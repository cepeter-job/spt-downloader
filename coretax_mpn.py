"""Pure Accounting payment qualification; private evidence never becomes SPT JSON.

Numeric source tokens stay distinct from JSON strings until projection. Nothing
in this module accesses a browser, fetches a catalog or changes source values.
"""
from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit
from spt_desktop.json_policy import MPN_SENSITIVE_KEYS as SENSITIVE_KEYS
from coretax_portal_request import CORETAX_ORIGIN as ORIGIN

GUID = r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
MAX_BODY = 20 * 1024 * 1024
MAX_EVIDENCE = 256 * 1024 * 1024
MAX_RESPONSES = 4096
REQUEST_LANGUAGES = ('en-US', 'id-ID')
DEBIT_INVENTORY = 'debit-v1'
DEBIT_NONZERO_INVENTORY = 'debit-nonzero-v1'
DEBIT_SCOPES = (DEBIT_INVENTORY, DEBIT_NONZERO_INVENTORY)
DIRECT_API_TRANSPORT = 'direct-api-v1'
DIRECT_LIST_FIRST_TRANSPORT = 'direct-list-first-v1'
# Reviewed current Accounting bundle; required for the list-first bootstrap.
CURRENT_SOURCE_PINS = {
    '/accounting/id-ID/main.f298e8d090419ba2.js': '3f161f3313b888e80d651f1d2dd62b547361101bef186fbcfa487c686561f8f7',
    '/accounting/id-ID/vendor.af967961a4e3aedd.js': 'cfbf4291f3aac1055b79fc671cedc58c94085b0999bc5386240db96db6a38362',
}
DIRECT_POST_ORIGIN = 'direct-post-v1'
DIRECT_BOOTSTRAP_ORIGIN = 'direct-bootstrap-post-v1'
TERMINAL_PROBE_ORIGIN = 'terminal-probe-v1'
SCOPED_POST_ORIGIN = 'scoped-post-v1'
SCOPED_BOOTSTRAP_ORIGIN = 'scoped-bootstrap-post-v1'
PROBE_ORIGIN = 'period-probe-diagnostic-v1'
MPN_PAGE_SIZES = (10, 25, 50)
MPN_LIST_PAGE_SIZES = (10, 25, 50, 100)
MPN_DIRECT_LIST_PAGE_SIZES = ('10', '50', '100')
MPN_DIRECT_DEFAULT_PAGE_SIZE = 100
MPN_PROBE_PAGE_SIZE = 50
SCOPED_ONLY_MODE = 'scoped-only'
LEGACY_SCOPED_ONLY_FORMAT = 'scoped-only-in-v1'
# Older checkpoints and workbooks used the receipt format as their mode.
SCOPED_ONLY_MODES = (SCOPED_ONLY_MODE, LEGACY_SCOPED_ONLY_FORMAT)
NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z')
ROW_KEYS = ('record_id', 'header_id', 'period_code', 'period_label', 'transaction_date',
            'posting_date', 'transaction_number', 'accounting_type', 'accounting_detail',
            'currency', 'currency_amount', 'exchange_rate', 'amount', 'reference',
            'parent_reference', 'revenue_code', 'source')


class MpnUnsupported(ValueError):
    """Missing/unproved source shape: a required MPN capture remains PARTIAL."""


class MpnSafetyError(ValueError):
    """Identity/privacy/snapshot contradiction: never convert to DOM fallback."""


class MpnNumber(str):
    """An original JSON number lexeme, deliberately distinct from ordinary str."""


def _number(token):
    if len(token) > 1024 or not NUMBER.fullmatch(token):
        raise MpnSafetyError('MPN numeric source exceeds the supported envelope')
    try:
        value = Decimal(token)
    except InvalidOperation:
        raise MpnSafetyError('MPN numeric source is invalid') from None
    if not value.is_finite():
        raise MpnSafetyError('MPN numeric source is nonfinite')
    return MpnNumber(token)


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise MpnSafetyError('MPN JSON contains duplicate object keys')
        if re.sub(r'[^a-z]', '', key.lower()) in SENSITIVE_KEYS:
            raise MpnSafetyError('MPN JSON contains forbidden authentication material')
        result[key] = value
    return result


def _forbidden_constant(_):
    raise MpnSafetyError('MPN JSON contains a nonfinite number')


