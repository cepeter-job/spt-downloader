"""Optional L3-B direct comparison in the same authorized browser document."""
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
import time
import unicodedata
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import Error as PlaywrightError

from coretax_corporate_projection import (
    _L3_B_TAX_TYPE_BARE_LABELS, _L3_FOOTER_SPANS, _L3_HEADERS, _active_grid_payload, _l3_integer, _l3_usd_exact,
    _number, _project_corporate_catalog, project_l3_domestic_row,
)
from coretax_json import (
    CORPORATE_L3_FOOTER_URL, CORPORATE_L3_GRID_URL, CORPORATE_L3_REFERENCE_URLS,
    ORIGIN, JsonSafetyError, _UnsupportedMetadata, _capture_clock_interval, _corporate_json,
)
from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX
from spt_desktop import diagnostics

_KIND = 'TAX_TYPE_BY_OTHER_PARTIES'
_CATALOG_URL = CORPORATE_L3_REFERENCE_URLS[_KIND]
_OBSERVED_URLS = (CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL, _CATALOG_URL)
_QUERY_KEYS = {'ReturnSheetRecordId', 'PeriodYear', 'First', 'Rows',
               'SortField', 'SortOrder', 'Filters', 'LanguageId'}
_MAX_PAGES = 20
_MAX_BYTES = 4 * 1024 * 1024
# Live DOM RPCs exceeded 40 seconds on a 4654-row L3-B. Allow headroom
# without granting unbounded dispatch; include the footer in the total.
_REQUEST_TIMEOUT_MS = 60_000
_DISPATCH_OVERHEAD_SECONDS = 5
_CLOCK_SAMPLE = "doc => doc === document ? ({epoch_ms:Date.now(),timezone:Intl.DateTimeFormat().resolvedOptions().timeZone}) : null"


def _result(reason, pages=0):
    return {'result': 'matched' if reason == 'exact_match' else 'dom_fallback',
            'reason': reason, 'pages_compared': pages}


def _dom_refusal(reason):
    diagnostics.record('corporate.l3b_dom_gate', l3b_dom_gate=reason)
    return _result('dom_unverified')


def _request_refusal(reason, *, page_size=None, expected=0, observed=0, missing=0, extra=0):
    diagnostics.record('corporate.l3b_request_gate', l3b_request_gate=reason,
                       page_rows=page_size, l3b_expected_pages=expected,
                       l3b_observed_pages=observed, l3b_missing_pages=missing,
                       l3b_extra_pages=extra)
    return _result('request_unverified')


def _grid_request(request, return_id, period_year):
    return (isinstance(request, dict) and set(request) == _QUERY_KEYS
            and request['ReturnSheetRecordId'] == return_id and request['PeriodYear'] == period_year
            and request['LanguageId'] == 'id-ID' and request['SortField'] == 'WithholdingSlipsDate'
            and type(request['SortOrder']) is int and request['SortOrder'] == 1
            and request['Filters'] == [] and type(request['First']) is int and request['First'] >= 0
            and type(request['Rows']) is int and 1 <= request['Rows'] <= 500
            and request['First'] % request['Rows'] == 0)


def _payload(raw):
    envelope = _corporate_json(raw)
    if not isinstance(envelope, dict) or envelope.get('IsSuccessful') is not True or 'Payload' not in envelope:
        raise _UnsupportedMetadata('unverified_l3b_reply')
    return envelope['Payload']


# The existing replayable native contract is corporate-l3-v1, which binds
# Rows=10. Do not widen historical native evidence based on a DOM-only pilot.
_NATIVE_PAGE_SIZE = 10
_NATIVE_MAX_PAGES = 500
_NATIVE_CAPTURE_SECONDS = 180
_NATIVE_REQUEST_MS = 8000


