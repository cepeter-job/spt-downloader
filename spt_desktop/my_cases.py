"""Read the signed-in operator's filtered Coretax case grid."""
from contextlib import suppress
import json
import re
import time
from uuid import UUID, uuid4

from playwright.sync_api import Error as PlaywrightError

from coretax_browser import CaptureCancelled
from coretax_portal_request import (CORETAX_BROWSER_REQUEST_ABORTABLE, CORETAX_SESSION_PREFIX,
                                    dispose_owned_document)
from coretax_transport import system_ca_manager
from . import diagnostics
from .auth import AuthBlocked, CORETAX_ORIGIN, CoretaxAuthorizeUnavailable, authenticate_owned
from .interaction import (
    AUDIT_PROGRAM_CASE_STEP, MY_CASE_PAGE_LIMIT, MY_CASE_PAGE_SIZE, MY_CASE_PICKER_ROUTES,
    validate_my_case_row, write_my_cases_result,
)
from .json_policy import strict_object_pairs
from .profile_lifecycle import temporary_profile


_PAGE_URL = f'{CORETAX_ORIGIN}/case-management/id-ID/my-cases'
_LIST_URL = f'{CORETAX_ORIGIN}/casemanagement/api/caselist/mycases'
_PROCESSING_LIST_URL = f'{CORETAX_ORIGIN}/casemanagement/api/caseprocessingrequest/getcaseprocessingrequests'
_CASE_TYPE = 'Pemeriksaan Lengkap di KPP'
_CASE_STATUS = 'In Progress'
_COLUMNS = ('MainTaxpayerTIN', 'MainTaxpayerName', 'CaseNumber', 'WorkflowStep')
_NEXT = 'csm-my-cases-list-grid p-paginator button.p-paginator-next'
_REFRESH = 'csm-my-cases-list-grid button:has(span.pi-refresh)'
_AUTO_REQUEST_GRACE_MS = 1_500
_CLICK_TIMEOUT_MS = 2_000
_TIMEOUT_MS = 12_000
_MAX_PAGE_BYTES = 1024 * 1024
_REQUEST_TAG = 'SPT-CASE/1 '
_MAX_REQUEST_BYTES = 4096
_PROCESSING_MAX_ROWS = MY_CASE_PAGE_LIMIT * MY_CASE_PAGE_SIZE
# Tag only inspected grid POSTs, before the portal can issue its first request.
# Strip the prefix at the route so the browser's headers and original JSON bytes stay intact.
_MARK_DOCUMENT = r'''({pageUrl, listUrl, key, tag}) => {
    if (window !== window.top || location.href !== pageUrl) return;
    const owner = crypto.randomUUID();
    Object.defineProperty(document, key, {value: owner});
    const tagged = (body, dispatch, correlation) => typeof body === 'string'
        ? `${tag}${owner} ${dispatch} ${correlation}\n${body}`
        : body;
    const matches = (method, url) => String(method).toUpperCase() === 'POST' &&
        new URL(String(url), location.href).href === listUrl;
    const fetch = window.fetch;
    window.fetch = function(input, init) {
        const request = input instanceof Request ? input : null;
        if (!matches(init?.method ?? request?.method ?? 'GET', request?.url ?? input))
            return fetch.apply(this, arguments);
        const correlation = new Headers(init?.headers ?? request?.headers).get('x-correlation-id') ?? '';
        const body = tagged(init?.body, init?.[key] ?? '', correlation);
        return fetch.call(this, input, {...init, body});
    };
    const xhr = XMLHttpRequest.prototype;
    const open = xhr.open, send = xhr.send, setHeader = xhr.setRequestHeader;
    const listRequests = new WeakMap();
    xhr.open = function(method, url) {
        open.apply(this, arguments);
        if (matches(method, url)) listRequests.set(this, {correlation: null});
        else listRequests.delete(this);
    };
    xhr.setRequestHeader = function(name, value) {
        setHeader.apply(this, arguments);
        const mark = listRequests.get(this);
        if (mark && String(name).toLowerCase() === 'x-correlation-id') {
            const correlation = String(value).trim();
            mark.correlation = mark.correlation === null ? correlation : `${mark.correlation}, ${correlation}`;
        }
    };
    xhr.send = function(body) {
        const mark = listRequests.get(this);
        if (!mark) return send.apply(this, arguments);
        return send.call(this, tagged(body, '', mark.correlation ?? ''));
    };
}'''
_START_READ = '''(doc, args) => {
    if (doc !== document) throw new Error('Case document changed');
    const state = {controller: new AbortController(), result: null};
    const read = (''' + CORETAX_BROWSER_REQUEST_ABORTABLE + ''');
    const fetchCase = (url, init) => window.fetch(url, {...init, [args.documentKey]: args.dispatchId});
    state.pending = read(args, state.controller, fetchCase).then(result => state.result = result,
                                                               () => state.result = {error: 'transport'});
    return state;
}'''


