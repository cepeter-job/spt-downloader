"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy
from hashlib import sha256
from itertools import islice

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _corporate_contract_digest,
    _current_induk_visibility,
    _l3_digest_add,
    _l3_stream_digest,
    bind_form_codes,
)
from coretax_corporate_projection_l11c import _project_corporate_catalog
from coretax_corporate_projection_l3 import _l3_date
from coretax_json import (
    CORPORATE_L11A_GRID_URLS,
    CORPORATE_L11A_REFERENCE_URLS,
    CORPORATE_REFERENCE_REQUESTS,
    ORIGIN,
    JsonSafetyError,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_integer,
    _corporate_json,
    _corporate_request_key,
)
from coretax_masa_bindings import _decimal, _evidence, _number, _presence_evidence

_CODES = bind_form_codes(
    integer_type='unsupported_corporate_l11a_number_type',
    integer_precision='unsupported_corporate_l11a_number_precision',
    sum_code='unsafe_corporate_l11a_ordered_cost_sum',
    text_code='unsupported_corporate_l11a_text')

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins call in _apply_l11a (the l11a control tests
# monkeypatch projection._current_urls/_corporate_pins), for the inline
# project_l11a lazy self-call, and for the core-resident grid helpers
# _reviewed_unfiltered_grid_query, _active_grid_payload and _unused_grid_index,
# still defined in the compatibility core with no leaf home yet; the reviewed
# grid query is shared with l10a and coretax_json_capture. The endgame removes
# this bridge once those helpers find a shared/leaf home and the pin/url seams
# repoint to pin_override/load_build_pins.
_reviewed_unfiltered_grid_query = _core._reviewed_unfiltered_grid_query
_active_grid_payload = _core._active_grid_payload
_unused_grid_index = _core._unused_grid_index

# Active L11-A consumers in the pinned corporate build; no taxpayer defaults.
_L11A_ROOT = 'L11AFormData'
_L11A_ENTERTAINMENT_ONLY = 'corporate-l11a-entertainment-only-v1'
_L11A_COSTS = ('ResidencyCost', 'HealthServiceCost', 'EducationCost', 'WorshipCost',
               'TransportationCost', 'SportsCost')
_L11A_RECAP = ('LocationAddress', 'NumberOfDecreeOfSpecificAreasDetermination',
    'DateOfDecreeOfSpecificAreasDetermination', 'NumberOfDecreeOfExtensificationOfSpecificAreasDetermination',
    'DateOfDecreeOfExtensificationOfSpecificAreasDetermination', *_L11A_COSTS, 'TotalAmountofCosts')
_L11A_CAPTIONS = ('Alamat Lokasi', 'Nomor Surat Keputusan Penetapan Daerah Tertentu',
    'Tanggal Surat Keputusan Penetapan Daerah Tertentu',
    'Nomor Surat Keputusan Perpanjangan Penetapan Daerah Tertentu',
    'Tanggal Surat Keputusan Perpanjangan Penetapan Daerah Tertentu',
    'Biaya yang dikeluarkan untuk tempat tinggal, termasuk perumahan untuk pegawai dan keluarganya',
    'Biaya yang dikeluarkan untuk pelayanan kesehatan',
    'Biaya yang dikeluarkan untuk pendidikan bagi pegawai dan keluarganya',
    'Biaya yang dikeluarkan untuk peribadatan',
    'Biaya yang dikeluarkan untuk pengangkutan bagi pegawai dan keluarganya',
    'Biaya yang dikeluarkan untuk olahraga bagi pegawai dan keluarganya, tidak termasuk golf, '
    'power boating, pacuan kuda, dan terbang layang', 'Jumlah Biaya yang dikeluarkan')
_L11A_GROUP = ('IV.B RINCIAN PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN '
               'YANG DIBERIKAN BERKENAAN DENGAN PELAKSANAAN PEKERJAAN DI DAERAH TERTENTU')
_L11A_FIELDS = [
    ('Index', 'RecipientIdentityNumber', 'RecipientName', 'RecipientAddress', 'RecipientDate',
     'RecipientFormAndTypeOfPromotionCost', 'RecipientAmountOfPromotionCost', 'RecipientDescription',
     'IncomeTax', 'WithholdingSlipNumber'),
    ('EntertainmentDate', 'EntertainmentPlace', 'EntertainmentAddress', 'EntertainmentType',
     'EntertainmentAmount', 'PartnerName', 'PartnerPosition', 'PartnerCompanyName', 'PartnerTypeOfBusiness', 'Description'),
    ('Index', 'IdentityNumber', 'Name', 'Address', 'DebtCeiling', 'UncollectibleDebt', 'DeductionMethod', 'TypeOfFulfillment'),
    ('TypeOfTangibleAssets', 'YearOfAcquisition', 'AcquisitionValue', 'UpToPreviousYear', 'CurrentYear', 'UpToCurrentYear'),
    ('Index', 'IdentityNumber', 'Name', 'Address', 'AmountBeginning', 'AmountEnd', 'AmountInterestCurrentYear', 'Category')]
_L11A_HEADERS = [
    ['No.', 'NOMOR IDENTITAS PENERIMA', 'NAMA PENERIMA', 'ALAMAT PENERIMA', 'TANGGAL', 'JENIS BIAYA',
     'NILAI (Rp.)', 'KETERANGAN', 'PPh YANG DIPOTONG/DIPUNGUT (Rp.)Rp.)', 'NOMOR BUKTI POTONG'],
    ['TANGGAL PEMBERIAN ENTERTAINMENT', 'TEMPAT PEMBERIAN ENTERTAINMENT', 'ALAMAT PEMBERIAN ENTERTAINMENT',
     'JENIS PEMBERIAN ENTERTAINMENT', 'NILAI PEMBERIAN ENTERTAINMENTRp.)', 'NAMA RELASI USAHA',
     'JABATAN RELASI USAHA', 'NAMA PERUSAHAAN RELASI USAHA', 'JENIS USAHA RELASI USAHA', 'DESKRIPSI'],
    ['No.', 'NOMOR IDENTITAS', 'NAMA DEBITUR', 'ALAMAT', 'PLAFON PIUTANG',
     'PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH', 'METODE PEMBEBANAN',
     'JENIS DOKUMEN PEMBUKTIAN PEMENUHAN PERSYARATAN'],
    ['NO.', 'JENIS HARTA BERWUJUD', 'TAHUN PEROLEHAN', 'NILAI PEROLEHAN', 'PENYUSUTAN / S.D. TAHUN LALU',
     'PENYUSUTAN / PENYUSUTAN TAHUN INI', 'PENYUSUTAN / S.D. TAHUN INI'],
    ['No.', 'NOMOR IDENTITAS', 'NAMA DEBITUR', 'ALAMAT', 'NILAI KREDIT KURANG LANCAR AWAL TAHUN BUKU',
     'NILAI KREDIT KURANG LANCAR AKHIR TAHUN BUKU', 'JUMLAH BUNGA PADA TAHUN BUKU (AKRUAL)', 'KATEGORI']]
_L11A_LABELS = {'RecipientFormAndTypeOfPromotionCost': 'TYPE_OF_PROMOTION_COST',
    'TypeOfTangibleAssets': 'TANGIBLE_ASSET_INCLUDING_BUILDINGS', 'Category': 'NON_PERFORMING_LOAN_CATEGORY',
    'DeductionMethod': 'DEDUCTION_METHOD', 'TypeOfFulfillment': 'TYPE_OF_FULFILLMENT'}
_L11A_MONEY = {'RecipientAmountOfPromotionCost', 'IncomeTax', 'EntertainmentAmount', 'DebtCeiling',
    'UncollectibleDebt', 'AcquisitionValue', 'UpToPreviousYear', 'CurrentYear', 'UpToCurrentYear',
    'AmountBeginning', 'AmountEnd', 'AmountInterestCurrentYear'}
_L11A_ENDPOINTS = {index: f'l11a-table-{index + 1}-grid' for index in (0, 1, 2, 4)}
_L11A_OWNERS = ('rshshr-citr-l11a-grid1', 'rshshr-citr-l11a-grid2', 'rshshr-citr-l11a-grid3',
                'rsh-citr-l11a-grid4', 'rshshr-citr-l11a-grid5')
_L11A_GROUPS = [
    ['I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN'],
    ['II. DAFTAR NOMINATIF BIAYA ENTERTAINMENT'],
    ['III. DAFTAR PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH'],
    ['IV. RINCIAN BAGI WAJIB PAJAK PEMBERI NATURA DAN/ATAU KENIKMATAN',
     'IV.A DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA'],
    ['V. DAFTAR DEBITUR NON-PERFORMING LOAN']]


def _apply_l11a(binding, section, observed_forms, *, root, payload, record, event,
                 reference_packets, auxiliary_packets, contracts=None):
    proof = binding['projection']
    approved = _core._corporate_pins(_core._current_urls())
    if (not isinstance(proof, dict)
            or set(proof) - {'visibility_binding'} != {'kind', 'builds', 'route', 'locale', 'timezone', 'tables', 'references'}
            or 'visibility_binding' in proof and proof['visibility_binding'] != 'current-induk-enabled-v1'
            or proof['kind'] not in ('corporate-l11a-v1', _L11A_ENTERTAINMENT_ONLY)
            or len(approved) != 3 or not all(approved.values()) or proof['builds'] != approved
            or proof['route'] != event['frame_url'] or binding.get('paths') != [[_L11A_ROOT]]
            or binding.get('grids', []) or binding.get('dependencies', [])
            or event.get('component_lifetime') is None):
        raise _UnsupportedMetadata('unverified_corporate_l11a_semantic_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    main = root.get('MainFormData')
    if (proof['route'] != route or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]
            or not _current_induk_visibility(payload, main, 'IsDeclareEntertainmentExpense', proof)):
        raise _UnsupportedMetadata('unverified_corporate_l11a_submitted_lifecycle')
    if 'PreviousFormData' not in payload:
        raise _UnsupportedMetadata('missing_corporate_l11a_previous_encoding')
    previous = payload['PreviousFormData']
    if previous is not None:
        if type(previous) is not str:
            raise _UnsupportedMetadata('unsupported_corporate_l11a_previous_encoding')
        previous = _corporate_json(previous)
        if previous is not None and not isinstance(previous, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l11a_previous_shape')
    previous_form = previous.get(_L11A_ROOT) if previous is not None else None
    previous_state = ('null' if payload['PreviousFormData'] is None else 'encoded-null'
                      if previous is None else 'absent-root' if _L11A_ROOT not in previous else 'null-root')
    tables = proof['tables']
    if not isinstance(tables, list) or len(tables) != 5:
        raise _UnsupportedMetadata('unverified_corporate_l11a_table_catalog')
    for index, table in enumerate(tables):
        structure = {'form': 'L11-A', 'component': _L11A_OWNERS[index], 'groups': _L11A_GROUPS[index]}
        if (not isinstance(table, dict)
                or set(table) != {'component', 'source_structure', 'headers', 'footer_spans'}
                or table['component'] != structure['component'] or table['source_structure'] != structure):
            raise _UnsupportedMetadata('unverified_corporate_l11a_grid_owner')
    responses = binding.get('responses')
    if not isinstance(responses, list) or len(responses) != 4:
        raise _UnsupportedMetadata('unverified_corporate_l11a_auxiliary_binding')
    page_sources, pages, expected = {}, {}, set()
    index_provenance, index_present = [], {}
    for response in responses:
        if (not isinstance(response, dict) or set(response) != {'name', 'endpoint', 'requests'}
                or response['endpoint'] not in CORPORATE_L11A_GRID_URLS):
            raise _UnsupportedMetadata('unverified_corporate_l11a_auxiliary_binding')
        endpoint = response['endpoint'].rsplit('/', 1)[-1]
        if response['name'] != 'L11-A/' + endpoint or endpoint in pages:
            raise _UnsupportedMetadata('unverified_corporate_l11a_auxiliary_binding')
        requests = response['requests']
        if not isinstance(requests, list) or not 1 <= len(requests) <= 1000:
            raise _UnsupportedMetadata('missing_corporate_l11a_page_requests')
        size = None
        for request in requests:
            if not isinstance(request, dict):
                raise _UnsupportedMetadata('unsupported_corporate_l11a_page_request')
            reviewed = _reviewed_unfiltered_grid_query(request, record['record_id'], request.get('First'),
                size=size, reason='unsupported_corporate_l11a_page_request')
            size = reviewed['Rows']
        pages[endpoint], page_sources[endpoint], index_present[endpoint] = [], [], []
        for request in sorted(requests, key=lambda value: value['First']):
            key = (response['endpoint'], _corporate_request_key(request))
            expected.add(key)
            packet = auxiliary_packets.get(key)
            source = packet['payload'] if packet is not None else None
            if not _active_grid_payload(source):
                raise _UnsupportedMetadata('unsupported_corporate_l11a_page_payload')
            pages[endpoint].append({'offset': request['First'], 'rows': request['Rows'],
                'total': _corporate_integer(source['TotalRecords']), 'data': source['Data']})
            page_sources[endpoint].append(packet['event'])
            index_provenance.extend(_unused_grid_index(source, packet['event'], 'L11-A'))
            index_present[endpoint].append('Index' in source)
    if expected != {key for key in auxiliary_packets if key[0] in CORPORATE_L11A_GRID_URLS}:
        raise _UnsupportedMetadata('incomplete_corporate_l11a_auxiliary_packets')
    entertainment_only = proof['kind'] == _L11A_ENTERTAINMENT_ONLY
    references = proof['references']
    reference_counts = (0,) if entertainment_only else (4, 5, 6)
    if not isinstance(references, list) or len(references) not in reference_counts:
        raise _UnsupportedMetadata('missing_corporate_l11a_reference_bindings')
    catalogs, sources = {}, {}
    contributors = []
    urls = set()
    for ref in references:
        if (not isinstance(ref, dict) or set(ref) != {'endpoint', 'method', 'sequences'}
                or type(ref['endpoint']) is not str or ref['endpoint'] in urls
                or ref['method'] != 'GET' or not isinstance(ref['sequences'], list) or not ref['sequences']):
            raise _UnsupportedMetadata('unsupported_corporate_l11a_reference_binding')
        kinds = CORPORATE_REFERENCE_REQUESTS.get(ref['endpoint'])
        if kinds is None or any(kind not in CORPORATE_L11A_REFERENCE_URLS for kind in kinds):
            raise _UnsupportedMetadata('unsupported_corporate_l11a_reference_binding')
        urls.add(ref['endpoint'])
        sequences = ref['sequences']
        if any(type(n) is not int or n <= 0 for n in sequences) or len(set(sequences)) != len(sequences):
            raise JsonSafetyError('Corporate L11-A reference sequence is invalid or repeated')
        actual = {n for n, packet in reference_packets.items() if packet['event']['url'] == ref['endpoint']}
        if set(sequences) != actual or any(not reference_packets[n]['successful'] for n in actual):
            raise _UnsupportedMetadata('missing_or_failed_corporate_l11a_catalog')
        source = reference_packets[min(sequences)]
        for kind in kinds:
            catalog = _project_corporate_catalog(source['payload'], kind=kind, requested_types=kinds,
                clock_interval=source['event'].get('clock_interval'))
            if kind in catalogs and catalog['lookups'] != catalogs[kind]['lookups']:
                raise JsonSafetyError('Corporate L11-A catalog selection changed across admitted transports')
            contributors.append((kind, catalog, source['event']))
            if kind not in sources or source['event']['sequence'] < sources[kind]['sequence']:
                catalogs[kind], sources[kind] = catalog, source['event']
    actual_urls = {packet['event']['url'] for packet in reference_packets.values()
                  if all(kind in CORPORATE_L11A_REFERENCE_URLS
                         for kind in CORPORATE_REFERENCE_REQUESTS[packet['event']['url']])}
    if urls != actual_urls:
        raise _UnsupportedMetadata('unbound_corporate_l11a_catalog')
    if not entertainment_only and set(catalogs) != set(CORPORATE_L11A_REFERENCE_URLS):
        raise _UnsupportedMetadata('missing_corporate_l11a_catalogs')
    result = project_l11a(root.get(_L11A_ROOT), previous=previous_form, pages=pages,
        headers=[t['headers'] for t in tables], footer_spans=[t['footer_spans'] for t in tables],
        tax_type=fields.get('TaxTypeCode'), locale=proof['locale'], timezone_name=proof['timezone'],
        labels={kind: catalog['lookups'] for kind, catalog in catalogs.items()}, entertainment_only=entertainment_only)
    if contracts is not None:
        contracts['L11-A'] = _l11a_source_contract(root[_L11A_ROOT], pages=pages, page_sources=page_sources,
            index_present=index_present, event=event, catalogs=catalogs, sources=sources,
            contributors=contributors, kind=proof['kind'], previous_state=previous_state)
    for index, table in enumerate(result['tables']):
        table['source_structure'] = deepcopy(tables[index]['source_structure'])
    section['tables'], section['fields'] = result['tables'], result['fields']
    for entry in tuple(result['provenance']):
        source = (page_sources[entry['endpoint']][entry['page_index']] if entry['source'] == 'grid' else event)
        entry.update(response_sequence=source['sequence'],
                     container=['Payload', 'CurrentFormData'] if source is event else ['Payload'])
        kind = _L11A_LABELS.get(entry['path'][-1]) if entry['rule'] == 'bound-reference-description' else None
        if kind is not None and entry['value'] in catalogs[kind]['selected']:
            result['provenance'].append({**deepcopy(catalogs[kind]['selected'][entry['value']]),
                'response_sequence': sources[kind]['sequence'], 'container': ['Payload'],
                'destination': deepcopy(entry['destination'])})
    for kind, catalog, source in contributors:
        result['provenance'].extend({**entry, 'response_sequence': source['sequence'],
            'container': ['Payload'], 'destination': {'table': 'L11-A', 'reference': kind}}
            for entry in catalog['provenance'])
    result['provenance'].extend(index_provenance)
    return {'form': 'L11-A', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance'],
            **({'visibility_binding': proof['visibility_binding']} if 'visibility_binding' in proof else {})}


def _l11a_integer(value, *, nullish=False):
    # Reviewed external interface: only the nullish switch is admitted; the
    # bound helper's refuse_signed_zero knob stays internal to the leaf.
    return _CODES.integer(value, nullish=nullish)


def _l11a_source_contract(form, *, pages, page_sources, index_present, event, catalogs,
                          sources, contributors, kind, previous_state):
    """Independent expectations for all five reviewed L11-A source tables."""
    facilities = form['Facilities']
    primary = event['sequence']
    direct, references, inventory, indices = (sha256() for _ in range(4))
    counts = [0, 0, 0, 0]

    def add(value, path, destination, *, endpoint=None, pi=None, rule='literal-source', missing=False):
        source = event if endpoint is None else page_sources[endpoint][pi]
        entry = {**_presence_evidence(value, path, missing=missing), 'source': 'current' if endpoint is None else 'grid',
            'destination': destination, 'rule': rule, 'response_sequence': source['sequence'],
            'container': ['Payload', 'CurrentFormData'] if endpoint is None else ['Payload']}
        if endpoint is not None:
            entry.update(endpoint=endpoint, page_index=pi)
        _l3_digest_add(direct, entry)
        counts[0] += 1
        ref_kind = _L11A_LABELS.get(path[-1]) if rule == 'bound-reference-description' else None
        if ref_kind is not None and value in catalogs[ref_kind]['selected']:
            _l3_digest_add(references, {**catalogs[ref_kind]['selected'][value],
                'response_sequence': sources[ref_kind]['sequence'], 'container': ['Payload'],
                'destination': destination})
            counts[1] += 1

    def number(value, fraction=0):
        return '' if value is None else _number(value, fraction, locale='id-ID')

    def text(value):
        return '' if value is None else value

    def render(value, key):
        if key in _L11A_LABELS:
            return catalogs[_L11A_LABELS[key]]['lookups'][value], 'bound-reference-description'
        if key in _L11A_MONEY:
            return number(value), 'source-number-id/null-blank'
        if key in ('RecipientDate', 'EntertainmentDate'):
            return _l3_date(value, domestic_jakarta_midnight=True), 'validated-iso/jakarta-dd-MM-yyyy'
        if key == 'PartnerName' and type(value) is _CorporateNumber:
            return number(value, 2), 'source-number-id-1.2-2'
        return text(value), 'literal-string/null-blank'

    groups = []
    for ti, keys in enumerate(_L11A_FIELDS):
        name = f'L11-A/grid{ti + 1}'
        endpoint = _L11A_ENDPOINTS.get(ti)
        cursor, body, page_contracts = 0, sha256(), []
        declarations = pages[endpoint] if endpoint is not None else [{'data': facilities or []}]
        for pi, page in enumerate(declarations):
            data, page_body = page['data'], sha256()
            for ri, row in enumerate(data):
                absolute = cursor + ri
                path = ['Data', ri] if endpoint is not None else [_L11A_ROOT, 'Facilities', ri]
                if endpoint is not None:
                    add(row['RecordId'], [*path, 'RecordId'], {'table': name, 'row': absolute, 'key': 'RecordId'},
                        endpoint=endpoint, pi=pi)
                rendered = [] if endpoint is not None else [str(ri + 1)]
                for column, key in enumerate(keys, 0 if endpoint is not None else 1):
                    value, rule = render(row[key], key)
                    rendered.append(value)
                    add(row[key], [*path, key], {'table': name, 'row': absolute, 'column': column},
                        endpoint=endpoint, pi=pi, rule=rule)
                _l3_digest_add(page_body if endpoint is not None else body, rendered)
            if endpoint is not None:
                source = page_sources[endpoint][pi]
                page_contracts.append({'sequence': source['sequence'], 'offset': cursor, 'rows': len(data),
                    'total': page['total'], 'has_index': index_present[endpoint][pi],
                    'query_digest': _corporate_contract_digest(source['request_json']),
                    'body_digest': page_body.hexdigest()})
            cursor += len(data)
        groups.append({'name': name, 'rows': cursor, **({'endpoint': endpoint, 'pages': page_contracts}
            if endpoint is not None else {'state': 'null' if facilities is None else 'array',
                                          'body_digest': body.hexdigest()})})
    recap, fields = form['Recapitulation'], []
    absent_total = 'TotalAmountofCosts' not in recap
    for key, caption in zip(_L11A_RECAP, _L11A_CAPTIONS):
        value = recap.get(key)
        if key in _L11A_COSTS or key == 'TotalAmountofCosts':
            display, rule = number(value), 'input-number-id/null-blank'
            if key == 'TotalAmountofCosts':
                rule = ('absent-inert-zero-total' if absent_total
                        else 'reconciled-six-cost-ordered-sum/final-nonnegative-clamp')
        elif key.startswith('DateOfDecree'):
            decree = re.fullmatch(r'([0-9]{4})-([0-9]{2})-([0-9]{2})T07:00:00\+07:00', value)
            if decree:
                display, rule = (f'{decree.group(3)}-{decree.group(2)}-{decree.group(1)}',
                                 'literal-date-jakarta-0700-offset')
            else:
                display, rule = _l3_date(value), 'validated-new-Date/jakarta-dd-MM-yyyy'
        else:
            display, rule = text(value), 'literal-input/null-blank'
        fields.append({'group': _L11A_GROUP, 'field': key, 'label': caption, 'value': display})
        add(value, [_L11A_ROOT, 'Recapitulation', key], {'field': key}, rule=rule, missing=key not in recap)
    for ref_kind, catalog, source in contributors:
        for entry in catalog['provenance']:
            _l3_digest_add(inventory, {**entry, 'response_sequence': source['sequence'],
                'container': ['Payload'], 'destination': {'table': 'L11-A', 'reference': ref_kind}})
            counts[2] += 1
    # The optional null envelope Index is retained in declaration order, which
    # can differ from the five semantic table positions.
    index_order = []
    for endpoint, present in index_present.items():
        for pi, has_index in enumerate(present):
            if has_index:
                seq = page_sources[endpoint][pi]['sequence']
                index_order.append(seq)
                _l3_digest_add(indices, {**_evidence(None, ['Index']), 'response_sequence': seq,
                    'container': ['Payload'], 'rule': 'unused-null-envelope-index',
                    'destination': {'table': 'L11-A', 'metadata': 'Index'}})
                counts[3] += 1
    return {'version': 1, 'kind': kind, 'primary_sequence': primary, 'previous_state': previous_state,
            'groups': groups, 'fields_digest': _corporate_contract_digest(fields),
            'absent_total': absent_total, 'index_order': index_order,
            'ledger': [{'count': count, 'digest': digest.hexdigest()}
                       for count, digest in zip(counts, (direct, references, inventory, indices), strict=True)]}


def l11a_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    if (not isinstance(section, dict) or section.get('name') != 'L11-A'
            or not isinstance(report, dict) or report.get('form') != 'L11-A'
            or report.get('kind') not in ('corporate-l11a-v1', _L11A_ENTERTAINMENT_ONLY)
            or not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1
            or contract.get('kind') != report['kind'] or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence
            or contract.get('previous_state') not in ('null', 'encoded-null', 'absent-root', 'null-root')
            or type(contract.get('absent_total')) is not bool
            or not isinstance(coverage, dict) or coverage.get('complete') is not True
            or not isinstance(events, list) or not isinstance(binding, dict)):
        return False
    tables, fields, values = section.get('tables'), section.get('fields'), report.get('values')
    groups, ledger = contract.get('groups'), contract.get('ledger')
    if (not isinstance(tables, list) or len(tables) != 5 or not isinstance(groups, list) or len(groups) != 5
            or not isinstance(fields, list) or len(fields) != len(_L11A_RECAP) or not isinstance(values, list)
            or not isinstance(ledger, list) or len(ledger) != 4):
        return False
    try:
        if (_corporate_contract_digest(fields) != contract.get('fields_digest')
                or binding.get('projection', {}).get('kind') != report['kind']):
            return False
        event_map, selected_pages = {}, {}
        for item in events:
            if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
                return False
            event_map[item['sequence']] = item
            if (item.get('url') in CORPORATE_L11A_GRID_URLS and item.get('method') == 'POST'
                    and type(item.get('status')) is int and 200 <= item['status'] < 300):
                # Adapter selects the first successful occurrence in iterator
                # order. This also binds empty pages with no direct row evidence
                # and no optional null Index control.
                selected_pages.setdefault((item['url'], _corporate_contract_digest(item.get('request_json'))),
                                          item['sequence'])
        if primary_sequence not in event_map:
            return False
        responses = binding['responses']
        if not isinstance(responses, list) or len(responses) != 4:
            return False
        declared = {r['name']: r for r in responses}
        seen, by_endpoint, index_sequences = {primary_sequence}, {}, set()
        for ti, (table, group) in enumerate(zip(tables, groups, strict=True)):
            name, endpoint = f'L11-A/grid{ti + 1}', _L11A_ENDPOINTS.get(ti)
            rows, count = table['rows'], group['rows']
            if (group['name'] != name or table['name'] != name or table.get('headers') != _L11A_HEADERS[ti]
                    or table.get('footer') != [] or table.get('footer_spans') != []
                    or table.get('source_structure') != {'form': 'L11-A', 'component': _L11A_OWNERS[ti],
                                                          'groups': _L11A_GROUPS[ti]}
                    or table.get('complete') is not True or type(count) is not int or not 0 <= count <= 100000
                    or any(type(table.get(k)) is not int or table[k] != count for k in ('body_row_count', 'source_total'))
                    or not isinstance(rows, list) or len(rows) != count
                    or report['kind'] == _L11A_ENTERTAINMENT_ONLY and bool(count) != (ti == 1)):
                return False
            if endpoint is None:
                if (count > 10000 or group['state'] not in ('null', 'array')
                        or group['state'] == 'null' and count != 0
                        or report['kind'] == _L11A_ENTERTAINMENT_ONLY and group['state'] != 'null'
                        or contract['absent_total'] and group['state'] != 'null'
                        or _l3_stream_digest(rows) != group['body_digest']):
                    return False
                continue
            response = declared['L11-A/' + endpoint]
            url = response['endpoint']
            pages, requests = group['pages'], response['requests']
            if (group['endpoint'] != endpoint or url not in CORPORATE_L11A_GRID_URLS
                    or url.rsplit('/', 1)[-1] != endpoint or not isinstance(pages, list)
                    or not 1 <= len(pages) <= 1000 or not isinstance(requests, list) or len(requests) != len(pages)):
                return False
            cursor, size = 0, None
            for page, query in zip(pages, sorted(requests, key=lambda req: req['First']), strict=True):
                query = _reviewed_unfiltered_grid_query(query, event_map[primary_sequence]['record_id'], cursor,
                    size=size, reason='unsupported_corporate_l11a_page_request')
                size = query['Rows']
                seq, n, offset, total = (page[k] for k in ('sequence', 'rows', 'offset', 'total'))
                source = event_map.get(seq, {})
                if (any(type(v) is not int for v in (seq, n, offset, total))
                        or seq <= 0 or seq in seen or offset != cursor or total != count
                        or type(page.get('has_index')) is not bool or not 0 <= n == min(size, count - cursor)
                        or n == 0 and (count != 0 or len(pages) != 1)
                        or type(query.get('First')) is not int or query['First'] != cursor
                        or type(query.get('Rows')) is not int or query['Rows'] != size
                        or source.get('url') != url or source.get('method') != 'POST'
                        or type(source.get('status')) is not int or not 200 <= source['status'] < 300
                        or _corporate_contract_digest(query) != page['query_digest']
                        or _corporate_contract_digest(source.get('request_json')) != page['query_digest']
                        or selected_pages.get((url, page['query_digest'])) != seq
                        or _l3_stream_digest(rows[cursor:cursor+n]) != page['body_digest']):
                    return False
                seen.add(seq)
                if page['has_index']:
                    index_sequences.add(seq)
                cursor += n
            if cursor != count:
                return False
            by_endpoint[endpoint] = pages

        iterator, consumed = iter(values), 0
        def direct_entries(entries):
            for entry in entries:
                source = entry['source']
                if source == 'current':
                    seq = primary_sequence
                elif source == 'grid':
                    pages, pi = by_endpoint[entry['endpoint']], entry['page_index']
                    if type(pi) is not int or not 0 <= pi < len(pages):
                        raise ValueError('Invalid L11-A page')
                    seq = pages[pi]['sequence']
                else:
                    raise ValueError('Invalid L11-A evidence source')
                if type(entry.get('response_sequence')) is not int or entry['response_sequence'] != seq:
                    raise ValueError('Invalid L11-A evidence sequence')
                if entry.get('path') == [_L11A_ROOT, 'Recapitulation', 'TotalAmountofCosts']:
                    if ((entry.get('rule') == 'absent-inert-zero-total') != contract['absent_total']
                            or (entry.get('type') == 'missing') != contract['absent_total']
                            or contract['absent_total'] and entry.get('value') is not None):
                        raise ValueError('Invalid L11-A total presence')
                yield entry

        index_order = contract['index_order']
        if (not isinstance(index_order, list) or any(type(seq) is not int for seq in index_order)
                or len(index_order) != len(index_sequences) or set(index_order) != index_sequences):
            return False
        for index, part in enumerate(ledger):
            if not isinstance(part, dict) or type(part.get('count')) is not int:
                return False
            count = part['count']
            if not 0 <= count <= len(values) - consumed:
                return False
            entries = islice(iterator, count)
            if index == 0:
                entries = direct_entries(entries)
            if index == 3:
                expected_indices = ({**_evidence(None, ['Index']), 'response_sequence': seq,
                    'container': ['Payload'], 'rule': 'unused-null-envelope-index',
                    'destination': {'table': 'L11-A', 'metadata': 'Index'}} for seq in index_order)
                if count != len(index_order) or _l3_stream_digest(expected_indices) != part.get('digest'):
                    return False
            if _l3_stream_digest(entries) != part.get('digest'):
                return False
            consumed += count
        return consumed == len(values)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, RecursionError, _UnsupportedMetadata):
        return False


def project_l11a(form, *, previous, pages, headers, footer_spans, tax_type, locale,
                  timezone_name, labels, entertainment_only=False):
    """Pure current-only consumer; no native observation or transport admission."""
    label_kinds = set() if entertainment_only else set(_L11A_LABELS.values())
    if (previous is not None or tax_type != 'ICT_RCIT' or locale != 'id-ID'
            or timezone_name != 'Asia/Jakarta' or headers != _L11A_HEADERS
            or footer_spans != [[], [], [], [], []] or not isinstance(labels, dict)
            or set(labels) != label_kinds
            or any(not isinstance(value, dict) for value in labels.values())):
        raise _UnsupportedMetadata('unverified_corporate_l11a_current_structure')
    if (not isinstance(form, dict) or set(form) != {'Facilities', 'Recapitulation'}
            or not isinstance(form['Recapitulation'], dict)
            or set(form['Recapitulation']) not in (set(_L11A_RECAP),
                                                   set(_L11A_RECAP) - {'TotalAmountofCosts'})
            or not isinstance(pages, dict) or set(pages) != set(_L11A_ENDPOINTS.values())):
        raise _UnsupportedMetadata('unsupported_corporate_l11a_source_shape')
    if entertainment_only and form['Facilities'] is not None:
        raise _UnsupportedMetadata('unsupported_corporate_l11a_entertainment_only')
    absent_total = 'TotalAmountofCosts' not in form['Recapitulation']
    facilities = [] if form['Facilities'] is None else form['Facilities']
    if not isinstance(facilities, list) or len(facilities) > 10000:
        raise _UnsupportedMetadata('unsupported_corporate_l11a_facilities')
    if absent_total and (form['Facilities'] is not None
                         or any(form['Recapitulation'].get(cost) is not None for cost in _L11A_COSTS)):
        # The live build omits the recap total only for a section with no
        # facilities and no cost amounts; any amount still demands the key.
        raise _UnsupportedMetadata('unsupported_corporate_l11a_missing_total')
    provenance = []

    def evidence(value, path, destination, *, endpoint=None, page_index=None, rule='literal-source', missing=False):
        entry = _presence_evidence(value, path, missing=missing)
        entry.update(source='current' if endpoint is None else 'grid', destination=destination, rule=rule)
        if endpoint is not None:
            entry.update(endpoint=endpoint, page_index=page_index)
        provenance.append(entry)

    def text(value):
        return _CODES.text(value)

    def number(value, fraction=0):
        if value is None:
            return ''
        _l11a_integer(value)
        return _number(value, fraction, locale=locale)

    def render(value, key):
        if key in _L11A_LABELS:
            choices = labels[_L11A_LABELS[key]]
            if (type(value) is not str or not value or value not in choices
                    or type(choices[value]) is not str or not choices[value].strip()):
                raise _UnsupportedMetadata('unbound_corporate_l11a_description')
            return choices[value], 'bound-reference-description'
        if key in _L11A_MONEY:
            return number(value), 'source-number-id/null-blank'
        if key in ('RecipientDate', 'EntertainmentDate'):
            # Live L11-A row dates are jakarta midnight with an explicit +07:00
            # offset, the same shape already admitted for L3 withholding dates.
            return _l3_date(value, domestic_jakarta_midnight=True), 'validated-iso/jakarta-dd-MM-yyyy'
        if key == 'PartnerName':
            if type(value) is _CorporateNumber:
                return number(value, 2), 'source-number-id-1.2-2'
            if type(value) is str and re.match(r'^(0[0-9]|1[0-9]|2[0-3]):[0-5][0-9]', value):
                raise _UnsupportedMetadata('unproved_corporate_l11a_time_like_name')
        return text(value), 'literal-string/null-blank'

    tables = []
    for table_index, keys in enumerate(_L11A_FIELDS):
        body, endpoint = [], _L11A_ENDPOINTS.get(table_index)
        if endpoint is None:
            source_pages = [(None, facilities)]
        else:
            declarations = pages[endpoint]
            if not isinstance(declarations, list) or not 1 <= len(declarations) <= 1000:
                raise _UnsupportedMetadata('missing_corporate_l11a_pages')
            source_pages, cursor, total, capacity = [], 0, None, None
            for page_index, page in enumerate(declarations):
                if (not isinstance(page, dict) or set(page) != {'offset', 'rows', 'total', 'data'}
                        or any(type(page[key]) is not int for key in ('offset', 'rows', 'total'))
                        or page['offset'] != cursor or page['rows'] not in (10, 25, 50, 100)
                        or not 0 <= page['total'] <= 100000 or not isinstance(page['data'], list)):
                    raise _UnsupportedMetadata('unsupported_corporate_l11a_page')
                if total is None:
                    total, capacity = page['total'], page['rows']
                if (page['total'] != total or page['rows'] != capacity or page_index and cursor >= total
                        or len(page['data']) != min(capacity, total - cursor)):
                    raise _UnsupportedMetadata('incomplete_corporate_l11a_pages')
                source_pages.append((page_index, page['data']))
                cursor += len(page['data'])
            if cursor != total:
                raise _UnsupportedMetadata('incomplete_corporate_l11a_pages')
        if entertainment_only and any(values for _, values in source_pages) != (table_index == 1):
            raise _UnsupportedMetadata('unsupported_corporate_l11a_entertainment_only')
        for page_index, values in source_pages:
            for row_index, row in enumerate(values):
                expected = set(keys) | ({'RecordId'} if endpoint is not None else set())
                if not isinstance(row, dict):
                    raise _UnsupportedMetadata('unsupported_corporate_l11a_row')
                extras = set(row) - expected
                # Live grid rows carry two non-column metadata fields: Action is
                # always null and Index is the numeric row ordinal.
                if (not expected <= set(row) or extras - {'Action', 'Index'}
                        or ('Action' in extras and row['Action'] is not None)
                        or ('Index' in extras
                            and type(row['Index']) not in (int, _CorporateNumber))):
                    raise _UnsupportedMetadata('unsupported_corporate_l11a_row')
                path = (['Data', row_index] if endpoint is not None else [_L11A_ROOT, 'Facilities', row_index])
                if endpoint is not None:
                    if type(row['RecordId']) is not str or not row['RecordId']:
                        raise _UnsupportedMetadata('unsupported_corporate_l11a_row_id')
                    evidence(row['RecordId'], [*path, 'RecordId'], {'table': f'L11-A/grid{table_index + 1}',
                        'row': len(body), 'key': 'RecordId'}, endpoint=endpoint, page_index=page_index)
                rendered = [] if endpoint is not None else [str(row_index + 1)]
                for column, key in enumerate(keys, 0 if endpoint is not None else 1):
                    value, rule = render(row[key], key)
                    rendered.append(value)
                    evidence(row[key], [*path, key], {'table': f'L11-A/grid{table_index + 1}',
                        'row': len(body), 'column': column}, endpoint=endpoint, page_index=page_index, rule=rule)
                body.append(rendered)
        tables.append({'name': f'L11-A/grid{table_index + 1}', 'headers': list(headers[table_index]),
            'rows': body, 'footer': [], 'footer_spans': [], 'body_row_count': len(body),
            'source_total': len(body), 'complete': True})

    recap, total = form['Recapitulation'], 0
    for key in _L11A_COSTS:
        operand = _l11a_integer(recap[key], nullish=True)
        # PrimeNG keeps a signed-zero cost control distinct from Angular's
        # normalized number display. Refuse this unproved presentation branch.
        if recap[key] is not None:
            original = _decimal(recap[key])
            if original.is_zero() and original.is_signed():
                raise _UnsupportedMetadata('unproved_corporate_l11a_signed_zero_cost')
        total = _CODES.add(total, operand)
    if not absent_total and _l11a_integer(recap['TotalAmountofCosts']) != max(0, total):
        raise _UnsupportedMetadata('unreconciled_corporate_l11a_total_costs')
    fields = []
    for key, caption in zip(_L11A_RECAP, _L11A_CAPTIONS):
        value = recap.get(key)
        if key in _L11A_COSTS or key == 'TotalAmountofCosts':
            display, rule = number(value), 'input-number-id/null-blank'
            if key == 'TotalAmountofCosts':
                rule = ('absent-inert-zero-total' if absent_total
                        else 'reconciled-six-cost-ordered-sum/final-nonnegative-clamp')
        elif key.startswith('DateOfDecree'):
            if type(value) is not str or not value:
                raise _UnsupportedMetadata('unsupported_corporate_l11a_decree_date')
            decree = re.fullmatch(r'([0-9]{4})-([0-9]{2})-([0-9]{2})T07:00:00\+07:00', value)
            if decree:
                # Live decree dates are the literal date at 07:00+07:00 (Jakarta
                # midnight in UTC terms); the calendar date is unambiguous.
                display, rule = (f'{decree.group(3)}-{decree.group(2)}-{decree.group(1)}',
                                 'literal-date-jakarta-0700-offset')
            else:
                display, rule = _l3_date(value), 'validated-new-Date/jakarta-dd-MM-yyyy'
        else:
            display, rule = text(value), 'literal-input/null-blank'
        fields.append({'group': _L11A_GROUP, 'field': key, 'label': caption, 'value': display})
        evidence(value, [_L11A_ROOT, 'Recapitulation', key], {'field': key}, rule=rule, missing=key not in recap)
    return {'tables': tables, 'fields': fields, 'provenance': provenance}
