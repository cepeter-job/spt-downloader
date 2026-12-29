"""Read the signed-in operator's filtered Coretax case grid."""
from contextlib import suppress
import json
import re
import time

from coretax_browser import CaptureCancelled
from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX
from coretax_transport import system_ca_manager
from .auth import AuthBlocked, CORETAX_ORIGIN, authenticate_owned
from .interaction import MY_CASE_PAGE_LIMIT, MY_CASE_PAGE_SIZE, validate_my_case_row, write_my_cases_result
from .json_policy import strict_object_pairs
from .profile_lifecycle import temporary_profile


_PAGE_URL = f'{CORETAX_ORIGIN}/case-management/id-ID/my-cases'
_LIST_URL = f'{CORETAX_ORIGIN}/casemanagement/api/caselist/mycases'
_CASE_TYPE = 'Pemeriksaan Lengkap di KPP'
_CASE_STATUS = 'In Progress'
_COLUMNS = ('MainTaxpayerTIN', 'MainTaxpayerName', 'CaseNumber', 'WorkflowStep')
_NEXT = 'csm-my-cases-list-grid p-paginator button.p-paginator-next'
_TIMEOUT_MS = 12_000
_MAX_PAGE_BYTES = 1024 * 1024
_START_READ = '''args => {
    const state = {controller: new AbortController(), result: null};
    const read = (''' + CORETAX_BROWSER_REQUEST + ''');
    read(args, state.controller).then(result => state.result = result,
                                     () => state.result = {error: 'transport'});
    return state;
}'''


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
    projected = [row[key] for key in _COLUMNS]
    validate_my_case_row(projected)
    return projected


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
        numbers = {row[2] for row in page_rows}
        if len(numbers) != len(page_rows) or seen.intersection(numbers):
            break
        rows.extend(page_rows)
        seen.update(numbers)
        if len(rows) == total or len(data) < MY_CASE_PAGE_SIZE:
            break
    return {'partial': len(rows) != total, 'rows': rows}


def _reject_json_constant(_):
    raise MyCasesError('Case list contains a non-JSON number')


def _response_page(response):
    status, raw = response.get('status'), response.get('raw')
    if status in (401, 403):
        raise AuthBlocked('Coretax refused access to the case list')
    if status != 200 or not isinstance(raw, str):
        raise MyCasesError('Coretax did not return a bounded case list')
    payload = json.loads(raw, object_pairs_hook=lambda pairs: strict_object_pairs(
        pairs, lambda: MyCasesError('Case list contains a duplicate JSON key')),
        parse_constant=_reject_json_constant)
    if not isinstance(payload, dict) or payload.get('IsSuccessful') is not True:
        raise MyCasesError('Coretax did not confirm the case list')
    data = payload.get('Payload')
    if not isinstance(data, dict):
        raise MyCasesError('Missing case list payload')
    return data.get('TotalRecords'), data.get('Data')


def _bounded_response(page, body, correlation, check_cancel):
    check_cancel()
    deadline = time.monotonic() + _TIMEOUT_MS / 1000
    state = page.evaluate_handle(_START_READ, {
        'origin': CORETAX_ORIGIN, 'documentUrl': _PAGE_URL, 'path': _LIST_URL,
        'tokenPrefix': CORETAX_SESSION_PREFIX, 'method': 'POST', 'body': body,
        'rawResponse': True, 'maxChars': _MAX_PAGE_BYTES, 'timeoutMs': _TIMEOUT_MS,
        'correlationId': correlation,
    })
    try:
        while True:
            check_cancel()
            if time.monotonic() >= deadline:
                raise MyCasesError('Case list response timed out')
            response = state.evaluate('state => state.result')
            if response is not None:
                if response.get('error') == 'timeout':
                    raise MyCasesError('Case list response timed out')
                return response
            page.wait_for_timeout(25)
    finally:
        try:
            state.evaluate('state => state.controller.abort()')
            state.dispose()
        except Exception:  # nosec B110 - Navigation already discards the owned document and stream.
            pass


def _wait_for_grid_request(page, first, held_request, check_cancel):
    check_cancel()
    if first == 0:
        page.goto(_PAGE_URL, wait_until='domcontentloaded', timeout=_TIMEOUT_MS)
    else:
        page.locator(_NEXT).click(timeout=_TIMEOUT_MS)
    deadline = time.monotonic() + _TIMEOUT_MS / 1000
    while held_request() is None:
        check_cancel()
        if time.monotonic() >= deadline:
            raise MyCasesError('Owned case list request was not observed')
        page.wait_for_timeout(25)


def _read_live(page, check_cancel):
    def read_page(first):
        held = None
        dispatched = False
        filtered = _filtered_body(first)

        def filter_request(route):
            nonlocal held, dispatched
            request = route.request
            try:
                check_cancel()
                if (request.url == _LIST_URL and request.frame == page.main_frame
                        and page.url == _PAGE_URL and request.method == 'POST'
                        and request.redirected_from is None):
                    body = request.post_data_json
                    if held is None and body == _request_body(first, []):
                        held = route
                        return
                    if held is not None and not dispatched and body == filtered:
                        dispatched = True
                        route.fallback()
                        return
            except (CaptureCancelled, ValueError):
                route.abort()
                return
            route.abort()

        page.route(_LIST_URL, filter_request)
        try:
            _wait_for_grid_request(page, first, lambda: held, check_cancel)
            check_cancel()
            correlation = held.request.headers.get('x-correlation-id', '')
            if correlation and not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', correlation):
                raise MyCasesError('Invalid case list correlation header')
            # Rebuild the changed body's portal header and stream in the same owned document.
            response = _bounded_response(page, filtered, correlation, check_cancel)
            result = _response_page(response)
            check_cancel()
            if not dispatched or page.url != _PAGE_URL:
                raise MyCasesError('Case list response is not bound to the owned request')
            held.fulfill(status=200, content_type='application/json', body=response['raw'])
            held = None
            return result
        finally:
            if held is not None:
                with suppress(Exception):
                    held.abort()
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