class MyCasesError(ValueError):
    """The case list could not be verified."""


class _ContinuationError(MyCasesError):
    """The optional short-page continuation read could not be verified."""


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


def _processing_request_body(case_id, first=0):
    return {
        'CaseIdentifier': case_id, 'First': first, 'Rows': MY_CASE_PAGE_SIZE,
        'SortField': '', 'SortOrder': 1, 'Filters': [], 'LanguageId': 'id-ID',
    }


def _canonical_case_id(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = UUID(value)
    except (ValueError, TypeError, AttributeError):
        return None
    if value.lower() != str(parsed):
        return None
    return str(parsed)


def _tax_year_from_period_code(code):
    if not isinstance(code, str) or not re.fullmatch(
            r'(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])(?:19|20)\d{2}', code):
        return None
    return code[-4:]


def _embedded_json(value):
    if not isinstance(value, str):
        raise MyCasesError('Invalid embedded case form data')
    result = _decode_case_json(value)
    if not isinstance(result, dict):
        raise MyCasesError('Invalid embedded case form object')
    return result


def _embedded_items(raw):
    if not isinstance(raw, str):
        raise MyCasesError('Invalid embedded case form data')
    data = _decode_case_json(raw)
    if isinstance(data, dict):
        items = data.get('Items')
    elif isinstance(data, list):
        items = data
    else:
        raise MyCasesError('Invalid embedded case form object')
    return items if isinstance(items, list) else None


def _item_period_years(value):
    form_raw = value.get('FormData')
    if isinstance(form_raw, str):
        form = _embedded_json(form_raw)
        return filter(None, [_tax_year_from_period_code(form.get('TaxPeriodCode'))])
    return filter(None, (_tax_year_from_period_code(value.get(field))
                         for field in ('StartTaxablePeriod', 'EndTaxablePeriod')))


def _extract_case_years(processing_rows):
    years = set()
    if not isinstance(processing_rows, list):
        raise MyCasesError('Invalid processing request list')
    for request in processing_rows:
        if not isinstance(request, dict) or not request.get('Data'):
            continue
        items = _embedded_items(request['Data'])
        if items is None:
            continue
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('Value'), str):
                continue
            value = _embedded_json(item['Value'])
            years.update(_item_period_years(value))
    return sorted(years)


def _processing_page_identity(processing_rows, canonical_id, seen_processing_ids):
    page_ids = set()
    stable = True
    for processing_row in processing_rows:
        if not isinstance(processing_row, dict):
            raise MyCasesError('Processing response identity is missing')
        response_case_id = processing_row.get('CaseAggregateIdentifier')
        if _canonical_case_id(response_case_id) != canonical_id:
            raise MyCasesError('Processing response belongs to another case')
        processing_id = processing_row.get('ProcessingRequestIdentifier')
        if (not isinstance(processing_id, str) or not processing_id
                or processing_id in seen_processing_ids or processing_id in page_ids):
            stable = False
        else:
            page_ids.add(processing_id)
    return page_ids, stable


def _processing_page_valid(page_total, processing_rows, first, total):
    return (type(page_total) is int
            and len(processing_rows) <= MY_CASE_PAGE_SIZE
            and page_total >= 0
            and page_total >= first + len(processing_rows)
            and (total is None or total == page_total))


