"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy
from decimal import Decimal, DecimalException

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _corporate_contract_digest,
    _current_induk_visibility,
)
from coretax_corporate_projection_l11c import bind_corporate_reference_catalogs
from coretax_json import (
    CORPORATE_L10_REFERENCE_URLS,
    CORPORATE_L10A_GRID_URL,
    L10A_CATALOG_MAX_BYTES,
    ORIGIN,
    JsonSafetyError,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_integer,
    _corporate_json,
    _corporate_request_key,
)
from coretax_masa_bindings import _decimal, _evidence, _number

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins calls in _apply_l10a/_apply_l10a_populated (the
# l10a control tests monkeypatch projection._current_urls/_corporate_pins) and
# for the shared core-resident _reviewed_unfiltered_grid_query helper, whose
# reviewed protocol also serves l11a and coretax_json_capture; it has no leaf
# home yet. The endgame removes this bridge once the grid helper finds a leaf
# home and the pin/url seams repoint to pin_override/load_build_pins.
_reviewed_unfiltered_grid_query = _core._reviewed_unfiltered_grid_query

L10A_ROOT = 'DeclarationTransactionRelatedParties'
L10A_GRID_ENDPOINT = CORPORATE_L10A_GRID_URL
L10A_GRID_NAME = 'L10-A/l10a-grid'
L10A_REACQUIRED_KIND = 'corporate-l10a-reacquired-v1'
# The pinned L10-A panel owns no scalar body control: it remembers the declared
# root but only re-reads PeriodYear/CollectorTin from outer baseFormData.
# All worksheet body data belongs to the independent l10a-grid response.
# Columns and captions are read from that owner's initColumn()/ngOnChanges.
L10A_COLUMNS = ('Name', 'TIN', 'Country', 'RelationshipCode', 'BusinessActivity',
                'TypeOfTransaction', 'TransactionValue', 'PricingMethod', 'ReasonPricingMethod')
# Row 2 of the approved L10-A sheet, in the reviewed grid order.
L10A_HEADERS = ['Nama', 'NPWP/TIN', 'Negara', 'BENTUK HUBUNGAN', 'Kegiatan Usaha',
                'Jenis Transaksi', 'NILAI TRANSAKSI (Rupiah)',
                'METODE PENENTUAN HARGA TRANSFER YANG DIGUNAKAN', 'ALASAN PENGGUNAAN METODE']
L10A_LABELS = {'Country': 'COUNTRY_CODE',
               'TypeOfTransaction': 'TRANSACTION_TYPE', 'PricingMethod': 'PRICING_METHOD'}
# The relationship code is not exposed as a live reference request; the portal
# resolves it from its own reviewed enum. Pinned from the portal's
# RELATIONSHIP_TYPE catalog (Pasal 18 ayat (4) huruf a-c, Pasal 9 ayat (1)).
L10A_RELATIONSHIP_LABELS = {
    'CIT_RT_01': 'Hubungan istimewa karena kepemilikan saham/ penyertaan sebagaimana '
                 'diatur oleh Pasal 18 ayat (4) huruf a UU Pajak Penghasilan',
    'CIT_RT_02': 'Hubungan istimewa karena penguasaan sebagaimana diatur oleh '
                 'Pasal 18 ayat (4) huruf b UU Pajak Penghasilan',
    'CIT_RT_03': 'Hubungan istimewa karena hubungan keluarga sebagaimana diatur oleh '
                 'Pasal 18 ayat (4) huruf c UU Pajak Penghasilan',
    'CIT_RT_04': 'Hubungan istimewa karena pengendalian sebagaimana diatur oleh '
                 'Pasal 9 ayat (1) Perjanjian Penghindaran Pajak Berganda (tax treaty) '
                 'antara Indonesia dengan negara domisili pihak yang mempunyai '
                 'hubungan istimewa dengan wajib pajak',
}


def _apply_l10a(binding, section, observed_forms, *, root, payload, record, event, grid_packets,
                 reference_packets=None, contracts=None):
    proof = binding['projection']
    if isinstance(proof, dict) and proof.get('kind') in ('corporate-l10a-populated-v1', L10A_REACQUIRED_KIND):
        return _apply_l10a_populated(binding, section, observed_forms, root=root, payload=payload,
            record=record, event=event, grid_packets=grid_packets, reference_packets=reference_packets or {},
            contracts=contracts)
    if (event.get('corporate_reference_providers') or {}).get('l10a_acquisition'):
        raise _UnsupportedMetadata('unverified_corporate_l10a_acquisition')
    cit_url, main_url, vendor_url = _core._current_urls()
    approved = _core._corporate_pins((cit_url,)).get(cit_url)
    if (not isinstance(proof, dict) or set(proof) != {'kind', 'builds', 'route'}
            or proof['kind'] != 'corporate-l10a-empty-v1'
            or type(approved) is not str or not re.fullmatch(r'[0-9a-f]{64}', approved)
            or proof['builds'] != {cit_url: approved}
            or proof['route'] != event['frame_url'] or binding.get('paths') != [[L10A_ROOT]]):
        raise _UnsupportedMetadata('unverified_corporate_l10a_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    if (proof['route'] != route or event.get('component_lifetime') is None
            or fields.get('TaxTypeCode') != 'ICT_RCIT' or fields.get('ReturnSheetTypeCode') != 'ICT_RCITR'
            or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]):
        raise _UnsupportedMetadata('unverified_corporate_l10a_submitted_lifecycle')
    request = _l10a_grid_binding(binding, record['record_id'])
    present, value = L10A_ROOT in root, root.get(L10A_ROOT)
    if present and value is not None and not (type(value) in (list, dict) and not value):
        # Flattened [{}] / {'Body': []} each has one empty leaf but is NOT an
        # inert root. Inspect the decoded original before replacing any table.
        raise _UnsupportedMetadata('unsupported_corporate_l10a_source_root')
    source = _l10a_page_source(grid_packets, request)
    page, source_event = source['payload'], source['event']
    # Packet shape, exact totals, contiguity and snapshots already passed in
    # the adapter. Preserve their original typed controls rather than rebuild
    # them from the generic presentation leaves or synthesize zero/null.
    if _corporate_integer(page['TotalRecords']) != 0 or page['Data']:
        raise _UnsupportedMetadata('unsupported_corporate_l10a_populated')
    result = project_l10a([] if page['Data'] is None else page['Data'],
                          headers=list(L10A_HEADERS), tax_type=fields.get('TaxTypeCode'), locale='id-ID')
    source_root = {'present': present, 'path': [L10A_ROOT],
                   'response_sequence': event['sequence'], 'container': ['Payload', 'CurrentFormData']}
    if present:
        source_root.update(type='null' if value is None else 'array' if type(value) is list else 'object',
                           value=deepcopy(value))
    values = [{'path': ['Data'], 'type': 'null' if page['Data'] is None else 'array',
               'value': deepcopy(page['Data'])},
              _evidence(page['TotalRecords'], ['TotalRecords']), _evidence(page['Index'], ['Index'])]
    for entry in values:
        entry.update(response_sequence=source_event['sequence'], container=['Payload'],
                     rule='captured-empty-grid-control')
    if contracts is not None:
        contracts['L10-A'] = _l10a_source_contract(proof['kind'], root, payload, event,
                                                   [_l10a_source_page(source, request, None)])
    section['fields'] = []
    section['tables'] = [{'name': L10A_GRID_NAME, 'headers': list(L10A_HEADERS),
                          'rows': result['rows'], 'footer': [], 'footer_spans': [],
                          'body_row_count': 0, 'source_total': 0, 'complete': True}]
    return {'form': 'L10-A', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'source_root': source_root,
            'grid_request': deepcopy(request), 'values': values}