def decode_mpn(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BODY:
        raise MpnSafetyError('MPN response body has an invalid byte budget')
    try:
        body = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_object,
                          parse_int=_number, parse_float=_number,
                          parse_constant=_forbidden_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as error:
        if isinstance(error, MpnSafetyError):
            raise
        raise MpnSafetyError('MPN response is not safe original JSON') from None
    pending = [(body, 0)]
    count = 0
    while pending:
        value, depth = pending.pop()
        count += 1
        if depth > 64 or count > 500000:
            raise MpnSafetyError('MPN JSON structure exceeds the supported budget')
        if isinstance(value, dict):
            pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
        elif isinstance(value, str) and not isinstance(value, MpnNumber):
            if (len(value) > 32767 or _credential_text(value)
                    or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', value)):
                raise MpnSafetyError('MPN JSON contains unsafe text')
    if not isinstance(body, dict):
        raise MpnUnsupported('MPN response root is unsupported')
    return body


def _credential_text(value):
    if re.search(r'\bauthorization\s*:\s*(?:Bearer|Basic)\s+\S+', value, re.I):
        return True
    match = re.fullmatch(r'\s*(Bearer|Basic)\s+(\S+)\s*', value, re.I)
    if match is None:
        return False
    scheme, token = match.groups()
    return (len(token) >= 16 if scheme.lower() == 'basic'
            else len(token) >= 24 or re.search(r'[^A-Za-z]', token) is not None)


def source_number(value):
    if type(value) is not MpnNumber:
        raise MpnUnsupported('MPN requires an original JSON numeric literal')
    return Decimal(value)


def source_integer(value):
    if type(value) is not MpnNumber or not re.fullmatch(r'0|[1-9][0-9]{0,8}', value):
        raise MpnUnsupported('MPN pagination requires a bounded unsigned JSON integer')
    return int(value)


def validate_page_total(payload, first, size, previous=None, *, mode='fixed-v1',
                        sizes=MPN_PAGE_SIZES):
    """Reconcile literal fixed totals or the original null-Index frontier.

    A frontier is only a promise of at least one more row. It is never a final
    inventory count until an original terminal page closes it.
    """
    if mode not in ('fixed-v1', 'frontier-v1'):
        raise MpnSafetyError('MPN original page total mode is unknown')
    if (not isinstance(payload, dict) or type(first) is not int or first < 0
            or type(size) is not int or size not in sizes or first % size
            or previous is not None and (type(previous) is not int or previous < 0)):
        raise MpnSafetyError('MPN original page position/size is invalid')
    total = source_integer(payload.get('TotalRecords'))
    rows = payload.get('Data')
    if (not isinstance(rows, list) or first > total
            or len(rows) != min(size, total - first)):
        raise MpnSafetyError('MPN original page rows do not reconcile with its total')
    if mode == 'fixed-v1':
        if previous is not None and previous != total:
            raise MpnSafetyError('MPN fixed original page total changed')
    else:
        if 'Index' not in payload or payload['Index'] is not None:
            raise MpnSafetyError('MPN continuation lacks its original null Index')
        if first == 0:
            valid = previous is None and len(rows) == size and total == size + 1
        else:
            valid = (previous == first + 1 and bool(rows)
                     and total in (first + len(rows), first + size + 1))
        if not valid:
            raise MpnSafetyError('MPN original continuation frontier changed')
    return total


def rounded_terminal_total(payload, first, size, previous):
    # The rounded bound is relative to the actual approved page size.
    # A first-page short/empty candidate still needs an independent probe.
    if (type(first) is not int or first < 0 or type(size) is not int or size not in MPN_LIST_PAGE_SIZES
            or first % size or (previous is not None if first == 0 else
                                type(previous) is not int or previous != first + 1)
            or not isinstance(payload, dict)
            or 'Index' not in payload or payload['Index'] is not None
            or not isinstance(payload.get('Data'), list)
            or not (0 if first == 0 else 1) <= len(payload['Data']) < size
            or source_integer(payload.get('TotalRecords')) != first + size):
        raise MpnSafetyError('MPN rounded terminal page is unproved')
    return first + size


def validate_terminal_probe(payload, first, size, actual):
    # A single aligned next-page read, never a row-bearing continuation.
    # Metadata may be zero, exact, or rounded without a continuation bit.
    if (type(first) is not int or type(size) is not int or size not in MPN_LIST_PAGE_SIZES
            or first < size or first % size or type(actual) is not int
            or not (first - size <= actual < first)
            or actual == first - size and first != size
            or not isinstance(payload, dict) or 'Index' not in payload
            or payload['Index'] is not None or payload.get('Data') != []
            or source_integer(payload.get('TotalRecords')) not in (0, actual, first, first + size)):
        raise MpnSafetyError('MPN terminal probe contradicts the rounded frontier')


def mpn_filter_matches(rule, name, value, mode):
    return (isinstance(rule, dict)
            and set(rule) <= {'PropertyName', 'Value', 'MatchMode', 'CaseSensitive', 'AsString'}
            and rule.get('PropertyName') == name
            and type(rule.get('Value')) is type(value) and rule['Value'] == value
            and rule.get('MatchMode') == mode
            and rule.get('CaseSensitive', True) is True and rule.get('AsString', False) is False)


def mpn_scope_filters(inventory_scope):
    filters = []
    if inventory_scope == DEBIT_NONZERO_INVENTORY:
        filters.append(('Amount', 0, 'notEquals'))
    if inventory_scope in DEBIT_SCOPES:
        filters.append(('TransactionType', 'Debit', 'equals'))
    return filters


def mpn_parent_filters_match(request, *, inventory_scope):
    filters = request.get('Filters') if isinstance(request, dict) else None
    expected = [('IsCancelled', '0', 'equals'), *mpn_scope_filters(inventory_scope)]
    return (isinstance(filters, list) and len(filters) == len(expected)
            and all(any(mpn_filter_matches(rule, *spec) for rule in filters) for spec in expected))


def mpn_scoped_filters_match(request, codes):
    if (not isinstance(request, dict) or not isinstance(request.get('Filters'), list)
            or not isinstance(codes, list) or not codes):
        return False
    rules = request['Filters']
    matches = [rule for rule in rules if mpn_filter_matches(rule, 'PeriodCode', codes, 'in')]
    return (len(matches) == 1
            and mpn_parent_filters_match({'Filters': [r for r in rules if r is not matches[0]]},
                                         inventory_scope=DEBIT_NONZERO_INVENTORY))


def mpn_preparation_date_query(request, *, inventory_scope):
    filters = request.get('Filters') if isinstance(request, dict) else None
    if not isinstance(filters, list) or any(not isinstance(rule, dict) for rule in filters):
        return False
    dates = [rule for rule in filters if rule.get('PropertyName') == 'TransactionDate']
    if len(dates) != 1:
        return False
    date = dates[0]
    value = date.get('Value')
    return (set(date) <= {'PropertyName', 'Value', 'MatchMode', 'CaseSensitive', 'AsString'}
            and date.get('MatchMode') == 'between'
            and date.get('CaseSensitive', True) is True and date.get('AsString', False) is False
            and isinstance(value, list) and len(value) == 2
            and all(type(part) is str for part in value)
            and mpn_parent_filters_match({'Filters': [rule for rule in filters if rule is not date]},
                                         inventory_scope=inventory_scope))


def mpn_experimental_anchor_matches(request, baseline):
    # The held baseline is the only query allowed to seed the experiment.
    # A UI Search can retain an offset and the reviewed default date interval;
    # neither is accepted as inventory or copied into the experimental query.
    scope = DEBIT_NONZERO_INVENTORY
    if (not isinstance(request, dict) or not isinstance(baseline, dict)
            or type(baseline.get('First')) is not int or baseline['First'] != 0
            or type(baseline.get('Rows')) is not int or baseline['Rows'] not in MPN_LIST_PAGE_SIZES
            or type(request.get('First')) is not int or request['First'] < 0
            or type(request.get('Rows')) is not int or request['Rows'] not in MPN_LIST_PAGE_SIZES
            or request['First'] % request['Rows']
            or not mpn_parent_filters_match(baseline, inventory_scope=scope)):
        return False
    if mpn_preparation_date_query(request, inventory_scope=scope):
        request = {**request, 'Filters': [rule for rule in request['Filters']
                                         if rule['PropertyName'] != 'TransactionDate']}
    if not mpn_parent_filters_match(request, inventory_scope=scope):
        return False
    return normalized_mpn_query(request) == normalized_mpn_query(
        {**baseline, 'Rows': request['Rows']})


def mpn_parent_matches_scope(header, inventory_scope):
    if inventory_scope in DEBIT_SCOPES and header.get('TransactionType') != 'Debit':
        return False
    if inventory_scope == DEBIT_NONZERO_INVENTORY:
        amount = header.get('Amount')
        return type(amount) is MpnNumber and source_number(amount) != 0
    return True


def mpn_reviewed_filter_shape(request):
    # Only the exact three independent predicates of the current Debit scope.
    # No arbitrary names, values, or unreviewed operators enter diagnostics.
    if (not isinstance(request, dict) or TAXPAYER_AGGREGATE_FIELD not in request
            or not mpn_parent_filters_match(request, inventory_scope=DEBIT_NONZERO_INVENTORY)):
        return {}
    abbreviations = {'Amount': 'a', 'IsCancelled': 'c', 'TransactionType': 'd'}
    order = ''.join(abbreviations[rule['PropertyName']] for rule in request['Filters'])
    by_name = {rule['PropertyName']: rule for rule in request['Filters']}
    mask = sum(1 << (index * 2 + flag)
               for index, name in enumerate(abbreviations)
               for flag, key in enumerate(('CaseSensitive', 'AsString'))
               if key in by_name[name])
    return {'mpn_filter_order': order, 'mpn_filter_default_mask': mask}


def normalized_mpn_query(request):
    """Query identity without First, with filter defaults filled in.

    The Search and paginator actions serialize the same logical filter
    differently: one omits the optional CaseSensitive/AsString keys, the
    other writes their reviewed defaults explicitly. Comparison only;
    the raw request and stored evidence are never rewritten. For the exact
    reviewed nonzero Debit list predicates, order is also immaterial: each
    required predicate has already been independently type/value validated.
    No other filter set is reordered. Non-default values and other fields
    stay distinct; direct dispatch retains its original request order.
    """
    if not isinstance(request, dict):
        return request
    query = {key: value for key, value in request.items() if key != 'First'}
    filters = query.get('Filters')
    if isinstance(filters, list):
        normalized = []
        for rule in filters:
            if isinstance(rule, dict):
                rule = {**rule, 'CaseSensitive': rule.get('CaseSensitive', True),
                        'AsString': rule.get('AsString', False)}
            normalized.append(rule)
        if mpn_reviewed_filter_shape(request):
            normalized.sort(key=lambda rule: rule['PropertyName'])
        query['Filters'] = normalized
    return query


def _text(data, key, *, optional=False):
    value = data.get(key)
    if optional and value is None:
        return ''
    if type(value) is not str or (not optional and not value):
        raise MpnUnsupported('MPN required literal text is missing or unsupported')
    return value


def _identity(value):
    return type(value) is str and re.fullmatch(GUID, value) is not None


def period_code_year(code):
    """Year digits of a PeriodCode, or None when the code is malformed.

    Scope decisions (detail capture skip, custody out-of-scope proof)
    use only these digits; full period validation with the captured
    catalog label stays in period_year for row projection.
    """
    if type(code) is not str or not re.fullmatch(r'[0-9]{8}', code):
        return None
    first, last, year = int(code[:2]), int(code[2:4]), int(code[4:])
    if not 1 <= first <= last <= 12 or not 1900 <= year <= 2100:
        return None
    return year


def period_year(code, catalog=None):
    if type(code) is not str or not re.fullmatch(r'[0-9]{8}', code):
        raise MpnUnsupported('MPN detail tax period is unsupported')
    first, last, year = int(code[:2]), int(code[2:4]), int(code[4:])
    if not 1 <= first <= last <= 12 or not 1900 <= year <= 2100:
        raise MpnUnsupported('MPN detail tax period is ambiguous')
    # Multi-month meanings require the observed exact period caption, not a
    # header year or the payment date. The ordinary full calendar year is exact.
    if first != last:
        months = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
                  'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')
        expected = f'{months[first - 1]} - {months[last - 1]} {year}'
        if not isinstance(catalog, dict) or catalog.get(code) != expected:
            raise MpnUnsupported('MPN period range lacks an exact captured catalog label')
    return year


def supports_blank_detail_classification(capture):
    return (capture.get('capture_transport') == DIRECT_LIST_FIRST_TRANSPORT
            and capture.get('inventory_scope') == DEBIT_NONZERO_INVENTORY
            and capture.get('source_pins') == CURRENT_SOURCE_PINS)


def project_payment(header, detail, *, year, catalog=None, allow_blank_classification=False):
    if not isinstance(header, dict) or not isinstance(detail, dict):
        raise MpnUnsupported('MPN header/detail source is unsupported')
    parent, identifier, owner = header.get('RecordId'), detail.get('RecordId'), detail.get('HeaderRecordId')
    if not all(_identity(value) for value in (parent, identifier, owner)):
        raise MpnUnsupported('MPN header/detail identity is unavailable')
    if owner != parent or identifier == parent:
        raise MpnSafetyError('MPN detail contradicts its owned header identity')
    if header.get('IsCancelled') is not False:
        raise MpnUnsupported('MPN header cancellation state is unproved')
    # Validate every source numeric operand before exclusion. A contradictory
    # or malformed row is never hidden by its year/positive amount.
    amount = source_number(detail.get('Amount'))
    source_number(detail.get('CurrencyAmount'))
    source_number(detail.get('HeaderExchangeRate'))
    if amount >= 0:
        return None
    # The header PeriodCode is the canonical scope: the collector captures
    # details only for headers in the scope year, and custody proves
    # out-of-scope headers from the same header code. A divergent detail
    # period can neither rescue an out-of-year header nor condemn an
    # in-year one; its code must still be well-formed.
    if period_year(_text(header, 'PeriodCode'), catalog) != year:
        return None
    code = _text(detail, 'PeriodCode')
    period_year(code, catalog)
    label = catalog.get(code, code) if isinstance(catalog, dict) else code
    if type(label) is not str or not label:
        raise MpnUnsupported('MPN period label is unsupported')
    fields = ('AccountingTypeCode', 'AccountingTypeDetailCode')
    if (allow_blank_classification
            and all(field in detail and detail[field] is None for field in fields)
            and all(type(header.get(field)) is str and header[field]
                    and type(detail.get('Header' + field)) is str
                    and detail['Header' + field] == header[field] for field in fields)):
        accounting_type, accounting_detail = '', ''
    else:
        accounting_type, accounting_detail = (_text(detail, field) for field in fields)
    return {
        'record_id': identifier, 'header_id': parent, 'period_code': code, 'period_label': label,
        'transaction_date': _text(detail, 'TransactionDate'),
        'posting_date': _text(detail, 'PostingDate'),
        'transaction_number': _text(detail, 'TransactionNumber'),
        'accounting_type': accounting_type,
        'accounting_detail': accounting_detail,
        'currency': _text(detail, 'CurrencyCode'),
        'currency_amount': str(detail['CurrencyAmount']),
        'exchange_rate': str(detail['HeaderExchangeRate']), 'amount': str(detail['Amount']),
        'reference': _text(detail, 'ReferenceNumber', optional=True),
        'parent_reference': _text(header, 'ReferenceNumber', optional=True),
        'revenue_code': _text(detail, 'RevenueCode'), 'source': 'json',
    }


def _dom_number(value):
    if type(value) is not str or not re.fullmatch(r'-?(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]+)?', value):
        raise MpnUnsupported('MPN DOM numeric text is unsupported')
    return Decimal(value.replace('.', '').replace(',', '.'))


def parent_numeric_binding(row, header):
    """Exact integer-only identity for the five inspected parent number cells."""
    if not isinstance(row, list) or len(row) != 24 or not isinstance(header, dict):
        return None
    columns = ((7, 'CurrencyAmount'), (8, 'CurrencyAmountLeft'), (9, 'ExchangeRate'),
               (10, 'Amount'), (11, 'AmountLeft'))
    values, unsupported = [], False
    for column, field in columns:
        try:
            value = source_number(header.get(field))
        except (MpnUnsupported, InvalidOperation):
            unsupported = True
            continue
        if (not value.is_finite() or value.copy_abs() > 999999999999999
                or value != value.to_integral_value()):
            unsupported = True
            continue
        try:
            observed = _dom_number(row[column])
        except (MpnUnsupported, InvalidOperation):
            unsupported = True
            continue
        if observed != value:
            raise MpnSafetyError('MPN parent numeric identity differs from its original source')
        values.append(value)
    return None if unsupported else tuple(values)


def dom_numbers_match(rows, details):
    if not isinstance(rows, list) or len(rows) != len(details):
        return False
    try:
        return all(isinstance(row, list) and len(row) == 9 and all(
            _dom_number(row[column]) == source_number(detail.get(field))
            for column, field in ((5, 'CurrencyAmount'), (6, 'HeaderExchangeRate'), (7, 'Amount')))
            for row, detail in zip(rows, details))
    except (MpnUnsupported, InvalidOperation):
        return False


def source_display_date(value):
    """The bounded inspected id-ID/Jakarta date projection, not a guessed date."""
    if type(value) is not str:
        return None
    try:
        if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            day = datetime.strptime(value, '%Y-%m-%d')
        elif re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?Z', value):
            day = datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone(timedelta(hours=7)))
        else:
            return None
        return day.strftime('%d-%m-%Y') if 1970 <= day.year <= 2100 else None
    except ValueError:
        return None