def _processing_advance(page_total, processing_rows, first, total, stable, valid):
    if not stable or not valid:
        return total, False, None
    if total is None:
        total = page_total
    if total > _PROCESSING_MAX_ROWS:
        return total, False, None
    end = first + len(processing_rows)
    if len(processing_rows) < MY_CASE_PAGE_SIZE:
        return total, end == total, None
    if end >= total:
        return total, True, None
    next_first = first + MY_CASE_PAGE_SIZE
    if next_first >= _PROCESSING_MAX_ROWS:
        return total, False, None
    return total, True, next_first


def _processing_years_for_case(document, row, check_cancel):
    case_id = row.get('AggregateIdentifier')
    canonical_id = _canonical_case_id(case_id)
    if canonical_id is None:
        raise MyCasesError('Case aggregate identifier is invalid')
    years = set()
    seen_processing_ids = set()
    total = None
    first = 0
    complete = True
    while True:
        check_cancel()
        response = _bounded_response(
            document, _processing_request_body(case_id, first), '', check_cancel,
            path=_PROCESSING_LIST_URL)
        page_total, processing_rows = _response_page(response)
        check_cancel()
        if processing_rows is None and page_total == 0:
            processing_rows = []
        if not isinstance(processing_rows, list):
            raise MyCasesError('Invalid processing request list')
        page_ids, stable = _processing_page_identity(
            processing_rows, canonical_id, seen_processing_ids)
        valid = _processing_page_valid(page_total, processing_rows, first, total)
        years.update(_extract_case_years(processing_rows))
        seen_processing_ids.update(page_ids)
        total, page_complete, next_first = _processing_advance(
            page_total, processing_rows, first, total, stable, valid)
        if not page_complete:
            complete = False
        if next_first is None:
            break
        first = next_first
    return sorted(years), complete


def _enrich_case_years(document, rows, check_cancel):
    all_complete = True
    for row in rows:
        check_cancel()
        if not isinstance(row, dict):
            raise MyCasesError('Invalid case list row')
        years, complete = _processing_years_for_case(document, row, check_cancel)
        row['_case_tax_year'] = ', '.join(years)
        if not complete:
            all_complete = False
    return all_complete


def _admit_case_row(row):
    if (not isinstance(row, dict) or row.get('CaseTypeName') != _CASE_TYPE
            or row.get('CaseStatus') != _CASE_STATUS or not all(key in row for key in _COLUMNS)):
        raise MyCasesError('Case row does not match the observed filters or fields')
    case_id = _canonical_case_id(row.get('AggregateIdentifier'))
    if case_id is None:
        raise MyCasesError('Case aggregate identifier is invalid')
    return case_id


def _project(row, year=None):
    if (not isinstance(row, dict) or row.get('CaseTypeName') != _CASE_TYPE
            or row.get('CaseStatus') != _CASE_STATUS or not all(key in row for key in _COLUMNS)):
        raise MyCasesError('Case row does not match the observed filters or fields')
    if year is None:
        year = row.get('_case_tax_year', '')
    if not isinstance(year, str):
        raise MyCasesError('Case tax year is invalid')
    projected = [row[key] for key in _COLUMNS]
    projected.insert(2, year)
    validate_my_case_row(projected)
    return projected


def _valid_case_list_page(page_total, data, first):
    return (type(page_total) is int
            and isinstance(data, list)
            and len(data) <= MY_CASE_PAGE_SIZE
            and page_total >= 0
            and page_total >= first + len(data))


def _admit_case_page(data, seen_numbers, seen_ids):
    admitted = []
    page_numbers = set()
    page_ids = set()
    for raw in data:
        case_id = _admit_case_row(raw)
        projected = _project(raw, '')
        number = projected[3]
        if (number in page_numbers or case_id in page_ids
                or number in seen_numbers or case_id in seen_ids):
            return admitted, page_numbers, page_ids, True
        page_numbers.add(number)
        page_ids.add(case_id)
        admitted.append(raw)
    return admitted, page_numbers, page_ids, False


def _eligible_cases(admitted, selection):
    if selection == 'audit_program':
        return [row for row in admitted if row['WorkflowStep'] == AUDIT_PROGRAM_CASE_STEP]
    return admitted


