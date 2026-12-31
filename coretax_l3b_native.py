"""Native L3-B API-first helpers shared by reviewed Corporate and Masa direct grids."""
from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import re
from urllib.parse import urlsplit

from coretax_corporate_projection import _active_grid_payload
from coretax_corporate_projection_l3 import (
    _L3_B_TAX_TYPE_BARE_LABELS, _l3_integer, project_l3_domestic_row,
)
from coretax_json import ORIGIN, _UnsupportedMetadata, _corporate_json

_QUERY_KEYS = {'ReturnSheetRecordId', 'PeriodYear', 'First', 'Rows',
               'SortField', 'SortOrder', 'Filters', 'LanguageId'}
_NATIVE_PAGE_SIZE = 10
_NATIVE_MAX_PAGES = 500
_NATIVE_CAPTURE_SECONDS = 180
_NATIVE_REQUEST_MS = 8000
# Larger rows-per-page values are probed in policy order after the seed
# verifies and are used only when the reply keeps the seed rows and paged
# total. Small grids keep the observed size so one request is sufficient.
_NATIVE_PREFERRED_PAGE_SIZE = 100
_NATIVE_FALLBACK_PROBE_SIZES = (50,)
_NATIVE_PROBE_SIZES = (_NATIVE_PREFERRED_PAGE_SIZE, *_NATIVE_FALLBACK_PROBE_SIZES)
_NATIVE_PROBE_MIN_TOTAL = 100

# ECMAScript WhiteSpace + LineTerminator, exactly the \s set used by
# coretax_browser.CELL_JS. Python \s also accepts U+0085 and U+001C..001F
# but omits U+FEFF; neither Python split nor Unicode normalization is equivalent.
_NAME_DOM_WHITESPACE = re.compile(r'[\u0009-\u000d\u0020\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+')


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


def native_l3b_plan(query, total, return_id, period_year, max_pages,
                    page_size=_NATIVE_PAGE_SIZE):
    """Derive only First from a uniquely observed native first-page request."""
    if (page_size not in (_NATIVE_PAGE_SIZE, *_NATIVE_PROBE_SIZES)
            or not _grid_request(query, return_id, period_year)
            or query['First'] != 0 or query['Rows'] != _NATIVE_PAGE_SIZE
            or type(total) is not int or not 0 <= total <= 100000
            or type(max_pages) is not int or max_pages <= 0):
        return None
    offsets = range(0, max(total, 1), page_size)
    if len(offsets) > min(max_pages, _NATIVE_MAX_PAGES):
        return None
    return [{**query, 'First': offset, 'Rows': page_size} for offset in offsets]


def native_l3b_probe_query(query, return_id, period_year, page_size):
    """Return the one larger-page read for a verified seed, or None."""
    if (page_size not in _NATIVE_PROBE_SIZES
            or not _grid_request(query, return_id, period_year)
            or query['First'] != 0 or query['Rows'] != _NATIVE_PAGE_SIZE):
        return None
    return {**query, 'First': 0, 'Rows': page_size}


def native_l3b_probe_matches(probe, seed_query, seed, total, return_id, period_year, page_size):
    """True only when a probe reply is a native page whose first rows equal the seed."""
    query = native_l3b_probe_query(seed_query, return_id, period_year, page_size)
    if query is None:
        return False
    try:
        payload = _payload(probe)
    except _UnsupportedMetadata:
        return False
    if not isinstance(payload, dict):
        return False
    try:
        if _l3_integer(payload.get('TotalRecords')) != total:
            return False
    except _UnsupportedMetadata:
        return False
    rows, seed_rows = payload.get('Data'), _payload(seed)['Data']
    if not isinstance(rows, list) or not isinstance(seed_rows, list):
        return False
    if len(rows) != min(page_size, total) or rows[:len(seed_rows)] != seed_rows:
        return False
    return True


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


def _project_dom_name(value):
    """Project only the validated L3-B Name into the DOM text-node contract."""
    return _NAME_DOM_WHITESPACE.sub(' ', value).strip(' ')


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
            or source.query or source.fragment or fields.get(TAXPAYER_AGGREGATE_FIELD) != taxpayer
            or any(not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9-]+', value)
                   for value in (taxpayer, return_id, aggregate))
            or not isinstance(period, str) or not re.fullmatch(r'0112[0-9]{4}', period)
            or period[-4:] == '0000'):
        return None
    return (f'{ORIGIN}/returnsheets/id-ID/corporate-income-tax-return/'
            f'{taxpayer}/{return_id}/ICT_RCIT/{aggregate}?view=true', period[-4:])