def native_l3b_plan(query, total, return_id, period_year, max_pages):
    """Derive only First from a uniquely observed native first-page request."""
    if (not _grid_request(query, return_id, period_year)
            or query['First'] != 0 or query['Rows'] != _NATIVE_PAGE_SIZE
            or type(total) is not int or not 0 <= total <= 100000
            or type(max_pages) is not int or max_pages <= 0):
        return None
    offsets = range(0, max(total, 1), _NATIVE_PAGE_SIZE)
    if len(offsets) > min(max_pages, _NATIVE_MAX_PAGES):
        return None
    return [{**query, 'First': offset} for offset in offsets]


def native_l3b_rows(raw, query, total, labels, seen, last_date):
    """Validate a page without mutating the caller's accepted identity set."""
    payload = _payload(raw)
    if not _active_grid_payload(payload) or _l3_integer(payload['TotalRecords']) != total:
        raise _UnsupportedMetadata('native_l3b_page_total')
    rows = payload['Data']
    if rows is None and total == 0:
        rows = []
    if not isinstance(rows, list) or len(rows) != min(query['Rows'], total - query['First']):
        raise _UnsupportedMetadata('native_l3b_page_count')
    projected, keys = [], set()
    for i, row in enumerate(rows, query['First'] + 1):
        values, _ = project_l3_domestic_row(row, i, labels)
        key = row['RecordId']
        date = tuple(reversed(values[7].split('-')))
        if not isinstance(key, str) or not key or key in seen or key in keys or (
                last_date is not None and date < last_date):
            raise _UnsupportedMetadata('native_l3b_page_identity_or_order')
        keys.add(key)
        last_date = date
        projected.append(values)
    return projected, keys, last_date


def native_l3b_first_page_matches(display, rows, captured, labels):
    """Use the exact independently reviewed DOM display rules for the seed."""
    if not isinstance(captured, list) or len(captured) != len(display):
        return False
    for value, row, expected in zip(display, rows, captured, strict=True):
        value = value.copy()
        value[1] = _project_dom_name(value[1])
        if (row['TaxType'] == 'ARTICLE23' and labels.get('ARTICLE23') == 'PPh Pasal 23'
                and value[3] == 'PPh Pasal 23' and isinstance(expected, list)
                and len(expected) == 8 and expected[3] == 'ARTICLE23'):
            value[3] = 'ARTICLE23'
        # The saved seed also has rows whose exact bare source alias is rendered
        # unchanged. Require its expected current catalog binding first; this
        # accommodation is for comparison only, not the native workbook.
        raw_kind = row['TaxType']
        code = _L3_B_TAX_TYPE_BARE_LABELS.get(raw_kind) if type(raw_kind) is str else None
        if (code is not None and value[3] == labels.get(code) == f'PPh {raw_kind}'
                and isinstance(expected, list) and len(expected) == 8 and expected[3] == raw_kind):
            value[3] = raw_kind
        if value != expected:
            return False
    return True


def _direct_payload(fetch, endpoint, request):
    reply = fetch(endpoint, request)
    if (not isinstance(reply, dict) or type(reply.get('status')) is not int
            or not 200 <= reply['status'] < 300 or not isinstance(reply.get('raw'), str)):
        raise _UnsupportedMetadata('l3b_direct_request_failed')
    return _payload(reply['raw'])


# ECMAScript WhiteSpace + LineTerminator, exactly the \s set used by
# coretax_browser.CELL_JS. Python \s also accepts U+0085 and U+001C..001F
# but omits U+FEFF; neither Python split nor Unicode normalization is equivalent.
_NAME_DOM_WHITESPACE = re.compile(r'[\u0009-\u000d\u0020\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+')


def _project_dom_name(value):
    """Project only the validated L3-B Name into the DOM text-node contract."""
    return _NAME_DOM_WHITESPACE.sub(' ', value).strip(' ')


def _mismatch_row_shape(row):
    return isinstance(row, list) and len(row) == 8 and all(isinstance(v, str) for v in row)


def _mismatch_mask(a, b):
    return sum(1 << i for i, (x, y) in enumerate(zip(a, b)) if x != y)


def _mismatch_identity(row):
    # Both visible identity fields must be nonempty. They are used only
    # in memory, never as telemetry or as a replacement for row equality.
    return (row[2], row[6]) if row[2] and row[6] else None