def _project_admitted_page(admitted, selection):
    page_rows = []
    for raw in admitted:
        row = _project(raw)
        if selection is not None:
            npwp, name, year, number, _step = row
            row = {'url': MY_CASE_PICKER_ROUTES[selection] + raw['AggregateIdentifier'],
                   'taxpayer_name': name, 'tax_year': year, 'case_number': number}
            if selection == 'audit_program':
                row['npwp'] = npwp
        else:
            due_date = raw.get('TopDueDate')
            if due_date not in (None, '', '0001-01-01T00:00:00'):
                row.append(due_date)
                validate_my_case_row(row)
        page_rows.append(row)
    return page_rows


def _probe_short_page(page_total, data, first, probe_page):
    """Resolve a short page below the reported total with one continuation read.

    Returns ``(stop, reconciled, probed)``. ``reconciled`` is true only when the
    same-filter continuation is a valid empty page with the same total.
    """
    if probe_page is None or not data:
        return 'total_mismatch', False, False
    next_first = first + len(data)
    try:
        probe_total, probe_data = probe_page(next_first)
    except _ContinuationError:
        return 'total_mismatch', False, True
    if probe_total != page_total:
        return 'total_changed', False, True
    if not _valid_case_list_page(probe_total, probe_data, next_first) or probe_data:
        return 'total_mismatch', False, True
    # The portal total can include rows excluded by the exact filters.
    return None, True, True


def collect_my_cases(read_page, check_cancel, enrich_page=None, *, selection=None,
                     probe_page=None):
    rows = []
    seen_numbers = set()
    seen_ids = set()
    total = None
    years_complete = True
    pages = 0
    admitted_count = 0
    stop = 'page_limit'
    total_reconciled = False
    for first in range(0, MY_CASE_PAGE_LIMIT * MY_CASE_PAGE_SIZE, MY_CASE_PAGE_SIZE):
        check_cancel()
        page_total, data = read_page(first)
        check_cancel()
        if not _valid_case_list_page(page_total, data, first):
            raise MyCasesError('Invalid case list page')
        pages += 1
        if total is not None and total != page_total:
            stop = 'total_changed'
            break
        total = page_total
        admitted, page_numbers, page_ids, duplicate = _admit_case_page(
            data, seen_numbers, seen_ids)
        admitted_count += len(page_ids)
        if duplicate:
            stop = 'duplicate_row'
            break
        eligible = _eligible_cases(admitted, selection)
        if enrich_page is not None and eligible:
            page_complete = enrich_page(eligible, check_cancel)
            if page_complete is False:
                years_complete = False
        rows.extend(_project_admitted_page(eligible, selection))
        seen_numbers.update(page_numbers)
        seen_ids.update(page_ids)
        if len(seen_ids) == total:
            stop = None
            break
        if len(data) < MY_CASE_PAGE_SIZE:
            stop, total_reconciled, probed = _probe_short_page(
                total, data, first, probe_page)
            pages += probed
            break
    partial = (len(seen_ids) != total and not total_reconciled) or not years_complete
    if partial:
        diagnostics.record('my_cases.list_partial', level='WARNING',
                           **_partial_diagnostic_fields(
                               selection, stop, total, admitted_count, len(rows), pages,
                               years_complete))
    return {'partial': partial, 'rows': rows}


def _partial_diagnostic_fields(selection, stop, total, admitted, row_count, pages,
                               years_complete):
    """Build the bounded payload for one partial case list.

    Counts and one fixed stop reason only; never NPWP, taxpayer names, case
    numbers or row values.
    """
    return {
        'operation': 'my_cases',
        'my_cases_selection': 'list' if selection is None else selection,
        'my_cases_partial_reason': stop or 'years_incomplete',
        'my_cases_total': total if type(total) is int else 0,
        'my_cases_admitted': admitted,
        'my_cases_rows': row_count,
        'my_cases_pages': pages,
        'my_cases_years_incomplete': not years_complete,
    }


def _reject_json_constant(_):
    raise MyCasesError('Case list contains a non-JSON number')


