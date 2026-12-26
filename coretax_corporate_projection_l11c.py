"""Form-oriented slice of coretax_corporate_projection."""
import re
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _closed_form_complete,
    _closed_form_expectation,
    _corporate_pins,
    _current_urls,
    coerce_integer,
)
from coretax_json import (
    CORPORATE_COUNTRY_REFERENCE_URL,
    CORPORATE_INDUK_REFERENCE_URLS,
    CORPORATE_L10_REFERENCE_URLS,
    CORPORATE_L11A_REFERENCE_URLS,
    CORPORATE_L2_REFERENCE_URLS,
    CORPORATE_L3_REFERENCE_URLS,
    CORPORATE_L4_REFERENCE_URLS,
    CORPORATE_L9_REFERENCE_URLS,
    CORPORATE_REFERENCE_REQUESTS,
    JsonSafetyError,
    ORIGIN,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_json,
    _reference_consumer_order,
    _reference_locale,
    _select_reference_version,
)
from coretax_masa_bindings import _decimal, _evidence, _number

L11C_ROOT, L11C_BODY = 'L11CFormData', 'ForeignPrivateDebtReports'
L11C_AMOUNTS = ('DebtPrincipalBeginningOfYear', 'AdditionOfDebtPrincipal',
    'SubstractionOfDebtPrincipal', 'DebtPrincipalEndOfYear', 'AmountOfInterest',
    'BorrowingCostOtherThanInterest')
L11C_TOTALS = ('TotalDebtPrincipalBeginningOfYear', 'TotalAdditionOfDebtPrincipal',
    'TotalSubstractionOfDebtPrincipal', 'TotalDebtPrincipalEndOfYear', 'TotalInterest',
    'TotalBorrowingCostOtherThanInterest')
L11C_COLUMNS = ('NameOfCreditor', 'AddressOfCreditor', 'CountryOfCreditor', 'Currency',
    'EndOfYearRate', *L11C_AMOUNTS[:4], 'LoanStartDate', 'LoanDueDate', 'InterestRate',
    *L11C_AMOUNTS[4:], 'LoanAllocation')
L11C_HEADERS = ['NO.', 'PEMBERI PINJAMAN / NAMA', 'PEMBERI PINJAMAN / ALAMAT',
    'PEMBERI PINJAMAN / NEGARA/YURISDIKSI', 'MATA UANG / KODE', 'MATA UANG / KURS AKHIR TAHUN',
    'POKOK UTANG (Rp) / AWAL TAHUN', 'POKOK UTANG (Rp) / MUTASI / PENAMBAHAN',
    'POKOK UTANG (Rp) / MUTASI / PENGURANGAN', 'POKOK UTANG (Rp) / AKHIR TAHUN',
    'JANGKA WAKTU PINJAMAN / Tanggal Mulai', 'JANGKA WAKTU PINJAMAN / Tanggal Jatuh Tempo',
    'BUNGA / TINGKAT (%)', 'BUNGA / JUMLAH (Rp)',
    'BIAYA TERKAIT PEROLEHAN PINJAMAN SELAIN BUNGA (Rp)', 'PERUNTUKAN PINJAMAN']
L11C_SPANS = [[1, 5, *([1] * 10)]]


def _l11c_integer(value):
    # No nullish kwarg: body/render sites normalize None externally, while the
    # unguarded total-reconciliation site lets None raise the type code; the
    # base default (nullish=False) preserves both reviewed paths.
    return coerce_integer(
        value,
        type_code='unsupported_corporate_l11c_number_type',
        precision_code='unsupported_corporate_l11c_number_precision')


def _l11c_date(value):
    if value is None or value == '':
        return ''
    if type(value) is not str or not (
            re.fullmatch(
                r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]'
                r'(?:\.[0-9]{1,3})?Z)?', value)
            or re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00\+07:00', value)):
        raise _UnsupportedMetadata('unsupported_corporate_l11c_date')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if date.year == 1:
            return ''  # Validated normalized ISO year0001 is the source sentinel.
        if not 1970 <= date.year <= 2100:
            raise ValueError('Unreviewed date range')
        date = date.replace(tzinfo=timezone.utc) if date.tzinfo is None else date
        return date.astimezone(timezone(timedelta(hours=7))).strftime('%d-%m-%Y')
    except (ValueError, OverflowError):
        raise _UnsupportedMetadata('unsupported_corporate_l11c_date') from None


