"""Pure, source-bound adaptation of the observed submitted-list metadata schema.

Eligibility is a page-level rendering decision, never whole-inventory acceptance.
Original response bytes remain the authority; rendered text is derived evidence.
"""
from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from spt_desktop.json_policy import (
    PlainTextNotJson, SECRET_TEXT, contains_secret, secret_key, strict_object_pairs,
)
from coretax_build_pins import load_build_pins, resolve_role_url
from coretax_detail_source import validate_detail_source as validate_detail_source
from coretax_portal_request import CORETAX_ORIGIN as ORIGIN, trusted_origin as _portal_trusted_origin

PPH21_REFERENCE_URL = (ORIGIN + '/referencedata/api/currentreferencedata/id-ID/'
                       'EBUPOT_TAX_CERTIFICATE,COUNTRY_CODE,EBUPOT_STATUS')
PPH21_MODEL_REFERENCE_URL = ORIGIN + '/referencedata/api/currentreferencedata/id-ID/RETURN_SHEET_MODEL'
PPH21_REFERENCE_URLS = (PPH21_REFERENCE_URL, PPH21_MODEL_REFERENCE_URL)
UNIFIKASI_REFERENCE_URL = (ORIGIN + '/referencedata/api/currentreferencedata/id-ID/'
    'EBUPOT_TAX_CERTIFICATE,EBUPOT_PAYMENT_METHOD,EBUPOTSP_TAX_OBJECT,EBUPOTCY_TAX_OBJECT,PERIOD')
CORPORATE_COUNTRY_REFERENCE_URL = ORIGIN + '/referencedata/api/currentreferencedata/id-ID/COUNTRY_CODE'
CORPORATE_TIN_LOOKUP_URL = ORIGIN + '/returnsheet/api/prefillreturnsheet/getinfotin'
CORPORATE_L3_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('COUNTRY_CODE', 'CURRENCY', 'FOREIGN_INCOME_TYPE_CIT', 'TAX_TYPE_BY_OTHER_PARTIES')}
CORPORATE_L10A_GRID_URL = ORIGIN + '/returnsheet/api/loadcit/l10a-grid'
CORPORATE_L3_GRID_URL = ORIGIN + '/returnsheet/api/loadcit/l3-table-b-grid'
CORPORATE_L3_FOOTER_URL = CORPORATE_L3_GRID_URL + '/footer'
CORPORATE_L11A_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('TYPE_OF_PROMOTION_COST', 'TANGIBLE_ASSET_INCLUDING_BUILDINGS',
                 'NON_PERFORMING_LOAN_CATEGORY', 'DEDUCTION_METHOD', 'TYPE_OF_FULFILLMENT')}
CORPORATE_L10_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('COUNTRY_CODE', 'RELATIONSHIP_TYPE', 'TRANSACTION_TYPE', 'PRICING_METHOD')}
CORPORATE_L10A_ACQUISITION_URLS = tuple(CORPORATE_L10_REFERENCE_URLS[kind]
    for kind in ('TRANSACTION_TYPE', 'PRICING_METHOD'))
CORPORATE_L4_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('TAX_OBJECT_CODE', 'INCOME_EXCLUDED_FROM_TAX_FOR_CIT')}
L4_CATALOG_MAX_BYTES = 8 * 1024 * 1024
L10A_CATALOG_MAX_BYTES = 8 * 1024 * 1024
INDUK_RATE_CATALOG_MAX_BYTES = 128 * 1024
CORPORATE_L2_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('COUNTRY_CODE', 'RELATED_PERSON_TYPE')}
CORPORATE_L9_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('TANGIBLE_ASSET', 'GROUP_OF_BUILDINGS', 'INTANGIBLE_ASSET',
                 'COMMERCIAL_METHOD', 'FISCAL_METHOD')}
CORPORATE_INDUK_REFERENCE_URLS = {kind: ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
    for kind in ('CIT_TAX_RATE',)}
CORPORATE_REFERENCE_REQUESTS = {url: (kind,) for kind, url in
    {**CORPORATE_L3_REFERENCE_URLS, **CORPORATE_L11A_REFERENCE_URLS,
     **CORPORATE_L10_REFERENCE_URLS, **CORPORATE_L4_REFERENCE_URLS,
     **CORPORATE_L2_REFERENCE_URLS, **CORPORATE_L9_REFERENCE_URLS,
     **CORPORATE_INDUK_REFERENCE_URLS}.items()}
CORPORATE_REFERENCE_REQUESTS[ORIGIN + '/referencedata/api/currentreferencedata/id-ID/'
    'DEDUCTION_METHOD,TYPE_OF_FULFILLMENT'] = ('DEDUCTION_METHOD', 'TYPE_OF_FULFILLMENT')
CORPORATE_L11A_GRID_URLS = tuple(ORIGIN + f'/returnsheet/api/loadcit/l11a-table-{index}-grid'
                                  for index in (1, 2, 3, 5))
REFERENCE_ORDER_SOURCE = resolve_role_url('vendor', ORIGIN + '/returnsheets/id-ID/vendor.c32c4ee39d966e30.js')
REFERENCE_ORDER_SHA256 = load_build_pins().get(REFERENCE_ORDER_SOURCE)
_CORPORATE_REFERENCE_DEFAULTS = tuple(ORIGIN + '/returnsheets/id-ID/' + name
    for name in ('525.4e63a9d496f5561d.js', 'main.cc3b47ac53bd3440.js',
                 'vendor.c32c4ee39d966e30.js'))


def _current_corporate_reference_sources():
    """Use reviewed defaults after overlay retirement, not import-time URLs."""
    return tuple(resolve_role_url(role, default) for role, default in
                 zip(('cit', 'main', 'vendor'), _CORPORATE_REFERENCE_DEFAULTS))


SUBMITTED_ENDPOINT = '/returnsheet/api/returnsheetssubmitted'
LOOKUP_HEADERS = {
    'TaxTypeCode': 'Jenis Pajak',
    'ReturnSheetTypeCode': 'Jenis Surat Pemberitahuan Pajak',
    'TaxPeriodCode': 'Masa Pajak',
    'ReturnSheetStatusCode': 'Status SPT',
    'ChannelCode': 'Kanal',
}
TEXT_HEADERS = {
    'TaxObjectNumber': 'NOP', 'TaxObjectName': 'Nama Objek Pajak',
    'ReturnSheetModel': 'Model SPT', 'BpsNo': 'Nomor Bukti Penerimaan',
    'OfficerName': 'Nama Pegawai', 'OfficerID': 'ID Petugas',
}
DATE_HEADERS = {
    'ExpectedReturnDate': ('Tanggal Jatuh Tempo',),
    'CreationDate': ('Tanggal Dibuat',),
    'EnteredDate': ('Tanggal Penerimaan', 'Tanggal Submit SPT'),
}
REQUIRED_FIELDS = frozenset(LOOKUP_HEADERS) | frozenset(TEXT_HEADERS) | frozenset(DATE_HEADERS) | {'DateOfReceipt'}
JAKARTA = timezone(timedelta(hours=7))


class JsonSafetyError(RuntimeError):
    """Contradictory custody, identity or count evidence cannot use DOM fallback."""


class BindingLostError(JsonSafetyError):
    """Bound detail page unavailable at finalization; custody void, not a contradiction.

    Narrow availability signal only: page closed, navigated away, or binding
    missing. Identity, privacy, authorization and component-lifetime
    contradictions stay plain JsonSafetyError and remain fatal.
    """


class _UnsupportedMetadata(ValueError):
    pass


def _reference_locale(payload):
    """Check explicit catalog/detail locale before any unsupported fallback."""
    if not isinstance(payload, list):
        return
    for catalog in payload:
        if not isinstance(catalog, dict):
            continue
        if 'language' in catalog and catalog['language'] != 'id-ID':
            raise JsonSafetyError('Reference catalog locale contradicts bound request')
        details = catalog.get('Details')
        if isinstance(details, list):
            for entry in details:
                if isinstance(entry, dict) and 'language' in entry and entry['language'] != 'id-ID':
                    raise JsonSafetyError('Reference detail locale contradicts bound request')


def _reference_order_proof(induk, projected):
    """Duplicate ordinary codes depend on the positively hashed loaded vendor."""
    present = 'reference_order_build' in induk
    if (present and (type(induk['reference_order_build']) is not str
                     or induk['reference_order_build'] != REFERENCE_ORDER_SHA256)
            or projected['requires_vendor'] and not present):
        raise _UnsupportedMetadata('unverified_reference_order_build')
    if present:
        for entry in projected['provenance']:
            if entry.get('catalog_order_rule'):
                entry['reference_order_build'] = induk['reference_order_build']


def _capture_clock_interval(value, attempt):
    """Validate optional custody metadata, never consult this machine's clock."""
    if (not isinstance(value, dict) or set(value) != {'attempt', 'start_ms', 'end_ms', 'timezone'}
            or type(attempt) is not str or not re.fullmatch(r'[a-f0-9]{32}', attempt)
            or value.get('attempt') != attempt or value.get('timezone') != 'Asia/Jakarta'
            or type(value.get('start_ms')) is not int or type(value.get('end_ms')) is not int
            or not 0 <= value['start_ms'] <= value['end_ms'] <= 8640000000000000):
        raise JsonSafetyError('Captured browser clock interval is invalid or unbound')
    return dict(value)


def _reference_date_ms(value):
    """Reviewed ISO subset of JS Date: date-only UTC; local datetime Jakarta."""
    if value is None or value == '':
        return None
    if (type(value) is not str or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]'
            r'(?:\.[0-9]{3})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?)?', value)):
        raise _UnsupportedMetadata('unsupported_grid_reference_date')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if date.year < 1970:
            raise ValueError('Unreviewed historic local offset')
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc if len(value) == 10 else timezone(timedelta(hours=7)))
        elapsed = date.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
        return (elapsed.days * 86400 + elapsed.seconds) * 1000 + elapsed.microseconds // 1000
    except (ValueError, OverflowError):
        raise _UnsupportedMetadata('unsupported_grid_reference_date') from None


def _capture_component_lifetime(value, *, attempt, record_id, source_url, detail_url):
    """Validate optional manifest-owned facts; a replay never probes a browser."""
    keys = {'attempt', 'kind', 'record_id', 'source_url', 'detail_url',
            'transition_count', 'same_document', 'source_owner', 'detail_owner'}
    if (not isinstance(value, dict) or set(value) != keys
            or type(attempt) is not str or not re.fullmatch(r'[a-f0-9]{32}', attempt)
            or value.get('attempt') != attempt or value.get('record_id') != record_id
            or value.get('kind') != 'corporate-submitted-spa-v1'
            or value.get('source_url') != source_url or value.get('detail_url') != detail_url
            or type(value.get('transition_count')) is not int or value['transition_count'] != 1
            or any(value.get(key) is not True for key in ('same_document', 'source_owner', 'detail_owner'))
            or not _trusted_origin(source_url) or not _trusted_origin(detail_url)):
        raise JsonSafetyError('Captured component lifetime is invalid or unbound')
    source, detail = urlparse(source_url), urlparse(detail_url)
    match = re.fullmatch(r'/returnsheets/id-ID/submitted-returnsheets/([^/]+)', source.path)
    if (match is None or source.params or source.query or source.fragment
            or detail.params or detail.query != 'view=true' or detail.fragment
            or not re.fullmatch(r'/returnsheets/id-ID/corporate-income-tax-return/'
                + re.escape(match.group(1)) + '/' + re.escape(record_id) + r'/ICT_RCIT/[^/%\\]+', detail.path)):
        raise JsonSafetyError('Captured component lifetime route is unverified')
    return dict(value)


def _capture_l7_lifetime(value, *, attempt, record_id, source_url, detail_url):
    """Closed manifest-owned child history; never manufacture a component fact."""
    facts = {'fresh_root', 'fresh_l7', 'stable_root', 'stable_form',
             'stable_grid', 'stable_table', 'enabled_boundaries'}
    if (not isinstance(value, dict)
            or set(value) != facts | {'kind', 'attempt', 'record_id', 'source_url', 'detail_url'}
            or value.get('kind') != 'corporate-l7-spa-v1'
            or type(attempt) is not str or not re.fullmatch(r'[a-f0-9]{32}', attempt)
            or type(record_id) is not str or not record_id
            or value.get('attempt') != attempt or value.get('record_id') != record_id
            or value.get('source_url') != source_url or value.get('detail_url') != detail_url
            or any(value.get(key) is not True for key in facts)
            or not _trusted_origin(source_url) or not _trusted_origin(detail_url)):
        raise JsonSafetyError('Captured L7 history is invalid or unbound')
    source, detail = urlparse(source_url), urlparse(detail_url)
    match = re.fullmatch(r'/returnsheets/id-ID/submitted-returnsheets/([^/]+)', source.path)
    if (match is None or source.params or source.query or source.fragment
            or detail.params or detail.query != 'view=true' or detail.fragment
            or not re.fullmatch(r'/returnsheets/id-ID/corporate-income-tax-return/'
                + re.escape(match.group(1)) + '/' + re.escape(record_id) + r'/ICT_RCIT/[^/%\\]+', detail.path)):
        raise JsonSafetyError('Captured L7 history route is unverified')
    return dict(value)