def captured_catalogs(body, *, include_codes=False):
    """Only unique, explicit id-ID/null-ValidTo rows need no cache clock choice."""
    expected = {'ACCOUNTING_TYPE', 'ACCOUNTING_TYPE_DETAIL',
                'REVENUE_CHART_OF_ACCOUNTS_6_DIGITS_SEGMENT', 'PERIOD'}
    payload = body.get('Payload')
    if body.get('IsSuccessful') is not True or not isinstance(payload, list):
        raise MpnUnsupported('MPN original reference envelope is unsupported')
    result, inventories = {}, {}
    for group in payload:
        if not isinstance(group, dict) or not isinstance(group.get('Details'), list):
            raise MpnUnsupported('MPN original reference group is unsupported')
        # Explicit language contradictions remain fatal before shape fallback.
        for detail in group['Details']:
            if isinstance(detail, dict) and detail.get('AppLanguageId') not in (None, 'id-ID'):
                raise MpnSafetyError('MPN reference language contradicts its original route')
        name = group.get('ReferenceDataType')
        if (name not in expected or name in result or type(group.get('Checksum')) is not str
                or not 0 < len(group['Checksum']) <= 1024):
            raise MpnUnsupported('MPN reference identity/version is unsupported')
        labels, seen, ambiguous = {}, set(), set()
        complete_codes = True
        for detail in group['Details']:
            if not isinstance(detail, dict) or type(detail.get('Code')) is not str:
                complete_codes = False
                continue
            code = detail['Code']
            if code in seen:
                ambiguous.add(code)
            seen.add(code)
            if (detail.get('AppLanguageId') != 'id-ID' or 'ValidTo' not in detail
                    or detail['ValidTo'] is not None or type(detail.get('CodeDescription')) is not str
                    or not detail['CodeDescription']):
                continue
            labels[code] = detail['CodeDescription']
        for code in ambiguous:
            labels.pop(code, None)
        result[name] = labels
        if include_codes:
            inventories[name] = frozenset(seen) if complete_codes else None
    if set(result) != expected:
        raise MpnUnsupported('MPN reference response is not the inspected exact type set')
    return (result, inventories) if include_codes else result