def project_countries(payload, *, clock_interval=None):
    """Exact naturally observed COUNTRY_CODE consumer; never read browser cache."""
    return _project_corporate_catalog(payload, kind='COUNTRY_CODE', clock_interval=clock_interval)


def _project_corporate_catalog(payload, *, kind, clock_interval=None, requested_types=None):
    """Reviewed singleton or exact ordered pair; preserve original array paths."""
    _reference_locale(payload)
    requested = (kind,) if requested_types is None else tuple(requested_types)
    if (kind not in {*CORPORATE_L3_REFERENCE_URLS, *CORPORATE_L11A_REFERENCE_URLS,
                    *CORPORATE_L10_REFERENCE_URLS, *CORPORATE_L4_REFERENCE_URLS,
                    *CORPORATE_L2_REFERENCE_URLS, *CORPORATE_L9_REFERENCE_URLS,
                    *CORPORATE_INDUK_REFERENCE_URLS}
            or requested not in ((kind,), ('DEDUCTION_METHOD', 'TYPE_OF_FULFILLMENT'))
            or kind not in requested or not isinstance(payload, list) or len(payload) != len(requested)
            or any(not isinstance(item, dict) or type(item.get('ReferenceDataType')) is not str
                   for item in payload)
            or {item['ReferenceDataType'] for item in payload} != set(requested)):
        raise _UnsupportedMetadata('unsupported_corporate_country_catalog')
    catalog_index = next(index for index, item in enumerate(payload) if item['ReferenceDataType'] == kind)
    catalog, groups, evidence = payload[catalog_index], {}, []
    if not isinstance(catalog.get('Details'), list):
        raise _UnsupportedMetadata('unsupported_corporate_country_catalog')
    if 'language' in catalog and catalog['language'] != 'id-ID':
        raise JsonSafetyError('Corporate country locale contradicts observed source')
    evidence.append(_evidence(kind, [catalog_index, 'ReferenceDataType']))
    descriptions = {}
    ordered, order_rule = _reference_consumer_order(catalog['Details'], kind)
    for index, row in enumerate(catalog['Details']):
        if (not isinstance(row, dict) or type(row.get('Code')) is not str or not row['Code']
                or type(row.get('CodeDescription')) is not str or not row['CodeDescription'].strip()):
            raise _UnsupportedMetadata('unsupported_corporate_country_description')
        if 'language' in row and row['language'] != 'id-ID':
            raise JsonSafetyError('Corporate country locale contradicts observed source')
        for key in ('ValidFrom', 'ValidTo'):
            if key in row and row[key] is not None and type(row[key]) is not str:
                raise _UnsupportedMetadata('unsupported_corporate_country_validity')
        for key in ('Code', 'CodeDescription', 'ValidFrom', 'ValidTo', 'ParameterData'):
            entry = (_evidence(row[key], [catalog_index, 'Details', index, key]) if key in row else
                     {'path': [catalog_index, 'Details', index, key], 'type': 'missing', 'value': None})
            evidence.append(entry)
            if key == 'CodeDescription':
                descriptions[index] = entry
    for index, row in ordered:
        groups.setdefault(row['Code'], []).append((index, row))
    lookups, selected = {}, {}
    for code, candidates in groups.items():
        # w1.getFullPosition uses ordered .find, NOT the active-version service.
        # L2 retains its separate duplicate refusal through requires_vendor.
        if kind == 'RELATED_PERSON_TYPE':
            index, row = candidates[0]
            rule = 'first-ordered-code-match'
        else:
            index, row, rule = _select_reference_version(candidates, clock_interval)
        lookups[code] = row['CodeDescription']
        entry = descriptions[index]
        entry['rule'] = ('reviewed-country-active-version:' if kind == 'COUNTRY_CODE'
                         else 'reviewed-related-person-' if kind == 'RELATED_PERSON_TYPE'
                         else 'reviewed-corporate-catalog-active-version:') + rule
        entry['catalog_order_rule'] = order_rule
        if clock_interval is not None and rule not in ('first-open-ended', 'only-version',
                                                       'first-ordered-code-match'):
            entry['clock_interval'] = dict(clock_interval)
        selected[code] = deepcopy(entry)
    return {'lookups': lookups, 'provenance': evidence, 'selected': selected,
            'raw_catalog': deepcopy(catalog), 'catalog_index': catalog_index,
            'requires_vendor': any(len(items) > 1 for items in groups.values())}