def _capture_l10b_lifetime(value, *, attempt, record_id, source_url, detail_url):
    """Own continuous non-display form history, not a borrowed sibling proof."""
    facts = {'fresh_root', 'fresh_form', 'stable_root', 'stable_form', 'enabled_boundaries'}
    if (not isinstance(value, dict)
            or set(value) != facts | {'kind', 'attempt', 'record_id', 'source_url', 'detail_url'}
            or value.get('kind') != 'corporate-l10b-spa-v1'
            or value.get('attempt') != attempt or value.get('record_id') != record_id
            or value.get('source_url') != source_url or value.get('detail_url') != detail_url
            or any(value.get(key) is not True for key in facts)):
        raise JsonSafetyError('Captured L10-B history is invalid or unbound')
    _capture_component_lifetime({'kind': 'corporate-submitted-spa-v1', 'attempt': attempt,
        'record_id': record_id, 'source_url': source_url, 'detail_url': detail_url,
        'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True},
        attempt=attempt, record_id=record_id, source_url=source_url, detail_url=detail_url)
    return dict(value)


def _capture_l10c_lifetime(value, *, attempt, record_id, source_url, detail_url):
    """Closed C-owned fact; the shared final-snapshot owner must seal it."""
    facts = {'fresh_root', 'fresh_form', 'stable_root', 'stable_form',
             'stable_grid', 'stable_controls', 'enabled_boundaries'}
    if (not isinstance(value, dict)
            or set(value) != facts | {'kind', 'attempt', 'record_id', 'source_url', 'detail_url'}
            or value.get('kind') != 'corporate-l10c-spa-v1'
            or type(record_id) is not str or not record_id
            or value.get('attempt') != attempt or value.get('record_id') != record_id
            or value.get('source_url') != source_url or value.get('detail_url') != detail_url
            or any(value.get(key) is not True for key in facts)):
        raise JsonSafetyError('Captured L10-C history is invalid or unbound')
    _capture_component_lifetime({'kind': 'corporate-submitted-spa-v1', 'attempt': attempt,
        'record_id': record_id, 'source_url': source_url, 'detail_url': detail_url,
        'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True},
        attempt=attempt, record_id=record_id, source_url=source_url, detail_url=detail_url)
    return dict(value)


def _capture_l8_lifetime(value, *, attempt, record_id, source_url, detail_url):
    """Validate the stronger optional L8 history, never inferred during replay."""
    keys = {'kind', 'attempt', 'record_id', 'source_url', 'detail_url',
            'fresh_root', 'stable_root', 'no_dependent_forms'}
    if (not isinstance(value, dict) or set(value) != keys
            or value.get('kind') != 'corporate-l8-spa-v1'
            or value.get('attempt') != attempt or value.get('record_id') != record_id
            or value.get('source_url') != source_url or value.get('detail_url') != detail_url
            or any(value.get(key) is not True for key in
                   ('fresh_root', 'stable_root', 'no_dependent_forms'))):
        raise JsonSafetyError('Captured L8 history is invalid or unbound')
    _capture_component_lifetime({'kind': 'corporate-submitted-spa-v1', 'attempt': attempt,
        'record_id': record_id, 'source_url': source_url, 'detail_url': detail_url,
        'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True},
        attempt=attempt, record_id=record_id, source_url=source_url, detail_url=detail_url)
    return dict(value)


def _corporate_reference_builds(value):
    """Positive configured loaded pins, never missing==missing or SHA shape alone."""
    pins = load_build_pins()
    sources = _current_corporate_reference_sources()
    return (isinstance(value, dict) and set(value) == set(sources)
            and all(type(value[url]) is str and re.fullmatch(r'[0-9a-f]{64}', value[url])
                    and type(pins.get(url)) is str and re.fullmatch(r'[0-9a-f]{64}', pins[url])
                    and value[url] == pins[url] for url in sources))


def _capture_corporate_reference_providers(value, *, attempt, record_id, source_url, detail_url):
    """Optional manifest-owned provider fact bound to the original owned Document."""
    keys = {'kind', 'attempt', 'record_id', 'source_url', 'detail_url', 'builds'}
    acquisitions = {'l4_acquisition': CORPORATE_L4_REFERENCE_URLS.values(),
                    'l10a_acquisition': CORPORATE_L10A_ACQUISITION_URLS,
                    'induk_rate_acquisition': CORPORATE_INDUK_REFERENCE_URLS.values()}
    if (not isinstance(value, dict) or set(value) - acquisitions.keys() != keys
            or value.get('kind') != 'corporate-reference-providers-v1'
            or value.get('attempt') != attempt or value.get('record_id') != record_id
            or value.get('source_url') != source_url or value.get('detail_url') != detail_url
            or not _corporate_reference_builds(value.get('builds'))):
        raise JsonSafetyError('Captured corporate reference providers are invalid or unbound')
    _capture_component_lifetime({'kind': 'corporate-submitted-spa-v1', 'attempt': attempt,
        'record_id': record_id, 'source_url': source_url, 'detail_url': detail_url,
        'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True},
        attempt=attempt, record_id=record_id, source_url=source_url, detail_url=detail_url)
    result = {**value, 'builds': dict(value['builds'])}
    claimed_sequences = set()
    for name, urls in acquisitions.items():
        if name not in value:
            continue
        receipt = value[name]
        country = None
        # L4 has a flat endpoint-to-sequence map; L10-A additionally proves
        # the earlier country packet. Keep the two persisted shapes distinct.
        if name == 'l10a_acquisition':
            if (not isinstance(receipt, dict) or set(receipt) != {'country_sequence', 'responses'}
                    or type(receipt['country_sequence']) is not int or receipt['country_sequence'] <= 0):
                raise JsonSafetyError('Captured L10-A country sequence is invalid')
            country = receipt['country_sequence']
            acquired = receipt['responses']
        else:
            acquired = receipt
        if (not isinstance(acquired, dict) or not acquired
                or not acquired.keys() <= set(urls)
                or any(type(sequence) is not int or sequence <= 0 for sequence in acquired.values())
                or len(set(acquired.values())) != len(acquired)
                or claimed_sequences.intersection(acquired.values())
                or country is not None and (country in claimed_sequences or country >= min(acquired.values()))):
            raise JsonSafetyError('Captured corporate acquisition sequences are invalid')
        claimed_sequences.update(acquired.values())
        if country is None:
            result[name] = dict(acquired)
        else:
            result[name] = {'country_sequence': country, 'responses': dict(acquired)}
    return result


def _reference_consumer_order(details, kind):
    """Pinned ordinary cache.add order, retaining original response ordinals.

    This is intentionally separate from PERIOD, model dropdowns, Code-sorted
    ignore types and ECONOMIC_CODE's additional lifecycle. Never sort raw bytes.
    """
    ordinary = {'EBUPOT_TAX_CERTIFICATE', 'COUNTRY_CODE', 'EBUPOT_STATUS',
                'EBUPOT_PAYMENT_METHOD', 'EBUPOTSP_TAX_OBJECT', 'EBUPOTCY_TAX_OBJECT',
                'CURRENCY', 'FOREIGN_INCOME_TYPE_CIT', 'TAX_TYPE_BY_OTHER_PARTIES',
                *CORPORATE_L11A_REFERENCE_URLS, *CORPORATE_L10_REFERENCE_URLS,
                *CORPORATE_L4_REFERENCE_URLS, *CORPORATE_L2_REFERENCE_URLS,
                *CORPORATE_L9_REFERENCE_URLS, *CORPORATE_INDUK_REFERENCE_URLS}
    if (kind not in ordinary or not isinstance(details, list)
            or any(not isinstance(row, dict) or type(row.get('CodeDescription')) is not str for row in details)):
        raise _UnsupportedMetadata('unsupported_reference_cache_order')

    def string_key(value):
        if type(value) is not str:
            raise _UnsupportedMetadata('unsupported_reference_cache_string')
        try:
            # Big-endian bytes compare unsigned UTF-16 code units, as JS does.
            return value.encode('utf-16-be')
        except UnicodeEncodeError:
            raise _UnsupportedMetadata('unsupported_reference_cache_string') from None

    if any(row.get('ParameterData') is not None and type(row['ParameterData']) is not str for row in details):
        raise _UnsupportedMetadata('unsupported_reference_cache_parameter')
    first = details[0].get('ParameterData') if details else None
    pairs = list(enumerate(details))
    rule = 'reviewed-cache-description-utf16'
    descriptions = [string_key(row['CodeDescription']) for row in details]
    if first is None or '"DisplayIndex":' not in first:
        keys = descriptions
    else:
        keys, types = [], set()
        for row in details:
            parameter = row.get('ParameterData')
            if type(parameter) is not str:
                raise _UnsupportedMetadata('unsupported_reference_display_index')
            try:
                parsed = json.loads(parameter, object_pairs_hook=_object_pairs, parse_constant=_reject_constant)
            except (ValueError, JsonSafetyError, RecursionError):
                raise _UnsupportedMetadata('unsupported_reference_display_index') from None
            if not isinstance(parsed, dict) or 'DisplayIndex' not in parsed:
                raise _UnsupportedMetadata('unsupported_reference_display_index')
            value = parsed['DisplayIndex']
            if type(value) is int and abs(value) <= 9007199254740991:
                key = value
            elif type(value) is str:
                key = string_key(value)
            else:
                raise _UnsupportedMetadata('unsupported_reference_display_index')
            keys.append(key)
            types.add(type(value))
        if len(types) != 1:
            raise _UnsupportedMetadata('mixed_reference_display_index_types')
        rule = ('reviewed-cache-display-index-integer' if types == {int} else
                'reviewed-cache-display-index-utf16')
    # Python's stable sort preserves the pinned Lodash original-index tie break.
    return sorted(pairs, key=lambda pair: keys[pair[0]]), rule


def _select_reference_version(candidates, clock_interval=None):
    """Pinned getActiveReferenceDataValue; require the same row at every cutoff.

    Candidates arrive in proved cache consumer order, carrying original source
    ordinals. Future rows can only expire as time moves forward, so the cursor
    advances at most once per row across all cutoffs.
    """
    clock = (_capture_clock_interval(clock_interval, clock_interval.get('attempt'))
             if isinstance(clock_interval, dict) else None)
    if clock_interval is not None and clock is None:
        raise JsonSafetyError('Captured browser clock interval is invalid or unbound')
    for ordinal, row in candidates:
        if 'ValidTo' in row and row['ValidTo'] in (None, ''):
            return ordinal, row, 'first-open-ended'
    if len(candidates) == 1:
        return *candidates[0], 'only-version'
    if not candidates or clock is None:
        raise _UnsupportedMetadata('clock_dependent_grid_reference_versions')
    dates, latest, fallback = [], None, 0
    for index, (_, row) in enumerate(candidates):
        if 'ValidTo' not in row:
            raise _UnsupportedMetadata('missing_grid_reference_validity')
        until, since = _reference_date_ms(row['ValidTo']), _reference_date_ms(row.get('ValidFrom'))
        dates.append(until)
        if since is not None and (latest is None or since > latest):
            latest, fallback = since, index
    start, end = clock['start_ms'], clock['end_ms']
    points = sorted({start, end, *(value for value in dates if value is not None and start <= value <= end)})
    cursor, chosen, rule = 0, None, None
    for point in points:
        while cursor < len(dates) and (dates[cursor] is None or dates[cursor] <= point):
            cursor += 1
        current = cursor if cursor < len(dates) else fallback
        if chosen is None:
            chosen = current
            rule = ('first-future-valid-to' if cursor < len(dates) else
                    'latest-valid-from' if latest is not None else 'first-candidate')
        elif current != chosen:
            raise _UnsupportedMetadata('unstable_grid_reference_version')
    return *candidates[chosen], rule


def _trusted_origin(value):
    # Thin ORIGIN-binding wrapper; the single trust implementation is coretax_portal_request.trusted_origin.
    return _portal_trusted_origin(value, ORIGIN)


def _object_pairs(pairs):
    return strict_object_pairs(pairs, lambda: JsonSafetyError('Duplicate JSON field makes source evidence ambiguous'))


def _reject_constant(value):
    raise JsonSafetyError('Non-finite JSON number is unsupported source evidence')


def _period_union_values(condition):
    """Recognize the shipped grid's OR-equality form without guessing operators."""
    if not isinstance(condition, dict) or condition.get('PropertyName') != 'TaxPeriodCode':
        return None
    mode = condition.get('MatchMode')
    if not isinstance(mode, str) or not mode.startswith('any-'):
        return None
    operators = mode.split('-')[1:]
    if not operators or any(operator != 'equals' for operator in operators):
        return None
    if condition.get('CaseSensitive') is not True or condition.get('AsString') is not False:
        raise JsonSafetyError('Unobserved period comparison flags')
    values = condition.get('Value')
    if (not isinstance(values, list) or len(values) != len(operators)
            or any(not isinstance(value, str) or not value or value != value.strip() for value in values)
            or len(set(values)) != len(values)):
        raise JsonSafetyError('Invalid period union filter')
    return values


def _period_contains_year(condition):
    if (not isinstance(condition, dict) or condition.get('PropertyName') != 'TaxPeriodCode'
            or condition.get('MatchMode') != 'contains'):
        return None
    value = condition.get('Value')
    if (not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}', value)
            or not 1900 <= int(value) <= 2100
            or condition.get('CaseSensitive') is not True or condition.get('AsString') is not False):
        raise JsonSafetyError('Invalid period year candidate filter')
    return value


def validate_period_filter(condition):
    """Limit owned request rewriting to the independently observed period forms."""
    if _period_contains_year(condition) is not None or _period_union_values(condition) is not None:
        return
    if (isinstance(condition, dict) and condition.get('PropertyName') == 'TaxPeriodCode'
            and condition.get('MatchMode') == 'equals'
            and isinstance(condition.get('Value'), str) and condition['Value']
            and condition['Value'] == condition['Value'].strip()
            and condition.get('CaseSensitive') is True and condition.get('AsString') is False):
        return
    raise JsonSafetyError('Unsupported owned period filter')


def validate_inventory_binding(context):
    """Validate the observed request/frame/epoch independently of metadata support."""
    taxpayer = context.get('taxpayer_id')
    if not isinstance(taxpayer, str) or not taxpayer or taxpayer != taxpayer.strip():
        raise JsonSafetyError('Missing taxpayer identity')
    source = context.get('source_url')
    if not _trusted_origin(source):
        raise JsonSafetyError('Source origin is not authorized')
    source_path = urlparse(source).path
    if source_path.rstrip('/') != '/returnsheets/id-ID/submitted-returnsheets/' + taxpayer:
        raise JsonSafetyError('Submitted source taxpayer or status scope mismatch')
    if context.get('source_status') != 'SPT Dilaporkan':
        raise JsonSafetyError('Submitted source status mismatch')
    endpoint = context.get('response_url')
    if not _trusted_origin(endpoint) or urlparse(endpoint).path != SUBMITTED_ENDPOINT:
        raise JsonSafetyError('Unexpected submitted-list response source or origin')
    frame = context.get('frame_url')
    if not _trusted_origin(frame) or urlparse(frame).path.rstrip('/') != source_path.rstrip('/'):
        raise JsonSafetyError('Response frame changed source or taxpayer')
    if context.get('method') != 'POST' or type(context.get('http_status')) is not int or not 200 <= context['http_status'] < 300:
        raise JsonSafetyError('List request method or HTTP status is unsafe')
    sequence, after = context.get('sequence'), context.get('after_sequence')
    if type(sequence) is not int or type(after) is not int or not 0 <= after < sequence:
        raise JsonSafetyError('Stale list response sequence')
    request = context.get('request')
    if not isinstance(request, dict) or request.get(TAXPAYER_AGGREGATE_FIELD) != taxpayer:
        raise JsonSafetyError('Request taxpayer scope mismatch')
    if (type(request.get('First')) is not int or request['First'] < 0
            or type(request.get('Rows')) is not int or request['Rows'] <= 0):
        raise JsonSafetyError('Invalid page request First/Rows')
    if request.get('isArchieved') is not False:
        raise JsonSafetyError('Archive request contradicts submitted source scope')
    if not isinstance(request.get('Filters'), list):
        raise JsonSafetyError('Invalid request filter scope')
    # Empty responses still require a well-formed declared scope.
    for condition in request['Filters']:
        _period_union_values(condition)
        _period_contains_year(condition)
    page = context.get('page')
    if type(page) is not int or page < 1 or request['First'] != (page - 1) * request['Rows']:
        raise JsonSafetyError('Request offset contradicts source page')
    return request


def validate_inventory_rows(rows, taxpayer_id):
    """Require literal RecordId and reject identity contradictions before rendering."""
    identifiers = []
    for row in rows:
        if not isinstance(row, dict):
            raise JsonSafetyError('Invalid record identity row')
        identifier = row.get('RecordId')
        if not isinstance(identifier, str) or not identifier or identifier != identifier.strip():
            raise JsonSafetyError('Missing or invalid RecordId identity')
        if identifier in identifiers:
            raise JsonSafetyError('Repeated RecordId identity')
        # Older safe DOM records may not expose this field; a supplied foreign
        # value is always a contradiction, not a reason to fall back.
        if TAXPAYER_AGGREGATE_FIELD in row and row[TAXPAYER_AGGREGATE_FIELD] != taxpayer_id:
            raise JsonSafetyError('Record taxpayer identity differs from selected scope')
        identifiers.append(identifier)
    return identifiers


def _display_text(value):
    if value is None:
        return ''
    if not isinstance(value, str):
        raise _UnsupportedMetadata('unsupported_metadata_type')
    return re.sub(r'\s+', ' ', value).strip()


def _display_date(value, context):
    if value is None:
        return ''
    if not isinstance(value, str):
        raise _UnsupportedMetadata('unsupported_date_type')
    if '0001' in value:
        return ''
    if context.get('date_format') != 'dd-MM-yyyy' or context.get('timezone') != 'Asia/Jakarta':
        raise _UnsupportedMetadata('unsupported_date_rendering')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?', value):
        raise _UnsupportedMetadata('unsupported_date_format')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise _UnsupportedMetadata('unsupported_date_format') from exc
    if date.tzinfo is None:
        date = date.replace(tzinfo=JAKARTA)
    return date.astimezone(JAKARTA).strftime('%d-%m-%Y')


def _render_row(row, context):
    if not REQUIRED_FIELDS <= row.keys():
        raise _UnsupportedMetadata('unsupported_metadata_schema')
    catalogs = context.get('lookup_labels')
    if not isinstance(catalogs, dict):
        raise _UnsupportedMetadata('unsupported_reference_catalog')
    meta = {}
    for field, header in LOOKUP_HEADERS.items():
        code = row[field]
        labels = catalogs.get(field)
        if not isinstance(code, str) or not isinstance(labels, dict) or code not in labels or not isinstance(labels[code], str):
            raise _UnsupportedMetadata('unsupported_reference_code')
        meta[header] = _display_text(labels[code])
    for field, header in TEXT_HEADERS.items():
        meta[header] = _display_text(row[field])
    for field, headers in DATE_HEADERS.items():
        value = _display_date(row[field], context)
        for header in headers:
            meta[header] = value
    meta['Tanggal Resi Pos'] = (_display_date(row['DateOfReceipt'], context)
                               if row['ChannelCode'] in ('PAPER_AT_COUNTER', 'PAPER_VIA_MAIL') else '')
    return meta


def _validate_page_request(request):
    """Reject a page request whose own shape cannot be trusted.

    The browser path validates the full binding before it reaches this reader.
    The direct-pagination pilot only observes the request, so the fields this
    reader indexes must be checked here rather than assumed.
    """
    if not isinstance(request, dict):
        raise JsonSafetyError('Page request is not an object')
    if type(request.get('First')) is not int or request['First'] < 0:
        raise JsonSafetyError('Invalid page request First')
    if type(request.get('Rows')) is not int or request['Rows'] <= 0:
        raise JsonSafetyError('Invalid page request Rows')
    filters = request.get('Filters')
    if not isinstance(filters, list) or any(not isinstance(item, dict) for item in filters):
        raise JsonSafetyError('Invalid page request Filters')


def read_inventory_page(body, request, taxpayer_id):
    """Read the strict submitted envelope for a request validated here."""
    _validate_page_request(request)
    if not isinstance(body, bytes):
        raise JsonSafetyError('Original list response bytes are required')
    try:
        data = json.loads(body, object_pairs_hook=_object_pairs, parse_constant=_reject_constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise JsonSafetyError('List response is not valid source JSON') from exc
    if not isinstance(data, dict) or data.get('IsSuccessful') is not True:
        raise JsonSafetyError('List response lacks explicit success status')
    payload = data.get('Payload')
    if not isinstance(payload, dict) or type(payload.get('TotalRecords')) is not int or payload['TotalRecords'] < 0:
        raise JsonSafetyError('Invalid declared TotalRecords count')
    total = payload['TotalRecords']
    rows = payload.get('Data')
    if rows is None and total == 0:
        rows = []
    if not isinstance(rows, list):
        raise JsonSafetyError('Data rows contradict declared total count')
    first = request['First']
    if first > total or len(rows) != min(request['Rows'], total - first):
        raise JsonSafetyError('Data row count contradicts request page or declared total')
    identifiers = validate_inventory_rows(rows, taxpayer_id)
    unsupported_filter = False
    for row in rows:
        if row.get(TAXPAYER_AGGREGATE_FIELD) != taxpayer_id:
            raise JsonSafetyError('Missing or foreign taxpayer identity in submitted record')
        if 'ReturnSheetStatusCode' in row and row['ReturnSheetStatusCode'] != 'SUBMITTED':
            raise JsonSafetyError('Record status contradicts submitted source')
        for condition in request['Filters']:
            year = _period_contains_year(condition)
            if year is not None:
                period = row.get('TaxPeriodCode')
                if not isinstance(period, str) or year not in period:
                    raise JsonSafetyError('Record period/filter contradicts request scope')
                continue
            values = _period_union_values(condition)
            if values is not None:
                if row.get('TaxPeriodCode') not in values:
                    raise JsonSafetyError('Record period/filter contradicts request scope')
                continue
            if not isinstance(condition, dict) or condition.get('MatchMode') != 'equals':
                unsupported_filter = True
                continue
            field = condition.get('PropertyName')
            if field not in row:
                unsupported_filter = True
            elif row[field] != condition.get('Value'):
                raise JsonSafetyError('Record period/filter contradicts request scope')
    return total, rows, identifiers, unsupported_filter


def adapt_inventory_page(body: bytes, context: dict) -> dict:
    """Adapt one original submitted-list response using its owned request context.

    Return page eligibility and literal display/source metadata without changing
    source bytes or identifiers. Unsupported layouts require whole-page DOM
    fallback. JsonSafetyError rejects request, identity, snapshot or known caption
    contradictions; native eligibility does not certify inventory completeness."""
    request = validate_inventory_binding(context)
    total, rows, identifiers, unsupported_filter = read_inventory_page(body, request, context['taxpayer_id'])
    if unsupported_filter:
        return {'eligible': False, 'reason': 'unsupported_request_filter', 'total': total, 'rows': []}
    rendered = []
    digest = hashlib.sha256(body).hexdigest()
    try:
        for row, identifier in zip(rows, identifiers):
            meta = _render_row(row, context)
            fields = REQUIRED_FIELDS | {'RecordId', 'AggregateIdentifier', TAXPAYER_AGGREGATE_FIELD}
            rendered.append({
                'record_id': identifier, 'meta': meta,
                'source_fields': {field: row[field] for field in fields if field in row},
                'source_identity': {
                    'record_id': identifier, 'aggregate_id': row.get('AggregateIdentifier'),
                    'taxpayer_id': context['taxpayer_id'], 'source_url': context['source_url'],
                    'source_status': context['source_status'], 'page': context['page'],
                    'sequence': context['sequence'], 'body_sha256': digest,
                },
            })
    except _UnsupportedMetadata as exc:
        # Skema tampilan yang belum didukung menggugurkan seluruh halaman JSON;
        # konflik identitas, filter, dan jumlah di atas tetap menjadi galat.
        return {'eligible': False, 'reason': str(exc), 'total': total, 'rows': []}
    return {'eligible': True, 'reason': 'verified_submitted_metadata', 'total': total, 'rows': rendered}


# Kept separate from inventory and capture: this API has no I/O or mode switch.
_CIT_CONTROLS = frozenset({'TaxType', 'IsDraft', 'TaxPeriodCode',
                           'ReturnSheetRecordIdentifier', 'ReturnSheetAggregateIdentifier'})
# 525 rebuild additions proven inert as explicit nulls (live 2026-11-09);
# any non-null value for these names still refuses.
_CIT_NULL_OMISSIONS = frozenset({'CalculationAfterTaxIncome5Years',
    'CalculationLetterOfTheIncomeTax', 'ConsolidatedFinancialStatement',
    'CopyOfIncomeTaxReturn', 'CorporateType',
    'FinancialStatementControlledForeignCompany', 'FinancialStatementXlsx',
    'L12AFormData', 'L12BNotificationReinvestmentNetIncome',
    'L13AListOfTaxFacilityInInvestment', 'L13BListOfAdditionalGrossIncomeDeduction',
    'L13CListOfTaxFacilityOfCorporateIncomeTaxReduction',
    'L14UtilizationOfRemainingExcess', 'L1aFormData', 'L1cFormData', 'L1eFormData',
    'L1fFormData', 'L1gFormData', 'L1hFormData', 'L1iFormData', 'L1jFormData',
    'L1kFormData', 'L1lFormData', 'ListOfGrossTurnover', 'MonthlyReport',
    'PeriodCode', 'ProofOfIncomeTax', 'ProofOfReinvestment', 'ProofOfZakat',
    'ReportOfShareholders', 'WithholdingSlip'})
# New data-bearing top-level keys, validated as source evidence when present
# (doc metadata never proves PDF custody; IDs/provenance are bound, not logged).
_CIT_METADATA_KEYS = frozenset({'ActualMonths', 'AuditOpinion', 'FinancialStatement',
    'OtherDocuments', 'PrefillFromId', 'ElectronicReceiptSubmission', 'FacilityRegisters'})
# Data-conditional form roots. The SPA omits the tab and serializes the root
# as an explicit null when the return carries no data for the form, so a null
# root with no observed path is inert. A data-bearing root still requires its
# observed path (fail-closed).
_CIT_DATA_CONDITIONAL_ROOTS = frozenset({
    'L1bFormData', 'CalculationFacilitiesIncomeTaxRateReduction',
    'ListOfIncomeSubjectToFinalTaxAndNonTaxableObject',
    'CalculationOfFiscalLossCompensation', 'DeclarationTransactionRelatedParties',
    'L10bFormData', 'L10cFormData', 'L10dFormData', 'L11AFormData', 'L11CFormData'})
CORPORATE_L4_GRID_URL = ORIGIN + '/returnsheet/api/loadcit/l4-table-a-grid'
CORPORATE_L4_FOOTER_URL = CORPORATE_L4_GRID_URL + '/footer'
_CIT_HEADERS = ['JSON path', 'JSON type', 'Source value']


def has_audit_dump_tables(sections, *, provenance=None):
    """True when a captured section is nothing but the generic payload dump.

    The dump is evidence for an unmapped payload root, not a form projection:
    no reviewed worksheet can bind it. A section that already carries reviewed
    ``fields`` has been projected, so its dump stays custody evidence only.
    """
    for section in sections or ():
        # Six recap fields do not cover twelve data-bearing grid inventories.
        # Preserve whole-record DOM fallback, even with reviewed scalar fields.
        if section.get('unprojected_grids'):
            return True
        if section.get('name') == 'L10-B':
            from coretax_corporate_projection_l10b import l10b_nondisplay_covered
            if not l10b_nondisplay_covered(section, provenance):
                return True
            continue
        if section.get('fields'):
            continue
        for table in section.get('tables') or ():
            if list(table.get('headers') or ()) == _CIT_HEADERS:
                return True
    return False


_CIT_INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


class _CorporateNumber(str):
    """Private parse marker; convert to plain lexical text at the DTO boundary."""


def _corporate_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=_object_pairs, parse_constant=_reject_constant,
                          parse_int=_CorporateNumber, parse_float=_CorporateNumber)
    except (ValueError, UnicodeError, RecursionError):
        # Parser excerpts and chained exceptions can contain private source text.
        raise JsonSafetyError('Corporate source JSON cannot be safely decoded') from None


def _corporate_embedded_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=_object_pairs, parse_constant=_reject_constant,
                          parse_int=_CorporateNumber, parse_float=_CorporateNumber)
    except json.JSONDecodeError:
        raise PlainTextNotJson from None
    except (ValueError, UnicodeError, RecursionError):
        raise JsonSafetyError('Corporate source JSON cannot be safely decoded') from None


_ENCODED_FORM_FIELDS = ('CurrentFormData', 'PreviousFormData', 'LastSubmittedFormData')


def _corporate_validate_encoded_forms(envelope):
    payload = envelope.get('Payload') if isinstance(envelope, dict) else None
    if not isinstance(payload, dict):
        return
    for field in _ENCODED_FORM_FIELDS:
        value = payload.get(field)
        if value is None or type(value) is not str:
            continue
        text = value.lstrip()
        if not text.startswith(('{', '[', '"')):
            continue
        try:
            _corporate_json(text)
        except JsonSafetyError:
            raise JsonSafetyError('Corporate form encoding is invalid') from None


def _corporate_secret_key(value):
    return secret_key(value)


def _corporate_privacy(value, depth=0):
    if contains_secret(value, _corporate_embedded_json):
        raise JsonSafetyError('Corporate source contains prohibited secret metadata')


def _corporate_url(value):
    from urllib.parse import parse_qsl, unquote
    if not _trusted_origin(value):
        return False
    parsed = urlparse(value)
    if parsed.fragment or SECRET_TEXT.search(unquote(value)):
        return False
    for key, item in parse_qsl(parsed.query, keep_blank_values=True):
        if _corporate_secret_key(unquote(key)):
            return False
        _corporate_privacy(item)
    return True


def _corporate_request_key(value, depth=0):
    """Do not let Python's True == 1 turn a different request into a binding."""
    if depth > 64:
        raise JsonSafetyError('Observed request nesting exceeds its budget')
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise JsonSafetyError('Observed request keys are not literal strings')
        return ('object', tuple((key, _corporate_request_key(value[key], depth + 1))
                                for key in sorted(value)))
    if isinstance(value, list):
        return ('array', tuple(_corporate_request_key(item, depth + 1) for item in value))
    if value is None or type(value) in (str, bool, int):
        return (type(value).__name__, value)
    if type(value) is float:
        import math
        if math.isfinite(value):
            return ('float', repr(value))
    raise JsonSafetyError('Observed request has an unsupported scalar type')


def _corporate_literal(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _corporate_selected(record, scope):
    if (not isinstance(scope, (list, tuple)) or len(scope) != 3
            or not isinstance(scope[0], str) or not re.fullmatch(r'[0-9]{16}', scope[0])
            or type(scope[1]) is not int or not 1900 <= scope[1] <= 2100
            or scope[2] not in ('period', 'submission')):
        raise JsonSafetyError('Invalid corporate scope; values are not normalized')
    if not isinstance(record, dict) or not _corporate_literal(record.get('record_id')):
        raise JsonSafetyError('Missing literal selected corporate record identity')
    identifier = record['record_id']
    if '/' in identifier or '\\' in identifier:
        raise JsonSafetyError('Invalid literal selected record identity')
    if 'scope' in record and _corporate_request_key(record['scope']) != _corporate_request_key(list(scope)):
        raise JsonSafetyError('Selected record contradicts corporate scope')
    source = record.get('list_url')
    if not _corporate_url(source):
        raise JsonSafetyError('Selected corporate source is not authorized')
    match = re.fullmatch(r'/returnsheets/id-ID/[^/]*returnsheets/([^/]+)/?', urlparse(source).path)
    if not match:
        raise JsonSafetyError('Selected corporate taxpayer source is unverified')
    fields, identity = record.get('source_fields', {}), record.get('source_identity', {})
    if not isinstance(fields, dict) or not isinstance(identity, dict):
        raise JsonSafetyError('Selected native identity metadata is invalid')
    bound = {}
    for canonical, native in [('record_id', 'RecordId'), ('aggregate_id', 'AggregateIdentifier'),
                              ('taxpayer_id', TAXPAYER_AGGREGATE_FIELD)]:
        values = [v for v in (identity.get(canonical), fields.get(native)) if v is not None]
        if any(not _corporate_literal(v) for v in values) or len(set(values)) > 1:
            raise JsonSafetyError('Selected canonical and native identities contradict')
        bound[canonical] = values[0] if values else None
    if bound['record_id'] is not None and bound['record_id'] != identifier:
        raise JsonSafetyError('Selected native record identity contradicts selection')
    if bound['taxpayer_id'] is not None and bound['taxpayer_id'] != match.group(1):
        raise JsonSafetyError('Selected native taxpayer contradicts source URL')
    if identity.get('source_url', source) != source:
        raise JsonSafetyError('Selected native source URL contradicts selection')
    bound.update(record_id=identifier, frame_taxpayer=match.group(1), native_fields=fields, source_url=source)
    return bound


def _corporate_bindings(observed_forms):
    if not isinstance(observed_forms, list):
        raise JsonSafetyError('Observed corporate forms must be explicit caller bindings')
    sections, paths, requests, grids, responses, dependencies = [], [], {}, [], [], []
    primary = None
    names = set()
    for form in observed_forms:
        if not isinstance(form, dict) or not _corporate_literal(form.get('name')) or form['name'] in names:
            raise JsonSafetyError('Observed form names are missing or ambiguous')
        names.add(form['name'])
        if 'original_custody' in form:
            from coretax_corporate_l10d import validate_binding
            validate_binding(form)
        section = {'name': form['name'], 'fields': [], 'tables': [], 'text': ''}
        if 'disabled' in form:
            if form['disabled'] is not True:
                raise JsonSafetyError('Observed source disabled marker is invalid')
            # A disabled binding is a path-only declaration (one-token root,
            # no request/projection surface) — anything else contradicts it
            # and would smuggle uninspected evidence past DOM-proof custody.
            declared_paths = form.get('paths')
            if (not isinstance(declared_paths, list) or len(declared_paths) != 1
                    or not isinstance(declared_paths[0], list)
                    or len(declared_paths[0]) != 1
                    or 'primary' in form or 'projection' in form or 'raw_negative_projection' in form
                    or form.get('grids') or form.get('responses')
                    or form.get('dependencies')):
                raise JsonSafetyError('Observed source disabled binding is contradictory')
            section['disabled'] = True
        if 'raw_negative_projection' in form:
            offer = form['raw_negative_projection']
            if (form['name'] != 'L7' or form.get('paths') != [['CalculationOfFiscalLossCompensation']]
                    or not isinstance(form.get('projection'), dict) or 'primary' in form
                    or any(form.get(key) for key in ('grids', 'responses', 'dependencies'))
                    or not isinstance(offer, dict)
                    or set(offer) != {'kind', 'builds', 'route', 'locale', 'timezone', 'visibility_binding', 'tables'}
                    or any(type(offer[key]) is not str for key in ('kind', 'route', 'locale', 'timezone', 'visibility_binding'))
                    or not isinstance(offer['builds'], dict)
                    or any(type(key) is not str or value is not None and type(value) is not str
                           for key, value in offer['builds'].items())
                    or not isinstance(offer['tables'], list) or len(offer['tables']) != 1):
                raise JsonSafetyError('Observed L7 negative capability is malformed or misplaced')
            table = offer['tables'][0]
            if (not isinstance(table, dict) or set(table) != {'component', 'headers', 'footer_spans', 'owner_chain'}
                    or type(table['component']) is not str
                    or any(not isinstance(table[key], list) for key in ('headers', 'footer_spans', 'owner_chain'))
                    or any(type(item) is not str for key in ('headers', 'owner_chain') for item in table[key])
                    or any(not isinstance(row, list) or any(type(n) is not int for n in row)
                           for row in table['footer_spans'])):
                raise JsonSafetyError('Observed L7 negative table capability is malformed')
        sections.append(section)
        if 'primary' in form:
            binding = form['primary']
            if (primary is not None or not isinstance(binding, dict)
                    or not _corporate_url(binding.get('endpoint'))
                    or not urlparse(binding['endpoint']).path.startswith('/returnsheet/api/')
                    or 'request_json' not in binding
                    or binding['request_json'] is not None and not isinstance(binding['request_json'], dict)):
                raise JsonSafetyError('Observed primary source binding is invalid or ambiguous')
            _corporate_privacy(binding['request_json'])
            primary = (binding['endpoint'], _corporate_request_key(binding['request_json']))
        declared = form.get('paths', [])
        if not isinstance(declared, list):
            raise JsonSafetyError('Observed source paths are invalid')
        for path in declared:
            if (not isinstance(path, list) or not path or len(path) > 64
                    or any(not _corporate_literal(token) for token in path)
                    or path[0] in _CIT_CONTROLS):
                raise JsonSafetyError('Observed source path tokens are invalid')
            key = tuple(path)
            if any(key[:len(old)] == old or old[:len(key)] == key for old, _ in paths):
                raise JsonSafetyError('Observed source paths overlap or repeat')
            paths.append((key, section))
        for kind in ('grids', 'responses', 'dependencies'):
            declared = form.get(kind, [])
            if not isinstance(declared, list):
                raise JsonSafetyError('Observed source request bindings are invalid')
            for binding in declared:
                if not isinstance(binding, dict) or not _corporate_url(binding.get('endpoint')):
                    raise JsonSafetyError('Observed source endpoint is not authorized')
                endpoint = binding['endpoint']
                if not urlparse(endpoint).path.startswith('/returnsheet/api/'):
                    raise JsonSafetyError('Observed source endpoint is not a detail API')
                state = {'kind': kind, 'section': section, 'endpoint': endpoint, 'seen': {}, 'expected': []}
                if kind != 'dependencies':
                    if not _corporate_literal(binding.get('name')):
                        raise JsonSafetyError('Observed source table name is missing')
                    state['name'] = binding['name']
                if kind == 'grids':
                    declarations = binding.get('pages')
                elif kind == 'responses':
                    values = binding.get('requests')
                    declarations = [{'request_json': req} for req in values] if isinstance(values, list) else None
                else:
                    declarations = [{'request_json': binding.get('request_json')}]
                if not isinstance(declarations, list) or not declarations:
                    raise JsonSafetyError('Observed source requests are missing')
                for declaration in declarations:
                    if not isinstance(declaration, dict):
                        raise JsonSafetyError('Observed page declaration is invalid')
                    request = declaration.get('request_json')
                    if not isinstance(request, dict) or not request:
                        raise JsonSafetyError('Observed request dictionaries must be nonempty')
                    _corporate_privacy(request)
                    if len(json.dumps(request, ensure_ascii=False).encode('utf-8')) > 65536:
                        raise JsonSafetyError('Observed request metadata exceeds its budget')
                    key = (endpoint, _corporate_request_key(request))
                    if key in requests:
                        raise JsonSafetyError('Observed request binding is ambiguous')
                    offset = declaration.get('offset', 0)
                    if type(offset) is not int or offset < 0:
                        raise JsonSafetyError('Observed source page offset is invalid')
                    requests[key] = (state, offset)
                    state['expected'].append(key)
                if kind == 'grids':
                    grids.append(state)
                elif kind == 'responses':
                    responses.append(state)
                else:
                    dependencies.append(state)
    if primary in requests:
        raise JsonSafetyError('Primary and auxiliary source bindings overlap')
    return sections, paths, requests, grids, responses, dependencies, primary


def _check_corporate_route(frame, selected):
    """Known submitted route identities remain fatal before any fallback gate."""
    match = re.fullmatch(r'/returnsheets/id-ID/corporate-income-tax-return/([^/]+)/([^/]+)/([^/]+)/([^/]+)/?',
                         urlparse(frame).path)
    if match:
        expected = (selected['frame_taxpayer'], selected['record_id'],
                    selected['native_fields'].get('TaxTypeCode'), selected['aggregate_id'])
        if any(value is not None and actual != value for actual, value in zip(match.groups(), expected)):
            raise JsonSafetyError('Corporate route identity contradicts selected source')


def _corporate_packet(item, selected, scope, attempt, sequences, *, allow_pph21_reference=False,
                      allow_unifikasi_reference=False, allow_corporate_reference=False):
    if not isinstance(item, dict) or not isinstance(item.get('body'), bytes) or not isinstance(item.get('context'), dict):
        raise JsonSafetyError('Original corporate body bytes and captured descriptor are required')
    raw, ctx = item['body'], item['context']
    _corporate_privacy(ctx)
    if (type(ctx.get('bytes')) is not int or ctx['bytes'] != len(raw)
            or len(raw) > 32 * 1024 * 1024 or ctx.get('sha256') != hashlib.sha256(raw).hexdigest()):
        raise JsonSafetyError('Captured corporate byte custody contradicts original source')
    if (ctx.get('record_id') != selected['record_id']
            or _corporate_request_key(ctx.get('scope')) != _corporate_request_key(list(scope))):
        raise JsonSafetyError('Captured corporate record or scope contradicts selection')
    current = ctx.get('attempt')
    if not isinstance(current, str) or not re.fullmatch(r'[a-f0-9]{32}', current) or attempt is not None and attempt != current:
        raise JsonSafetyError('Captured corporate attempts are missing or mixed')
    clock = _capture_clock_interval(ctx['clock_interval'], current) if 'clock_interval' in ctx else None
    sequence = ctx.get('sequence')
    if type(sequence) is not int or sequence < 1 or sequence in sequences:
        raise JsonSafetyError('Captured corporate event sequence is invalid or duplicated')
    sequences.add(sequence)
    endpoint, frame = ctx.get('url'), ctx.get('frame_url')
    if not _corporate_url(endpoint):
        raise JsonSafetyError('Captured corporate endpoint or method is unsafe')
    reference = (allow_pph21_reference is True and endpoint in PPH21_REFERENCE_URLS
                 and ctx.get('method') == 'GET' and ctx.get('request_json') is None
                 and selected['native_fields'].get('TaxTypeCode') == 'ICT_WIT'
                 and selected['native_fields'].get('ReturnSheetTypeCode') == 'ICT_WITR')
    reference = reference or (allow_unifikasi_reference is True and endpoint == UNIFIKASI_REFERENCE_URL
                 and ctx.get('method') == 'GET' and ctx.get('request_json') is None
                 and selected['native_fields'].get('TaxTypeCode') == 'ICT_WT'
                 and selected['native_fields'].get('ReturnSheetTypeCode') == 'ICT_WTR')
    reference = reference or (allow_corporate_reference is True and endpoint in CORPORATE_REFERENCE_REQUESTS
                 and ctx.get('method') == 'GET' and ctx.get('request_json') is None
                 and (endpoint not in ({url for kind, url in CORPORATE_L10_REFERENCE_URLS.items()
                                      if kind != 'COUNTRY_CODE'} | set(CORPORATE_L4_REFERENCE_URLS.values())
                                      | {url for kind, url in CORPORATE_L2_REFERENCE_URLS.items()
                                         if kind != 'COUNTRY_CODE'}
                                      | set(CORPORATE_L9_REFERENCE_URLS.values())
                                      | set(CORPORATE_INDUK_REFERENCE_URLS.values()))
                      or 'request_json' in ctx)
                 and selected['native_fields'].get('TaxTypeCode') == 'ICT_RCIT'
                 and selected['native_fields'].get('ReturnSheetTypeCode') == 'ICT_RCITR')
    ordinary = (urlparse(endpoint).path.startswith('/returnsheet/api/')
                and not urlparse(endpoint).path.casefold().startswith('/returnsheet/api/returnsheets')
                and ctx.get('method') == 'POST')
    if not (ordinary or reference):
        raise JsonSafetyError('Captured corporate endpoint or method is unsafe')
    if endpoint in (CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL, *CORPORATE_L11A_GRID_URLS):
        request = ctx.get('request_json')
        if isinstance(request, dict) and 'ReturnSheetRecordId' in request:
            value = request['ReturnSheetRecordId']
            if type(value) is not str or value != selected['record_id']:
                raise JsonSafetyError('Known corporate request contradicts selected return')
    if not _corporate_url(frame) or not urlparse(frame).path.startswith('/returnsheets/'):
        raise JsonSafetyError('Captured corporate frame is unauthorized')
    parts = urlparse(frame).path.split('/')
    if selected['record_id'] not in parts or selected['frame_taxpayer'] not in parts:
        raise JsonSafetyError('Captured corporate frame ownership contradicts selection')
    _check_corporate_route(frame, selected)
    lifetime = None
    if 'component_lifetime' in ctx:
        if (selected['native_fields'].get('TaxTypeCode') != 'ICT_RCIT'
                or selected['native_fields'].get('ReturnSheetTypeCode') != 'ICT_RCITR'):
            raise JsonSafetyError('Captured component lifetime has an unsupported owner')
        lifetime = _capture_component_lifetime(ctx['component_lifetime'], attempt=current,
            record_id=selected['record_id'], source_url=selected['source_url'], detail_url=frame)
    providers = None
    if 'corporate_reference_providers' in ctx:
        if lifetime is None or clock is None:
            raise JsonSafetyError('Corporate reference providers lack original lifetime or clock')
        providers = _capture_corporate_reference_providers(ctx['corporate_reference_providers'],
            attempt=current, record_id=selected['record_id'],
            source_url=selected['source_url'], detail_url=frame)
    l7_lifetime = None
    if 'corporate_l7_lifetime' in ctx:
        if lifetime is None:
            raise JsonSafetyError('Captured L7 history lacks its component lifetime')
        l7_lifetime = _capture_l7_lifetime(ctx['corporate_l7_lifetime'], attempt=current,
            record_id=selected['record_id'], source_url=selected['source_url'], detail_url=frame)
    l10c_lifetime = None
    if 'corporate_l10c_lifetime' in ctx:
        if lifetime is None:
            raise JsonSafetyError('Captured L10-C history lacks its component lifetime')
        l10c_lifetime = _capture_l10c_lifetime(ctx['corporate_l10c_lifetime'], attempt=current,
            record_id=selected['record_id'], source_url=selected['source_url'], detail_url=frame)
    l8_lifetime = None
    if 'corporate_l8_lifetime' in ctx:
        if lifetime is None:
            raise JsonSafetyError('Captured L8 history lacks its component lifetime')
        l8_lifetime = _capture_l8_lifetime(ctx['corporate_l8_lifetime'], attempt=current,
            record_id=selected['record_id'], source_url=selected['source_url'], detail_url=frame)
    l10b_lifetime = None
    if 'corporate_l10b_lifetime' in ctx:
        if lifetime is None:
            raise JsonSafetyError('Captured L10-B history lacks its component lifetime')
        l10b_lifetime = _capture_l10b_lifetime(ctx['corporate_l10b_lifetime'], attempt=current,
            record_id=selected['record_id'], source_url=selected['source_url'], detail_url=frame)
    l10d_lifetime = None
    if 'corporate_l10d_lifetime' in ctx:
        from coretax_corporate_l10d import validate_lifetime
        l10d_lifetime = validate_lifetime(ctx['corporate_l10d_lifetime'], lifetime)
    status = ctx.get('status')
    if type(status) is not int or not 100 <= status <= 599 or status in (401, 403):
        raise JsonSafetyError('Captured corporate HTTP authorization is unsafe')
    envelope = _corporate_json(raw)
    _corporate_privacy(envelope)
    _corporate_validate_encoded_forms(envelope)
    if reference and isinstance(envelope, dict):
        _reference_locale(envelope.get('Payload'))
    if (urlparse(endpoint).path == '/returnsheet/api/prefillreturnsheet/corporate-income'
            and isinstance(envelope, dict) and isinstance(envelope.get('Payload'), dict)):
        status_source = selected['native_fields'].get('ReturnSheetStatusCode')
        payload = envelope['Payload']
        if (status_source is not None and 'ReturnSheetStatusCode' in payload
                and (type(payload['ReturnSheetStatusCode']) is not str
                     or payload['ReturnSheetStatusCode'] != status_source)):
            raise JsonSafetyError('Corporate response status contradicts selected source')
    # Only bounded metadata is retained, never the collector packet/raw payload.
    event = {key: ctx[key] for key in ('relative_path', 'bytes', 'sha256', 'url', 'method', 'status',
                                     'frame_url', 'sequence', 'attempt', 'record_id', 'identity_validated') if key in ctx}
    event['scope'] = list(scope)
    if clock is not None:
        event['clock_interval'] = clock
    if lifetime is not None:
        event['component_lifetime'] = lifetime
    if providers is not None:
        event['corporate_reference_providers'] = providers
    if l7_lifetime is not None:
        event['corporate_l7_lifetime'] = l7_lifetime
    if l8_lifetime is not None:
        event['corporate_l8_lifetime'] = l8_lifetime
    if l10b_lifetime is not None:
        event['corporate_l10b_lifetime'] = l10b_lifetime
    if l10c_lifetime is not None:
        event['corporate_l10c_lifetime'] = l10c_lifetime
    if l10d_lifetime is not None:
        event['corporate_l10d_lifetime'] = l10d_lifetime
    if ctx.get('request_json') is not None:
        _corporate_request_key(ctx['request_json'])
        event['request_json'] = json.loads(json.dumps(ctx['request_json'], ensure_ascii=False))
    return envelope, ctx, current, event


def _corporate_pointer(tokens):
    return '/' + '/'.join(str(token).replace('~', '~0').replace('/', '~1') for token in tokens)


def _corporate_rows(value, tokens, rows, depth=0):
    if depth > 64:
        raise JsonSafetyError('Corporate source hierarchy exceeds its budget')
    if isinstance(value, dict) and value:
        for key, item in value.items():
            _corporate_rows(item, (*tokens, key), rows, depth + 1)
        return
    if isinstance(value, list) and value:
        for index, item in enumerate(value):
            _corporate_rows(item, (*tokens, index), rows, depth + 1)
        return
    if isinstance(value, _CorporateNumber):
        kind, scalar = 'number', str(value)
    elif isinstance(value, str):
        kind, scalar = 'string', value
    elif type(value) is bool:
        kind, scalar = 'boolean', value
    elif value is None:
        kind, scalar = 'null', None
    elif isinstance(value, list):
        kind, scalar = 'array', '[]'
    elif isinstance(value, dict):
        kind, scalar = 'object', '{}'
    else:
        raise JsonSafetyError('Corporate decoded source scalar is unsupported')
    pointer = _corporate_pointer(tokens)
    for text in (pointer, scalar):
        if isinstance(text, str) and (len(text) > 32767 or _CIT_INVALID_XML.search(text)):
            raise _UnsupportedMetadata('unexportable_corporate_source_text')
    rows.append([pointer, kind, scalar])


def _corporate_table(name, rows):
    return {'name': name, 'headers': list(_CIT_HEADERS), 'rows': rows, 'complete': True}


def _corporate_integer(value):
    if isinstance(value, _CorporateNumber) and re.fullmatch(r'0|[1-9][0-9]*', value):
        try:
            return int(value)
        except ValueError:
            pass
    raise JsonSafetyError('Native corporate count or year is not a nonnegative JSON integer')


def _envelope_declared_total(envelope):
    """Read one valid declared TotalRecords even from an unsupported envelope."""
    payload = envelope.get('Payload') if isinstance(envelope, dict) else None
    if not isinstance(payload, dict) or 'TotalRecords' not in payload:
        return None
    try:
        return _corporate_integer(payload['TotalRecords'])
    except JsonSafetyError:
        return None


def _paginator_total(text):
    """Parse a localized paginator total such as 'of 1.234' or 'dari 1,234'."""
    if not isinstance(text, str):
        return None
    match = re.search(r'(?:of|dari)\s+([0-9]+(?:[.,][0-9]{3})*)(?![0-9.,])', text, re.I)
    if match is None:
        return None
    return int(re.sub(r'[^0-9]', '', match[1]))


def _empty_absent_l4_payload(payload):
    """True for the empty grid/footer an absent (data-conditional) L4 fetches."""
    if not isinstance(payload, dict):
        return False
    if 'TotalRecords' in payload:
        return (isinstance(payload.get('TotalRecords'), _CorporateNumber)
                and str(payload['TotalRecords']) == '0' and not payload.get('Data'))
    keys = {'TaxBase', 'IncomeTax', 'TaxBaseUsd', 'IncomeTaxUsd'}
    return set(payload) == keys and all(
        value is None or (isinstance(value, _CorporateNumber) and str(value) == '0')
        for value in payload.values())


def _corporate_expected_year(period, literal_period, scope):
    if isinstance(period, str) and re.search(r'[0-9]{4}$', period):
        return int(period[-4:])
    if literal_period is not None:
        return int(literal_period[4:])
    if scope[2] == 'period':
        return scope[1]
    return None


def _corporate_primary_outer(payload, record, selected, scope):
    fields = selected['native_fields']
    if 'TIN' in payload and (type(payload['TIN']) is not str or payload['TIN'] != scope[0]):
        raise JsonSafetyError('Outer corporate taxpayer number contradicts selected scope')
    period = fields.get('TaxPeriodCode')
    meta = record.get('meta', {})
    label = meta.get('Masa Pajak')
    literal_period = label if isinstance(label, str) and re.fullmatch(r'[0-9]{8}', label) else None
    if literal_period is not None:
        first, last = int(literal_period[:2]), int(literal_period[2:4])
        if not 1 <= first <= last <= 12:
            raise JsonSafetyError('Selected corporate literal period month bounds are invalid')
        if period is not None and period != literal_period:
            raise JsonSafetyError('Selected corporate literal period contradicts native code')
        if scope[2] == 'period' and int(literal_period[4:]) != scope[1]:
            raise JsonSafetyError('Selected corporate literal period contradicts scope year')
    expected_year = _corporate_expected_year(period, literal_period, scope)
    if 'PeriodYear' in payload:
        outer_year = _corporate_integer(payload['PeriodYear'])
        if expected_year is not None and outer_year != expected_year:
            raise JsonSafetyError('Outer corporate year contradicts selected native period')
    return literal_period, expected_year, period, meta


def _corporate_primary_current(payload, selected, literal_period):
    raw = payload.get('CurrentFormData')
    if not isinstance(raw, str):
        raise _UnsupportedMetadata('unsupported_current_form_encoding')
    root = _corporate_json(raw)
    if not isinstance(root, dict):
        raise _UnsupportedMetadata('missing_corporate_current_source')
    # This comparison rejects contradictions; it cannot replace absent native
    # listing fields in the eligibility checks below.
    if literal_period is not None and 'TaxPeriodCode' in root:
        if type(root['TaxPeriodCode']) is not str or root['TaxPeriodCode'] != literal_period:
            raise JsonSafetyError('Current corporate period contradicts selected literal period')
    fields = selected['native_fields']
    expected = {'ReturnSheetRecordIdentifier': selected['record_id'],
                'ReturnSheetAggregateIdentifier': selected['aggregate_id'],
                'TaxType': fields.get('TaxTypeCode'), 'TaxPeriodCode': fields.get('TaxPeriodCode')}
    missing_binding = False
    for key, value in expected.items():
        if _corporate_literal(value) and key in root:
            if type(root[key]) is not str or root[key] != value:
                raise JsonSafetyError('Current corporate form identity contradicts selected source')
        else:
            missing_binding = True
    return root, missing_binding


def _corporate_primary_validate_main(payload, root, meta, scope, expected_year):
    main = root.get('MainFormData')
    if not isinstance(main, dict):
        raise _UnsupportedMetadata('missing_corporate_main_source')
    # Validate every supplied identity before treating any missing field as
    # unsupported coverage. Missing Tin must not hide a contradictory TaxYear.
    if 'Tin' in main and (type(main['Tin']) is not str or main['Tin'] != scope[0]):
        raise JsonSafetyError('Current corporate taxpayer number contradicts selected scope')
    year = None
    if 'TaxYear' in main:
        year = _corporate_integer(main['TaxYear'])
        if not 1900 <= year <= 2100:
            raise JsonSafetyError('Current corporate tax year is outside the selected source contract')
        years = set(re.findall(r'(?<![0-9])(?:19|20|21)[0-9]{2}(?![0-9])', meta.get('Masa Pajak', '')))
        if ((expected_year is not None and year != expected_year)
                or (years and years != {str(year)})):
            raise JsonSafetyError('Current corporate year contradicts native inventory period')
        if scope[2] == 'period' and year != scope[1]:
            raise JsonSafetyError('Current corporate tax year contradicts selected period scope')
        if 'PeriodYear' in payload and _corporate_integer(payload['PeriodYear']) != year:
            raise JsonSafetyError('Outer corporate year contradicts current source form')
    return main, year


def _corporate_primary_require_identity(payload, root, main, year, meta, scope, period, missing_binding, provenance):
    if 'Tin' not in main:
        raise _UnsupportedMetadata('missing_corporate_taxpayer_number')
    if year is None:
        raise _UnsupportedMetadata('missing_native_corporate_tax_year')
    if not isinstance(period, str) or not re.search(r'[0-9]{4}$', period):
        raise _UnsupportedMetadata('unsupported_native_corporate_period')
    if scope[2] == 'submission':
        submitted = meta.get('Tanggal Submit SPT', '')
        if not isinstance(submitted, str) or not re.fullmatch(r'[0-9]{2}-[0-9]{2}-' + str(scope[1]), submitted):
            raise _UnsupportedMetadata('unverified_corporate_submission_year')
    if missing_binding:
        raise _UnsupportedMetadata('missing_native_corporate_identity_binding')
    if type(root.get('IsDraft')) is not bool or type(payload.get('IsDraft')) is not bool:
        raise _UnsupportedMetadata('unsupported_corporate_draft_observation')
    provenance['draft_flags'] = {'outer': payload['IsDraft'], 'inner': root['IsDraft']}


def _corporate_primary_controls(root, provenance):
    controls = []
    for key, value in root.items():
        if key in _CIT_CONTROLS:
            _corporate_rows(value, (key,), controls)
    provenance['controls'] = controls


def _corporate_primary_omissions(root, paths, provenance):
    # Reviewed metadata/omission handling for the rebuild's new top-level keys.
    # Null omissions are proven inert only as exact nulls; data keys below
    # validate type, range and relation before any value is recorded.
    omitted = []
    owned_l1a = any(path == ('L1aFormData',) and section.get('name') == 'L1-A' and not section.get('disabled') for path, section in paths)
    for key, value in list(root.items()):
        if key in _CIT_NULL_OMISSIONS and not (key == 'L1aFormData' and owned_l1a):
            if value is not None:
                raise _UnsupportedMetadata('unverified_corporate_null_omission_value')
            omitted.append(key)
    provenance['omitted_null_keys'] = sorted(omitted)
    return owned_l1a, omitted


def _corporate_primary_actual_months(root, payload, metadata, metadata_rows):
    if 'ActualMonths' not in root:
        return
    months = root['ActualMonths']
    if isinstance(months, bool) or not (isinstance(months, (_CorporateNumber, int))
            and str(months).isdigit() and 1 <= int(str(months)) <= 12):
        raise _UnsupportedMetadata('unverified_corporate_actual_months')
    start, end = payload.get('PeriodMonthStart'), payload.get('PeriodMonthEnd')
    if isinstance(start, bool) or isinstance(end, bool) or isinstance(start, dict) or isinstance(end, dict):
        raise _UnsupportedMetadata('unverified_corporate_actual_months')
    try:
        start, end = int(str(start)), int(str(end))
    except (ValueError, TypeError):
        raise _UnsupportedMetadata('unverified_corporate_actual_months') from None
    if not (1 <= start <= 12 and 1 <= end <= 12):
        raise _UnsupportedMetadata('unverified_corporate_actual_months')
    # Cross-year wraps are unsupported: the 525 fallback's odd 13-End+Start
    # rule is itself unreviewed, so fail closed instead of guessing.
    if start > end:
        raise _UnsupportedMetadata('unverified_corporate_actual_months')
    derived = end - start + 1
    if int(str(months)) != derived:
        raise _UnsupportedMetadata('unverified_corporate_actual_months')
    metadata['ActualMonths'] = int(str(months))
    _corporate_rows(months, ('ActualMonths',), metadata_rows)


def _corporate_primary_metadata_tokens(root, metadata, metadata_rows):
    if 'PrefillFromId' in root:
        prefill_id = root['PrefillFromId']
        if (not isinstance(prefill_id, str)
                or not re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
                                    r'[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', prefill_id)):
            raise _UnsupportedMetadata('unverified_corporate_prefill_identity')
        # Bounded hash proof; the raw identifier never reaches durable output.
        metadata['PrefillFromId'] = {
            'present': True, 'format': 'uuid',
            'sha256': hashlib.sha256(prefill_id.encode()).hexdigest()}
        _corporate_rows(prefill_id, ('PrefillFromId',), metadata_rows)
    if 'ElectronicReceiptSubmission' in root:
        receipt = root['ElectronicReceiptSubmission']
        # Explicit null is the live "no receipt yet" source value and is
        # admitted as an empty metadata cell; any non-null value must be a
        # strict boolean (no 0/1 or string coercions).
        if receipt is not None and type(receipt) is not bool:
            raise _UnsupportedMetadata('unverified_corporate_receipt_status')
        metadata['ElectronicReceiptSubmission'] = receipt
        _corporate_rows(receipt, ('ElectronicReceiptSubmission',), metadata_rows)


def _corporate_primary_disabled_paths(root, paths):
    # A declared disabled panel carries no DOM proof; its JSON root is bound
    # only when the source value is exactly null/missing (this also gives the
    # inert null evidence row a pointer). Any other value refuses closed,
    # so stored data can never enter through an uninspected panel.
    disabled_paths = [path for path, section in paths if section.get('disabled')]
    for path in disabled_paths:
        value = root
        for token in path:
            if not isinstance(value, dict) or token not in value:
                break
            value = value[token]
        else:
            if value is not None:
                raise _UnsupportedMetadata('unverified_corporate_disabled_panel')


def _corporate_primary_documents(root, metadata, metadata_rows):
    doc_keys = {'DocumentAggregateIdentifier', 'DocumentId', 'FileName', 'DocumentType', 'CreationDate'}
    for name in ('AuditOpinion', 'FinancialStatement', 'OtherDocuments'):
        if name not in root:
            continue
        value = root[name]
        if name == 'AuditOpinion' and value is None:
            # Submitted returns without an audit-opinion document retain an
            # explicit null as source evidence, not as a document or PDF.
            item_rows = []
            _corporate_rows(value, (name,), item_rows)
            metadata_rows.extend(item_rows)
            metadata[name] = {'count': 0, 'types': [], 'rows': item_rows}
            continue
        items = [value] if name == 'AuditOpinion' else value
        if not isinstance(items, list) or len(items) > 32:
            raise _UnsupportedMetadata('unverified_corporate_document_metadata')
        for item in items:
            # Exact str (JSON string), not the _CorporateNumber subclass that
            # marks JSON number tokens; numeric IDs are a different type.
            if (not isinstance(item, dict) or set(item) != doc_keys
                    or any(type(item[k]) is not str or not item[k] or len(item[k]) > 1024
                           for k in doc_keys)):
                raise _UnsupportedMetadata('unverified_corporate_document_metadata')
        # Non-PDF-custody source evidence: full leaves stay in provenance.
        item_rows = []
        for index, item in enumerate(items):
            _corporate_rows(item, (name, index), item_rows)
        metadata_rows.extend(item_rows)
        metadata[name] = {'count': len(items),
                          'types': sorted({item['DocumentType'] for item in items}),
                          'rows': item_rows}


def _corporate_primary_evidence(root, payload, paths, owned_l1a, metadata_rows, omitted):
    # Only the verified L1-A-only projection profile can omit explicit
    # null L1-D. Do not create an L1-D binding or swallow non-null data.
    main = root.get('MainFormData')
    inert_l1d = (owned_l1a and isinstance(main, dict) and main.get('BusinessClassification') == 'BC01'
                 and payload.get('BusinessClassification', 'BC01') == 'BC01'
                 and not any(path[:1] == ('L1dFormData',) for path, _ in paths))
    # Every leaf/empty container outside control roots needs exactly one path.
    evidence = []
    for key, value in root.items():
        if key == 'L1dFormData' and value is None and inert_l1d:
            continue  # No display section; original primary packet remains intact.
        if (key not in _CIT_CONTROLS and key not in _CIT_METADATA_KEYS
                and (key not in _CIT_NULL_OMISSIONS or key == 'L1aFormData' and owned_l1a)):
            # A null data-conditional form root with no observed path is inert:
            # the SPA omits the tab and serializes the root as an explicit
            # null. A data-bearing root still requires its observed path.
            if (value is None and key in _CIT_DATA_CONDITIONAL_ROOTS
                    and not any(path[:1] == [key] for path, _ in paths)):
                continue
            _corporate_rows(value, (key,), evidence)
    pointers = [_corporate_pointer(path) for path, _ in paths]
    if any(not any(row[0] == pointer or row[0].startswith(pointer + '/') for pointer in pointers)
           for row in evidence):
        raise _UnsupportedMetadata('unmapped_corporate_source_subtree')
    # Validated metadata/omission rows count as source evidence too.
    evidence.extend(metadata_rows)
    for key in omitted:
        _corporate_rows(None, (key,), evidence)
    return evidence


def _corporate_primary_tables(root, paths):
    for path, section in paths:
        # The backend omits the empty L10-A section; the frontend reads it
        # via ?. and the grid coverage below stands on its own.
        if tuple(path) == ('DeclarationTransactionRelatedParties',) and path[0] not in root:
            continue
        # A declared disabled panel is inert only when its root is absent;
        # a non-null value is refused above, a missing one is skipped here.
        # Emit no table for the inert null: there is no data to export under
        # a disabled/absent panel (mirrors the L10-A absent skip).
        if section.get('disabled'):
            continue
        value = root
        for token in path:
            if not isinstance(value, dict) or token not in value:
                raise _UnsupportedMetadata('missing_observed_corporate_source_path')
            value = value[token]
        rows = []
        _corporate_rows(value, path, rows)
        section['tables'].append(_corporate_table(_corporate_pointer(path), rows))


def _corporate_primary(payload, record, selected, scope, paths, provenance):
    literal_period, expected_year, period, meta = _corporate_primary_outer(payload, record, selected, scope)
    root, missing_binding = _corporate_primary_current(payload, selected, literal_period)
    main, year = _corporate_primary_validate_main(payload, root, meta, scope, expected_year)
    _corporate_primary_require_identity(payload, root, main, year, meta, scope, period, missing_binding, provenance)
    _corporate_primary_controls(root, provenance)
    owned_l1a, omitted = _corporate_primary_omissions(root, paths, provenance)
    metadata = {}
    metadata_rows = []
    _corporate_primary_actual_months(root, payload, metadata, metadata_rows)
    _corporate_primary_metadata_tokens(root, metadata, metadata_rows)
    _corporate_primary_disabled_paths(root, paths)
    _corporate_primary_documents(root, metadata, metadata_rows)
    provenance['corporate_metadata'] = metadata
    evidence = _corporate_primary_evidence(root, payload, paths, owned_l1a, metadata_rows, omitted)
    _corporate_primary_tables(root, paths)
    return len(root), len(evidence), root


def _corporate_grid_page(state, key, offset, payload, digest):
    if not isinstance(payload, dict) or 'TotalRecords' not in payload:
        raise _UnsupportedMetadata('unsupported_corporate_grid_payload')
    total = _corporate_integer(payload['TotalRecords'])
    if set(payload) != {'TotalRecords', 'Data', 'Index'}:
        raise _UnsupportedMetadata('unbound_corporate_grid_payload_fields')
    if 'total' in state and state['total'] != total:
        raise JsonSafetyError('Corporate grid declared counts disagree')
    state['total'] = total
    data = payload.get('Data')
    if data is None and total == 0:
        data = []
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise _UnsupportedMetadata('unsupported_corporate_grid_rows')
    if offset + len(data) > total:
        raise JsonSafetyError('Corporate page rows exceed declared total')
    if key in state['seen']:
        if state['seen'][key]['sha256'] != digest:
            raise JsonSafetyError('Repeated corporate source page changed within one attempt')
        return
    if payload.get('Index') is not None or 'Index' not in payload:
        raise _UnsupportedMetadata('unsupported_corporate_grid_index')
    rows = []
    for index, row in enumerate(data, offset):
        _corporate_rows(row, ('Payload', 'Data', index), rows)
    state['seen'][key] = {'offset': offset, 'count': len(data), 'rows': rows, 'sha256': digest}


def _corporate_catalog_fingerprint(value):
    """Lossless typed equality across admitted transports, without raw copies."""
    digest = hashlib.sha256()

    def add(item):
        if item is None:
            digest.update(b'n')
        elif type(item) is bool:
            digest.update(b't' if item else b'f')
        elif isinstance(item, str):
            raw = item.encode('utf-8', errors='surrogatepass')
            digest.update(b'#' if type(item) is _CorporateNumber else b's')
            digest.update(str(len(raw)).encode('ascii') + b':' + raw)
        elif isinstance(item, list):
            digest.update(b'[' + str(len(item)).encode('ascii') + b':')
            for child in item:
                add(child)
            digest.update(b']')
        elif isinstance(item, dict):
            digest.update(b'{' + str(len(item)).encode('ascii') + b':')
            for key in sorted(item):
                add(key)
                add(item[key])
            digest.update(b'}')
        else:
            raise JsonSafetyError('Unsupported decoded corporate catalog type')

    add(value)
    return digest.digest()


_FINANCIAL_STATEMENT_DOCUMENT_TYPE = 'CIT_DOC_001'


def _financial_statement_hint(root, document_url):
    """Return one PDF name from metadata already validated by the primary decoder."""
    documents = root.get('FinancialStatement')
    if not isinstance(documents, list) or len(documents) != 1:
        return None
    item = documents[0]
    name = item['FileName']
    # Live FinancialStatement documents carry CIT_DOC_001; other uploads are
    # numbered differently (AuditOpinion is CIT_DOC_003), so the code is the
    # slot discriminator.
    if (item['DocumentType'] != _FINANCIAL_STATEMENT_DOCUMENT_TYPE or name != name.strip()
            or not name.lower().endswith('.pdf') or len(name) <= 4
            or any(char in '/\\:' or ord(char) < 32 or ord(char) == 127 for char in name)):
        return None
    return {'document_url': document_url, 'filenames': (name,)}


def _corporate_observe_lifetimes(event, clocks, lifetimes, reference_providers,
                                  l8_lifetimes, l7_lifetimes, l10b_lifetimes,
                                  l10c_lifetimes, l10d_lifetimes):
    clocks.add(_corporate_request_key(event.get('clock_interval')))
    if len(clocks) != 1:
        raise JsonSafetyError('Corporate capture clock evidence is missing or mixed within one attempt')
    lifetimes.add(_corporate_request_key(event.get('component_lifetime')))
    if len(lifetimes) != 1:
        raise JsonSafetyError('Corporate component lifetime is missing or mixed within one attempt')
    reference_providers.add(_corporate_request_key(event.get('corporate_reference_providers')))
    if len(reference_providers) != 1:
        raise JsonSafetyError('Corporate reference providers are missing or mixed within one attempt')
    l8_lifetimes.add(_corporate_request_key(event.get('corporate_l8_lifetime')))
    l7_lifetimes.add(_corporate_request_key(event.get('corporate_l7_lifetime')))
    l10b_lifetimes.add(_corporate_request_key(event.get('corporate_l10b_lifetime')))
    if len(l10b_lifetimes) != 1:
        raise JsonSafetyError('Corporate L10-B history is missing or mixed within one attempt')
    if len(l7_lifetimes) != 1:
        raise JsonSafetyError('Corporate L7 history is missing or mixed within one attempt')
    l10c_lifetimes.add(_corporate_request_key(event.get('corporate_l10c_lifetime')))
    if len(l10c_lifetimes) != 1:
        raise JsonSafetyError('Corporate L10-C history is missing or mixed within one attempt')
    if len(l8_lifetimes) != 1:
        raise JsonSafetyError('Corporate L8 history is missing or mixed within one attempt')
    l10d_lifetimes.add(_corporate_request_key(event.get('corporate_l10d_lifetime')))
    if len(l10d_lifetimes) != 1:
        raise JsonSafetyError('Corporate L10-D history is missing or mixed within one attempt')


def _corporate_grid_coverage(grids, coverage, reasons):
    # Jumlah baris saja belum membuktikan cakupan; offset harus menyambung
    # dari nol sampai total tanpa celah atau tumpang tindih.
    for state in grids:
        pages = sorted(state['seen'].values(), key=lambda page: page['offset'])
        total = state.get('total')
        received = sum(page['count'] for page in pages)
        cursor = 0
        complete = total is not None and len(state['seen']) == len(state['expected'])
        rows = []
        for page in pages:
            if page['offset'] < cursor and page['count']:
                raise JsonSafetyError('Corporate grid source spans overlap')
            if page['offset'] != cursor:
                complete = False
            cursor = page['offset'] + page['count']
            rows.extend(page['rows'])
        complete = bool(complete and cursor == total and received == total)
        coverage['grids'].append({'name': state['name'], 'total': total,
                                  'received': received, 'complete': complete})
        if not complete:
            reasons.append('incomplete_corporate_grid_source')
        else:
            state['section']['tables'].append(_corporate_table(state['name'], rows))
            coverage['evidence_row_count'] += len(rows)


def _corporate_collect_responses(responses, dependencies, coverage, provenance, reasons):
    for state in responses + dependencies:
        if len(state['seen']) != len(state['expected']):
            reasons.append('missing_declared_corporate_source_response')
            continue
        rows = [row for key in state['expected'] for row in state['seen'][key]['rows']]
        if state['kind'] == 'responses':
            state['section']['tables'].append(_corporate_table(state['name'], rows))
            coverage['evidence_row_count'] += len(rows)
        else:
            provenance.setdefault('dependencies', []).append(
                {'endpoint': state['endpoint'], 'rows': rows})


def _corporate_original_custody(observed_forms, record, primary_source, provenance, reasons):
    if not reasons and primary_source is not None:
        # Original-only custody is independent of worksheet projection. An
        # offered L10-D candidate retains every raw operand but cannot supply
        # the unobserved final-Induk/continuous-child capability. Keep that
        # blocker explicit; never add dummy fields or exempt its dump table.
        from coretax_corporate_l10d import collect_original_custody, FINAL_CUSTODY_BLOCKER
        root, payload, event = primary_source
        for binding in observed_forms:
            if 'original_custody' not in binding:
                continue
            try:
                candidate = collect_original_custody(binding, observed_forms, root=root,
                    payload=payload, record=record, event=event)
                provenance.setdefault('non_display_originals', []).append(candidate)
                # Approved 2026-11-18: L10-D is non-display custody. Its raw
                # originals stay sealed and its admission stays False, but the
                # unobserved final-Induk capability is reported as a partial
                # rather than vetoing the whole record's native source.
                provenance.setdefault('non_display_partials', []).append(
                    {'kind': candidate['kind'], 'blocker': FINAL_CUSTODY_BLOCKER})
            except _UnsupportedMetadata as error:
                reasons.append(str(error))


def _corporate_apply_projections(sections, observed_forms, record, primary_source,
                                 country_packets, reference_packets, auxiliary_packets,
                                 grid_packets, provenance, reasons):
    if not reasons and primary_source is not None:
        from coretax_corporate_projection import apply_projections
        try:
            root, payload, event = primary_source
            # Bind downstream completeness checks to the actual verified
            # primary selected by this adapter, independently of the ledger.
            provenance['primary_sequence'] = event['sequence']
            contracts = {}
            projected = apply_projections(sections, observed_forms, root=root, payload=payload,
                record=record, event=event, country_packets=country_packets,
                reference_packets=reference_packets, auxiliary_packets=auxiliary_packets,
                grid_packets=grid_packets, contracts=contracts)
            if contracts:
                provenance['field_contracts'] = contracts
            if projected:
                provenance['projections'] = projected
        except _UnsupportedMetadata as error:
            reasons.append(str(error))


def _corporate_initial_reasons(reasons, supported_tax, selected, observed_forms, paths, primary):
    if not supported_tax:
        reasons.append('unsupported_corporate_tax_kind')
    if not selected['aggregate_id'] or not selected['taxpayer_id']:
        reasons.append('missing_native_corporate_identity_binding')
    if not observed_forms or not paths:
        reasons.append('missing_observed_corporate_forms')
    if primary is None:
        reasons.append('missing_observed_corporate_primary_binding')


def _corporate_disable_non_display(sections, observed_forms):
    # Non-display custody (approved 2026-11-18 for L10-D) keeps its originals in
    # `sections` for positional pairing but never publishes a worksheet.
    non_display = {binding['name'] for binding in observed_forms
                   if 'original_custody' in binding and 'projection' not in binding}
    for section in sections:
        if section.get('name') in non_display:
            section['disabled'] = True


def _corporate_packet_identity(ctx, payload, success, selected, primary,
                               request_bindings, snapshots):
    request = ctx.get('request_json')
    key = (ctx['url'], _corporate_request_key(request))
    binding = request_bindings.get(key)
    is_primary = primary is not None and key == primary
    is_country = ctx['url'] == CORPORATE_COUNTRY_REFERENCE_URL
    reference_kinds = CORPORATE_REFERENCE_REQUESTS.get(ctx['url'])
    is_auxiliary = ctx['url'] in (CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL,
                                  CORPORATE_L4_FOOTER_URL, *CORPORATE_L11A_GRID_URLS)
    if is_primary or binding is not None or reference_kinds is not None or is_auxiliary:
        old_hash = snapshots.get(key)
        if old_hash is not None and old_hash != ctx['sha256']:
            raise JsonSafetyError('Declared corporate source snapshot changed within one attempt')
        snapshots[key] = ctx['sha256']
    return request, key, binding, is_primary, is_country, reference_kinds, is_auxiliary


def _corporate_check_query_snapshot(ctx, payload, success, request, selected, query_counts):
    if (ctx['url'] in (CORPORATE_L3_GRID_URL, *CORPORATE_L11A_GRID_URLS) and success
            and isinstance(payload, dict) and 'TotalRecords' in payload
            and isinstance(request, dict)
            and request.get('ReturnSheetRecordId') == selected['record_id']
            and type(request.get('First')) is int and request['First'] >= 0
            and type(request.get('Rows')) is int and request['Rows'] > 0):
        # First identifies a page; every other query field identifies the
        # dataset. Contradictions are fatal even without a semantic binding.
        query = (ctx['url'], _corporate_request_key(
            {name: value for name, value in request.items() if name != 'First'}))
        count = _corporate_integer(payload['TotalRecords'])
        if query in query_counts and query_counts[query] != count:
            raise JsonSafetyError('Corporate page count snapshot changed within one query')
        query_counts[query] = count


def _corporate_check_catalog_snapshots(ctx, payload, success, reference_kinds, catalog_snapshots):
    if reference_kinds is None or not success or not isinstance(payload, list):
        return
    for catalog in payload:
        if not isinstance(catalog, dict):
            continue
        kind = catalog.get('ReferenceDataType')
        if type(kind) is not str or kind not in reference_kinds:
            continue
        fingerprint = _corporate_catalog_fingerprint(catalog)
        prior = catalog_snapshots.setdefault(kind, {})
        if any(url != ctx['url'] and values != {fingerprint} for url, values in prior.items()):
            raise JsonSafetyError('Corporate catalog snapshot changed across admitted transports')
        prior.setdefault(ctx['url'], set()).add(fingerprint)


def _corporate_ignored_endpoint_query(endpoint, request, selected, record):
    from coretax_corporate_projection import (_REVIEWED_UNFILTERED_GRID_SIZES,
                                               _reviewed_unfiltered_grid_query)
    from coretax_corporate_projection_l4 import (_L4_REVIEWED_GRID_SIZES,
                                                  _l4_reviewed_query)
    from coretax_corporate_projection_l9 import L9_GRIDS
    from coretax_l9_pagination import SIZES as L9_SIZES, valid_query

    if not isinstance(request, dict):
        return None
    offset = request.get('First')
    try:
        if endpoint == CORPORATE_L4_GRID_URL:
            period = record.get('source_fields', {}).get('TaxPeriodCode')
            if not isinstance(period, str) or len(period) != 8:
                return None
            canonical = _l4_reviewed_query(request, selected['record_id'], offset, period)
            return (canonical, _L4_REVIEWED_GRID_SIZES,
                    lambda query: _l4_reviewed_query(
                        query, selected['record_id'], query.get('First'), period))
        if endpoint == CORPORATE_L10A_GRID_URL or endpoint in CORPORATE_L11A_GRID_URLS:
            canonical = _reviewed_unfiltered_grid_query(
                request, selected['record_id'], offset,
                reason='unsupported_corporate_ignored_grid_request')
            return (canonical, _REVIEWED_UNFILTERED_GRID_SIZES,
                    lambda query: _reviewed_unfiltered_grid_query(
                        query, selected['record_id'], query.get('First'),
                        reason='unsupported_corporate_ignored_grid_request'))
        if endpoint in {url for _, url in L9_GRIDS}:
            group = request.get('GroupType')
            if not isinstance(group, str) or not valid_query(
                    request, selected['record_id'], group):
                return None
            return (request, L9_SIZES,
                    lambda query: query if valid_query(
                        query, selected['record_id'], group) else None)
    except _UnsupportedMetadata:
        return None
    return None


def _corporate_ignored_alternatives(endpoint, request, selected, record):
    resolved = _corporate_ignored_endpoint_query(endpoint, request, selected, record)
    if resolved is None:
        return ()
    canonical, sizes, validate = resolved
    size = canonical['Rows']
    if size == 100:
        alternatives = tuple(value for value in sizes if value < 100)
    elif size < 100:
        alternatives = (100,) if 100 in sizes else ()
    else:
        alternatives = ()
    result = []
    for value in alternatives:
        query = {**canonical, 'First': 0, 'Rows': value}
        try:
            if validate(query) is None:
                continue
        except _UnsupportedMetadata:
            continue
        result.append(query)
    return tuple(result)


def _corporate_ignored_declarations(observed_forms):
    for form in observed_forms:
        for state in form.get('grids', []) or []:
            endpoint = state.get('endpoint')
            for declaration in state.get('pages', []) or []:
                request = declaration.get('request_json') if isinstance(declaration, dict) else None
                yield form, endpoint, request
        for state in form.get('responses', []) or []:
            endpoint = state.get('endpoint')
            for request in state.get('requests', []) or []:
                yield form, endpoint, request


def _corporate_ignored_l9_allowed(form, endpoint, request):
    from coretax_corporate_projection_l9 import L9_GRIDS
    from coretax_l9_pagination import MODE

    if endpoint not in {url for _, url in L9_GRIDS}:
        return True
    projection = form.get('projection')
    if not isinstance(projection, dict) or projection.get('group_pagination') != MODE:
        return False
    if not isinstance(request, dict) or not isinstance(request.get('GroupType'), str):
        return False
    group = request['GroupType']
    dependencies = form.get('dependencies', []) or []
    if not isinstance(dependencies, list):
        return False
    for dependency in dependencies:
        if not isinstance(dependency, dict) or not isinstance(dependency.get('request_json'), dict):
            return False
        if (dependency.get('endpoint') == endpoint
                and dependency['request_json'].get('GroupType') == group):
            return False
    return True


def _corporate_grid_base_key(endpoint, request):
    return (endpoint, _corporate_request_key(
        {name: value for name, value in request.items()
         if name not in ('First', 'Rows')}))


def _corporate_ignored_key(endpoint, query):
    return (endpoint, _corporate_request_key(query)), _corporate_grid_base_key(endpoint, query)


def _corporate_ignored_allowlist(observed_forms, selected, record):
    allowed = {}
    for form, endpoint, request in _corporate_ignored_declarations(observed_forms):
        if not _corporate_ignored_l9_allowed(form, endpoint, request):
            continue
        for query in _corporate_ignored_alternatives(
                endpoint, request, selected, record):
            key, base = _corporate_ignored_key(endpoint, query)
            allowed[key] = base
    return allowed, frozenset(allowed.values())


def _corporate_take_ignored(base, consumed, ctx):
    if ctx.get('status') != 200 or base in consumed:
        return False
    consumed.add(base)
    return True


def _corporate_declared_total(payload):
    if not isinstance(payload, dict) or 'TotalRecords' not in payload:
        return None
    try:
        return _corporate_integer(payload['TotalRecords'])
    except JsonSafetyError:
        return None


def _corporate_track_grid_total(grid_totals, base, payload):
    total = _corporate_declared_total(payload)
    if total is None:
        return
    previous = grid_totals.setdefault(base, total)
    if previous != total:
        raise JsonSafetyError('Corporate grid declared counts disagree across page sizes')


def _corporate_track_reviewed_packet(grid_totals, canonical_pages, bases,
                                     ctx, request, payload, binding, success):
    if not isinstance(request, dict):
        return
    base = _corporate_grid_base_key(ctx['url'], request)
    if base not in bases:
        return
    _corporate_track_grid_total(grid_totals, base, payload)
    if (success and binding is not None
            and binding[0]['kind'] in ('grids', 'responses')
            and binding[0]['endpoint'] == ctx['url']):
        canonical_pages.setdefault(base, []).append(
            {'request': request, 'payload': payload})


def _corporate_note_ignored_probe(probes, base, endpoint, request, payload, success):
    probes.append({'base': base, 'endpoint': endpoint, 'request': request,
                   'payload': payload, 'success': success})


def _corporate_grid_exact_value(left, right):
    if type(left) is dict and type(right) is dict:
        return (left.keys() == right.keys()
                and all(_corporate_grid_exact_value(left[key], right[key]) for key in left))
    if type(left) is list and type(right) is list:
        return (len(left) == len(right)
                and all(_corporate_grid_exact_value(a, b) for a, b in zip(left, right)))
    return type(left) is type(right) and left == right


def _corporate_grid_prefix_match(rows, prefix):
    return (isinstance(rows, list) and isinstance(prefix, list)
            and len(rows) >= len(prefix)
            and all(_corporate_grid_exact_value(rows[index], prefix[index])
                    for index in range(len(prefix))))


def _corporate_canonical_zero(pages, rows=None):
    matches = [page for page in pages
               if isinstance(page.get('request'), dict)
               and page['request'].get('First') == 0
               and (rows is None or page['request'].get('Rows') == rows)]
    return matches[0] if len(matches) == 1 else None


def _corporate_canonical_size(pages):
    requests = [page['request'] for page in pages if isinstance(page.get('request'), dict)]
    sizes = {request.get('Rows') for request in requests}
    if len(requests) != len(pages) or len(sizes) != 1:
        return None
    size = next(iter(sizes))
    return size if type(size) is int and size > 0 else None


def _corporate_adopted_seed_valid(probe, pages, seed_size):
    canonical_size = _corporate_canonical_size(pages)
    if probe['success'] is not True or canonical_size != 100:
        return False
    seed_payload = probe['payload']
    total = _corporate_declared_total(seed_payload)
    if total is None or total <= seed_size:
        return False
    _corporate_check_ignored_l9(probe, total)
    seed_data = seed_payload.get('Data') if isinstance(seed_payload, dict) else None
    if not isinstance(seed_data, list) or len(seed_data) != seed_size:
        return False
    zero = _corporate_canonical_zero(pages, 100)
    if zero is None or _corporate_declared_total(zero['payload']) != total:
        return False
    canonical_data = zero['payload'].get('Data') if isinstance(zero['payload'], dict) else None
    return _corporate_grid_prefix_match(canonical_data, seed_data)


def _corporate_rejected_probe_valid(probe, pages):
    canonical_size = _corporate_canonical_size(pages)
    if canonical_size is None or not 0 < canonical_size < 100:
        return False
    zero = _corporate_canonical_zero(pages, canonical_size)
    if zero is None:
        return False
    total = _corporate_declared_total(zero['payload'])
    if total is None or total <= canonical_size:
        return False
    _corporate_check_ignored_l9(probe, total)
    data = zero['payload'].get('Data') if isinstance(zero['payload'], dict) else None
    return isinstance(data, list) and len(data) == canonical_size


def _corporate_check_ignored_l9(probe, total):
    if probe.get('success') is not True:
        return
    from coretax_corporate_projection_l9 import L9_GRIDS
    if probe.get('endpoint') not in {url for _, url in L9_GRIDS}:
        return
    from coretax_l9_pagination import page_shape
    try:
        page_shape(probe['request'], probe['payload'], expected_total=total)
    except _UnsupportedMetadata:
        return


def _corporate_ignored_probe_valid(probe, pages):
    request = probe['request']
    if not isinstance(request, dict):
        return False
    size = request.get('Rows')
    if type(size) is not int or request.get('First') != 0:
        return False
    if size == 100:
        return _corporate_rejected_probe_valid(probe, pages)
    if not 0 < size < 100:
        return False
    return _corporate_adopted_seed_valid(probe, pages, size)


def _corporate_validate_ignored_probes(probes, canonical_pages, reasons):
    for probe in probes:
        if not _corporate_ignored_probe_valid(
                probe, canonical_pages.get(probe['base'], [])):
            reasons.append('unbound_corporate_source_response')


def _corporate_check_l4_footer(payload, primary_source):
    if primary_source is None or not isinstance(payload, dict) \
            or set(payload) != {'IncomeTax', 'IncomeTaxUsd', 'TaxBase', 'TaxBaseUsd'}:
        raise _UnsupportedMetadata('unverified_corporate_l4_footer')
    stored = primary_source[0].get(
        'ListOfIncomeSubjectToFinalTaxAndNonTaxableObject', {})
    try:
        # USD totals have no FormData counterpart; validate numeric JSON
        # type + finite decimals only.
        if (type(payload['TaxBaseUsd']) is not _CorporateNumber
                or type(payload['IncomeTaxUsd']) is not _CorporateNumber):
            raise _UnsupportedMetadata('unverified_corporate_l4_footer')
        usd = [Decimal(str(payload['TaxBaseUsd'])),
               Decimal(str(payload['IncomeTaxUsd']))]
        if any(not value.is_finite() for value in usd):
            raise _UnsupportedMetadata('unverified_corporate_l4_footer')
        if (Decimal(str(payload['TaxBase'])) != Decimal(str(stored['TotalTaxBase']))
                or Decimal(str(payload['IncomeTax']))
                != Decimal(str(stored['TotalFinalIncomeTaxPayable']))):
            raise JsonSafetyError('Corporate L4 footer contradicts stored totals')
    except (KeyError, TypeError, ValueError, InvalidOperation):
        raise _UnsupportedMetadata('unverified_corporate_l4_footer') from None


def _corporate_take_reference_packet(payload, success, is_country, event,
                                     reference_kinds, reference_packets, country_packets):
    if isinstance(payload, list):
        for catalog in payload:
            if not isinstance(catalog, dict):
                continue
            entries = catalog.get('Details')
            for value in [catalog, *(entries if isinstance(entries, list) else [])]:
                if isinstance(value, dict) and 'language' in value and value['language'] != 'id-ID':
                    raise JsonSafetyError('Corporate country locale contradicts observed source')
    if len(reference_kinds) == 1:
        event['reference_catalog'] = reference_kinds[0]
    else:
        event['reference_catalogs'] = list(reference_kinds)
    packet = {'payload': payload, 'event': event, 'successful': success}
    reference_packets[event['sequence']] = packet
    if is_country:
        country_packets[event['sequence']] = packet


def adapt_corporate_detail(bodies, record: dict, scope, observed_forms: list, *,
                           accept_financial_statement=None) -> dict:
    """Pure, source-bound corporate evidence; coverage never grants PDF/run COMPLETE.

    Observed UI paths and exact request/offset bindings are trusted caller input,
    not inferred API aliases. Consume the capture iterator once; unsafe evidence
    anywhere aborts even after an earlier response was safely unsupported.
    """
    selected = _corporate_selected(record, scope)
    sections, paths, request_bindings, grids, responses, dependencies, primary = _corporate_bindings(observed_forms)
    coverage = {'complete': False, 'source_root_count': 0, 'evidence_row_count': 0, 'grids': []}
    provenance = {'events': [], 'controls': [], 'draft_flags': {}}
    reasons, sequences, snapshots, clocks, lifetimes, l8_lifetimes = [], set(), {}, set(), set(), set()
    l7_lifetimes, l10b_lifetimes, l10c_lifetimes, l10d_lifetimes = set(), set(), set(), set()
    reference_providers = set()
    query_counts, catalog_snapshots = {}, {}
    attempt, primary_hash, total_bytes = None, None, 0
    primary_source, country_packets, reference_packets, auxiliary_packets = None, {}, {}, {}
    financial_statement = None
    grid_packets = {}
    ignored_allowlist, reviewed_bases = _corporate_ignored_allowlist(
        observed_forms, selected, record)
    ignored_consumed = set()
    ignored_probes, canonical_reviewed_pages, grid_base_totals = [], {}, {}
    supported_tax = record.get('meta', {}).get('Jenis Pajak') == 'PPh Badan'
    _corporate_initial_reasons(reasons, supported_tax, selected, observed_forms, paths, primary)
    for item in bodies:
        envelope, ctx, attempt, event = _corporate_packet(item, selected, scope, attempt, sequences,
                                                        allow_corporate_reference=supported_tax)
        _corporate_observe_lifetimes(event, clocks, lifetimes, reference_providers,
            l8_lifetimes, l7_lifetimes, l10b_lifetimes, l10c_lifetimes, l10d_lifetimes)
        total_bytes += ctx['bytes']
        if len(sequences) > 1024 or total_bytes > 128 * 1024 * 1024:
            raise JsonSafetyError('Corporate source response budget exceeded')
        provenance['events'].append(event)
        payload = envelope.get('Payload') if isinstance(envelope, dict) else None
        success = (200 <= ctx['status'] < 300 and isinstance(envelope, dict)
                   and envelope.get('IsSuccessful') is True)
        (request, key, binding, is_primary, is_country,
         reference_kinds, is_auxiliary) = _corporate_packet_identity(
            ctx, payload, success, selected, primary, request_bindings, snapshots)
        ignored_base = ignored_allowlist.get(key)
        _corporate_track_reviewed_packet(
            grid_base_totals, canonical_reviewed_pages, reviewed_bases,
            ctx, request, payload, binding, success)
        _corporate_check_query_snapshot(ctx, payload, success, request, selected, query_counts)
        _corporate_check_catalog_snapshots(ctx, payload, success, reference_kinds, catalog_snapshots)
        try:
            if isinstance(envelope, dict) and (is_primary or binding is not None):
                envelope_rows = []
                for field, value in envelope.items():
                    if field != 'Payload':
                        _corporate_rows(value, (field,), envelope_rows)
                event['envelope_fields'] = envelope_rows
            if reference_kinds is not None:
                # Even an unused naturally observed catalog keeps all generic
                # packet/clock/snapshot/privacy checks. Its presence must not
                # change old L7/evidence-leaf coverage into an unbound response.
                _corporate_take_reference_packet(
                    payload, success, is_country, event, reference_kinds,
                    reference_packets, country_packets)
            elif is_primary:
                if not success:
                    reasons.append('failed_corporate_primary_response')
                if not isinstance(payload, dict):
                    raise _UnsupportedMetadata('unsupported_corporate_primary_payload')
                if primary_hash is None:
                    primary_hash = ctx['sha256']
                    roots, rows, root = _corporate_primary(payload, record, selected, scope, paths, provenance)
                    primary_source = (root, payload, event)
                    if success and supported_tax and accept_financial_statement is not None:
                        financial_statement = _financial_statement_hint(root, ctx['frame_url'])
                    coverage['source_root_count'], coverage['evidence_row_count'] = roots, rows
                    wrapper_rows = []
                    for field, value in envelope.items():
                        if field == 'Payload':
                            for name, source in payload.items():
                                if name != 'CurrentFormData':
                                    _corporate_rows(source, ('Payload', name), wrapper_rows)
                        else:
                            _corporate_rows(value, (field,), wrapper_rows)
                    provenance['prefill_fields'] = wrapper_rows
            elif binding is not None:
                state, offset = binding
                if not isinstance(envelope, dict) or 'Payload' not in envelope:
                    raise _UnsupportedMetadata('missing_declared_corporate_payload')
                if not success:
                    raise _UnsupportedMetadata('failed_declared_corporate_source_response')
                if state['kind'] == 'grids':
                    _corporate_grid_page(state, key, offset, payload, ctx['sha256'])
                    if state['endpoint'] == CORPORATE_L4_GRID_URL:
                        # The reviewed L4 projection consumes decoded page values,
                        # exactly like the L3/L11-A auxiliary grids; the rendered
                        # evidence rows stay audit-only. Keep the original payload
                        # for this single endpoint instead of widening `is_auxiliary`.
                        auxiliary_packets.setdefault(key, {'payload': payload, 'event': event})

                    if ctx['url'] == CORPORATE_L10A_GRID_URL:
                        # Keep the decoded original, including empty/null Data
                        # and typed count/Index. Projection chooses the earliest
                        # successful exact-query sequence after all safety gates.
                        grid_packets[event['sequence']] = {
                            'payload': payload, 'event': event, 'successful': success}
                    if state['section']['name'] == 'L9':
                        # Semantic consumers use the decoded ORIGINAL Data and
                        # page event, never reconstructed flattened audit rows.
                        # First successful original sequence wins; repeats must
                        # already have passed the exact snapshot/hash guard.
                        auxiliary_packets.setdefault(key, {'payload': payload, 'event': event})
                else:
                    old = state['seen'].get(key)
                    if old is not None and old['sha256'] != ctx['sha256']:
                        raise JsonSafetyError('Repeated corporate bound response changed within one attempt')
                    if old is None:
                        rows = []
                        _corporate_rows(payload, ('Payload',), rows)
                        state['seen'][key] = {'sha256': ctx['sha256'], 'rows': rows}
                        if state['endpoint'] == CORPORATE_L4_FOOTER_URL:
                            _corporate_check_l4_footer(payload, primary_source)
                        if is_auxiliary or (state['section']['name'] == 'L9'
                                and state['kind'] == 'dependencies'):
                            # Explicit L9 initialization dependencies retain
                            # original empty out-of-range packets for replay;
                            # they never enter generic page coverage.
                            auxiliary_packets[key] = {'payload': payload, 'event': event}
            elif ignored_base is not None:
                if not _corporate_take_ignored(ignored_base, ignored_consumed, ctx):
                    raise _UnsupportedMetadata('unbound_corporate_source_response')
                _corporate_note_ignored_probe(
                    ignored_probes, ignored_base, ctx['url'], request, payload, success)
            elif (ctx['url'] == CORPORATE_TIN_LOOKUP_URL and ctx['method'] == 'POST' and ctx['status'] == 400
                  and isinstance(envelope, dict) and envelope.get('IsSuccessful') is False
                  and 'Payload' in envelope and payload is None):
                # Exact passive lookup only. Do not retry, invent an identifier
                # or suppress a declared dependency (handled above).
                event['informational_failure'] = True
            elif (ctx['url'] in (CORPORATE_L4_GRID_URL, CORPORATE_L4_FOOTER_URL) and success
                  and _empty_absent_l4_payload(payload)):
                # L4 is data-conditional: an absent L4 still fetches an empty
                # grid page and a zero footer with no observed binding. Keep the
                # original empty payloads for replay like the L4 footer; they are
                # never projected without an L4 section. A NON-empty unbound L4
                # response still fails closed below (data without an observed tab).
                auxiliary_packets.setdefault(key, {'payload': payload, 'event': event})
            else:
                raise _UnsupportedMetadata('unbound_corporate_source_response')
        except _UnsupportedMetadata as error:
            reasons.append(str(error))
        # Do not retain collector wrapper dictionaries across iterator advances.
        del item
    _corporate_validate_ignored_probes(
        ignored_probes, canonical_reviewed_pages, reasons)
    if primary_hash is None:
        reasons.append('missing_corporate_primary_response')
    _corporate_grid_coverage(grids, coverage, reasons)
    _corporate_collect_responses(responses, dependencies, coverage, provenance, reasons)
    _corporate_original_custody(observed_forms, record, primary_source, provenance, reasons)
    _corporate_disable_non_display(sections, observed_forms)
    _corporate_apply_projections(sections, observed_forms, record, primary_source,
        country_packets, reference_packets, auxiliary_packets, grid_packets, provenance, reasons)
    if financial_statement is not None and accept_financial_statement is not None:
        accept_financial_statement(financial_statement)
    if reasons:
        return {'eligible': False, 'reason': ','.join(dict.fromkeys(reasons)), 'sections': [],
                'coverage': coverage, 'provenance': provenance}
    coverage['complete'] = True
    # Inert absent/disabled roots have already passed null-only checks and
    # contributed to the evidence coverage above. Keep them in `sections`
    # through semantic projection (which pairs forms by position), but do
    # not publish them as empty workbook worksheets.
    published_sections = [section for section in sections if not section.get('disabled')]
    return {'eligible': True, 'reason': 'verified_corporate_source_coverage', 'sections': published_sections,
            'coverage': coverage, 'provenance': provenance}