def _source_digest(value):
    def typed(item):
        if type(item) is MpnNumber:
            return ['number', str(item)]
        if isinstance(item, dict):
            return ['object', [[key, typed(child)] for key, child in sorted(item.items())]]
        if isinstance(item, list):
            return ['array', [typed(child) for child in item]]
        return [type(item).__name__, item]
    return hashlib.sha256(json.dumps(typed(value), ensure_ascii=False,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def _mpn_directories(path):
    path = Path(path).absolute()
    if '..' in path.parts:
        raise MpnSafetyError('MPN private path contains parent traversal')
    result = {}
    for component in reversed((path, *path.parents)):
        info = component.lstat()
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & 1024):
            raise MpnSafetyError('MPN private directory is an alias or reparse point')
        result[str(component)] = (info.st_dev, info.st_ino)
    return result


def taxpayer_id(run):
    candidates = set()
    for source in run.get('sources', []):
        url = source.get('url') if isinstance(source, dict) else None
        if not isinstance(url, str):
            continue
        parsed = urlsplit(url)
        match = re.fullmatch(r'/returnsheets/id-ID/submitted-returnsheets/(' + GUID + ')', parsed.path)
        if parsed.scheme == 'https' and parsed.netloc == urlsplit(ORIGIN).netloc and match and not parsed.query and not parsed.fragment:
            candidates.add(match[1])
    if len(candidates) != 1:
        raise MpnSafetyError('MPN requires one verified submitted-list taxpayer source')
    return candidates.pop()


def require_mpn(run, detail_source):
    if detail_source not in ('dom', 'json', 'json-first', 'json-hybrid'):
        raise ValueError('MPN detail source is unsupported')
    identifier = taxpayer_id(run)
    scope = [run['npwp'], run['year'], run['year_basis']]
    if 'mpn' in run:
        validate_mpn(run)
        if run['mpn']['taxpayer_id'] != identifier:
            raise MpnSafetyError('MPN taxpayer declaration changed')
        return run['mpn']
    run['complete'] = False
    run['mpn'] = {'version': 1, 'required': True, 'scope': scope,
                  'taxpayer_id': identifier, 'detail_source': detail_source,
                  'status': 'PENDING', 'inventory_complete': False, 'details_complete': False,
                  'headers': 0, 'details': 0, 'rows': [], 'audit': [], 'evidence': []}
    return run['mpn']


def mpn_filename(run):
    if 'mpn' not in run:
        return None
    validate_mpn(run)
    return f"MPN_{run['year']}.xlsx"


def mpn_scoped_bootstrap_query(taxpayer):
    """The reviewed initial list request for fresh scoped-only acquisition."""
    return {TAXPAYER_AGGREGATE_FIELD: taxpayer, 'First': 0, 'Rows': MPN_PROBE_PAGE_SIZE,
            'SortField': 'PostingDate', 'SortOrder': -1, 'LanguageId': 'id-ID',
            'Filters': [
                {'PropertyName': 'IsCancelled', 'Value': '0', 'MatchMode': 'equals',
                 'CaseSensitive': True, 'AsString': False},
                {'PropertyName': 'Amount', 'Value': 0, 'MatchMode': 'notEquals'},
                {'PropertyName': 'TransactionType', 'Value': 'Debit', 'MatchMode': 'equals'},
            ]}


def mpn_scoped_bootstrap_matches(request, taxpayer, pins):
    return (pins == CURRENT_SOURCE_PINS
            and request == mpn_scoped_bootstrap_query(taxpayer)
            and all(type(request[key]) is int for key in ('First', 'Rows', 'SortOrder'))
            and mpn_parent_filters_match(request, inventory_scope=DEBIT_NONZERO_INVENTORY))


def mpn_direct_bootstrap_query(taxpayer):
    """The reviewed first-page request for fresh production direct API startup."""
    return {TAXPAYER_AGGREGATE_FIELD: taxpayer, 'First': 0,
            'Rows': MPN_DIRECT_DEFAULT_PAGE_SIZE,
            'SortField': 'PostingDate', 'SortOrder': -1, 'LanguageId': 'id-ID',
            'Filters': [
                {'PropertyName': 'IsCancelled', 'Value': '0', 'MatchMode': 'equals',
                 'CaseSensitive': True, 'AsString': False},
                {'PropertyName': 'Amount', 'Value': 0, 'MatchMode': 'notEquals'},
                {'PropertyName': 'TransactionType', 'Value': 'Debit', 'MatchMode': 'equals'},
            ]}


def mpn_direct_bootstrap_matches(request, taxpayer, pins):
    return (pins == CURRENT_SOURCE_PINS
            and request == mpn_direct_bootstrap_query(taxpayer)
            and all(type(request[key]) is int for key in ('First', 'Rows', 'SortOrder'))
            and mpn_parent_filters_match(request, inventory_scope=DEBIT_NONZERO_INVENTORY))


def mpn_list_first_detail_query(parent_id, language):
    """Fixed detail request verified for the reviewed Accounting providers."""
    return {'RecordId': parent_id, 'First': 0, 'Rows': 10,
            'SortField': 'TransactionDate', 'SortOrder': -1,
            'LanguageId': language, 'Filters': []}


def validate_mpn(run):
    """Validate optional MPN declarations and refuse contradictory completion.

    Check literal scope, ordered rows, evidence descriptors, coverage and row
    provenance. MpnSafetyError rejects invalid declarations. This metadata gate
    never substitutes for holding/reconciling original Accounting response bytes."""
    if 'mpn' not in run:
        return
    value = run['mpn']
    if (not isinstance(value, dict) or type(value.get('version')) is not int or value['version'] != 1
            or value.get('required') is not True
            or value.get('scope') != [run['npwp'], run['year'], run['year_basis']]
            or not _identity(value.get('taxpayer_id'))
            or value.get('status') not in ('PENDING', 'PARTIAL', 'COMPLETE')
            or any(type(value.get(k)) is not bool for k in ('inventory_complete', 'details_complete'))
            or any(type(value.get(k)) is not int or value[k] < 0 for k in ('headers', 'details'))
            or not isinstance(value.get('rows'), list) or not isinstance(value.get('audit'), list)
            or not isinstance(value.get('evidence'), list)):
        raise ValueError('MPN declaration/scope is invalid')
    if (value.get('detail_source') not in ('dom', 'json', 'json-first', 'json-hybrid')
            or len(value['rows']) > 10000 or len(value['audit']) > 200000
            or any(not isinstance(entry, dict) or set(entry) != {'message'}
                   or type(entry['message']) is not str for entry in value['audit'])):
        raise ValueError('MPN mode/row/audit declaration is invalid')
    if 'attempt' in value and (type(value['attempt']) is not str or not re.fullmatch(r'[0-9a-f]{32}', value['attempt'])):
        raise MpnSafetyError('MPN private attempt declaration is invalid')
    try:
        decode_mpn(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))
    except (TypeError, ValueError):
        raise MpnSafetyError('MPN declaration contains unsafe text or exceeds its budget') from None
    if value['status'] == 'COMPLETE' and (not value['inventory_complete'] or not value['details_complete'] or value['audit']):
        raise ValueError('MPN COMPLETE requires complete inventories without unresolved audit')
    if 'attempt' in value and value['status'] == 'COMPLETE' and not value['evidence']:
        raise MpnSafetyError('MPN COMPLETE has no owned original inventory evidence')
    if run.get('complete') and value['status'] != 'COMPLETE':
        raise ValueError('MPN capture is required before a COMPLETE job')
    coverage = value.get('coverage')
    if coverage is not None:
        if (not isinstance(coverage, dict) or set(coverage) != {'excluded', 'unresolved', 'duplicates'}
                or any(type(number) is not int or number < 0 for number in coverage.values())
                or sum(coverage.values()) + len(value['rows']) > value['details']
                or value['status'] == 'COMPLETE' and (
                    coverage['unresolved'] or sum(coverage.values()) + len(value['rows']) != value['details'])):
            raise MpnSafetyError('MPN coverage counters do not reconcile')
    seen = set()
    for row in value['rows']:
        if (not isinstance(row, dict) or set(row) != set(ROW_KEYS)
                or any(type(row[k]) is not str or len(row[k]) > 32767 for k in ROW_KEYS)
                or not _identity(row['record_id']) or not _identity(row['header_id'])
                or row['record_id'] in seen or row['source'] not in ('json', 'dom')):
            raise ValueError('MPN canonical rows are invalid or duplicated')
        seen.add(row['record_id'])
        for key in ('amount', 'currency_amount', 'exchange_rate'):
            _number(row[key])
        # Scope was proven by the parent header at capture and custody;
        # a row's own detail period code must only be well-formed here.
        if Decimal(row['amount']) >= 0:
            raise ValueError('MPN row is outside the negative tax-period scope')
        try:
            period_year(row['period_code'], {row['period_code']: row['period_label']})
        except MpnUnsupported:
            raise ValueError('MPN row is outside the negative tax-period scope') from None
    if len(value['evidence']) > MAX_RESPONSES:
        raise ValueError('MPN evidence count exceeds its bound')
    paths, size = set(), 0
    for item in value['evidence']:
        name = item.get('path') if isinstance(item, dict) else None
        if (type(name) is not str or not re.fullmatch(r'mpn/[0-9a-f]{32}/[0-9]{6}-(?:list|detail|catalog)\.json', name)
                or name.casefold() in paths or type(item.get('bytes')) is not int or not 0 < item['bytes'] <= MAX_BODY
                or not isinstance(item.get('sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', item['sha256'])):
            raise ValueError('MPN private evidence declaration is invalid')
        if 'attempt' in value and not name.startswith('mpn/' + value['attempt'] + '/'):
            raise MpnSafetyError('MPN selected evidence mixes private attempts')
        paths.add(name.casefold())
        size += item['bytes']
    if size > MAX_EVIDENCE:
        raise ValueError('MPN private evidence byte budget exceeded')
    if 'attempt' in value or 'provenance' in value:
        header_rows, detail_rows = _mpn_provenance_page_sizes(value)
        validate_provenance(value['rows'], value.get('provenance'), value['evidence'],
                            header_rows=header_rows, detail_rows=detail_rows)
    if 'inventory_scope' in value and value['inventory_scope'] not in DEBIT_SCOPES:
        raise MpnSafetyError('MPN inventory scope is unsupported')
    direct_api = value.get('capture_transport') in (DIRECT_API_TRANSPORT, DIRECT_LIST_FIRST_TRANSPORT)
    if 'capture_transport' in value and (not direct_api or 'attempt' not in value):
        raise MpnSafetyError('MPN capture transport is unsupported')
    if 'blank_detail_classification' in value and (
            value['blank_detail_classification'] is not True
            or not supports_blank_detail_classification(value)):
        raise MpnSafetyError('MPN blank detail classification policy is unsupported')
    scope_mode = value.get('year_scope_mode')
    scope_proof = value.get('year_scope_proof')
    if scope_mode is not None or scope_proof is not None:
        if scope_mode not in SCOPED_ONLY_MODES or not direct_api or value.get('inventory_scope') != DEBIT_NONZERO_INVENTORY:
            raise MpnSafetyError('MPN year scope declaration is unsupported')
        if scope_proof is None:
            if value['status'] == 'COMPLETE':
                raise MpnSafetyError('MPN year scope COMPLETE lacks its original proof')
        else:
            if not value['evidence'] or 'attempt' not in value:
                raise MpnSafetyError('MPN scoped proof lacks original evidence')
            from coretax_mpn_period_probe import validate_scoped_only_proof
            validate_scoped_only_proof(scope_proof)
    for binding in value.get('bindings', []):
        if not isinstance(binding, dict) or 'origin' not in binding:
            continue
        if not _mpn_origin_supported(binding, value, direct_api, scope_mode):
            raise MpnSafetyError('MPN evidence origin is unsupported')


def _mpn_origin_supported(binding, value, direct_api, scope_mode):
    kind, origin = binding.get('kind'), binding['origin']
    if type(origin) is not str:
        return False
    if kind == 'catalog':
        return origin in ('observed-get-v1', 'adapter-get-v1')
    if kind in ('list', 'detail') and direct_api and origin == DIRECT_POST_ORIGIN:
        return True
    if kind == 'list' and origin == SCOPED_POST_ORIGIN:
        return scope_mode in SCOPED_ONLY_MODES
    if kind == 'list' and origin == DIRECT_BOOTSTRAP_ORIGIN:
        return (value.get('capture_transport') == DIRECT_LIST_FIRST_TRANSPORT
                and scope_mode is None and binding.get('terminal_role') is None
                and binding.get('parent_id') is None
                and isinstance(binding.get('request'), dict)
                and mpn_direct_bootstrap_matches(
                    binding['request'], value['taxpayer_id'], value.get('source_pins')))
    return (kind == 'list' and origin == TERMINAL_PROBE_ORIGIN
            and binding.get('terminal_role') == 'empty-probe-v1')


def _mpn_provenance_page_sizes(value):
    bindings = value.get('bindings')
    if not isinstance(bindings, list):
        return None, None
    paths = {item.get('path'): item.get('sha256') for item in value['evidence']
             if isinstance(item, dict)}
    header_rows, detail_rows = {}, {}
    for binding in bindings:
        if not isinstance(binding, dict):
            continue
        kind, request = binding.get('kind'), binding.get('request')
        rows = request.get('Rows') if isinstance(request, dict) else None
        sha = paths.get(binding.get('path'))
        if type(rows) is int and type(sha) is str:
            if kind == 'list':
                header_rows[sha] = rows
            elif kind == 'detail':
                detail_rows[sha] = rows
    return header_rows, detail_rows


def _mpn_provenance_index(value, limit, sizes):
    return type(value) is int and type(limit) is int and limit in sizes and 0 <= value < limit


def validate_provenance(rows, provenance, evidence, *, header_rows=None, detail_rows=None):
    """Bind ordered qualified rows to their declared original evidence occurrences.

    Require exact record identities and known response hashes, with bounded
    occurrences. Raise MpnSafetyError on missing, mixed or contradictory proof;
    held readers must still reconcile the actual original response bytes."""
    if (not isinstance(provenance, list) or len(provenance) != len(rows)
            or any(not isinstance(entry, dict) or set(entry) != {'record_id', 'occurrences'}
                   for entry in provenance)
            or [entry['record_id'] for entry in provenance] != [row['record_id'] for row in rows]):
        raise MpnSafetyError('MPN qualified provenance identity/count is invalid')
    hashes = {item['sha256'] for item in evidence}
    count = 0
    for entry in provenance:
        occurrences = entry['occurrences']
        if not isinstance(occurrences, list) or not occurrences:
            raise MpnSafetyError('MPN qualified provenance has no original occurrence')
        count += len(occurrences)
        if count > MAX_RESPONSES * 50:
            raise MpnSafetyError('MPN qualified provenance exceeds its budget')
        for item in occurrences:
            if (not isinstance(item, dict) or set(item) != {
                    'header_sha256', 'header_index', 'detail_sha256', 'detail_index'}
                    or any(type(item[key]) is not str or item[key] not in hashes
                           for key in ('header_sha256', 'detail_sha256'))
                    or not _mpn_provenance_index(
                        item.get('header_index'),
                        (header_rows.get(item['header_sha256']) if header_rows is not None
                         else max(MPN_LIST_PAGE_SIZES)), MPN_LIST_PAGE_SIZES)
                    or not _mpn_provenance_index(
                        item.get('detail_index'),
                        (detail_rows.get(item['detail_sha256']) if detail_rows is not None
                         else max(MPN_PAGE_SIZES)), MPN_PAGE_SIZES)):
                raise MpnSafetyError('MPN qualified provenance has an invalid original row binding')


def _mpn_reconcile_out_of_year(headers, detail_offsets, year):
    # Parents without detail bindings are complete only when their own
    # header PeriodCode proves a different year; anything else (in-year
    # or malformed) leaves the COMPLETE gate below to refuse.
    for parent, header in headers.items():
        if parent not in detail_offsets:
            year_of_code = period_code_year(header.get('PeriodCode'))
            if year_of_code is not None and year_of_code != year:
                detail_offsets[parent] = (0, 0)


def _mpn_reconcile_originals(headers, details, detail_offsets, catalogs, run, value, complete):
    originals, expected_ids = {}, []
    for parent, header in headers.items():
        if parent not in detail_offsets or detail_offsets[parent][0] != detail_offsets[parent][1]:
            continue
        for detail in details.get(parent, []):
            try:
                projected = project_payment(
                    header, detail, year=run['year'], catalog=catalogs.get('PERIOD'),
                    allow_blank_classification=value.get('blank_detail_classification') is True)
            except MpnUnsupported:
                if complete:
                    raise MpnSafetyError('MPN COMPLETE includes an unqualified original detail') from None
                continue
            if projected is not None:
                expected_ids.append(detail['RecordId'])
                originals[detail['RecordId']] = (detail, projected)
    return originals, expected_ids


def _mpn_reconcile_provenance(value, occurrences, complete):
    for entry in value.get('provenance', []):
        expected_occurrences = occurrences[entry['record_id']]
        actual_occurrences = entry['occurrences']
        if actual_occurrences != (expected_occurrences if complete
                                  else expected_occurrences[:len(actual_occurrences)]):
            raise MpnSafetyError('MPN qualified row provenance differs from original evidence')


def _mpn_reconcile_rows(value, originals, catalogs, direct_detail_parents):
    for row in value['rows']:
        detail, expected = originals[row['record_id']]
        if row['source'] == 'dom':
            if row['header_id'] in direct_detail_parents:
                raise MpnSafetyError('MPN direct detail has no DOM source')
            dates = [source_display_date(detail.get(key)) for key in ('TransactionDate', 'PostingDate')]
            if any(date is None for date in dates):
                raise MpnSafetyError('MPN DOM date lacks its bounded original projection')
            expected.update(source='dom', transaction_date=dates[0], posting_date=dates[1],
                            accounting_type=catalogs.get('ACCOUNTING_TYPE', {}).get(detail['AccountingTypeCode'], detail['AccountingTypeCode']),
                            accounting_detail=catalogs.get('ACCOUNTING_TYPE_DETAIL', {}).get(detail['AccountingTypeDetailCode'], detail['AccountingTypeDetailCode']))
        if row != expected:
            raise MpnSafetyError('MPN canonical row differs from its original numeric/text source')


def _mpn_reconcile_detail_rows(rows, parent, *, path, by_item, header_locations,
                               occurrences, detail_hashes, values):
    for detail_index, detail in enumerate(rows):
        if (not isinstance(detail, dict) or not _identity(detail.get('RecordId'))
                or detail.get('HeaderRecordId') != parent):
            raise MpnSafetyError('MPN held detail identity changed')
        identifier, fingerprint = detail['RecordId'], _source_digest(detail)
        header_sha, header_index = header_locations[parent]
        occurrences.setdefault(identifier, []).append({
            'header_sha256': header_sha, 'header_index': header_index,
            'detail_sha256': by_item[path]['sha256'], 'detail_index': detail_index})
        if identifier in detail_hashes:
            if detail_hashes[identifier] != (parent, fingerprint):
                raise MpnSafetyError('MPN held duplicate detail changed')
            continue
        detail_hashes[identifier] = (parent, fingerprint)
        values.append(detail)


def _mpn_reconcile_complete_gates(value, complete, *, scoped_only, scoped_context,
                                  scoped_list_first, observed_detail_parent, header_hashes,
                                  headers, rounded_tail, terminal_proved, list_total,
                                  list_first, detail_offsets):
    if scoped_only and complete and (
            scoped_context is None
            or any(header_hashes.get(key) != digest for key, digest in scoped_context['year_fingerprints'].items())
            or headers and not scoped_list_first and observed_detail_parent != next(iter(headers))
            or {key: header_hashes[key] for key, header in headers.items()
                if header['PeriodCode'] in scoped_context['controls']} != scoped_context['selected_control']):
        raise MpnSafetyError('MPN scoped-only held inventory/observed detail coverage is incomplete')
    if rounded_tail is not None and not terminal_proved and (complete or value['inventory_complete']):
        raise MpnSafetyError('MPN rounded terminal inventory has no original empty probe')
    if complete and (list_total is None or list_first != list_total or any(
            parent not in detail_offsets or detail_offsets[parent][0] != detail_offsets[parent][1] for parent in headers)):
        raise MpnSafetyError('MPN original inventories do not prove COMPLETE')
    if complete and (value['headers'] != len(headers) or value['details'] != sum(offset[1] for offset in detail_offsets.values())):
        raise MpnSafetyError('MPN captured counters differ from its original inventories')


def _mpn_request_shape_valid(kind, request, total, role):
    identity = TAXPAYER_AGGREGATE_FIELD if kind == 'list' else 'RecordId'
    sizes = MPN_LIST_PAGE_SIZES if kind == 'list' else MPN_PAGE_SIZES
    return (set(request) == {identity, 'First', 'Rows', 'SortField', 'SortOrder', 'LanguageId', 'Filters'}
            and type(request['First']) is int and request['First'] >= 0
            and type(request['Rows']) is int and request['Rows'] in sizes
            and not request['First'] % request['Rows']
            and (role is not None or request['First'] <= total)
            and type(request['LanguageId']) is str and request['LanguageId'] in REQUEST_LANGUAGES
            and type(request['SortOrder']) is int and request['SortOrder'] == -1
            and request['SortField'] == ('PostingDate' if kind == 'list' else 'TransactionDate'))


def _mpn_request_rows_valid(request, rows, total, role):
    return (isinstance(rows, list)
            and (role is not None
                 or len(rows) == min(request['Rows'], max(0, total - request['First']))))


def _mpn_held_request_valid(kind, request, rows, total, role):
    return (_mpn_request_shape_valid(kind, request, total, role)
            and _mpn_request_rows_valid(request, rows, total, role))


def _mpn_validate_header_identity(header, value, run, inventory_scope):
    if (not isinstance(header, dict) or not _identity(header.get('RecordId'))
            or header.get(TAXPAYER_AGGREGATE_FIELD) != value['taxpayer_id']
            or header.get('TaxpayerTIN') != run['npwp'] or header.get('IsCancelled') is not False
            or not mpn_parent_matches_scope(header, inventory_scope)):
        raise MpnSafetyError('MPN held parent identity/scope changed')


def _mpn_validate_scoped_header(header, identifier, fingerprint, headers, scoped_only,
                                scoped_context, scoped_list_first):
    if not scoped_only:
        return
    if (type(header.get('PeriodCode')) is not str
            or header['PeriodCode'] not in scoped_context['plan']['codes']
            or identifier in headers
            or identifier in scoped_context['year_fingerprints']
            and scoped_context['year_fingerprints'][identifier] != fingerprint):
        raise MpnSafetyError('MPN scoped-only held parent period/identity changed')
    if not headers and not scoped_list_first and (not scoped_context['year_rows']
            or identifier != scoped_context['year_rows'][0]['RecordId']):
        raise MpnSafetyError('MPN scoped-only first held parent differs from observed bootstrap')


def _mpn_accept_list_headers(rows, *, value, run, inventory_scope, scoped_only, scoped_context,
                             scoped_list_first, role, header_hashes, headers, header_locations,
                             current_list_ids, path, by_item):
    for header_index, header in enumerate(rows):
        _mpn_validate_header_identity(header, value, run, inventory_scope)
        identifier, fingerprint = header['RecordId'], _source_digest(header)
        _mpn_validate_scoped_header(header, identifier, fingerprint, headers, scoped_only,
                                    scoped_context, scoped_list_first)
        if role == 'rounded-tail-v1' and identifier in header_hashes:
            raise MpnSafetyError('MPN rounded terminal parent is duplicated')
        if identifier in header_hashes and header_hashes[identifier] != fingerprint:
            raise MpnSafetyError('MPN held duplicate parent changed')
        header_hashes[identifier] = fingerprint
        headers.setdefault(identifier, header)
        header_locations.setdefault(identifier, (by_item[path]['sha256'], header_index))
        current_list_ids.add(identifier)


def _mpn_accept_empty_probe(binding, payload, request, *, rounded_tail, original_list_query,
                            scoped_only, list_filters, query, list_query, list_first, headers,
                            list_total):
    if (rounded_tail is None
            or binding.get('origin') != (SCOPED_POST_ORIGIN if scoped_only else TERMINAL_PROBE_ORIGIN)
            or request != {**original_list_query, 'First': rounded_tail}
            or not list_filters(request)
            or query != list_query or list_first != len(headers)
            or binding.get('parent_id') is not None
            or list_total != rounded_tail):
        raise MpnSafetyError('MPN held terminal probe binding changed')
    validate_terminal_probe(payload, request['First'], request['Rows'], list_first)
    return True, list_first


def _mpn_require_direct_bootstrap(kind, request, *, original_list_query, list_first_transport,
                                  detail_offsets, observed_detail_parent):
    observed_progress = detail_offsets.get(observed_detail_parent)
    if (kind == 'list' and (original_list_query is None or request['First'] == 0)
            or not list_first_transport and (observed_progress is None
                or observed_progress[0] != observed_progress[1])):
        raise MpnSafetyError('MPN direct source lacks its completed observed bootstrap')
    if kind == 'list' and request != {**original_list_query, 'First': request['First']}:
        raise MpnSafetyError('MPN direct list query changed from its observed bootstrap')


def _mpn_check_direct_detail(request, identity, query, *, value, original_list_query,
                             detail_offsets, detail_queries, observed_detail_parent,
                             list_first_transport, direct_list_started, direct_detail_parents):
    observed_progress = detail_offsets.get(observed_detail_parent)
    if observed_detail_parent is None and list_first_transport and direct_list_started:
        if value.get('source_pins') != CURRENT_SOURCE_PINS:
            raise MpnSafetyError('MPN direct detail query lacks its reviewed provider pair')
        expected = mpn_list_first_detail_query(request[identity], original_list_query['LanguageId'])
        if request != {**expected, 'First': request['First']}:
            raise MpnSafetyError('MPN direct detail query changed from its fixed bootstrap')
    elif (observed_progress is None or observed_progress[0] != observed_progress[1]
            or request[identity] == observed_detail_parent
            or any(query[key] != expected
                   for key, expected in detail_queries[observed_detail_parent].items()
                   if key != identity)):
        raise MpnSafetyError('MPN direct detail query changed from its observed bootstrap')
    direct_detail_parents.add(request[identity])


def _mpn_check_observed_binding(kind, request, identity, *, direct_started,
                                observed_detail_parent, detail_offsets, scoped_only,
                                scoped_context, current_list_ids):
    if direct_started or (kind == 'list' and observed_detail_parent is not None
                          and (observed_progress := detail_offsets.get(observed_detail_parent)) is not None
                          and observed_progress[0] == observed_progress[1]):
        raise MpnSafetyError('MPN observed grids cannot resume after the direct bootstrap')
    if kind != 'detail':
        return observed_detail_parent
    if observed_detail_parent is not None and observed_detail_parent != request[identity]:
        raise MpnSafetyError('MPN direct transport has more than one observed detail parent')
    if scoped_only and (scoped_context is None or not scoped_context['year_rows']
            or request[identity] != scoped_context['year_rows'][0]['RecordId']
            or request[identity] not in current_list_ids):
        raise MpnSafetyError('MPN scoped-only observed detail lacks its bootstrap parent')
    return request[identity]


@dataclass(frozen=True)
class _MpnDirectBindingState:
    value: dict
    original_list_query: object
    list_first_transport: bool
    detail_offsets: dict
    detail_queries: dict
    scoped_only: bool
    scoped_context: object
    current_list_ids: set
    observed_detail_parent: object
    direct_list_started: bool
    direct_started: bool
    direct_detail_parents: set
    inventory_scope: object
    list_first: int


def _mpn_check_direct_binding(kind, binding, request, identity, query, state):
    value = state.value
    original_list_query = state.original_list_query
    list_first_transport = state.list_first_transport
    detail_offsets = state.detail_offsets
    detail_queries = state.detail_queries
    scoped_only = state.scoped_only
    scoped_context = state.scoped_context
    current_list_ids = state.current_list_ids
    observed_detail_parent = state.observed_detail_parent
    direct_list_started = state.direct_list_started
    direct_started = state.direct_started
    direct_detail_parents = state.direct_detail_parents
    inventory_scope = state.inventory_scope
    list_first = state.list_first
    if binding.get('origin') == DIRECT_BOOTSTRAP_ORIGIN:
        _mpn_check_direct_bootstrap(
            kind, binding, request, value, list_first_transport=list_first_transport,
            scoped_only=scoped_only, inventory_scope=inventory_scope,
            list_first=list_first, original_list_query=original_list_query,
            direct_list_started=direct_list_started, direct_started=direct_started)
        direct_list_started = direct_started = True
    elif binding.get('origin') == DIRECT_POST_ORIGIN:
        _mpn_require_direct_bootstrap(kind, request, original_list_query=original_list_query,
            list_first_transport=list_first_transport, detail_offsets=detail_offsets,
            observed_detail_parent=observed_detail_parent)
        if kind == 'list':
            direct_list_started = True
        else:
            _mpn_check_direct_detail(request, identity, query, value=value,
                original_list_query=original_list_query, detail_offsets=detail_offsets,
                detail_queries=detail_queries, observed_detail_parent=observed_detail_parent,
                list_first_transport=list_first_transport, direct_list_started=direct_list_started,
                direct_detail_parents=direct_detail_parents)
        direct_started = True
    else:
        observed_detail_parent = _mpn_check_observed_binding(kind, request, identity,
            direct_started=direct_started, observed_detail_parent=observed_detail_parent,
            detail_offsets=detail_offsets, scoped_only=scoped_only,
            scoped_context=scoped_context, current_list_ids=current_list_ids)
    return direct_list_started, direct_started, observed_detail_parent


def _mpn_check_direct_bootstrap(kind, binding, request, value, *,
                                list_first_transport, scoped_only, inventory_scope,
                                list_first, original_list_query,
                                direct_list_started, direct_started):
    if (not list_first_transport or scoped_only
            or inventory_scope != DEBIT_NONZERO_INVENTORY
            or kind != 'list' or binding.get('terminal_role') is not None
            or request['First'] != 0 or list_first != 0
            or original_list_query is not None
            or direct_list_started or direct_started
            or binding.get('parent_id') is not None
            or not mpn_direct_bootstrap_matches(
                request, value['taxpayer_id'], value.get('source_pins'))):
        raise MpnSafetyError('MPN direct bootstrap binding changed')


def _reconcile_held(run, readers, scoped_context=None):
    value = run.get('mpn', {})
    if 'attempt' not in value:
        return  # Pure/legacy render fixtures declare no browser-attempt custody.
    bindings = value.get('bindings')
    if not isinstance(bindings, list):
        raise MpnSafetyError('MPN captured page bindings are unavailable')
    by_path = {item['path']: stream for item, stream in readers}
    by_item = {item['path']: item for item, _ in readers}
    catalogs, headers, header_hashes, details, detail_hashes = {}, {}, {}, {}, {}
    header_locations, occurrences = {}, {}
    list_first, list_total, detail_offsets = 0, None, {}
    list_mode, list_query, detail_modes, detail_queries = None, None, {}, {}
    request_language = None
    seen_paths = set()
    direct_api = value.get('capture_transport') in (DIRECT_API_TRANSPORT, DIRECT_LIST_FIRST_TRANSPORT)
    inventory_scope = value.get('inventory_scope')
    scoped_only = value.get('year_scope_mode') in SCOPED_ONLY_MODES
    scoped_list_first = scoped_only and scoped_context is not None and scoped_context['allow_list_first_detail']

    def list_filters(request):
        if scoped_only:
            return (scoped_context is not None
                    and mpn_scoped_filters_match(request, scoped_context['plan']['codes'])
                    and request == {**scoped_context['initial'], 'First': request['First']})
        return mpn_parent_filters_match(request, inventory_scope=inventory_scope)

    original_list_query = None
    list_first_transport = value.get('capture_transport') == DIRECT_LIST_FIRST_TRANSPORT
    direct_list_started = False
    direct_detail_parents = set()
    direct_started = False
    observed_detail_parent = None
    current_list_ids = set()
    rounded_tail = None
    terminal_proved = False
    for binding in bindings:
        if not isinstance(binding, dict) or binding.get('path') not in by_path:
            raise MpnSafetyError('MPN captured page binding is invalid')
        path = binding['path']
        if path in seen_paths:
            raise MpnSafetyError('MPN original page binding is duplicated')
        seen_paths.add(path)
        stream = by_path[path]
        stream.seek(0)
        raw = stream.read(MAX_BODY + 1)
        if hashlib.sha256(raw).hexdigest() != by_item[path]['sha256']:
            raise MpnSafetyError('MPN held source bytes changed')
        body = decode_mpn(raw)
        kind = binding.get('kind')
        if kind not in ('catalog', 'list', 'detail') or not path.endswith('-' + kind + '.json'):
            raise MpnSafetyError('MPN page kind differs from its evidence namespace')
        if terminal_proved:
            raise MpnSafetyError('MPN evidence follows terminal probe')
        if kind == 'catalog':
            if 'terminal_role' in binding:
                raise MpnSafetyError('MPN catalog cannot carry a terminal role')
            if catalogs:
                raise MpnSafetyError('MPN selected reference source is duplicated')
            catalogs = captured_catalogs(body)
            continue
        if kind not in ('list', 'detail') or body.get('IsSuccessful') is not True:
            raise MpnSafetyError('MPN held page envelope/kind is unsupported')
        payload, request = body.get('Payload'), binding.get('request')
        if not isinstance(payload, dict) or not isinstance(request, dict):
            raise MpnSafetyError('MPN held page/request is unsupported')
        total = source_integer(payload.get('TotalRecords'))
        rows = payload.get('Data')
        identity = TAXPAYER_AGGREGATE_FIELD if kind == 'list' else 'RecordId'
        role = binding.get('terminal_role')
        if (role not in (None, 'rounded-tail-v1', 'empty-probe-v1')
                or role is not None and (kind != 'list' or inventory_scope != DEBIT_NONZERO_INVENTORY
                                         or binding.get('total_mode') != 'frontier-v1')):
            raise MpnSafetyError('MPN terminal role is unsupported')
        if not _mpn_held_request_valid(kind, request, rows, total, role):
            raise MpnSafetyError('MPN held original query/count is invalid')
        if request_language is None:
            request_language = request['LanguageId']
        elif request['LanguageId'] != request_language:
            raise MpnSafetyError('MPN held original request language changed')
        mode = binding.get('total_mode', 'fixed-v1')
        query = normalized_mpn_query(request)
        if role == 'empty-probe-v1':
            terminal_proved, list_total = _mpn_accept_empty_probe(
                binding, payload, request, rounded_tail=rounded_tail,
                original_list_query=original_list_query, scoped_only=scoped_only,
                list_filters=list_filters, query=query, list_query=list_query,
                list_first=list_first, headers=headers, list_total=list_total)
            continue
        if binding.get('origin') == TERMINAL_PROBE_ORIGIN:
            raise MpnSafetyError('MPN terminal probe origin has no proof role')
        if rounded_tail is not None and kind == 'list':
            raise MpnSafetyError('MPN list page follows rounded tail without probe')
        if scoped_only and kind == 'list':
            if (binding.get('origin') != SCOPED_POST_ORIGIN or not list_filters(request)
                    or not scoped_list_first and request['First'] != 0 and headers and (
                        observed_detail_parent not in detail_offsets
                        or detail_offsets[observed_detail_parent][0] != detail_offsets[observed_detail_parent][1])):
                raise MpnSafetyError('MPN scoped-only native list lacks its reviewed bootstrap')
            direct_list_started = scoped_list_first
        elif direct_api:
            direct_state = _MpnDirectBindingState(
                value=value, original_list_query=original_list_query,
                list_first_transport=list_first_transport, detail_offsets=detail_offsets,
                detail_queries=detail_queries, scoped_only=scoped_only,
                scoped_context=scoped_context, current_list_ids=current_list_ids,
                observed_detail_parent=observed_detail_parent,
                direct_list_started=direct_list_started, direct_started=direct_started,
                direct_detail_parents=direct_detail_parents,
                inventory_scope=inventory_scope, list_first=list_first)
            direct_list_started, direct_started, observed_detail_parent = _mpn_check_direct_binding(
                kind, binding, request, identity, query, direct_state)
        if kind == 'list':
            if (request[identity] != value['taxpayer_id'] or request['First'] != list_first
                    or list_mode is not None and list_mode != mode
                    or list_query is not None and list_query != query
                    or not list_filters(request)):
                raise MpnSafetyError('MPN held parent inventory query changed')
            if original_list_query is None:
                original_list_query = request
            if role == 'rounded-tail-v1':
                rounded_terminal_total(payload, request['First'], request['Rows'], list_total)
                if (list_mode != 'frontier-v1' and list_first != 0) or len(headers) != list_first:
                    raise MpnSafetyError('MPN rounded terminal prior inventory is not unique')
                rounded_tail = total
            else:
                validate_page_total(payload, request['First'], request['Rows'], list_total,
                                    mode=mode, sizes=MPN_LIST_PAGE_SIZES)
            list_first += len(rows)
            list_total = total
            list_mode, list_query = mode, query
            current_list_ids.clear()
            _mpn_accept_list_headers(
                rows, value=value, run=run, inventory_scope=inventory_scope,
                scoped_only=scoped_only, scoped_context=scoped_context,
                scoped_list_first=scoped_list_first, role=role, header_hashes=header_hashes,
                headers=headers, header_locations=header_locations,
                current_list_ids=current_list_ids, path=path, by_item=by_item)
        else:
            parent = request[identity]
            previous_first, previous_total = detail_offsets.get(parent, (0, None))
            if (binding.get('origin') == DIRECT_POST_ORIGIN
                    and (parent not in current_list_ids
                         or period_code_year(headers[parent].get('PeriodCode')) not in (None, run['year']))):
                raise MpnSafetyError('MPN direct detail parent is outside its current list page or year')
            if (parent not in headers or request['Filters'] != [] or request['First'] != previous_first
                    or parent in detail_modes and detail_modes[parent] != mode
                    or parent in detail_queries and detail_queries[parent] != query
                    or binding.get('parent_id') != parent):
                raise MpnSafetyError('MPN held detail query/parent changed')
            validate_page_total(payload, request['First'], request['Rows'], previous_total, mode=mode)
            detail_offsets[parent] = (previous_first + len(rows), total)
            detail_modes[parent], detail_queries[parent] = mode, query
            values = details.setdefault(parent, [])
            _mpn_reconcile_detail_rows(rows, parent, path=path, by_item=by_item,
                header_locations=header_locations, occurrences=occurrences,
                detail_hashes=detail_hashes, values=values)
    if seen_paths != set(by_path):
        raise MpnSafetyError('MPN original evidence lacks its owned page binding')
    _mpn_reconcile_out_of_year(headers, detail_offsets, run['year'])
    complete = value['status'] == 'COMPLETE'
    _mpn_reconcile_complete_gates(value, complete, scoped_only=scoped_only,
        scoped_context=scoped_context, scoped_list_first=scoped_list_first,
        observed_detail_parent=observed_detail_parent, header_hashes=header_hashes,
        headers=headers, rounded_tail=rounded_tail, terminal_proved=terminal_proved,
        list_total=list_total, list_first=list_first, detail_offsets=detail_offsets)
    originals, expected_ids = _mpn_reconcile_originals(
        headers, details, detail_offsets, catalogs, run, value, complete)
    actual_ids = [row['record_id'] for row in value['rows']]
    if actual_ids != (expected_ids if complete else expected_ids[:len(actual_ids)]):
        raise MpnSafetyError('MPN qualified row inventory differs from original evidence')
    if complete and value.get('coverage') != {
            'excluded': len(detail_hashes) - len(expected_ids), 'unresolved': 0,
            'duplicates': sum(offset[1] for offset in detail_offsets.values()) - len(detail_hashes)}:
        raise MpnSafetyError('MPN coverage differs from its original inventories')
    _mpn_reconcile_provenance(value, occurrences, complete)
    _mpn_reconcile_rows(value, originals, catalogs, direct_detail_parents)


@contextmanager
def mpn_custody(run, folder, check_cancel=None):
    """Hold verified private Accounting bytes through the caller's transaction.

    Yield readers only after directory/file ownership and original evidence
    reconciliation. Stop and safety failures propagate, including checks after
    yield. Close this context before renaming held files; raw MPN JSON remains
    outside public SPT JSON output namespaces."""
    validate_mpn(run)
    if not run.get('mpn', {}).get('evidence'):
        yield []
        return
    from spt_desktop.output_windows import DirectoryGuard, locked_file
    readers = []
    root = Path(folder).absolute()
    with DirectoryGuard() as guard, ExitStack() as stack:
        guard.include(_mpn_directories(root))
        for item in run.get('mpn', {}).get('evidence', []):
            if check_cancel:
                check_cancel()
            path = root / item['path']
            parent = root
            for component in Path(item['path']).parts:
                if any(child.name.casefold() == component.casefold() and child.name != component for child in parent.iterdir()):
                    raise MpnSafetyError('MPN private evidence contains a case alias')
                parent = parent / component
            guard.include(_mpn_directories(path.parent))
            stream = stack.enter_context(locked_file(path))
            raw = stream.read(MAX_BODY + 1)
            if len(raw) != item['bytes'] or hashlib.sha256(raw).hexdigest() != item['sha256']:
                raise MpnSafetyError('MPN evidence bytes changed')
            decode_mpn(raw)
            stream.seek(0)
            readers.append((item, stream))
        scoped_readers, scoped_context = [], None
        value = run.get('mpn', {})
        proof = value.get('year_scope_proof')
        if proof is not None and value.get('year_scope_mode') in SCOPED_ONLY_MODES:
            from coretax_mpn_period_probe import hold_scoped_only_proof
            scoped_context, scoped_readers = hold_scoped_only_proof(
                run, root, readers, stack, guard, check_cancel)
        _reconcile_held(run, readers, scoped_context)
        yield readers
        for item, stream in readers + scoped_readers:
            if check_cancel:
                check_cancel()
            stream.seek(0)
            raw = stream.read(MAX_BODY + 1)
            if len(raw) != item['bytes'] or hashlib.sha256(raw).hexdigest() != item['sha256']:
                raise MpnSafetyError('MPN evidence changed during publication')