def bind_corporate_reference_catalogs(references, reference_packets, *, kinds, event, builds):
    """Bind existing packet custody before reusing the one ordinary catalog consumer.

    Only already reviewed singleton transports participate. Other observed
    catalogs remain fully checked custody, not implicit form dependencies.
    """
    from coretax_json import (_corporate_reference_builds, _capture_clock_interval,
                              _capture_corporate_reference_providers, _capture_component_lifetime)

    urls = {types[0]: url for url, types in CORPORATE_REFERENCE_REQUESTS.items() if len(types) == 1}
    if (not isinstance(kinds, (tuple, list)) or not kinds or len(set(kinds)) != len(kinds)
            or any(kind not in urls for kind in kinds)
            or not isinstance(references, list) or len(references) != len(kinds)
            or not _corporate_reference_builds(builds)):
        raise _UnsupportedMetadata('unverified_corporate_reference_binding')
    providers, lifetime, clock = (event.get(key) for key in
        ('corporate_reference_providers', 'component_lifetime', 'clock_interval'))
    if not isinstance(providers, dict) or not isinstance(lifetime, dict) or clock is None:
        raise _UnsupportedMetadata('missing_corporate_reference_custody')
    _capture_component_lifetime(lifetime, attempt=event.get('attempt'),
        record_id=event.get('record_id'), source_url=providers.get('source_url'),
        detail_url=event.get('frame_url'))
    _capture_corporate_reference_providers(providers, attempt=event.get('attempt'),
        record_id=event.get('record_id'), source_url=lifetime.get('source_url'),
        detail_url=event.get('frame_url'))
    _capture_clock_interval(clock, event.get('attempt'))
    if builds != providers['builds']:
        raise _UnsupportedMetadata('unverified_corporate_reference_builds')
    expected = {urls[kind]: kind for kind in kinds}
    catalogs, seen = {}, set()
    for ref in references:
        if (not isinstance(ref, dict) or set(ref) != {'endpoint', 'method', 'sequences'}
                or type(ref['endpoint']) is not str or ref['endpoint'] not in expected
                or ref['endpoint'] in seen or ref['method'] != 'GET'
                or not isinstance(ref['sequences'], list) or not ref['sequences']):
            raise _UnsupportedMetadata('unsupported_corporate_reference_binding')
        seen.add(ref['endpoint'])
        sequences = ref['sequences']
        if any(type(n) is not int or n <= 0 for n in sequences) or len(set(sequences)) != len(sequences):
            raise JsonSafetyError('Corporate reference sequence is invalid or repeated')
        actual = {n for n, packet in reference_packets.items() if packet['event']['url'] == ref['endpoint']}
        if actual != set(sequences) or any(reference_packets[n]['successful'] is not True for n in actual):
            raise _UnsupportedMetadata('missing_or_failed_corporate_reference_packet')
        hashes = set()
        for sequence in sequences:
            source = reference_packets[sequence]['event']
            if (source.get('sequence') != sequence or source.get('method') != 'GET'
                    or source.get('request_json') is not None
                    or any(source.get(key) != event.get(key) for key in
                        ('attempt', 'record_id', 'frame_url', 'clock_interval',
                         'component_lifetime', 'corporate_reference_providers'))):
                raise JsonSafetyError('Corporate reference packet custody contradicts primary')
            hashes.add(source['sha256'])
        if len(hashes) != 1:
            raise JsonSafetyError('Corporate reference full snapshot changed')
        first = reference_packets[min(sequences)]
        kind = expected[ref['endpoint']]
        catalog = _project_corporate_catalog(first['payload'], kind=kind,
            clock_interval=clock, requested_types=(kind,))
        catalogs[kind] = {**catalog, 'source': deepcopy(first['event']), 'sequences': sorted(sequences)}
    return catalogs