def _decode_case_json(raw):
    return json.loads(raw, object_pairs_hook=lambda pairs: strict_object_pairs(
        pairs, lambda: MyCasesError('Case list contains a duplicate JSON key')),
        parse_constant=_reject_json_constant)


def _split_tagged_request(raw):
    if not isinstance(raw, bytes) or len(raw) > _MAX_REQUEST_BYTES:
        raise MyCasesError('Case list request has no bounded local marker')
    marker, _, original = raw.partition(b'\n')
    match = re.fullmatch(
        re.escape(_REQUEST_TAG.encode('ascii')) + rb'([a-f0-9-]{36}) ([a-f0-9]{32})? ([A-Za-z0-9_.:/+=-]{0,128})',
        marker)
    if match is None or not original:
        raise MyCasesError('Invalid case list request marker')
    owner, dispatch, correlation = (value.decode('ascii') for value in match.groups(b''))
    return owner, dispatch, correlation, original


def _response_page(response):
    status, raw = response.get('status'), response.get('raw')
    if status in (401, 403):
        raise AuthBlocked('Coretax refused access to the case list')
    if status != 200 or not isinstance(raw, str):
        raise MyCasesError('Coretax did not return a bounded case list')
    payload = _decode_case_json(raw)
    if not isinstance(payload, dict) or payload.get('IsSuccessful') is not True:
        raise MyCasesError('Coretax did not confirm the case list')
    data = payload.get('Payload')
    if not isinstance(data, dict):
        raise MyCasesError('Missing case list payload')
    return data.get('TotalRecords'), data.get('Data')


def _bounded_response(document, body, correlation, check_cancel, *, dispatch_id='', document_key='',
                      path=_LIST_URL):
    check_cancel()
    deadline = time.monotonic() + _TIMEOUT_MS / 1000
    state = document.evaluate_handle(_START_READ, {
        'origin': CORETAX_ORIGIN, 'documentUrl': _PAGE_URL, 'path': path,
        'tokenPrefix': CORETAX_SESSION_PREFIX, 'method': 'POST', 'body': body,
        'rawResponse': True, 'maxChars': _MAX_PAGE_BYTES, 'timeoutMs': _TIMEOUT_MS,
        'correlationId': correlation, 'dispatchId': dispatch_id, 'documentKey': document_key,
    })
    try:
        while True:
            check_cancel()
            if time.monotonic() >= deadline:
                raise MyCasesError('Case list response timed out')
            response = state.evaluate('''async state => {
                await Promise.race([state.pending, new Promise(resolve => setTimeout(resolve, 25))]);
                return state.result;
            }''')
            if response is not None:
                if response.get('error') == 'timeout':
                    raise MyCasesError('Case list response timed out')
                return response
    finally:
        with suppress(Exception):
            state.evaluate('state => state.controller.abort()')
        dispose_owned_document(state)