def _name_difference(a, b):
    if a == b:
        return 'exact'
    if a.strip() == b.strip():
        return 'edge_whitespace'
    if ' '.join(a.split()) == ' '.join(b.split()):
        return 'whitespace'
    if unicodedata.normalize('NFC', a) == unicodedata.normalize('NFC', b):
        return 'unicode_canonical'
    if unicodedata.normalize('NFKC', a) == unicodedata.normalize('NFKC', b):
        return 'unicode_compatibility'
    if a.casefold() == b.casefold():
        return 'case_only'
    return 'different'


def _row_mismatch_evidence(display, expected, body, row_index, first, page_size):
    a, b = display[row_index], expected[row_index]
    identity = _mismatch_identity(a)
    matches = [i for i, row in enumerate(body) if _mismatch_row_shape(row)
               and identity is not None and _mismatch_identity(row) == identity]
    position = 'unavailable' if identity is None else 'absent'
    evidence = {}
    if len(matches) > 1:
        position = 'ambiguous'
    elif len(matches) == 1:
        index = matches[0]
        other = body[index]
        position = ('same_position' if index == first + row_index else
                    'same_page' if first <= index < first + len(expected) else 'other_page')
        evidence = {'l3b_identity_row': index + 1,
                    'l3b_identity_difference_mask': _mismatch_mask(a, other),
                    'l3b_identity_name_difference': _name_difference(a[1], other[1])}
    # Ignore ONLY the display-dependent label and generated ordinal here.
    # This detects a permutation even when the literal caption changes at
    # page boundaries. It does not grant acceptance or prove source identity.
    def content(row):
        return tuple(row[1:3] + row[4:])

    actual = [content(r) for r in display]
    wanted = [content(r) for r in expected]
    order = 'unresolved'
    if actual == wanted:
        order = 'same_order'
    elif Counter(actual) == Counter(wanted):
        order = ('same_date_permutation' if [r[7] for r in display] == [r[7] for r in expected]
                 else 'page_permutation')
    elif Counter(actual) <= Counter(content(r) for r in body if _mismatch_row_shape(r)):
        order = 'cross_page_membership'
    diagnostics.record('corporate.l3b_mismatch_evidence', pages=first // page_size + 1,
                       l3b_mismatch_row=first + row_index + 1,
                       l3b_difference_mask=_mismatch_mask(a, b),
                       l3b_page_mismatch_rows=sum(x != y for x, y in zip(display, expected)),
                       l3b_identity_position=position, l3b_name_difference=_name_difference(a[1], b[1]),
                       l3b_order_evidence=order, **evidence)


def _row_mismatch(display, expected, body, first, page_size):
    # Only fixed categories and positions leave this function. Ignore the
    # generated ordinal for permutation detection, never for acceptance.
    row_index = next((i for i, (a, b) in enumerate(zip(display, expected)) if a != b),
                     min(len(display), len(expected)))
    column = 0
    category = 'shape'
    if row_index < min(len(display), len(expected)):
        a, b = display[row_index], expected[row_index]
        if all(_mismatch_row_shape(r) for r in display + expected):
            _row_mismatch_evidence(display, expected, body, row_index, first, page_size)
            column = next(i + 1 for i, (x, y) in enumerate(zip(a, b)) if x != y)
            actual = Counter(tuple(r[1:]) for r in display)
            wanted = Counter(tuple(r[1:]) for r in expected)
            if actual == wanted and [r[1:] for r in display] != [r[1:] for r in expected]:
                category = ('same_date_permutation' if [r[7] for r in display] == [r[7] for r in expected]
                            else 'page_permutation')
            elif actual != wanted and actual <= Counter(tuple(r[1:]) for r in body if isinstance(r, list) and len(r) == 8
                                                and all(isinstance(v, str) for v in r)):
                category = 'cross_page_membership'
            else:
                differing = {i for x, y in zip(display, expected) for i in range(8) if x[i] != y[i]}
                if differing == {0}:
                    category = 'ordinal'
                elif differing == {3}:
                    category = 'tax_label'
                elif differing and differing <= {4, 5}:
                    def amount(value):
                        if not isinstance(value, str) or not re.fullmatch(r'-?(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]+)?', value):
                            raise InvalidOperation
                        return Decimal(value.replace('.', '').replace(',', '.'))
                    try:
                        equal = all(amount(x[i]) == amount(y[i]) for x, y in zip(display, expected)
                                    for i in differing if x[i] != y[i])
                    except InvalidOperation:
                        equal = False
                    category = 'amount_format' if equal else 'amount_difference'
                elif differing == {7}:
                    category = 'date_difference'
                else:
                    category = 'row_content'
    diagnostics.record('corporate.l3b_rows_mismatch', pages=first // page_size + 1,
                       l3b_mismatch_row=first + row_index + 1, l3b_mismatch_column=column,
                       l3b_mismatch_category=category)