def project_l11c(form, *, headers, footer_spans, tax_type, locale, timezone_name, country_labels):
    """Caller proves loaded provider/consumer pins and submitted current lifecycle."""
    if (headers != L11C_HEADERS or footer_spans != L11C_SPANS or tax_type != 'ICT_RCIT'
            or locale != 'id-ID' or timezone_name != 'Asia/Jakarta' or not isinstance(country_labels, dict)):
        raise _UnsupportedMetadata('unverified_corporate_l11c_structure')
    if not isinstance(form, dict) or set(form) != {L11C_BODY, *L11C_TOTALS}:
        raise _UnsupportedMetadata('unsupported_corporate_l11c_source_shape')
    body = [] if form[L11C_BODY] is None else form[L11C_BODY]
    if (not isinstance(body, list) or len(body) > 10000
            or any(not isinstance(row, dict) or set(row) != set(L11C_COLUMNS) for row in body)):
        raise _UnsupportedMetadata('unsupported_corporate_l11c_source_shape')
    rows, evidence, sums = [], [], [0] * len(L11C_AMOUNTS)
    for index, source in enumerate(body):
        rendered = [str(index + 1)]
        for column, key in enumerate(L11C_COLUMNS, 1):
            value = source[key]
            entry = _evidence(value, [L11C_ROOT, L11C_BODY, index, key])
            entry['destination'] = {'table': 'L11-C', 'row': index, 'column': column}
            if key in L11C_AMOUNTS:
                number = 0 if value is None else _l11c_integer(value)
                position = L11C_AMOUNTS.index(key)
                sums[position] += number
                if abs(sums[position]) > _MAX_INTEGER:
                    raise _UnsupportedMetadata('unsafe_corporate_l11c_ordered_total')
                digits = 2 if key == 'DebtPrincipalEndOfYear' else 0
                text = _number(str(number), digits, locale=locale)
                entry['rule'] = 'nullish-zero/angular-number-id' if value is None else 'angular-number-id'
            elif key == 'InterestRate':
                # Live rates carry up to two fraction digits; the integer helper
                # only proved whole percentages.
                if value is None:
                    text = ''
                else:
                    number = _decimal(value)
                    if abs(number) > _MAX_INTEGER or number.as_tuple().exponent < -2:
                        raise _UnsupportedMetadata('unsupported_corporate_l11c_number_precision')
                    text = _number(str(number), 2, locale=locale)
                entry['rule'] = 'angular-number-1.2-2-id'
            elif key == 'EndOfYearRate' and type(value) in (int, float, _CorporateNumber):
                # The live build sends the year-end rate as a JSON number while
                # the reviewed fixture keeps the locale-formatted string.
                number = _decimal(value)
                if number != number.to_integral_value() or abs(number) > _MAX_INTEGER:
                    raise _UnsupportedMetadata('unsupported_corporate_l11c_number_precision')
                text = _number(str(int(number)), 2, locale=locale)
                entry['rule'] = 'angular-number-1.2-2-id'
            elif key in ('LoanStartDate', 'LoanDueDate'):
                text = _l11c_date(value)
                entry['rule'] = 'validated-date/normalized-sentinel/jakarta-dd-MM-yyyy'
            elif key == 'CountryOfCreditor':
                if value is None or value == '':
                    text = ''
                elif type(value) is str and value in country_labels and type(country_labels[value]) is str:
                    text = country_labels[value]
                else:
                    raise _UnsupportedMetadata('unbound_corporate_country_description')
                entry['rule'] = 'country-code-to-description'
            elif value is None or type(value) is str:
                text = '' if value is None else value
                entry['rule'] = 'literal-string'
            else:
                raise _UnsupportedMetadata('unsupported_corporate_l11c_text_type')
            rendered.append(text)
            evidence.append(entry)
        rows.append(rendered)
    amounts = []
    for index, key in enumerate(L11C_TOTALS):
        if _l11c_integer(form[key]) != sums[index]:
            raise _UnsupportedMetadata('unreconciled_corporate_l11c_reported_total')
        amounts.append(_number(form[key], 2 if index == 3 else 0, locale=locale))
        entry = _evidence(form[key], [L11C_ROOT, key])
        entry.update(destination={'table': 'L11-C', 'footer': 0, 'column': (6, 7, 8, 9, 13, 14)[index]},
                     rule='reconciled-reported-total/angular-number-id')
        evidence.append(entry)
    footer = ['', 'JUMLAH', *amounts[:4], '', '', '', *amounts[4:], '']
    return {'table': {'name': 'L11-C', 'headers': list(headers), 'rows': rows + [footer],
        'footer': [footer], 'footer_spans': deepcopy(L11C_SPANS), 'body_row_count': len(body),
        'source_total': len(body), 'complete': True}, 'provenance': evidence}