def _apply_l10a_populated(binding, section, observed_forms, *, root, payload, record, event,
                          grid_packets, reference_packets, contracts=None):
    proof = binding['projection']
    # Call-time allowlist, matching the observer's per-call resolution.
    cit_url, main_url, vendor_url = _core._current_urls()
    pins = _core._corporate_pins((cit_url, main_url, vendor_url))
    if (not isinstance(proof, dict)
            or set(proof) != {'kind', 'builds', 'route', 'locale', 'timezone', 'tables',
                              'references', 'visibility_binding'}
            or proof['kind'] not in ('corporate-l10a-populated-v1', L10A_REACQUIRED_KIND)
            or proof['visibility_binding'] != 'current-induk-enabled-v1'
            or set(pins) != {cit_url, main_url, vendor_url}
            or any(type(digest) is not str or not re.fullmatch(r'[0-9a-f]{64}', digest)
                   for digest in pins.values())
            or proof['builds'] != pins or proof['route'] != event['frame_url']
            or proof['locale'] != 'id-ID' or proof['timezone'] != 'Asia/Jakarta'
            or binding.get('paths') != [[L10A_ROOT]]):
        raise _UnsupportedMetadata('unverified_corporate_l10a_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    receipt = (event.get('corporate_reference_providers') or {}).get('l10a_acquisition')
    if bool(receipt) != (proof['kind'] == L10A_REACQUIRED_KIND) or receipt and literal != 'Normal':
        raise _UnsupportedMetadata('unverified_corporate_l10a_acquisition')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    main = root.get('MainFormData')
    tables = proof['tables']
    structure = {'form': 'L10-A', 'owner_chain': [
        'rshshr-citr-l10a-form', 'rshshr-citr-l10a-form-grid1', 'ui-grid', 'p-table', 'table'],
        'header_controls': ['PeriodYear', 'CollectorTin']}
    if (not isinstance(tables, list) or len(tables) != 1 or not isinstance(tables[0], dict)
            or tables[0] != {'component': 'rshshr-citr-l10a-form-grid1',
                'headers': L10A_HEADERS, 'footer_spans': [], 'source_structure': structure}):
        raise _UnsupportedMetadata('unverified_corporate_l10a_grid_owner')
    present, value = L10A_ROOT in root, root.get(L10A_ROOT)
    if present and value is not None and not (type(value) in (list, dict) and not value):
        raise _UnsupportedMetadata('unsupported_corporate_l10a_source_root')
    grids = binding.get('grids')
    if (not isinstance(grids, list) or len(grids) != 1 or not isinstance(grids[0], dict)
            or set(grids[0]) != {'name', 'endpoint', 'pages'}
            or grids[0]['name'] != L10A_GRID_NAME or grids[0]['endpoint'] != L10A_GRID_ENDPOINT
            or not isinstance(grids[0]['pages'], list) or not 1 <= len(grids[0]['pages']) <= 1000
            or binding.get('responses') or binding.get('dependencies')):
        raise _UnsupportedMetadata('unverified_corporate_l10a_grid_binding')
    pages, offsets = [], set()
    size = None
    for page in grids[0]['pages']:
        if (not isinstance(page, dict) or set(page) != {'request_json', 'offset'}
                or type(page['offset']) is not int or page['offset'] < 0 or page['offset'] in offsets):
            raise _UnsupportedMetadata('unverified_corporate_l10a_grid_page')
        query = _l10a_reviewed_query(page['request_json'], record['record_id'], page['offset'], size=size)
        size = query['Rows']
        offsets.add(page['offset'])
        pages.append((_l10a_page_source(grid_packets, query), query))
    if (len(grids[0]['pages']) == 1 and
            _corporate_integer(pages[0][0]['payload']['TotalRecords']) == 0):
        if receipt:
            raise _UnsupportedMetadata('unverified_corporate_l10a_acquisition')
        # A valid stronger offer cannot disable the independently valid legacy
        # empty path. No catalog label or populated-only flag is consumed here.
        empty = {**binding, 'projection': {'kind': 'corporate-l10a-empty-v1',
            'builds': {cit_url: proof['builds'][cit_url]}, 'route': proof['route']}}
        empty_forms = [empty if form is binding else form for form in observed_forms]
        report = _apply_l10a(empty, section, empty_forms, root=root, payload=payload,
            record=record, event=event, grid_packets=grid_packets, contracts=contracts)
        report['offered_kind'] = proof['kind']
        return report
    if (proof['route'] != route or event.get('component_lifetime') is None
            or fields.get('TaxTypeCode') != 'ICT_RCIT' or fields.get('ReturnSheetTypeCode') != 'ICT_RCITR'
            or fields.get('ReturnSheetStatusCode') != 'SUBMITTED'
            or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or not isinstance(main, dict)
            or not _current_induk_visibility(payload, main, 'IsTransactionWithRelated', proof)
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]):
        raise _UnsupportedMetadata('unverified_corporate_l10a_submitted_lifecycle')
    if 'PreviousFormData' not in payload:
        raise _UnsupportedMetadata('missing_corporate_l10a_previous_encoding')
    previous = payload['PreviousFormData']
    if previous is not None:
        if type(previous) is not str:
            raise _UnsupportedMetadata('unsupported_corporate_l10a_previous_encoding')
        try:
            decoded_previous = _corporate_json(previous)
        except JsonSafetyError:
            raise _UnsupportedMetadata('unsupported_corporate_l10a_previous_encoding') from None
        if decoded_previous is not None and not isinstance(decoded_previous, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l10a_previous_shape')
    if (type(payload.get('PeriodYear')) is not _CorporateNumber
            or not re.fullmatch(r'[0-9]{4}', payload['PeriodYear'])
            or type(payload.get('TIN')) is not str):
        raise _UnsupportedMetadata('unverified_corporate_l10a_header_sources')
    catalogs = bind_corporate_reference_catalogs(proof['references'], reference_packets,
        kinds=tuple(L10A_LABELS.values()), event=event, builds=proof['builds'])
    acquired = receipt['responses'] if receipt else {}
    if receipt:
        country = receipt['country_sequence']
        if (country not in catalogs['COUNTRY_CODE']['sequences']
                or reference_packets[country]['event']['status'] != 200):
            raise JsonSafetyError('Corporate L10-A country response contradicts acquisition custody')
    for kind, catalog in catalogs.items():
        sequence = acquired.get(CORPORATE_L10_REFERENCE_URLS[kind])
        if sequence is not None and (catalog['sequences'] != [sequence]
                                     or catalog['source']['status'] != 200
                                     or catalog['source']['bytes'] > L10A_CATALOG_MAX_BYTES):
            raise JsonSafetyError('Corporate L10-A acquired response contradicts original custody')
    # The live grid can send a literal zero in every row's Index metadata.
    # Verify that profile across all selected packets before projecting any page.
    page_rows = (source['payload']['Data'] for source, _ in pages)
    constant_zero_index = all(
        isinstance(data, list) and data and all(
            isinstance(row, dict) and type(row.get('Index')) in (int, _CorporateNumber)
            and str(row['Index']) == '0' for row in data)
        for data in page_rows)
    rows, values, queries, total = [], [], [], None
    source_pages = []
    for source, query in sorted(pages, key=lambda item: item[1]['First']):
        page, source_event = source['payload'], source['event']
        count = _corporate_integer(page['TotalRecords'])
        data = page['Data']
        if (query['First'] != len(rows) or not isinstance(data, list) or not data
                or len(data) != min(query['Rows'], count - query['First'])
                or total is not None and total != count):
            raise _UnsupportedMetadata('unverified_corporate_l10a_complete_pages')
        total = count
        # Snapshot just this bounded page before the presentation function;
        # derive the independent expectation after its existing shape checks.
        original = ({'payload': deepcopy(page), 'event': {'sequence': source_event['sequence']}}
                    if contracts is not None else None)
        result = project_l10a_populated(data, headers=proof['tables'][0]['headers'],
            tax_type=fields['TaxTypeCode'], locale=proof['locale'],
            labels={kind: catalog['lookups'] for kind, catalog in catalogs.items()},
            constant_zero_index=constant_zero_index)
        if original is not None:
            source_pages.append(_l10a_source_page(original, query, catalogs))
        for entry in result['provenance']:
            entry['destination']['row'] += len(rows)
            entry.update(response_sequence=source_event['sequence'], container=['Payload'])
            values.append(entry)
            kind = L10A_LABELS.get(entry['path'][-1])
            if kind is not None and entry['value'] in catalogs[kind]['selected']:
                values.append({**deepcopy(catalogs[kind]['selected'][entry['value']]),
                    'response_sequence': catalogs[kind]['source']['sequence'], 'container': ['Payload'],
                    'destination': deepcopy(entry['destination'])})
        for key in ('TotalRecords', 'Index'):
            entry = _evidence(page[key], [key])
            entry.update(response_sequence=source_event['sequence'], container=['Payload'],
                         rule='captured-original-grid-control')
            values.append(entry)
        rows.extend(result['rows'])
        queries.append(deepcopy(query))
    if len(rows) != total:
        raise _UnsupportedMetadata('unverified_corporate_l10a_complete_pages')
    catalog_values = [{**entry, 'response_sequence': catalog['source']['sequence'], 'container': ['Payload'],
        'destination': {'table': L10A_GRID_NAME, 'reference': kind}}
        for kind, catalog in catalogs.items() for entry in catalog['provenance']]
    if contracts is not None:
        contracts['L10-A'] = _l10a_source_contract(proof['kind'], root, payload, event,
                                                   source_pages, catalog_values=catalog_values)
    values.extend(catalog_values)
    for owner, source, prefix, keys in ((payload, 'primary', [], ('ReturnSheetStatusCode',
            'ReturnSheetModel', 'PreviousFormData', 'IsTransactionWithRelated')),
            (main, 'current', ['MainFormData'], ('IsTransactionWithRelated',))):
        for key in keys:
            if key not in owner:
                # The live amendment omits the outer transaction flag; the
                # current-Induk visibility binding proves it instead.
                continue
            entry = _evidence(owner[key], prefix + [key])
            entry.update(response_sequence=event['sequence'],
                container=['Payload'] if source == 'primary' else ['Payload', 'CurrentFormData'],
                rule='retained-original-submitted-grid-predicate')
            values.append(entry)
    source_root = {'present': present, 'path': [L10A_ROOT], 'response_sequence': event['sequence'],
                   'container': ['Payload', 'CurrentFormData']}
    if present:
        source_root.update(type='null' if value is None else 'array' if type(value) is list else 'object',
                           value=deepcopy(value))
    section['fields'] = [
        {'group': 'HEADER', 'field': 'PeriodYear', 'label': 'Tahun Pajak', 'value': str(payload['PeriodYear'])},
        {'group': 'HEADER', 'field': 'CollectorTin', 'label': 'Nomor Identitas WP', 'value': payload['TIN']}]
    for control, key in (('PeriodYear', 'PeriodYear'), ('CollectorTin', 'TIN')):
        entry = _evidence(payload[key], [key])
        entry.update(response_sequence=event['sequence'], container=['Payload'],
            rule='outer-baseFormData/input-text', destination={'form': 'L10-A', 'field': control})
        values.append(entry)
    # The approved clean template intentionally omits these two real header
    # controls. Preserve them and their unresolved counts; never hide them to
    # manufacture a COMPLETE nine-column worksheet.
    section['projection_complete'] = False
    section['projection_reason'] = 'l10a_header_slots_omitted'
    section['tables'] = [{'name': L10A_GRID_NAME, 'headers': list(L10A_HEADERS), 'rows': rows,
        'footer': [], 'footer_spans': [], 'body_row_count': len(rows), 'source_total': total, 'complete': True}]
    return {'form': 'L10-A', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'source_root': source_root, 'grid_requests': queries, 'values': values}


def _l10a_grid_binding(binding, record_id):
    """The empty branch needs exactly one reviewed first-page request."""
    grids = binding.get('grids')
    if (not isinstance(grids, list) or len(grids) != 1 or not isinstance(grids[0], dict)
            or set(grids[0]) != {'name', 'endpoint', 'pages'}
            or grids[0]['name'] != L10A_GRID_NAME or grids[0]['endpoint'] != L10A_GRID_ENDPOINT
            or not isinstance(grids[0]['pages'], list) or len(grids[0]['pages']) != 1
            or binding.get('responses') or binding.get('dependencies')):
        raise _UnsupportedMetadata('unverified_corporate_l10a_grid_binding')
    page = grids[0]['pages'][0]
    if (not isinstance(page, dict) or set(page) != {'request_json', 'offset'}
            or type(page['offset']) is not int or page['offset'] != 0):
        raise _UnsupportedMetadata('unverified_corporate_l10a_grid_page')
    return _l10a_reviewed_query(page['request_json'], record_id, 0)


def _l10a_number(value):
    # The active checkIsString predicate includes null; null never reaches the
    # number pipe even though that pipe internally coalesces null to zero.
    if value is None or type(value) is str:
        if type(value) is str and re.match(r'^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]', value):
            raise _UnsupportedMetadata('unsupported_corporate_l10a_time_string')
        return '' if value is None else value, 'grid-checkIsString/literal-null-or-string'
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l10a_number_type')
    try:
        _decimal(value)  # Preserve the original strict finite/token budget gate.
        if not re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?', value):
            raise _UnsupportedMetadata('unsupported_corporate_l10a_number_precision')
        # JSON.parse has already converted the original decimal token to a
        # binary64 Number before Ka/DecimalPipe sees it. Keep the wire token in
        # provenance, but render that Number, including rounded decimal inputs
        # and real Number underflow. Do not apply Decimal math to the raw token.
        browser_number = float(value)
        number = Decimal.from_float(browser_number)
        if not number.is_finite() or abs(number) > _MAX_INTEGER:
            raise _UnsupportedMetadata('unsupported_corporate_l10a_number_precision')
        # In this bounded range every integer and half-integer is exactly
        # representable. A round-trip decimal spelling of the same binary64
        # cannot cross one of those thresholds. Thus Python's spelling and the
        # pinned Angular Number.toString path have identical zero-digit rounding;
        # the independent exact-source Edge inventory exercises those boundaries.
        text = _number(str(browser_number), 0, locale='id-ID')
        if abs(_decimal(text.replace('.', ''))) > _MAX_INTEGER:
            raise _UnsupportedMetadata('unsupported_corporate_l10a_number_precision')
        return text, 'angular-decimal-1.0-0-id/json-number-binary64'
    except (_UnsupportedMetadata, DecimalException, ValueError, OverflowError):
        raise _UnsupportedMetadata('unsupported_corporate_l10a_number_precision') from None


def _l10a_page_source(packets, request):
    """Choose earliest successful original exact-query packet, not iterator-first."""
    matches = []
    for packet in packets.values():
        event = packet['event']
        if (packet['successful'] is True and event.get('url') == L10A_GRID_ENDPOINT
                and event.get('method') == 'POST'
                and type(event.get('status')) is int and 200 <= event['status'] < 300
                and type(event.get('sequence')) is int and event['sequence'] > 0
                and _corporate_request_key(event.get('request_json')) == _corporate_request_key(request)):
            matches.append(packet)
    if not matches:
        raise _UnsupportedMetadata('missing_corporate_l10a_grid_response')
    return min(matches, key=lambda packet: packet['event']['sequence'])


def _l10a_reviewed_query(query, record_id, offset, *, size=None):
    return _reviewed_unfiltered_grid_query(query, record_id, offset, size=size,
                                          reason='unverified_corporate_l10a_grid_page')


def _l10a_source_contract(kind, root, payload, event, pages, *, catalog_values=()):
    present, value = L10A_ROOT in root, root.get(L10A_ROOT)
    original_root = {'present': present, 'path': [L10A_ROOT], 'response_sequence': event['sequence'],
                     'container': ['Payload', 'CurrentFormData']}
    if present:
        # This root is only read by the digest, not retained in the DTO.
        original_root.update(type='null' if value is None else 'array' if type(value) is list else 'object',
                             value=value)
    fields, evidence, predicates = [], [], []
    if kind != 'corporate-l10a-empty-v1':
        for owner, prefix, container, keys in (
                (payload, [], ['Payload'], ('ReturnSheetStatusCode', 'ReturnSheetModel',
                                             'PreviousFormData', 'IsTransactionWithRelated')),
                (root['MainFormData'], ['MainFormData'], ['Payload', 'CurrentFormData'],
                 ('IsTransactionWithRelated',))):
            for key in keys:
                if key in owner:
                    entry = _evidence(owner[key], prefix + [key])
                    entry.update(response_sequence=event['sequence'], container=container,
                                 rule='retained-original-submitted-grid-predicate')
                    predicates.append(entry)
        for control, key, label in (('PeriodYear', 'PeriodYear', 'Tahun Pajak'),
                                    ('CollectorTin', 'TIN', 'Nomor Identitas WP')):
            fields.append({'group': 'HEADER', 'field': control, 'label': label, 'value': str(payload[key])})
            entry = _evidence(payload[key], [key])
            entry.update(response_sequence=event['sequence'], container=['Payload'],
                         rule='outer-baseFormData/input-text', destination={'form': 'L10-A', 'field': control})
            evidence.append(entry)
    return {'version': 1, 'kind': kind, 'primary_sequence': event['sequence'],
            'root_digest': _corporate_contract_digest(original_root),
            'fields_digest': _corporate_contract_digest(fields), 'header_digest': _corporate_contract_digest(evidence),
            'catalog_count': len(catalog_values), 'catalog_digest': _corporate_contract_digest(list(catalog_values)),
            'predicate_digest': _corporate_contract_digest(predicates), 'pages': pages}


def _l10a_source_page(source, query, catalogs):
    """Derive required slots from original page operands, not projected rows.

    At most fifty rows per page. Reuse the reviewed scalar renderers and the
    already bound catalog lookups, but independently enumerate every required
    column and retained row id. The digest covers both display and evidence.
    No extra portal read or catalog admission is granted by this contract.
    """
    page, sequence = source['payload'], source['event']['sequence']
    offset, rows, values = query['First'], [], []
    if catalogs is None:
        data = page['Data']
        if data is not None and data != []:
            raise _UnsupportedMetadata('unsupported_corporate_l10a_populated')
        values.append({'path': ['Data'], 'type': 'null' if data is None else 'array',
                       'value': deepcopy(data)})
    else:
        for local, original in enumerate(page['Data']):
            row, absolute = [], offset + local
            for column, key in enumerate(L10A_COLUMNS):
                value = original[key]
                dest = {'table': L10A_GRID_NAME, 'row': absolute, 'column': column}
                entry = _evidence(value, ['Data', local, key])
                kind = L10A_LABELS.get(key)
                if kind is not None:
                    text, rule = catalogs[kind]['lookups'].get(value, ''), 'bound-reference-description'
                elif key == 'RelationshipCode':
                    text, rule = L10A_RELATIONSHIP_LABELS.get(value, ''), 'reviewed-relationship-enum'
                elif key == 'TransactionValue':
                    text, rule = _l10a_number(value)
                else:
                    text, rule = '' if value is None else value, 'literal-string'
                entry.update(destination=dest, rule=rule, response_sequence=sequence, container=['Payload'])
                values.append(entry)
                if kind is not None and value in catalogs[kind]['selected']:
                    values.append({**deepcopy(catalogs[kind]['selected'][value]),
                        'response_sequence': catalogs[kind]['source']['sequence'], 'container': ['Payload'],
                        'destination': dict(dest)})
                row.append(text)
            if 'RecordId' in original:
                entry = _evidence(original['RecordId'], ['Data', local, 'RecordId'])
                entry.update(rule='retained-original-unused-row-id', response_sequence=sequence,
                             container=['Payload'], destination={'table': L10A_GRID_NAME,
                             'row': absolute, 'control': 'RecordId'})
                values.append(entry)
            rows.append(row)
    for key in ('TotalRecords', 'Index'):
        values.append(_evidence(page[key], [key]))
    # Empty proof also carries the original null/array Data control.
    controls = values if catalogs is None else values[-2:]
    for entry in controls:
        entry.update(response_sequence=sequence, container=['Payload'],
                     rule='captured-empty-grid-control' if catalogs is None else 'captured-original-grid-control')
    total = _corporate_integer(page['TotalRecords'])
    return {'query': deepcopy(query), 'sequence': sequence, 'total': total,
            'rows': len(rows), 'values': len(values),
            'digest': _corporate_contract_digest([sequence, query, total, rows, values])}


def l10a_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    """Verify the final DTO against compact expectations from verified originals.

    This does not replace the adapter's source/custody or catalog checks.
    The workbook mapping status (omitted template header slots) is separate.
    """
    if (not isinstance(section, dict) or section.get('name') != 'L10-A'
            or not isinstance(report, dict) or report.get('form') != 'L10-A'
            or not isinstance(contract, dict) or not isinstance(coverage, dict)
            or type(contract.get('version')) is not int or contract['version'] != 1
            or coverage.get('complete') is not True
            or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int
            or contract['primary_sequence'] != primary_sequence
            or contract.get('kind') != report.get('kind')
            or report.get('kind') not in ('corporate-l10a-empty-v1', 'corporate-l10a-populated-v1',
                                          L10A_REACQUIRED_KIND)):
        return False
    tables, fields, values, pages = (section.get('tables'), section.get('fields'),
                                     report.get('values'), contract.get('pages'))
    grids = coverage.get('grids')
    if (not isinstance(tables, list) or len(tables) != 1 or not isinstance(tables[0], dict)
            or not isinstance(fields, list) or not isinstance(values, list)
            or not isinstance(pages, list) or not 1 <= len(pages) <= 1000
            or not isinstance(grids, list)):
        return False
    table = tables[0]
    rows, total = table.get('rows'), table.get('source_total')
    if (table.get('name') != L10A_GRID_NAME or table.get('headers') != L10A_HEADERS
            or table.get('footer') != [] or table.get('footer_spans') != []
            or table.get('complete') is not True or type(total) is not int or not 0 <= total <= 10000
            or type(table.get('body_row_count')) is not int or table['body_row_count'] != total
            or not isinstance(rows, list) or len(rows) != total
            or any(not isinstance(row, list) or len(row) != len(L10A_COLUMNS) for row in rows)):
        return False
    matched = [grid for grid in grids if isinstance(grid, dict) and grid.get('name') == L10A_GRID_NAME]
    if (len(matched) != 1 or matched[0].get('complete') is not True
            or any(type(matched[0].get(key)) is not int or matched[0][key] != total
                   for key in ('total', 'received'))):
        return False
    empty = report['kind'] == 'corporate-l10a-empty-v1'
    if empty != (total == 0) or (empty and len(pages) != 1):
        return False
    row_cursor = value_cursor = 0
    queries, sequences = [], set()
    try:
        if not isinstance(events, list) or not isinstance(binding, dict):
            return False
        event_map = {}
        for item in events:
            if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
                return False
            event_map[item['sequence']] = item
        primary = event_map.get(primary_sequence, {})
        record_id = primary.get('record_id')
        if not isinstance(record_id, str) or not record_id:
            return False
        declared, = binding['grids']
        if (declared['name'] != L10A_GRID_NAME or declared['endpoint'] != L10A_GRID_ENDPOINT
                or len(declared['pages']) != len(pages)):
            return False
        declared_pages = sorted(declared['pages'], key=lambda p: p['offset'])
        size = None
        for page, declaration in zip(pages, declared_pages, strict=True):
            if not isinstance(page, dict):
                return False
            count, entries, seq, query = (page.get('rows'), page.get('values'),
                                          page.get('sequence'), page.get('query'))
            query = _l10a_reviewed_query(query, record_id, row_cursor, size=size)
            size = query['Rows']
            if type(seq) is not int:
                return False
            source = event_map.get(seq, {})
            if (type(declaration['offset']) is not int or declaration['offset'] != row_cursor
                    or _corporate_request_key(declaration['request_json']) != _corporate_request_key(query)
                    or source.get('record_id') != record_id or source.get('url') != L10A_GRID_ENDPOINT
                    or source.get('method') != 'POST' or type(source.get('status')) is not int
                    or not 200 <= source['status'] < 300
                    or _corporate_request_key(source.get('request_json')) != _corporate_request_key(query)):
                return False
            if (type(count) is not int or count != min(size, total - row_cursor) or (not empty and count == 0)
                    or type(entries) is not int
                    or entries < (3 if empty else len(L10A_COLUMNS) * count + 2)
                    or entries > (3 if empty else (len(L10A_COLUMNS) + len(L10A_LABELS) + 1) * count + 2)
                    or type(seq) is not int or seq <= 0 or seq == primary_sequence or seq in sequences
                    or type(page.get('total')) is not int or page['total'] != total
                    or not isinstance(query, dict) or type(query.get('First')) is not int
                    or query['First'] != row_cursor or row_cursor + count > total
                    or value_cursor + entries > len(values)):
                return False
            if _corporate_contract_digest([seq, query, total, rows[row_cursor:row_cursor + count],
                             values[value_cursor:value_cursor + entries]]) != page.get('digest'):
                return False
            queries.append(query)
            sequences.add(seq)
            row_cursor += count
            value_cursor += entries
        if row_cursor != total:
            return False
        reported_queries = [report.get('grid_request')] if empty else report.get('grid_requests')
        if _corporate_contract_digest(queries) != _corporate_contract_digest(reported_queries):
            return False
        if (_corporate_contract_digest(fields) != contract.get('fields_digest')
                or _corporate_contract_digest(report.get('source_root')) != contract.get('root_digest')):
            return False
        if empty:
            return fields == [] and value_cursor == len(values)
        if [field.get('field') for field in fields if isinstance(field, dict)] != ['PeriodYear', 'CollectorTin']:
            return False
        catalog_count = contract.get('catalog_count')
        if (type(catalog_count) is not int or catalog_count < 0
                or value_cursor + catalog_count + 2 > len(values)
                or _corporate_contract_digest(values[value_cursor:value_cursor + catalog_count]) != contract.get('catalog_digest')
                or _corporate_contract_digest(values[-2:]) != contract.get('header_digest')):
            return False
        return (_corporate_contract_digest(values[value_cursor + catalog_count:-2])
                == contract.get('predicate_digest'))
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, RecursionError, _UnsupportedMetadata):
        return False