class _CaseGrid:
    def __init__(self, page, check_cancel):
        self.page = page
        self.check_cancel = check_cancel
        self.key = uuid4().hex
        self.document = None
        self.document_id = None
        self.committed = False
        self.navigation_requested = False
        self.invalid = False
        self.first = None
        self.held = None
        self.correlation = ''
        self.dispatch_id = None
        self.forwarded = False
        self.continuation = False

    def on_request(self, request):
        if request.is_navigation_request() and request.frame == self.page.main_frame:
            if self.committed:
                self.invalid = True
            self.navigation_requested = True

    def on_navigation(self, frame):
        if frame != self.page.main_frame:
            return
        new_document = self.navigation_requested
        self.navigation_requested = False
        if frame.url != _PAGE_URL or (self.committed and new_document):
            self.invalid = True
        if new_document or not self.committed:
            self.committed = True

    def check(self):
        self.check_cancel()
        if self.invalid:
            raise MyCasesError('Case list document or request changed')

    def check_document(self):
        self.check()
        try:
            owner = self.document.evaluate(
                "(doc, args) => doc === document && location.href === args.url ? doc[args.key] : null",
                {'key': self.key, 'url': _PAGE_URL})
        except PlaywrightError:
            self.check()
            raise MyCasesError('Case list document is unavailable') from None
        self.check()
        if not owner or owner != self.document_id:
            raise MyCasesError('Case list request is from another document')

    def _accept(self, route):
        self.check()
        request = route.request
        if (self.first is None or not self.committed or request.url != _LIST_URL
                or request.method != 'POST' or request.frame != self.page.main_frame
                or self.page.url != _PAGE_URL or request.redirected_from is not None
                or request.resource_type not in ('xhr', 'fetch')):
            raise MyCasesError('Unsupported case list request')
        owner, dispatch_id, correlation, original = _split_tagged_request(request.post_data_buffer)
        if self.document_id is not None and owner != self.document_id:
            raise MyCasesError('Case list request is from another document')
        body = _decode_case_json(original.decode('utf-8'))
        if (self.continuation and self.held is None and not self.forwarded
                and dispatch_id == self.dispatch_id and correlation == self.correlation
                and body == _filtered_body(self.first)):
            self.forwarded = True
            self.check_document()
            route.fallback(post_data=original)
        elif self.held is None and not dispatch_id and body == _request_body(self.first, []):
            self.held = route
            self.document_id = owner
            self.correlation = correlation
        elif (self.held is not None and not self.forwarded and dispatch_id == self.dispatch_id
              and correlation == self.correlation and body == _filtered_body(self.first)):
            self.forwarded = True
            self.check_document()
            route.fallback(post_data=original)
        else:
            raise MyCasesError('Ambiguous case list requests')

    def intercept(self, route):
        try:
            self._accept(route)
        except (CaptureCancelled, PlaywrightError, ValueError):
            self.invalid = True
            with suppress(PlaywrightError):
                route.abort()

    def _request_first_page(self):
        deadline = time.monotonic() + _AUTO_REQUEST_GRACE_MS / 1000
        while self.held is None and time.monotonic() < deadline:
            self.check()
            self.page.wait_for_timeout(25)
        if self.held is not None:
            return
        deadline = time.monotonic() + _TIMEOUT_MS / 1000
        control = self.page.locator(_REFRESH)
        while self.held is None:
            self.check()
            if time.monotonic() >= deadline:
                raise MyCasesError('Case grid Refresh control was not actionable')
            if control.count() == 1 and control.is_visible() and control.is_enabled():
                self.check()
                if self.held is None:
                    control.click(timeout=_CLICK_TIMEOUT_MS)
                    return
            self.page.wait_for_timeout(25)

    def _wait_for_request(self):
        deadline = time.monotonic() + _TIMEOUT_MS / 1000
        while self.held is None:
            self.check()
            if time.monotonic() >= deadline:
                raise MyCasesError('Owned case list request was not observed')
            self.page.wait_for_timeout(25)
        self.check_document()

    def read(self, first):
        self.check()
        self.first = first
        self.forwarded = False
        try:
            if first == 0:
                self.page.goto(_PAGE_URL, wait_until='domcontentloaded', timeout=_TIMEOUT_MS)
                self.check()
                self.document = self.page.evaluate_handle('() => document')
                self._request_first_page()
            else:
                self.check_document()
                self.page.locator(_NEXT).click(timeout=_TIMEOUT_MS)
            self._wait_for_request()
            self.dispatch_id = uuid4().hex
            response = _bounded_response(self.document, _filtered_body(first), self.correlation,
                                         self.check_document, dispatch_id=self.dispatch_id, document_key=self.key)
            self.check()
            result = _response_page(response)
            self.check_document()
            if not self.forwarded:
                raise MyCasesError('Case list response is not bound to the owned request')
            self.held.fulfill(status=200, content_type='application/json', body=response['raw'])
            self.held = None
            self.check()
            return result
        except PlaywrightError:
            self.check()
            raise MyCasesError('Case list browser interaction failed') from None
        finally:
            self.first = self.dispatch_id = None
            if self.held is not None:
                with suppress(PlaywrightError):
                    self.held.abort()
                self.held = None

    def probe(self, first):
        """Read one same-filter continuation after a short terminal page."""
        self.check()
        self.check_document()
        self.first = first
        self.forwarded = False
        self.continuation = True
        self.dispatch_id = uuid4().hex
        try:
            try:
                response = _bounded_response(
                    self.document, _filtered_body(first), self.correlation,
                    self.check_document, dispatch_id=self.dispatch_id, document_key=self.key)
            except MyCasesError:
                self.check_document()
                raise _ContinuationError('Case list continuation failed') from None
            self.check()
            try:
                result = _response_page(response)
            except json.JSONDecodeError:
                raise _ContinuationError('Invalid case list continuation') from None
            except MyCasesError:
                raise _ContinuationError('Invalid case list continuation') from None
            self.check_document()
            if not self.forwarded:
                raise _ContinuationError('Case list response is not bound to the owned request')
            self.check()
            return result
        except PlaywrightError:
            self.check()
            raise MyCasesError('Case list browser interaction failed') from None
        finally:
            self.first = self.dispatch_id = None
            self.continuation = False