def _l11c_source_contract(form, event, catalogs, catalog_source):
    body = form[L11C_BODY] or []
    rows, values = [], []
    seq = event['sequence']
    for i, row in enumerate(body):
        cells = [str(i + 1)]
        for col, key in enumerate(L11C_COLUMNS, 1):
            value = row[key]
            if key in L11C_AMOUNTS:
                rendered = _number(str(0 if value is None else _l11c_integer(value)),
                                   2 if key == 'DebtPrincipalEndOfYear' else 0, locale='id-ID')
                rule = 'nullish-zero/angular-number-id' if value is None else 'angular-number-id'
            elif key == 'InterestRate':
                rendered = '' if value is None else _number(str(_decimal(value)), 2, locale='id-ID')
                rule = 'angular-number-1.2-2-id'
            elif key == 'EndOfYearRate' and type(value) is _CorporateNumber:
                rendered, rule = _number(str(int(_decimal(value))), 2, locale='id-ID'), 'angular-number-1.2-2-id'
            elif key in ('LoanStartDate', 'LoanDueDate'):
                rendered, rule = _l11c_date(value), 'validated-date/normalized-sentinel/jakarta-dd-MM-yyyy'
            elif key == 'CountryOfCreditor':
                rendered, rule = ('' if not value else catalogs['lookups'][value]), 'country-code-to-description'
            else:
                rendered, rule = ('' if value is None else value), 'literal-string'
            cells.append(rendered)
            values.append({**_evidence(value, [L11C_ROOT, L11C_BODY, i, key]),
                'destination': {'table': 'L11-C', 'row': i, 'column': col}, 'rule': rule,
                'response_sequence': seq, 'container': ['Payload', 'CurrentFormData']})
        rows.append(cells)
    amounts = [_number(form[key], 2 if i == 3 else 0, locale='id-ID') for i, key in enumerate(L11C_TOTALS)]
    footer = ['', 'JUMLAH', *amounts[:4], '', '', '', *amounts[4:], '']
    for col, key in zip((6, 7, 8, 9, 13, 14), L11C_TOTALS, strict=True):
        values.append({**_evidence(form[key], [L11C_ROOT, key]), 'rule': 'reconciled-reported-total/angular-number-id',
            'destination': {'table': 'L11-C', 'footer': 0, 'column': col},
            'response_sequence': seq, 'container': ['Payload', 'CurrentFormData']})
    if catalog_source is not None:
        ref_seq = catalog_source['event']['sequence']
        for entry in catalogs['provenance']:
            values.append({**entry, 'response_sequence': ref_seq, 'container': ['Payload'],
                           'destination': {'table': 'L11-C', 'reference': 'COUNTRY_CODE'}})
        for i, row in enumerate(body):
            if row['CountryOfCreditor'] in catalogs['selected']:
                values.append({**catalogs['selected'][row['CountryOfCreditor']], 'response_sequence': ref_seq,
                    'container': ['Payload'], 'destination': {'table': 'L11-C', 'row': i, 'column': 3}})
    table = {'name': 'L11-C', 'headers': list(L11C_HEADERS), 'rows': rows + [footer],
             'footer': [footer], 'footer_spans': deepcopy(L11C_SPANS), 'body_row_count': len(body),
             'source_total': len(body), 'complete': True}
    contract = _closed_form_expectation('corporate-l11c-v1', event, tables=[table], fields=[], values=values)
    # Empty null/array is established by the admitted original plus its six
    # reconciled zero totals, never by the rendered footer alone.
    contract['body_state'] = 'null' if form[L11C_BODY] is None else 'array'
    return contract


def l11c_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    if not isinstance(contract, dict) or contract.get('body_state') not in ('null', 'array'):
        return False
    if not _closed_form_complete(section, report, contract, coverage, events, binding,
            primary_sequence=primary_sequence, kinds=('corporate-l11c-v1',)):
        return False
    return contract['body_state'] != 'null' or section['tables'][0]['body_row_count'] == 0