def project_l10a(rows, *, headers, tax_type, locale):
    """Only empty rows are proved without original active catalog descriptions.

    The ordinary grid reference branch does NOT display raw codes. Its number
    branch uses DecimalPipe 1.0-0, not two-decimal trimming. No populated,
    including null-code/null-amount, branch is admitted by this capability.
    """
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or headers != L10A_HEADERS
            or not isinstance(rows, list)):
        raise _UnsupportedMetadata('unverified_corporate_l10a_structure')
    if rows:
        raise _UnsupportedMetadata('unsupported_corporate_l10a_populated')
    return {'rows': [], 'provenance': []}


def project_l10a_populated(rows, *, headers, tax_type, locale, labels, constant_zero_index=False):
    """Pure active-grid consumer; caller proves original catalog and SPA custody.

    This is additive to empty-v1, never a raw-code fallback. Complete catalog
    inventories prove even null/missing-code blank descriptions. Preserve every
    original page-local leaf, duplicate occurrence and numeric lexeme.
    """
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or headers != L10A_HEADERS
            or not isinstance(rows, list) or not 1 <= len(rows) <= 10000):
        raise _UnsupportedMetadata('unverified_corporate_l10a_structure')
    if (not isinstance(labels, dict) or set(labels) != set(L10A_LABELS.values())
            or any(not isinstance(catalog, dict) or any(type(code) is not str or not code
                or type(label) is not str or not label.strip() for code, label in catalog.items())
                for catalog in labels.values())):
        raise _UnsupportedMetadata('unverified_corporate_l10a_catalogs')
    rendered, evidence = [], []
    for index, source in enumerate(rows):
        expected_index = '0' if constant_zero_index else str(index)
        if (not isinstance(source, dict) or not set(L10A_COLUMNS) <= set(source)
                or set(source) - set(L10A_COLUMNS) - {'RecordId', 'Index', 'Action'}
                or 'RecordId' in source and (type(source['RecordId']) is not str
                    or not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', source['RecordId']))
                or 'Index' in source and (type(source['Index']) not in (int, _CorporateNumber)
                    or str(source['Index']) != expected_index)
                or 'Action' in source and source['Action'] is not None):
            raise _UnsupportedMetadata('unsupported_corporate_l10a_row')
        output = []
        for column, key in enumerate(L10A_COLUMNS):
            value = source[key]
            entry = _evidence(value, ['Data', index, key])
            entry['destination'] = {'table': L10A_GRID_NAME, 'row': index, 'column': column}
            if key in L10A_LABELS:
                if value is not None and type(value) is not str:
                    raise _UnsupportedMetadata('unsupported_corporate_l10a_reference_type')
                text = labels[L10A_LABELS[key]].get(value, '')
                entry['rule'] = 'bound-reference-description'
            elif key == 'RelationshipCode':
                # Reviewed portal enum, not a captured reference request.
                if value is not None and type(value) is not str:
                    raise _UnsupportedMetadata('unsupported_corporate_l10a_reference_type')
                text = '' if value is None else L10A_RELATIONSHIP_LABELS.get(value, '')
                entry['rule'] = 'reviewed-relationship-enum'
            elif key == 'TransactionValue':
                text, entry['rule'] = _l10a_number(value)
            elif value is None or type(value) is str:
                text, entry['rule'] = '' if value is None else value, 'literal-string'
            else:
                raise _UnsupportedMetadata('unsupported_corporate_l10a_text_type')
            output.append(text)
            evidence.append(entry)
        if 'RecordId' in source:
            entry = _evidence(source['RecordId'], ['Data', index, 'RecordId'])
            entry.update(rule='retained-original-unused-row-id',
                         destination={'table': L10A_GRID_NAME, 'row': index, 'control': 'RecordId'})
            evidence.append(entry)
        rendered.append(output)
    return {'rows': rendered, 'provenance': evidence}