def _read_live(page, check_cancel, *, selection=None):
    grid = _CaseGrid(page, check_cancel)
    config = json.dumps({'pageUrl': _PAGE_URL, 'listUrl': _LIST_URL, 'key': grid.key, 'tag': _REQUEST_TAG})
    page.add_init_script(f'({_MARK_DOCUMENT})({config})')
    navigation, intercept = grid.on_navigation, grid.intercept
    request_listener = grid.on_request
    page.on('framenavigated', navigation)
    page.on('request', request_listener)
    try:
        page.route(_LIST_URL, intercept)
        result = collect_my_cases(
            grid.read, check_cancel,
            lambda admitted_rows, _cancel: _enrich_case_years(
                grid.document, admitted_rows, grid.check_document),
            selection=selection, probe_page=grid.probe)
        grid.check_document()
        return result
    finally:
        # The init script lives until the owned page closes. Keep its route
        # closed to further traffic so a late request cannot carry local markers.
        grid.invalid = True
        try:
            page.remove_listener('framenavigated', navigation)
            page.remove_listener('request', request_listener)
        finally:
            dispose_owned_document(grid.document)
            grid.document = None


def _picker_selection(payload):
    selection = payload.get('selection')
    if selection is not None and (
            not isinstance(selection, str) or selection not in MY_CASE_PICKER_ROUTES):
        raise MyCasesError('Invalid case picker selection')
    return selection


def run_my_cases(payload, root, job_id, browser, headless, emit, check_cancel, playwright_factory):
    def login_required(kind, _message):
        if kind == 'login_required':
            emit({'job_id': job_id, 'type': kind, 'stage': 'authentication', 'percent': 0})

    def finish(status, code, **fields):
        emit({'job_id': job_id, 'type': 'terminal', 'stage': 'finished',
              'status': status, 'percent': 100 if status == 'COMPLETE' else 0, **fields})
        return code

    try:
        check_cancel()
        account = payload.get('account') if isinstance(payload, dict) else None
        if (not isinstance(account, str) or len(account) > 256 or '\0' in account
                or (account and not account.strip())):
            return finish('BLOCKED', 3)
        selection = _picker_selection(payload)
        with (temporary_profile(root, 'login-run') as profile,
              system_ca_manager(playwright_factory()) as playwright):
            context, page = authenticate_owned(playwright, profile, browser, headless,
                                                login_required, check_cancel, account=account)
            try:
                result = _read_live(page, check_cancel, selection=selection)
                bound = (selection is None and account
                         and getattr(context, '_spt_saved_login_account', None) == account)
            finally:
                context.close()
        check_cancel()
        write_my_cases_result(root / 'jobs' / job_id, job_id, result, selection=selection)
        check_cancel()
        fields = {'case_account_bound': True} if bound else {}
        return finish('PARTIAL', 2, **fields) if result['partial'] else finish('COMPLETE', 0, **fields)
    except CaptureCancelled:
        return finish('CANCELLED', 4)
    except CoretaxAuthorizeUnavailable:
        return finish('BLOCKED', 3, message_code='my_cases.auth_http_500')
    except AuthBlocked:
        return finish('BLOCKED', 3)
    except Exception:
        return finish('ERROR', 1)