def _apply_l11c(binding, section, observed_forms, *, root, payload, record, event, country_packets, contracts=None):
    proof = binding['projection']
    if (not isinstance(proof, dict) or set(proof) != {'kind', 'builds', 'route', 'locale', 'timezone', 'tables', 'references'}
            or proof['kind'] != 'corporate-l11c-v1'
            or proof['builds'] != _corporate_pins(_current_urls())
            or proof['route'] != event['frame_url'] or binding.get('paths') != [[L11C_ROOT]]
            or binding.get('grids', []) or binding.get('responses', []) or binding.get('dependencies', [])):
        raise _UnsupportedMetadata('unsupported_corporate_l11c_semantic_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier')))
    literal = record.get('meta', {}).get('Model SPT')
    model = 'NORMAL' if literal == 'Normal' else 'AMENDMENT' if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None
    if (proof['route'] not in (route, route + '?view=true') or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]):
        raise _UnsupportedMetadata('unverified_corporate_l11c_submitted_lifecycle')
    if 'PreviousFormData' not in payload:
        raise _UnsupportedMetadata('missing_corporate_l11c_previous_encoding')
    previous = payload['PreviousFormData']
    if previous is not None:
        if type(previous) is not str:
            raise _UnsupportedMetadata('unsupported_corporate_l11c_previous_encoding')
        try:
            previous = _corporate_json(previous)
        except JsonSafetyError:
            raise _UnsupportedMetadata('unsupported_corporate_l11c_previous_encoding') from None
        if previous is not None and not isinstance(previous, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l11c_previous_shape')
    if not isinstance(proof['tables'], list) or len(proof['tables']) != 1:
        raise _UnsupportedMetadata('unverified_corporate_l11c_table_catalog')
    table = proof['tables'][0]
    if (not isinstance(table, dict) or set(table) != {'component', 'headers', 'footer_spans'}
            or table['component'] != 'rshshr-citr-l11c-form-grid1'):
        raise _UnsupportedMetadata('unverified_corporate_l11c_grid_owner')
    references = proof['references']
    if not isinstance(references, list) or len(references) > 1:
        raise _UnsupportedMetadata('unsupported_corporate_country_binding')
    catalogs, catalog_source = {'lookups': {}, 'provenance': [], 'selected': {}}, None
    if references:
        ref = references[0]
        if (not isinstance(ref, dict) or set(ref) != {'endpoint', 'method', 'sequences'}
                or ref['endpoint'] != CORPORATE_COUNTRY_REFERENCE_URL or ref['method'] != 'GET'
                or not isinstance(ref['sequences'], list) or not ref['sequences']):
            raise _UnsupportedMetadata('unsupported_corporate_country_binding')
        sequences = ref['sequences']
        if any(type(n) is not int or n <= 0 for n in sequences) or len(set(sequences)) != len(sequences):
            raise JsonSafetyError('Corporate country sequence is invalid or repeated')
        if set(sequences) != set(country_packets) or any(not country_packets[n]['successful'] for n in sequences):
            raise _UnsupportedMetadata('missing_or_failed_corporate_country_packet')
        catalog_source = country_packets[sequences[0]]
        catalogs = project_countries(catalog_source['payload'], clock_interval=catalog_source['event'].get('clock_interval'))
    result = project_l11c(root.get(L11C_ROOT), headers=table['headers'], footer_spans=table['footer_spans'],
        tax_type=fields.get('TaxTypeCode'), locale=proof['locale'], timezone_name=proof['timezone'],
        country_labels=catalogs['lookups'])
    section['tables'] = [result['table']]
    for entry in result['provenance']:
        entry.update(response_sequence=event['sequence'], container=['Payload', 'CurrentFormData'])
    if catalog_source is not None:
        for entry in catalogs['provenance']:
            result['provenance'].append({**entry, 'response_sequence': catalog_source['event']['sequence'],
                'container': ['Payload'], 'destination': {'table': 'L11-C', 'reference': 'COUNTRY_CODE'}})
        for index, row in enumerate(root[L11C_ROOT][L11C_BODY] or []):
            if row['CountryOfCreditor'] in catalogs['selected']:
                result['provenance'].append({**deepcopy(catalogs['selected'][row['CountryOfCreditor']]),
                    'response_sequence': catalog_source['event']['sequence'], 'container': ['Payload'],
                    'destination': {'table': 'L11-C', 'row': index, 'column': 3}})
    if contracts is not None:
        contracts['L11-C'] = _l11c_source_contract(root[L11C_ROOT], event, catalogs, catalog_source)
    return {'form': 'L11-C', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance']}
