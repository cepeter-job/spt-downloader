"""Read the signed-in operator's filtered Coretax case grid."""
import json

from coretax_browser import CaptureCancelled
from coretax_transport import system_ca_manager
from .auth import AuthBlocked, CORETAX_ORIGIN, authenticate_owned
from .interaction import MY_CASE_PAGE_LIMIT, MY_CASE_PAGE_SIZE, validate_my_cases_result, write_my_cases_result
from .profile_lifecycle import temporary_profile


_PAGE_URL = f'{CORETAX_ORIGIN}/case-management/id-ID/my-cases'
_LIST_URL = f'{CORETAX_ORIGIN}/casemanagement/api/caselist/mycases'
_CASE_TYPE = 'Pemeriksaan Lengkap di KPP'
_CASE_STATUS = 'In Progress'
_COLUMNS = ('MainTaxpayerTIN', 'MainTaxpayerName', 'CaseNumber', 'WorkflowStep')
_NEXT = 'csm-my-cases-list-grid p-paginator button.p-paginator-next'
_TIMEOUT_MS = 12_000
_MAX_PAGE_BYTES = 1024 * 1024


class MyCasesError(ValueError):
    """The case list could not be verified."""


def _request_body(first, filters):
    return {
        'First': first, 'Rows': MY_CASE_PAGE_SIZE, 'SortField': '', 'SortOrder': 1,
        'Filters': filters, 'LanguageId': 'id-ID',
    }


def _filtered_body(first):
    return _request_body(first, [
        {'PropertyName': field, 'Value': value, 'MatchMode': 'equals',
         'CaseSensitive': True, 'AsString': False}
        for field, value in (('CaseTypeName', _CASE_TYPE), ('CaseStatus', _CASE_STATUS))
    ])


def _project(row):
    if (not isinstance(row, dict) or row.get('CaseTypeName') != _CASE_TYPE
            or row.get('CaseStatus') != _CASE_STATUS or not all(key in row for key in _COLUMNS)):
        raise MyCasesError('Case row does not match the observed filters or fields')
    return [row[key] for key in _COLUMNS]


def collect_my_cases(read_page, check_cancel):
    rows = []
    seen = set()
    total = None
    for first in range(0, MY_CASE_PAGE_LIMIT * MY_CASE_PAGE_SIZE, MY_CASE_PAGE_SIZE):
        check_cancel()
        page_total, data = read_page(first)
        check_cancel()
        if (type(page_total) is not int or not isinstance(data, list)
                or not 0 <= len(data) <= MY_CASE_PAGE_SIZE or page_total < first + len(data)):
            raise MyCasesError('Invalid case list page')
        if total is not None and total != page_total:
            break
        total = page_total
        page_rows = [_project(row) for row in data]
        validate_my_cases_result({'partial': True, 'rows': page_rows})
        numbers = {row[2] for row in page_rows}
        if len(numbers) != len(page_rows) or seen.intersection(numbers):
            break
        rows.extend(page_rows)
        seen.update(numbers)
        if len(rows) == total or len(data) < MY_CASE_PAGE_SIZE:
            break
    return {'partial': len(rows) != total, 'rows': rows}


def _response_page(response):
    if response.status != 200 or response.url != _LIST_URL:
        raise MyCasesError('Coretax did not return a case list')
    body = response.body()
    if len(body) > _MAX_PAGE_BYTES:
        raise MyCasesError('Case list response exceeds the page limit')
    payload = json.loads(body)
    if not isinstance(payload, dict) or payload.get('IsSuccessful') is not True:
        raise MyCasesError('Coretax did not confirm the case list')
    data = payload.get('Payload')
    if not isinstance(data, dict):
        raise MyCasesError('Missing case list payload')
    return data.get('TotalRecords'), data.get('Data')


def _read_live(page, check_cancel):
    def read_page(first):
        bound_request = None

        def filter_request(route):
            nonlocal bound_request
            request = route.request
            try:
                check_cancel()
                if (bound_request is not None or request.url != _LIST_URL or request.frame != page.main_frame
                        or page.url != _PAGE_URL or request.method != 'POST'
                        or request.redirected_from is not None
                        or request.post_data_json != _request_body(first, [])):
                    route.abort()
                    return
            except (CaptureCancelled, ValueError):
                route.abort()
                return
            bound_request = request
            # Keep the portal's authentication and change only the observed filters.
            route.fallback(post_data=json.dumps(_filtered_body(first)))

        page.route(_LIST_URL, filter_request)
        try:
            with page.expect_response(lambda response: response.request == bound_request,
                                      timeout=_TIMEOUT_MS) as pending:
                if first == 0:
                    page.goto(_PAGE_URL, wait_until='domcontentloaded', timeout=_TIMEOUT_MS)
                else:
                    page.locator(_NEXT).click(timeout=_TIMEOUT_MS)
            check_cancel()
            if page.url != _PAGE_URL:
                raise MyCasesError('The case list navigated away')
            return _response_page(pending.value)
        finally:
            page.unroute(_LIST_URL, filter_request)
            check_cancel()

    return collect_my_cases(read_page, check_cancel)


def run_my_cases(payload, root, job_id, browser, headless, emit, check_cancel, playwright_factory):
    def login_required(kind, _message):
        if kind == 'login_required':
            emit({'job_id': job_id, 'type': kind, 'stage': 'authentication', 'percent': 0})

    def finish(status, code):
        emit({'job_id': job_id, 'type': 'terminal', 'stage': 'finished',
              'status': status, 'percent': 100 if status == 'COMPLETE' else 0})
        return code

    try:
        check_cancel()
        account = payload.get('account') if isinstance(payload, dict) else None
        if (not isinstance(account, str) or len(account) > 256 or '\0' in account
                or (account and not account.strip())):
            return finish('BLOCKED', 3)
        with (temporary_profile(root, 'login-run') as profile,
              system_ca_manager(playwright_factory()) as playwright):
            context, page = authenticate_owned(playwright, profile, browser, headless,
                                               login_required, check_cancel, account=account)
            try:
                result = _read_live(page, check_cancel)
            finally:
                context.close()
        check_cancel()
        write_my_cases_result(root / 'jobs' / job_id, job_id, result)
        check_cancel()
        return finish('PARTIAL', 2) if result['partial'] else finish('COMPLETE', 0)
    except CaptureCancelled:
        return finish('CANCELLED', 4)
    except AuthBlocked:
        return finish('BLOCKED', 3)
    except Exception:
        return finish('ERROR', 1)