def compare_l3b(dom, page_size, observed, footer_observed, labels, fetch, *, catalog_loader=None):
    """Compare fresh API rows and the callback totals, without promoting the DOM capture."""
    total = dom.get('source_total')
    if dom.get('complete') is not True:
        return _dom_refusal('incomplete')
    if dom.get('headers') != _L3_HEADERS[1]:
        return _dom_refusal('headers')
    if dom.get('footer_spans') != _L3_FOOTER_SPANS[1]:
        return _dom_refusal('footer_spans')
    if type(total) is not int or total < 0:
        return _dom_refusal('source_total')
    if type(dom.get('body_row_count')) is not int or dom['body_row_count'] != total:
        return _dom_refusal('body_count')
    if type(page_size) is not int or not 1 <= page_size <= 500:
        return _request_refusal('page_size_invalid')
    if not footer_observed:
        return _request_refusal('footer_unobserved', page_size=page_size)
    offsets = range(0, max(total, 1), page_size)
    if len(offsets) > _MAX_PAGES or dom.get('pages') != len(offsets):
        return _result('page_budget_or_shape')
    queries = {item['First']: item for item in observed if item['Rows'] == page_size}
    if set(queries) != set(offsets):
        return _request_refusal('offset_coverage', page_size=page_size,
                                expected=len(offsets), observed=len(queries),
                                missing=len(set(offsets) - set(queries)),
                                extra=len(set(queries) - set(offsets)))
    footer = dom.get('footer')
    if (not isinstance(footer, list) or len(footer) != 3
            or any(not isinstance(row, list) or len(row) != 4 for row in footer)):
        return _dom_refusal('footer_shape')
    # The exact reviewed L3-B spans and headers bind these two labels.
    # Live DOM uses TOTAL; the native projection uses JUMLAH. Never rewrite
    # the checkpoint or permit a generic caption/amount normalization.
    if footer[0][0] not in ('JUMLAH', 'TOTAL'):
        return _dom_refusal('footer_label')
    if catalog_loader is not None and labels is None:
        labels = catalog_loader()
        if not isinstance(labels, dict):
            return _result('catalog_unverified')
    if total and not isinstance(labels, dict):
        return _result('catalog_unverified')

    checked = 0
    try:
        for first in offsets:
            payload = _direct_payload(fetch, CORPORATE_L3_GRID_URL, queries[first])
            if not _active_grid_payload(payload):
                return _result('unverified_response', checked)
            if _l3_integer(payload['TotalRecords']) != total:
                return _result('count_mismatch', checked)
            source = payload['Data']
            rows = [] if total == 0 and source is None else source
            if not isinstance(rows, list) or len(rows) != min(page_size, total - first):
                return _result('count_mismatch', checked)
            expected = dom['rows'][first:first + len(rows)]
            display = [project_l3_domestic_row(row, position, labels)[0]
                       for position, row in enumerate(rows, first + 1)]
            # The inspected l3bcit renderer displays the literal source code
            # while its async description is unresolved (see the Nov 1
            # renderer evidence). Admit only the exact observed ARTICLE23
            # branch, after normal row/catalog validation; never treat the
            # bare Pasal 23 alias or an unknown code as the literal code.
            literal_count = 0
            name_count = 0
            for projected in display:
                # CELL_JS joins text nodes, collapses ECMAScript whitespace
                # and trims. Project the source Name independently of DOM
                # values; leave every other column and native output intact.
                name = _project_dom_name(projected[1])
                name_count += name != projected[1]
                projected[1] = name
            if name_count:
                diagnostics.record('corporate.l3b_name_whitespace', pages=first // page_size + 1,
                                   count=name_count)
            for source_row, projected, captured in zip(rows, display, expected):
                if (source_row['TaxType'] == 'ARTICLE23'
                        and labels.get('ARTICLE23') == 'PPh Pasal 23'
                        and projected[3] == 'PPh Pasal 23'
                        and isinstance(captured, list) and len(captured) == 8
                        and captured[3] == 'ARTICLE23'):
                    projected[3] = source_row['TaxType']
                    literal_count += 1
            if literal_count:
                diagnostics.record('corporate.l3b_literal_tax_label', pages=first // page_size + 1,
                                   count=literal_count)
            if display != expected:
                _row_mismatch(display, expected, dom['rows'][:total], first, page_size)
                return _result('rows_mismatch', checked)
            checked += 1
        query = {'ReturnSheetRecordId': queries[0]['ReturnSheetRecordId']}
        amounts = _direct_payload(fetch, CORPORATE_L3_FOOTER_URL, query)
        if not isinstance(amounts, dict) or set(amounts) != {'TaxBase', 'IncomeTax', 'IncomeTaxUsd'}:
            return _result('unverified_response', checked)
        _l3_usd_exact(amounts['IncomeTaxUsd'], nullish=True)
        totals = [_number(str(_l3_integer(amounts[key], nullish=True)), 0, locale='id-ID')
                  for key in ('TaxBase', 'IncomeTax')]
        return _result('exact_match' if footer[0][1:3] == totals else 'totals_mismatch', checked)
    except (JsonSafetyError, _UnsupportedMetadata) as error:
        # Never report the exception text, which may describe unsupported input.
        reason = ('request_failed' if error.args == ('l3b_direct_request_failed',)
                  else 'unverified_response')
        return _result(reason, checked)


def _reviewed_url(record):
    from coretax_browser import list_taxpayer_id

    fields = record.get('source_fields', {})
    list_url = record.get('list_url', '')
    if not isinstance(fields, dict) or not isinstance(list_url, str):
        return None
    try:
        source = urlsplit(list_url)
        taxpayer = list_taxpayer_id(list_url)
    except (RuntimeError, ValueError):
        return None  # An unverified list identity never authorizes replay.
    return_id = record.get('record_id')
    aggregate = fields.get('AggregateIdentifier')
    period = fields.get('TaxPeriodCode')
    if (record.get('source_status') != 'SPT Dilaporkan' or fields.get('TaxTypeCode') != 'ICT_RCIT'
            or source.netloc != urlsplit(ORIGIN).netloc
            or not source.path.startswith('/returnsheets/id-ID/submitted-returnsheets/')
            or source.query or source.fragment or fields.get('TaxpayerAggregateIdentifier') != taxpayer
            or any(not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9-]+', value)
                   for value in (taxpayer, return_id, aggregate))
            or not isinstance(period, str) or not re.fullmatch(r'0112[0-9]{4}', period)
            or period[-4:] == '0000'):
        return None
    return (f'{ORIGIN}/returnsheets/id-ID/corporate-income-tax-return/'
            f'{taxpayer}/{return_id}/ICT_RCIT/{aggregate}?view=true', period[-4:])


def _comparison_budget(pages):
    if type(pages) is not int or not 1 <= pages <= _MAX_PAGES:
        return None
    return (pages + 1) * (_REQUEST_TIMEOUT_MS / 1000) + _DISPATCH_OVERHEAD_SECONDS


class L3BDirectPilot:
    """Capture same-document DOM request evidence without changing normal pagination."""

    def __init__(self, page, record, check_cancel, *, before_view=False):
        self.page = page
        self.source_page = page
        self.before_view = before_view
        self.event_source = page.context if before_view else page
        self.candidate = None
        self.candidate_frame = None
        self.view_started = not before_view
        self.observed_counts = {'grid': 0, 'footer': 0, 'catalog': 0}
        self.record = record
        self.check_cancel = check_cancel
        self.scope = _reviewed_url(record)
        self.requests = {}
        self.pending = {}
        self.footer_observed = False
        self.catalog = None
        self.refused = False
        self.listening = False
        self.document = None
        self.attempt = uuid4().hex
        self.clock_start = None
        self.catalog_reacquire_attempted = False
        self.pre_view_catalog_resource = None

    def _sample_clock(self):
        from coretax_browser import _check_cancel

        _check_cancel(self.check_cancel)
        sample = self.document.evaluate(_CLOCK_SAMPLE)
        _check_cancel(self.check_cancel)
        if not isinstance(sample, dict) or set(sample) != {'epoch_ms', 'timezone'}:
            return None
        try:
            _capture_clock_interval({'attempt': self.attempt, 'start_ms': sample['epoch_ms'],
                                     'end_ms': sample['epoch_ms'], 'timezone': sample['timezone']}, self.attempt)
        except JsonSafetyError:
            return None  # An unbound clock cannot select a dated catalog version.
        return sample

    def _clock_interval(self):
        end = self._sample_clock()
        if self.clock_start is None or end is None:
            return None
        try:
            return _capture_clock_interval({
                'attempt': self.attempt, 'start_ms': self.clock_start['epoch_ms'],
                'end_ms': end['epoch_ms'], 'timezone': end['timezone']}, self.attempt)
        except JsonSafetyError:
            return None  # Reversed or invalid samples cannot authorize dated selection.

    def _bind_document(self, target):
        if self.candidate is not None:
            if target is not self.candidate:
                self.refused = True
            return
        self.candidate = target
        self.candidate_frame = target.main_frame
        target.on('framenavigated', self._navigated)
        self.document = target.evaluate_handle('() => document')
        self.clock_start = self._sample_clock()

    def _navigated(self, frame):
        if frame is self.candidate_frame:
            self.refused = True

    def begin_readonly_view(self):
        from coretax_browser import _check_cancel

        _check_cancel(self.check_cancel)
        # Resource timing is only a hint about an earlier load, not authority
        # to consume cache contents or reuse a prior document's response.
        if self.scope is not None and self.before_view:
            try:
                self.pre_view_catalog_resource = self.source_page.evaluate(
                    'url => performance.getEntriesByName(url, "resource").length > 0', _CATALOG_URL)
            except PlaywrightError:
                self.pre_view_catalog_resource = None
        _check_cancel(self.check_cancel)
        self.view_started = True

    def bind_detail_page(self, detail):
        try:
            if self.scope is None or detail.url != self.scope[0] or not self._owned_target(detail):
                self.refused = True
                return
            self._bind_document(detail)
            self.page = detail
        except PlaywrightError:
            self.refused = True

    def _owned_target(self, target):
        return (target is self.source_page or
                (self.before_view and target.context is self.source_page.context
                 and target.opener() is self.source_page))

    def __enter__(self):
        if self.scope and (self.before_view or self.page.url == self.scope[0]):
            try:
                if not self.before_view:
                    self._bind_document(self.page)
                self.event_source.on('request', self._start_request)
                self.event_source.on('requestfailed', self._failed_request)
                self.event_source.on('response', self._observe)
                self.listening = True
            except PlaywrightError:
                self.refused = True  # The optional observer cannot block DOM capture.
        return self

    def _detach(self):
        if self.listening:
            self.event_source.remove_listener('request', self._start_request)
            self.event_source.remove_listener('requestfailed', self._failed_request)
            self.event_source.remove_listener('response', self._observe)
            self.pending.clear()
            self.listening = False
        if self.candidate is not None:
            self.candidate.remove_listener('framenavigated', self._navigated)
            self.candidate = None

    def __exit__(self, *_):
        self._detach()
        if self.document is not None:
            try:
                self.document.dispose()
            except PlaywrightError:
                # A closed page already released its handle.
                self.document = None

    def _start_request(self, request):
        if self.refused or not self.view_started or request.url not in _OBSERVED_URLS:
            return
        try:
            frame = request.frame
            target = frame.page
            if not self._owned_target(target):
                return
            if (frame != target.main_frame or frame.url != self.scope[0]
                    or len(self.pending) >= 128):
                self.refused = True
                return
            # Register the request before sampling the document: Playwright can
            # deliver response events during a synchronous browser evaluation.
            self.pending[request] = frame
            self._bind_document(target)
        except PlaywrightError:
            self.refused = True  # Detached or service-worker traffic cannot bind the page.

    def _failed_request(self, request):
        if self.pending.pop(request, None) is not None:
            self.refused = True

    def _observe(self, response):
        endpoint = response.url
        request = response.request
        frame = self.pending.pop(request, None)
        if self.refused or endpoint not in _OBSERVED_URLS or frame is None:
            return
        try:
            if (request.url != endpoint or request.frame is not frame or frame is not self.candidate_frame
                    or frame.url != self.scope[0] or request.redirected_from is not None
                    or response.status != 200):
                self.refused = True
                return
            if endpoint == _CATALOG_URL:
                if request.method != 'GET' or request.post_data is not None:
                    self.refused = True
                    return
                length = response.headers.get('content-length')
                if length is not None and (not length.isascii() or not length.isdecimal()
                                           or int(length) > _MAX_BYTES):
                    self.refused = True
                    return
                raw = response.body()
                if len(raw) > _MAX_BYTES or self.catalog is not None and raw != self.catalog:
                    self.refused = True
                    return
                self.catalog = raw
                self.observed_counts['catalog'] += 1
                return
            query = request.post_data_json
            if request.method != 'POST' or not isinstance(query, dict):
                self.refused = True
                return
            if endpoint == CORPORATE_L3_FOOTER_URL:
                if query == {'ReturnSheetRecordId': self.record['record_id']}:
                    self.footer_observed = True
                    self.observed_counts['footer'] += 1
                else:
                    self.refused = True
            elif _grid_request(query, self.record['record_id'], self.scope[1]) and len(self.requests) < 128:
                self.requests[(query['Rows'], query['First'])] = query
                self.observed_counts['grid'] += 1
            else:
                self.refused = True
        except (AttributeError, PlaywrightError, ValueError):
            # A redirected, failed or unrecognized observation grants no dispatch.
            self.refused = True

    def compare(self, table, captured):
        from coretax_browser import _check_cancel

        _check_cancel(self.check_cancel)
        diagnostics.record('corporate.l3b_observation', l3b_grid_observed=self.observed_counts['grid'],
                           l3b_footer_observed=self.observed_counts['footer'],
                           l3b_catalog_observed=self.observed_counts['catalog'],
                           l3b_pre_view_catalog_resource=self.pre_view_catalog_resource,
                           table_request_pending=len(self.pending))
        if self.candidate is not self.page:
            self.refused = True
        if self.pending:
            self.refused = True  # No unfinished source response authorizes replay.
        self._detach()
        if captured.get('complete') is not True:
            return _dom_refusal('incomplete')
        if self.refused or self.document is None or self.scope is None or self.page.url != self.scope[0]:
            return _result('owner_unverified')
        owner = None
        try:
            owner = table.element_handle(timeout=1000)
            if owner is None:
                return _result('owner_unverified')
            return self._compare_owner(owner, captured)
        except PlaywrightError:
            return _result('owner_unverified')  # DOM already owns the completed result.
        finally:
            if owner is not None:
                try:
                    owner.dispose()
                except PlaywrightError:
                    # An already closed browser has released the table handle.
                    pass

    def _compare_owner(self, owner, captured):
        from coretax_browser import _check_cancel

        expected = self.scope[0]
        scope = {'url': expected, 'table': owner}
        guard = """(doc, spec) => {
            const t = spec.table;
            const grid = t?.closest('rshshr-citr-l3-grid2');
            return !!(doc === document && location.href === spec.url && t?.isConnected &&
                 grid?.closest('rshshr-citr-l3-form') && t.closest('p-table'));
        }"""
        if (self.document.evaluate(guard, scope) is not True or
                self.document.evaluate('() => navigator.language === "id-ID" && '
                    'Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Jakarta"') is not True):
            return _result('owner_unverified')
        size = owner.evaluate("""table => table.closest('p-table')
            ?.querySelector('.p-paginator-rpp-options .p-dropdown-label')?.textContent?.trim()""")
        if not isinstance(size, str) or not re.fullmatch(r'[0-9]{1,3}', size):
            return _request_refusal('page_size_invalid')
        budget = _comparison_budget(captured.get('pages'))
        if budget is None:
            return _result('page_budget_or_shape')
        deadline = None

        def load_labels():
            from coretax_corporate import _fetch_reference_catalogs

            source = 'passive' if self.catalog is not None else 'reacquired'
            outcome = 'unverified'
            started = time.monotonic()
            try:
                raw = self.catalog
                if raw is None:
                    if self.catalog_reacquire_attempted:
                        return None
                    self.catalog_reacquire_attempted = True
                    raw = _fetch_reference_catalogs(self.page, [_CATALOG_URL], self.check_cancel,
                        document=self.document, guard=guard, scope=scope, maximum=_MAX_BYTES)
                if raw is None or self.document.evaluate(guard, scope) is not True:
                    return None
                _check_cancel(self.check_cancel)
                labels = _project_corporate_catalog(_payload(raw), kind=_KIND,
                    clock_interval=self._clock_interval())['lookups']
                outcome = 'verified'
                return labels
            except (JsonSafetyError, _UnsupportedMetadata, PlaywrightError, UnicodeError):
                _check_cancel(self.check_cancel)
                return None
            finally:
                diagnostics.record('corporate.l3b_catalog_acquisition', l3b_catalog_source=source,
                    l3b_catalog_outcome=outcome, duration_ms=(time.monotonic() - started) * 1000)
        js = ('async (doc, spec) => {const same = ' + guard + ';'
              'if (!same(doc,spec)) return null;'
              'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
              'return same(doc,spec) ? reply : null;}')

        def fetch(endpoint, body):
            _check_cancel(self.check_cancel)
            # Keep the original grid/footer budget separate from the bounded
            # reference read. No API page is dispatched before labels verify.
            nonlocal deadline
            if deadline is None:
                deadline = time.monotonic() + budget
            left = deadline - time.monotonic()
            if left < 0.001 or self.page.url != expected:
                return None
            started = time.monotonic()
            is_grid = endpoint == CORPORATE_L3_GRID_URL
            event = 'corporate.l3b_api_page_timing' if is_grid else 'corporate.l3b_api_footer_timing'
            fields = {'pages': body['First'] // body['Rows'] + 1} if is_grid else {}
            outcome = 'raised'
            try:
                reply = self.document.evaluate(js, {**scope, 'origin': ORIGIN, 'method': 'POST',
                    'path': urlsplit(endpoint).path, 'body': body, 'rawResponse': True,
                    'timeoutMs': min(_REQUEST_TIMEOUT_MS, int(left * 1000)), 'maxChars': _MAX_BYTES,
                    'tokenPrefix': CORETAX_SESSION_PREFIX})
                _check_cancel(self.check_cancel)
                if time.monotonic() > deadline or self.page.url != expected:
                    outcome = 'refused'
                    return None
                outcome = ('returned' if isinstance(reply, dict) and type(reply.get('status')) is int
                           and 200 <= reply['status'] < 300 and isinstance(reply.get('raw'), str)
                           else 'timeout' if isinstance(reply, dict) and reply.get('error') == 'timeout'
                           else 'refused')
                return reply
            finally:
                diagnostics.record(event, **fields, l3b_api_outcome=outcome,
                                   duration_ms=(time.monotonic() - started) * 1000)

        return compare_l3b(captured, int(size), self.requests.values(), self.footer_observed, None, fetch,
                           catalog_loader=load_labels if self.catalog is not None or captured.get('source_total') else None)
