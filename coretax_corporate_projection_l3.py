"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import json
import re
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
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
from coretax_json import (
    CORPORATE_L3_FOOTER_URL,
    CORPORATE_L3_GRID_URL,
    CORPORATE_L3_REFERENCE_URLS,
    ORIGIN,
    JsonSafetyError,
    _UnsupportedMetadata,
    _corporate_integer,
    _corporate_json,
    _corporate_request_key,
)
from coretax_masa_bindings import _evidence, _number, _presence_evidence

_CODES = bind_form_codes(
    integer_type='unsupported_corporate_l3_number_type',
    integer_precision='unsupported_corporate_l3_number_precision',
    sum_code='unsafe_corporate_l3_ordered_sum',
    text_code='unsupported_corporate_l3_text')

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins pin/url call in _apply_l3 (tests monkeypatch
# projection._current_urls/_corporate_pins), for the
# bind_corporate_reference_catalogs observer seam in _apply_l3 (the passive
# catalogs observer test monkeypatches projection.bind_corporate_reference_catalogs,
# so this stays late-bound on _core instead of direct-importing like
# _project_corporate_catalog), for the inline project_l3 lazy self-call, and for
# the core-resident grid helpers _active_grid_payload and _unused_grid_index,
# still defined in the compatibility core with no leaf home yet. The endgame
# removes this bridge once the helpers find a shared/leaf home and the
# observer/pin/self-call seams repoint.
_active_grid_payload = _core._active_grid_payload
_unused_grid_index = _core._unused_grid_index

_L3_ROOT = 'ListIncomeTaxWithheldByOtherParties'
_L3_OWNERS = ('rsh-citr-l3-grid1', 'rshshr-citr-l3-grid2')
_L3_GROUPS = ('A. PENGHASILAN DARI LUAR NEGERI', 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN')
_L3_HEADERS = [['NO.', 'PEMOTONG PAJAK / NAMA', 'PEMOTONG PAJAK / NEGARA',
    'TANGGAL TRANSAKSI/PEMBAYARAN PPh', 'JENIS PENGHASILAN', 'PENGHASILAN NETO (RUPIAH)',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / NILAI (Rp)',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / MATA UANG',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / NILAI DALAM MATA UANG ASING',
    'JUMLAH KREDIT PAJAK YANG DAPAT DIPERHITUNGKAN (Rp)'],
    ['NO.', 'NAMA PEMOTONG/PEMUNGUT', 'NPWPW PEMOTONG/PEMUNGUT', 'Jenis Pajak',
     'DASAR PENGENAAN PAJAK (Rupiah)', 'PPH YANG DIPOTONG/DIPUNGUT (Rupiah)',
     'BUKTI POTONG/SSP/SSPCP - NOMOR', 'BUKTI POTONG/SSP/SSPCP - TANGGAL']]
_L3_FOOTER_SPANS = [[[1, 4, 1, 1, 2, 1]], [[4, 1, 1, 2] for _ in range(3)]]
_L3_SCALARS = ('OverseasTotalNetIncome', 'OverseasTotalTaxPayable', 'OverseasTotalTaxCredit',
    'OverseasRefundPreviousYear', 'OverseasTotalCalculatedCurrentYear', 'OtherPartiesTotalTaxBase',
    'OtherPartiesIncomeTaxWithheld', 'OtherPartiesIncomeTaxWithheldUsd',
    'OtherPartiesOverseasIncomeTax', 'OtherPartiesTotalCredit', 'OtherPartiesTotalCreditUsd')
_L3_A_FIELDS = ('Name', 'CountryCode', 'DateOfTransaction', 'IncomeCode', 'NetIncome',
    'PayableRupiah', 'PayableCurrency', 'AmountForeignCurrency', 'CreditCalculated')
_L3_B_FIELDS = ('Name', 'TIN', 'TaxType', 'TaxBase', 'IncomeTax',
    'WithholdingSlipsNumber', 'WithholdingSlipsDate')
_L3_B_METADATA = ('IncomeTaxUsd', 'IsManually', 'TableSource', 'Index', 'Action')
# The pinned L3-B grid emits rows from these two source grids (plus manual rows
# with a null TableSource). Any other TableSource is unproved and refuses.
_L3_B_TABLE_SOURCES = frozenset((None, 'EBUPOTBPU_GRID', 'TAXPAYER_ACCOUNTING'))
# The two pinned source grids a non-manual (grid-sourced) row may name.
_L3_B_GRID_SOURCES = frozenset(('EBUPOTBPU_GRID', 'TAXPAYER_ACCOUNTING'))
_L3_B_ROW_FIELDS = frozenset(('RecordId', *_L3_B_FIELDS))
_L3_B_EXTENDED_FIELDS = _L3_B_ROW_FIELDS | frozenset(_L3_B_METADATA)
_L3_LABELS = ('COUNTRY_CODE', 'CURRENCY', 'FOREIGN_INCOME_TYPE_CIT', 'TAX_TYPE_BY_OTHER_PARTIES')
# The pinned L3-B grid emits these two bare aliases as well as catalog codes.
# The resolved code must still bind through the observed catalog.
_L3_B_TAX_TYPE_BARE_LABELS = {'Pasal 22': 'ARTICLE22', 'Pasal 23': 'ARTICLE23'}
_L3_CAPTIONS = (
    'PENGEMBALIAN/PENGURANGAN PAJAK PENGHASILAN LUAR NEGERI (PASAL 24) YANG TELAH DIKREDITKAN UNTUK TAHUN SEBELUMNYA',
    'JUMLAH PAJAK PENGHASILAN YANG DIBAYAR DI LUAR NEGERI YANG DAPAT DIPERHITUNGKAN DALAM TAHUN BERJALAN')
# The portal renamed these two header-only controls to English in the reviewed
# redeploy. The worksheet labels stay the approved Indonesian template text; only
# the structural layout proof accepts either exact source pair.
_L3_LAYOUT_CAPTIONS = (
    _L3_CAPTIONS,
    ('REFUND/DEDUCTION OF CREDITED OVERSEAS INCOME TAXES(ARTICLE 24) THAT HAS BEEN CREDITED FOR PREVIOUS YEAR',
     'TOTAL INCOME TAX PAID IN OVERSEAS THAT CAN BE CALCULATED IN CURRENT YEAR'))


def _apply_l3(binding, section, observed_forms, *, root, payload, record, event,
              reference_packets, auxiliary_packets, contracts=None):
    proof = binding['projection']
    keys = {'kind', 'builds', 'route', 'locale', 'timezone', 'tables', 'references'}
    if (not isinstance(proof, dict)
            or set(proof) - {'standalone_layout', 'visibility_binding',
                             'pagination_initialization', 'rejected_probes'} != keys
            or 'standalone_layout' in proof and proof['standalone_layout'] != 'overseas-controls-v1'
            or 'visibility_binding' in proof and proof['visibility_binding'] != 'current-induk-enabled-v1'
            or proof['kind'] != 'corporate-l3-v1'
            or proof['builds'] != _core._corporate_pins(_core._current_urls())
            or proof['route'] != event['frame_url'] or binding.get('paths') != [[_L3_ROOT]]
            or binding.get('grids', []) or event.get('component_lifetime') is None):
        raise _UnsupportedMetadata('unverified_corporate_l3_semantic_binding')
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
            or not _current_induk_visibility(payload, main, 'IsIncomeTaxOverseas', proof)):
        raise _UnsupportedMetadata('unverified_corporate_l3_submitted_lifecycle')
    if 'PreviousFormData' not in payload:
        raise _UnsupportedMetadata('missing_corporate_l3_previous_encoding')
    previous = payload['PreviousFormData']
    if previous is not None:
        if type(previous) is not str:
            raise _UnsupportedMetadata('unsupported_corporate_l3_previous_encoding')
        previous = _corporate_json(previous)
        if previous is not None and not isinstance(previous, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l3_previous_shape')
    tables = proof['tables']
    if not isinstance(tables, list) or len(tables) != 2:
        raise _UnsupportedMetadata('unverified_corporate_l3_table_catalog')
    for index, table in enumerate(tables):
        structure = {'form': 'L3', 'component': _L3_OWNERS[index], 'groups': [_L3_GROUPS[index]]}
        if (not isinstance(table, dict)
                or set(table) != {'component', 'source_structure', 'headers', 'footer_spans'}
                or table['component'] != structure['component'] or table['source_structure'] != structure):
            raise _UnsupportedMetadata('unverified_corporate_l3_grid_owner')
    responses, dependencies = binding.get('responses'), binding.get('dependencies')
    footer_request = {'ReturnSheetRecordId': record['record_id']}
    if (not isinstance(responses, list) or len(responses) != 1
            or not isinstance(responses[0], dict) or set(responses[0]) != {'name', 'endpoint', 'requests'}
            or responses[0]['name'] != 'L3/domestic' or responses[0]['endpoint'] != CORPORATE_L3_GRID_URL
            or dependencies != [{'endpoint': CORPORATE_L3_FOOTER_URL, 'request_json': footer_request}]):
        raise _UnsupportedMetadata('unverified_corporate_l3_auxiliary_binding')
    requests = responses[0]['requests']
    if not isinstance(requests, list) or not 1 <= len(requests) <= 1000:
        raise _UnsupportedMetadata('missing_corporate_l3_page_requests')
    requests, initialization = _l3_initialization_partition(requests, proof)
    period = fields.get('TaxPeriodCode')
    for request in requests:
        if (not isinstance(request, dict) or set(request) != {'ReturnSheetRecordId', 'PeriodYear',
                'First', 'Rows', 'SortField', 'SortOrder', 'Filters', 'LanguageId'}
                or request['ReturnSheetRecordId'] != record['record_id']
                or request['LanguageId'] != 'id-ID'
                or not isinstance(period, str) or request['PeriodYear'] != period[-4:]
                or type(request['First']) is not int or request['First'] < 0
                or type(request['Rows']) is not int or request['Rows'] not in (10, 100, 50)
                or request['SortField'] != 'WithholdingSlipsDate'
                or type(request['SortOrder']) is not int or request['SortOrder'] != 1
                or request['Filters'] != []):
            raise _UnsupportedMetadata('unsupported_corporate_l3_page_request')
    requests = sorted(requests, key=lambda value: value['First'])
    page_sources, pages, expected = [], [], set()
    index_provenance, index_present = [], []
    for request in requests:
        key = (CORPORATE_L3_GRID_URL, _corporate_request_key(request))
        expected.add(key)
        packet = auxiliary_packets.get(key)
        source = packet['payload'] if packet is not None else None
        if not _active_grid_payload(source):
            raise _UnsupportedMetadata('unsupported_corporate_l3_page_payload')
        pages.append({'offset': request['First'], 'rows': request['Rows'],
                      'total': _corporate_integer(source['TotalRecords']), 'data': source['Data']})
        page_sources.append(packet['event'])
        index_provenance.extend(_unused_grid_index(source, packet['event'], 'L3'))
        index_present.append('Index' in source)
    footer_key = (CORPORATE_L3_FOOTER_URL, _corporate_request_key(footer_request))
    expected.add(footer_key)
    expected.update((CORPORATE_L3_GRID_URL, _corporate_request_key(query))
                    for query in initialization)
    # Rejected probes are declared negative evidence: their unconsumed replies
    # may be drain-captured with original custody and must be accounted for,
    # never treated as unbound extra packets.
    rejected_probes = proof.get('rejected_probes', [])
    expected.update((CORPORATE_L3_GRID_URL, _corporate_request_key(query))
                    for query in rejected_probes)
    _l3_rejected_probe_receipts(rejected_probes, requests, initialization,
                                pages, auxiliary_packets)
    if expected != {key for key in auxiliary_packets
                    if key[0] in (CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL)}:
        raise _UnsupportedMetadata('incomplete_corporate_l3_auxiliary_packets')
    footer = auxiliary_packets[footer_key]
    references = proof['references']
    if not isinstance(references, list) or len(references) != 4:
        raise _UnsupportedMetadata('missing_corporate_l3_reference_bindings')
    catalogs, sources, labels, seen_kinds = {}, {}, {}, set()
    for ref in references:
        if (not isinstance(ref, dict) or set(ref) != {'endpoint', 'method', 'sequences'}
                or ref['method'] != 'GET' or not isinstance(ref['sequences'], list) or not ref['sequences']):
            raise _UnsupportedMetadata('unsupported_corporate_l3_reference_binding')
        kind = next((kind for kind, url in CORPORATE_L3_REFERENCE_URLS.items() if url == ref['endpoint']), None)
        if kind is None or kind in seen_kinds:
            raise _UnsupportedMetadata('unsupported_corporate_l3_reference_binding')
        seen_kinds.add(kind)
        sequences = ref['sequences']
        if any(type(n) is not int or n <= 0 for n in sequences) or len(set(sequences)) != len(sequences):
            raise JsonSafetyError('Corporate L3 reference sequence is invalid or repeated')
        actual = {n for n, packet in reference_packets.items() if packet['event']['url'] == ref['endpoint']}
        if set(sequences) != actual or any(not reference_packets[n]['successful'] for n in actual):
            raise _UnsupportedMetadata('missing_or_failed_corporate_l3_catalog')
        source = reference_packets[sequences[0]]
        catalogs[kind] = _project_corporate_catalog(source['payload'], kind=kind,
            clock_interval=source['event'].get('clock_interval'))
        sources[kind], labels[kind] = source['event'], catalogs[kind]['lookups']
    if 'corporate_reference_providers' in event:
        from coretax_corporate_projection_l11c import bind_corporate_reference_catalogs
        catalogs = bind_corporate_reference_catalogs(references, reference_packets,
            kinds=tuple(CORPORATE_L3_REFERENCE_URLS), event=event, builds=proof['builds'])
        sources = {kind: catalog['source'] for kind, catalog in catalogs.items()}
        labels = {kind: catalog['lookups'] for kind, catalog in catalogs.items()}
    result = project_l3(root.get(_L3_ROOT), pages=pages, footer_payload=footer['payload'],
        headers=[t['headers'] for t in tables], footer_spans=[t['footer_spans'] for t in tables],
        tax_type=fields.get('TaxTypeCode'), locale=proof['locale'], timezone_name=proof['timezone'], labels=labels)
    receipts = _l3_initialization_receipts(initialization, requests, pages, page_sources, auxiliary_packets)
    if contracts is not None:
        contracts['L3'] = _l3_source_contract(root[_L3_ROOT],
            [{**page, 'has_index': present} for page, present in zip(pages, index_present, strict=True)],
            page_sources, footer, event, catalogs, sources, labels)
        if receipts:
            contracts['L3']['pagination_initialization'] = receipts
    for index, table in enumerate(result['tables']):
        table['source_structure'] = deepcopy(tables[index]['source_structure'])
    section['tables'], section['fields'] = result['tables'], result['fields']
    label_fields = {'CountryCode': 'COUNTRY_CODE', 'PayableCurrency': 'CURRENCY',
                    'IncomeCode': 'FOREIGN_INCOME_TYPE_CIT', 'TaxType': 'TAX_TYPE_BY_OTHER_PARTIES'}
    for entry in tuple(result['provenance']):
        source = (page_sources[entry['page_index']] if entry['source'] == 'grid'
                  else footer['event'] if entry['source'] == 'footer' else event)
        entry.update(response_sequence=source['sequence'],
                     container=['Payload', 'CurrentFormData'] if source is event else ['Payload'])
        kind = label_fields.get(entry['path'][-1]) if entry['rule'] == 'bound-reference-label' else None
        if kind is not None and entry['value'] in catalogs[kind]['selected']:
            result['provenance'].append({**deepcopy(catalogs[kind]['selected'][entry['value']]),
                'response_sequence': sources[kind]['sequence'], 'container': ['Payload'],
                'destination': deepcopy(entry['destination'])})
    for kind, catalog in catalogs.items():
        result['provenance'].extend({**entry, 'response_sequence': sources[kind]['sequence'],
            'container': ['Payload'], 'destination': {'table': 'L3', 'reference': kind}}
            for entry in catalog['provenance'])
    result['provenance'].extend(index_provenance)
    return {'form': 'L3', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance'],
            **({'visibility_binding': proof['visibility_binding']} if 'visibility_binding' in proof else {})}


def _l3_date(value, *, offline=False, domestic_jakarta_midnight=False):
    if value is None or offline and value == '':
        return ''
    if type(value) is not str or not (re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]'
            r'(?:\.[0-9]{1,3})?Z)?', value)
            or domestic_jakarta_midnight is True and not offline and re.fullmatch(
                r'[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00\+07:00', value)):
        raise _UnsupportedMetadata('unsupported_corporate_l3_date')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if not 1970 <= date.year <= 2100:
            raise ValueError('Unreviewed date range')
        date = date.replace(tzinfo=timezone.utc) if date.tzinfo is None else date
        return date.astimezone(timezone(timedelta(hours=7))).strftime('%d-%m-%Y')
    except (ValueError, OverflowError):
        raise _UnsupportedMetadata('unsupported_corporate_l3_date') from None


def _l3_check_probe_query_shape(query, canonical):
    if (not isinstance(query, dict) or set(query) != set(canonical)
            or query.get('First') != 0
            or type(query.get('Rows')) is not int or query['Rows'] not in (50, 100)
            or any(query[k] != canonical[k]
                   for k in canonical if k not in ('Rows', 'First'))):
        raise _UnsupportedMetadata('unsupported_corporate_l3_probe_query')


def _l3_probe_reply_contradicts(source, seed_rows, total, query):
    return (_active_grid_payload(source) and seed_rows is not None
            and _corporate_integer(source.get('TotalRecords')) == total
            and isinstance(source.get('Data'), list)
            and len(source['Data']) == min(query['Rows'], total)
            and source['Data'][:len(seed_rows)] == seed_rows)


def _l3_seed_packet_rows(initialization, requests, auxiliary_packets):
    """Resolve the verified seed packet, its sequence and seed rows for probe ordering."""
    seed_query = initialization[0] if initialization else requests[0]
    seed_packet = auxiliary_packets.get(
        (CORPORATE_L3_GRID_URL, _corporate_request_key(seed_query)))
    if seed_packet is None:
        raise _UnsupportedMetadata('unverified_corporate_l3_probe_receipt')
    seed_sequence = seed_packet['event']['sequence']
    seed_rows = None
    seed_source = seed_packet.get('payload')
    if _active_grid_payload(seed_source) and isinstance(seed_source.get('Data'), list):
        seed_rows = seed_source['Data']
    return seed_sequence, seed_rows


def _l3_tail_page_sequences(requests, auxiliary_packets):
    """Sequences of captured later-page (First>0) packets, used to bound probe placement."""
    tail_sequences = []
    for query in requests:
        if query.get('First', 0) > 0:
            packet = auxiliary_packets.get(
                (CORPORATE_L3_GRID_URL, _corporate_request_key(query)))
            if packet is not None:
                tail_sequences.append(packet['event']['sequence'])
    return tail_sequences


def _l3_rejected_probe_receipts(rejected, requests, initialization, pages, auxiliary_packets):
    """Validate rejected probes as exact negative evidence.

    A rejected probe is not a free pass to drop an arbitrary request from
    canonical validation. Every receipt must: be a First=0 Rows=50/100 query
    identical to the canonical page request except Rows/First; belong to at
    most two distinct probe sizes; be disjoint from published pages and
    initialization; have its own captured packet; sit in sequence between the
    seed and the first later page; and its captured reply must not be a fully
    valid adoptable page (that would contradict the recorded rejection).
    """
    if not rejected:
        return
    if not requests or not pages:
        raise _UnsupportedMetadata('unverified_corporate_l3_probe_receipt')
    canonical = requests[0]
    total = pages[0]['total']
    # Observer gate: probes start only at total >= _NATIVE_PROBE_MIN_TOTAL (100).
    if type(total) is not int or total < 100:
        raise _UnsupportedMetadata('unverified_corporate_l3_probe_receipt')
    seed_sequence, seed_rows = _l3_seed_packet_rows(
        initialization, requests, auxiliary_packets)
    page_keys = {_corporate_request_key(q) for q in requests}
    init_keys = {_corporate_request_key(q) for q in initialization}
    tail_sequences = _l3_tail_page_sequences(requests, auxiliary_packets)
    seen_sizes, seen_keys = set(), set()
    for query in rejected:
        _l3_check_probe_query_shape(query, canonical)
        key = _corporate_request_key(query)
        if key in seen_keys or key in page_keys or key in init_keys:
            raise _UnsupportedMetadata('unsupported_corporate_l3_probe_query')
        seen_keys.add(key)
        seen_sizes.add(query['Rows'])
        if len(seen_sizes) > 2:
            raise _UnsupportedMetadata('unsupported_corporate_l3_probe_query')
        packet = auxiliary_packets.get((CORPORATE_L3_GRID_URL, key))
        if packet is None:
            raise _UnsupportedMetadata('unverified_corporate_l3_probe_receipt')
        sequence = packet['event']['sequence']
        if sequence <= seed_sequence or (tail_sequences and sequence >= min(tail_sequences)):
            raise _UnsupportedMetadata('unverified_corporate_l3_probe_receipt')
        # A captured reply that is a complete adoptable page contradicts the
        # recorded failed attempt: the observer would have adopted it.
        source = packet.get('payload')
        if _l3_probe_reply_contradicts(source, seed_rows, total, query):
            raise _UnsupportedMetadata('contradictory_corporate_l3_probe_packet')


def _l3_initialization_partition(requests, proof):
    """Old-size packets are explicit dependencies; rejected probes are neither."""
    initialization = proof.get('pagination_initialization', [])
    rejected = proof.get('rejected_probes', [])
    if (not isinstance(initialization, list)
            or 'pagination_initialization' in proof and not initialization and not rejected
            or any(not isinstance(q, dict) for q in initialization)
            or not isinstance(rejected, list) or any(not isinstance(q, dict) for q in rejected)
            or any(not isinstance(q, dict) for q in requests)):
        raise _UnsupportedMetadata('invalid_corporate_l3_pagination_initialization')
    rejected_keys = {json.dumps(q, sort_keys=True) for q in rejected}
    init_keys = {json.dumps(q, sort_keys=True) for q in initialization}
    non10 = [q for q in requests if q.get('Rows') != 10
             and json.dumps(q, sort_keys=True) not in rejected_keys]
    if non10 == initialization:
        # Legacy: old-size packets are explicit dependencies, never pages.
        return [q for q in requests if q.get('Rows') == 10
                and json.dumps(q, sort_keys=True) not in rejected_keys], non10
    # Adopted probe plan: the observer proved one uniform 100/50 page sequence
    # read strictly after the single verified 10-row seed; the seed and any
    # earlier legacy packet stay explicit dependencies and the
    # probe pages publish. Rejected probes stay negative evidence in the
    # projection, never pages or dependencies.
    pages = [q for q in requests if json.dumps(q, sort_keys=True) not in init_keys
             and json.dumps(q, sort_keys=True) not in rejected_keys]
    if (initialization and _l3_seed_query(initialization[0])
            and all(not _l3_seed_query(q) for q in initialization[1:])
            and len({q.get('Rows') for q in pages}) == 1
            and all(q.get('Rows') in (100, 50) and type(q.get('First')) is int
                    and q['First'] >= 0 and q['First'] % q['Rows'] == 0 for q in pages)):
        return sorted(pages, key=lambda q: q['First']), initialization
    raise _UnsupportedMetadata('unbound_corporate_l3_pagination_initialization')


def _l3_seed_query(query):
    return (isinstance(query, dict) and query.get('Rows') == 10
            and query.get('First') == 0)


def _l3_initialization_sequence_order(initialization, sequences, page_sequence):
    """Pre-seed legacy packets precede the seed, which precedes published pages."""
    if (not isinstance(sequences, list) or len(sequences) != len(initialization)
            or type(page_sequence) is not int or page_sequence <= 0):
        return False
    if any(type(sequence) is not int or sequence <= 0 or sequence >= page_sequence
           for sequence in sequences):
        return False
    seeds = [index for index, query in enumerate(initialization)
             if _l3_seed_query(query)]
    if not seeds:
        return True
    if seeds != [0]:
        return False
    seed_sequence = sequences[0]
    return all(sequence < seed_sequence for sequence in sequences[1:])


def _l3_initialization_page_limit(initialization, page_sequences):
    if (not isinstance(page_sequences, list) or not page_sequences
            or any(type(sequence) is not int or sequence <= 0
                   for sequence in page_sequences)):
        return None
    if any(_l3_seed_query(query) for query in initialization):
        return min(page_sequences)
    return page_sequences[0]


def _l3_initialization_pages_limit(initialization, pages):
    if not isinstance(pages, list) or not pages:
        return None
    sequences = []
    for page in pages:
        if not isinstance(page, dict):
            return None
        sequences.append(page.get('sequence'))
    return _l3_initialization_page_limit(initialization, sequences)


def _l3_initialization_receipts_valid(initialization, receipts, *, contract,
                                      pages, bound):
    """Validate saved receipts and their pre-seed/adopted-page boundary."""
    if (not isinstance(receipts, list) or len(receipts) != len(initialization)
            or 'pagination_initialization' in contract and not receipts):
        return False
    page_limit = _l3_initialization_pages_limit(initialization, pages)
    if page_limit is None:
        return False
    sequences = []
    for receipt, query in zip(receipts, initialization, strict=True):
        if (not isinstance(receipt, dict) or set(receipt) != {'sequence', 'query_digest'}
                or receipt['query_digest'] != _corporate_contract_digest(query)
                or type(receipt['sequence']) is not int
                or receipt['sequence'] >= page_limit
                or not bound(receipt['sequence'], CORPORATE_L3_GRID_URL,
                             receipt['query_digest'])):
            return False
        sequences.append(receipt['sequence'])
    return _l3_initialization_sequence_order(initialization, sequences, page_limit)


def _l3_check_initialization_rows(rows, size, offset, total, pages, canonical_size):
    if not isinstance(rows, list) or len(rows) != min(size, total - offset):
        raise _UnsupportedMetadata('incomplete_corporate_l3_initialization_packet')
    for position, row in enumerate(rows, offset):
        page_index, local = divmod(position, canonical_size)
        canonical = pages[page_index]['data'][local]
        if (not isinstance(row, dict) or not isinstance(canonical, dict)
                or set(row) != set(canonical)
                or any(type(value) is not type(canonical[k]) or value != canonical[k]
                       for k, value in row.items())):
            raise _UnsupportedMetadata('corporate_l3_initialization_row_mismatch')


def _l3_initialization_receipts(initialization, requests, pages, page_sources, auxiliary_packets):
    if not initialization:
        return []
    if not requests or requests[0]['First'] != 0:
        raise _UnsupportedMetadata('missing_corporate_l3_initialization_seed')
    total = pages[0]['total']
    seed = requests[0]
    canonical_size = pages[0]['rows']
    receipts = []
    for query in initialization:
        size, offset = query.get('Rows'), query.get('First')
        if (set(query) != set(seed) or type(size) is not int or not 1 <= size <= 500
                or type(offset) is not int or offset < 0 or offset % size
                or offset >= max(total, 1)
                or any(query[k] != seed[k] for k in seed if k not in ('Rows', 'First'))):
            raise _UnsupportedMetadata('unsupported_corporate_l3_initialization_query')
        packet = auxiliary_packets.get((CORPORATE_L3_GRID_URL, _corporate_request_key(query)))
        source = packet['payload'] if packet is not None else None
        if (not _active_grid_payload(source) or _corporate_integer(source['TotalRecords']) != total
                or type(packet['event'].get('sequence')) is not int
                or packet['event']['sequence'] <= 0):
            raise _UnsupportedMetadata('unverified_corporate_l3_initialization_packet')
        rows = source['Data']
        if rows is None and total == 0:
            rows = []
        _l3_check_initialization_rows(
            rows, size, offset, total, pages, canonical_size)
        receipts.append({'sequence': packet['event']['sequence'],
                         'query_digest': _corporate_contract_digest(query)})
    page_limit = _l3_initialization_page_limit(
        initialization, [source['sequence'] for source in page_sources])
    if page_limit is None or not _l3_initialization_sequence_order(
            initialization, [receipt['sequence'] for receipt in receipts],
            page_limit):
        raise _UnsupportedMetadata('unverified_corporate_l3_initialization_packet')
    return receipts


def _l3_integer(value, *, nullish=False):
    # Reviewed external interface: only the nullish switch is admitted; the
    # bound helper's refuse_signed_zero knob stays internal to the leaf.
    return _CODES.integer(value, nullish=nullish)


def _l3_source_contract(form, pages, page_sources, footer, event, catalogs, sources, labels):
    """Enumerate required output and evidence from verified original operands.

    The existing pure projector has already validated source shapes, arithmetic
    and label domains. Read those unchanged originals, not its output or ledger.
    Hash entries incrementally: no second full L3 table or provenance list.
    """
    overseas = [] if form['IncomeOverseas'] is None else form['IncomeOverseas']
    primary = event['sequence']
    footer_sequence = footer['event']['sequence']
    amounts = footer['payload']
    base, references, inventory, indices = (sha256() for _ in range(4))
    counts = [0, 0, 0, 0]
    label_fields = {'CountryCode': 'COUNTRY_CODE', 'PayableCurrency': 'CURRENCY',
                    'IncomeCode': 'FOREIGN_INCOME_TYPE_CIT', 'TaxType': 'TAX_TYPE_BY_OTHER_PARTIES'}

    def evidence(value, path, dest, *, source='current', sequence=primary,
                 page_index=None, rule='literal-source', missing=False):
        item = {**_presence_evidence(value, path, missing=missing), 'source': source, 'destination': dest, 'rule': rule,
                'response_sequence': sequence,
                'container': ['Payload', 'CurrentFormData'] if source == 'current' else ['Payload']}
        if page_index is not None:
            item['page_index'] = page_index
        _l3_digest_add(base, item)
        counts[0] += 1
        kind = label_fields.get(path[-1]) if rule == 'bound-reference-label' else None
        # Match the existing literal-source selected-description ledger. A
        # reviewed bare tax label is rendered via its resolved catalog code,
        # while the complete original catalog inventory is still retained.
        if kind is not None and value in catalogs[kind]['selected']:
            _l3_digest_add(references, {**catalogs[kind]['selected'][value],
                'response_sequence': sources[kind]['sequence'], 'container': ['Payload'],
                'destination': dest})
            counts[1] += 1

    def number(value, fraction=0):
        return _number(value, fraction, locale='id-ID')

    def text(value):
        return '' if value is None else value

    def label(value, kind):
        return '' if value in (None, '') else labels[kind][value]

    for field in _L3_SCALARS:
        evidence(form.get(field), [_L3_ROOT, field], {'control': field}, missing=field not in form)
    arows = sha256()
    for index, row in enumerate(overseas):
        _l3_digest_add(arows, [str(index + 1), text(row['Name']), label(row['CountryCode'], 'COUNTRY_CODE'),
            _l3_date(row['DateOfTransaction'], offline=True), label(row['IncomeCode'], 'FOREIGN_INCOME_TYPE_CIT'),
            number(row['NetIncome']), number(row['PayableRupiah']), label(row['PayableCurrency'], 'CURRENCY'),
            number(row['AmountForeignCurrency'], 2), number(row['CreditCalculated'])])
        for column, field in enumerate(_L3_A_FIELDS, 1):
            evidence(row[field], [_L3_ROOT, 'IncomeOverseas', index, field],
                {'table': 'L3/overseas', 'row': index, 'column': column},
                rule='bound-reference-label' if field in label_fields
                else 'date-id-jakarta' if field == 'DateOfTransaction'
                else 'number-id-fraction-2' if field == 'AmountForeignCurrency'
                else 'number-id-fraction-0' if field in ('NetIncome', 'PayableRupiah', 'CreditCalculated')
                else 'literal-source')
    for field, column in zip(_L3_SCALARS[:3], (5, 6, 9)):
        evidence(form[field], [_L3_ROOT, field], {'table': 'L3/overseas', 'footer': 0, 'column': column},
                 rule='reconciled-model-ordered-sum')

    page_contracts = []
    for page_index, (page, source_event) in enumerate(zip(pages, page_sources, strict=True)):
        sequence, offset = source_event['sequence'], page['offset']
        body = sha256()
        for local, row in enumerate(page['data']):
            absolute = offset + local
            code = _L3_B_TAX_TYPE_BARE_LABELS.get(row['TaxType'], row['TaxType'])
            _l3_digest_add(body, [str(absolute + 1), text(row['Name']), text(row['TIN']),
                label(code, 'TAX_TYPE_BY_OTHER_PARTIES'), number(row['TaxBase']), number(row['IncomeTax']),
                text(row['WithholdingSlipsNumber']), _l3_date(row['WithholdingSlipsDate'], domestic_jakarta_midnight=True)])
            dest = {'table': 'L3/domestic', 'row': absolute}
            evidence(row['RecordId'], ['Data', local, 'RecordId'], dest,
                     source='grid', sequence=sequence, page_index=page_index, rule='non-displayed-row-key')
            for column, field in enumerate(_L3_B_FIELDS, 1):
                evidence(row[field], ['Data', local, field], {**dest, 'column': column},
                    source='grid', sequence=sequence, page_index=page_index,
                    rule='bound-reference-label' if field == 'TaxType' else 'date-id-jakarta'
                    if field == 'WithholdingSlipsDate' else 'number-id-fraction-0'
                    if field in ('TaxBase', 'IncomeTax') else 'literal-source')
            if set(row) == _L3_B_EXTENDED_FIELDS:
                for field in _L3_B_METADATA:
                    evidence(row[field], ['Data', local, field], {**dest, 'metadata': field},
                        source='grid', sequence=sequence, page_index=page_index,
                        rule='non-displayed-domestic-row-metadata')
        page_contracts.append({'sequence': sequence, 'offset': offset, 'rows': len(page['data']),
            **({} if source_event['request_json']['Rows'] == 10
               else {'page_size': source_event['request_json']['Rows']}),
            'total': page['total'], 'has_index': page['has_index'],
            'query_digest': _corporate_contract_digest(source_event['request_json']),
            'body_digest': body.hexdigest()})

    for field, value in amounts.items():
        dest = ({'table': 'L3/domestic', 'footer': 0, 'column': 4 if field == 'TaxBase' else 5}
                if field != 'IncomeTaxUsd' else {'hidden_control': 'OtherPartiesIncomeTaxWithheldUsd'})
        evidence(value, [field], dest, source='footer', sequence=footer_sequence,
                 rule='captured-footer-nullish-zero')
    for footer_index in (1, 2):
        dest = {'table': 'L3/domestic', 'footer': footer_index, 'column': 5}
        for index, row in enumerate(overseas):
            evidence(row['CreditCalculated'], [_L3_ROOT, 'IncomeOverseas', index, 'CreditCalculated'],
                     dest, rule='credit-sum-minus-refund')
        evidence(form.get('OverseasRefundPreviousYear'), [_L3_ROOT, 'OverseasRefundPreviousYear'],
                 dest, rule='credit-sum-minus-refund', missing='OverseasRefundPreviousYear' not in form)
        if footer_index == 2:
            evidence(amounts['IncomeTax'], ['IncomeTax'], dest, source='footer',
                     sequence=footer_sequence, rule='overseas-model-plus-footer-income-tax')
    for kind, catalog in catalogs.items():
        for entry in catalog['provenance']:
            _l3_digest_add(inventory, {**entry, 'response_sequence': sources[kind]['sequence'],
                'container': ['Payload'], 'destination': {'table': 'L3', 'reference': kind}})
            counts[2] += 1
    # The auxiliary page's optional null envelope Index is not a body field.
    for page, source_event in zip(pages, page_sources, strict=True):
        if page['has_index']:
            _l3_digest_add(indices, {**_evidence(None, ['Index']), 'response_sequence': source_event['sequence'],
                'container': ['Payload'], 'rule': 'unused-null-envelope-index',
                'destination': {'table': 'L3', 'metadata': 'Index'}})
            counts[3] += 1

    foreign = _l3_sum([_l3_sum(_l3_integer(row['CreditCalculated']) for row in overseas),
                       -_l3_integer(form.get('OverseasRefundPreviousYear'), nullish=True)])
    tax_base, tax = (_l3_integer(amounts[key], nullish=True) for key in ('TaxBase', 'IncomeTax'))
    footers = [[['', 'JUMLAH', number(form[_L3_SCALARS[0]]), number(form[_L3_SCALARS[1]]),
                 '', number(form[_L3_SCALARS[2]])]],
               [['JUMLAH', number(str(tax_base)), number(str(tax)), ''],
                ['KREDIT PAJAK LUAR NEGERI', '', number(str(foreign)), ''],
                ['JUMLAH KREDIT PAJAK', '', number(str(_l3_sum([foreign, tax]))), '']]]
    fields = [{'field': field, 'label': caption,
               'value': '' if form.get(field) is None else number(form[field]), 'group': _L3_GROUPS[0]}
              for field, caption in zip(_L3_SCALARS[3:5], _L3_CAPTIONS)]
    return {'version': 1, 'kind': 'corporate-l3-v1', 'primary_sequence': primary,
            'overseas': {'state': 'null' if form['IncomeOverseas'] is None else 'array',
                         'rows': len(overseas), 'body_digest': arows.hexdigest()},
            'pages': page_contracts, 'footer_sequence': footer_sequence,
            'footer_query_digest': _corporate_contract_digest(footer['event']['request_json']),
            'footer_digest': _corporate_contract_digest(footers), 'fields_digest': _corporate_contract_digest(fields),
            'ledger': [{'count': count, 'digest': digest.hexdigest()}
                       for count, digest in zip(counts, (base, references, inventory, indices), strict=True)]}


_l3_sum = _CODES.ordered_sum


def _l3_usd(value, *, nullish=False):
    # Foreign-currency (USD) amounts carry a 2-decimal fraction, unlike the
    # whole-rupiah controls. Never invent precision: reject beyond 2 decimals.
    return _CODES.decimal(value, places=2, nullish=nullish, nullish_value=Decimal(0))


def _l3_usd_exact(value, *, nullish=False):
    # Hidden USD totals (the footer callback and row metadata) keep the portal's
    # exact source lexeme. The observed portal emits up to 8 decimals, but the
    # contract is a bounded finite decimal (|value| <= _MAX_INTEGER) of any
    # scale, preserved exactly and never rounded. The 2-decimal scalar controls
    # stay on _l3_usd.
    return _CODES.decimal(value, places=None, nullish=nullish, nullish_value=Decimal(0))


def _l3_event_map(events, primary_sequence):
    """Validate and index events by sequence; None on malformed, duplicate or missing primary."""
    event_map = {}
    for item in events:
        if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
            return None
        event_map[item['sequence']] = item
    if primary_sequence not in event_map:
        return None
    return event_map


def l3_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    """Final L3 DTO check; independent source admission remains in the adapter."""
    if (not isinstance(section, dict) or section.get('name') != 'L3'
            or not isinstance(report, dict) or report.get('form') != 'L3' or report.get('kind') != 'corporate-l3-v1'
            or not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1
            or contract.get('kind') != report['kind'] or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence
            or not isinstance(coverage, dict) or coverage.get('complete') is not True
            or not isinstance(events, list) or not isinstance(binding, dict)):
        return False
    tables, fields, values = section.get('tables'), section.get('fields'), report.get('values')
    overseas, pages, ledger = contract.get('overseas'), contract.get('pages'), contract.get('ledger')
    if (not isinstance(tables, list) or len(tables) != 2 or not isinstance(fields, list)
            or not isinstance(values, list) or not isinstance(overseas, dict)
            or overseas.get('state') not in ('null', 'array')
            or not isinstance(pages, list) or not 1 <= len(pages) <= 1000
            or not isinstance(ledger, list) or len(ledger) != 4):
        return False
    try:
        spans = _L3_FOOTER_SPANS
        footers, totals = [], []
        for index, table in enumerate(tables):
            if not isinstance(table, dict):
                return False
            count, rows, footer = table.get('body_row_count'), table.get('rows'), table.get('footer')
            if (table.get('name') != ('L3/overseas', 'L3/domestic')[index]
                    or table.get('headers') != _L3_HEADERS[index] or table.get('footer_spans') != spans[index]
                    or table.get('source_structure') != {'form': 'L3', 'component': _L3_OWNERS[index],
                                                         'groups': [_L3_GROUPS[index]]}
                    or table.get('complete') is not True
                    or type(count) is not int or not 0 <= count <= 100000
                    or type(table.get('source_total')) is not int or table['source_total'] != count
                    or not isinstance(rows, list) or not isinstance(footer, list)
                    or len(footer) != (1 if index == 0 else 3) or len(rows) != count + len(footer)
                    or _corporate_contract_digest(rows[count:]) != _corporate_contract_digest(footer)):
                return False
            totals.append(count)
            footers.append(footer)
        if (type(overseas.get('rows')) is not int or overseas['rows'] != totals[0]
                or overseas['state'] == 'null' and totals[0] != 0
                or _l3_stream_digest(islice(tables[0]['rows'], totals[0])) != overseas.get('body_digest')
                or _corporate_contract_digest(footers) != contract.get('footer_digest')
                or _corporate_contract_digest(fields) != contract.get('fields_digest')):
            return False
        # L3 uses auxiliary responses/dependencies, not the generic grid
        # coverage list. Bind every compact page to the observed exact request
        # inventory and the verified event selected by the adapter.
        responses, dependencies = binding.get('responses'), binding.get('dependencies')
        if (not isinstance(responses, list) or len(responses) != 1
                or not isinstance(dependencies, list) or len(dependencies) != 1):
            return False
        requests = responses[0]['requests']
        if not isinstance(requests, list):
            return False
        requests, initialization = _l3_initialization_partition(requests, binding.get('projection', {}))
        if len(requests) != len(pages):
            return False
        requests = sorted(requests, key=lambda request: request['First'])
        event_map = _l3_event_map(events, primary_sequence)
        if event_map is None:
            return False
        seen = {primary_sequence}

        def bound(sequence, url, query_digest):
            if type(sequence) is not int or sequence <= 0 or sequence in seen:
                return False
            source = event_map.get(sequence, {})
            if (source.get('url') != url or source.get('method') != 'POST'
                    or type(source.get('status')) is not int or not 200 <= source['status'] < 300
                    or _corporate_contract_digest(source.get('request_json')) != query_digest):
                return False
            seen.add(sequence)
            return True

        receipts = contract.get('pagination_initialization', [])
        if not _l3_initialization_receipts_valid(
                initialization, receipts, contract=contract,
                pages=pages, bound=bound):
            return False
        cursor = 0
        page_size = requests[0].get('Rows')
        if type(page_size) is not int or page_size not in (10, 100, 50):
            return False
        for page, request in zip(pages, requests, strict=True):
            if not isinstance(page, dict) or not isinstance(request, dict):
                return False
            count, offset, total = page.get('rows'), page.get('offset'), page.get('total')
            if (type(count) is not int or type(offset) is not int or offset != cursor
                    or type(total) is not int or total != totals[1]
                    or type(page.get('has_index')) is not bool
                    or type(request.get('First')) is not int or request['First'] != cursor
                    or type(request.get('Rows')) is not int or request['Rows'] != page_size
                    or request['Rows'] != 10 and page.get('page_size') != page_size
                    or not 0 <= count == min(page_size, total - cursor)
                    or count == 0 and (total != 0 or len(pages) != 1)
                    or _corporate_contract_digest(request) != page.get('query_digest')
                    or not bound(page.get('sequence'), CORPORATE_L3_GRID_URL, page.get('query_digest'))
                    or _l3_stream_digest(tables[1]['rows'][cursor:cursor + count]) != page.get('body_digest')):
                return False
            cursor += count
        if (cursor != totals[1]
                or _corporate_contract_digest(dependencies[0]['request_json']) != contract.get('footer_query_digest')
                or not bound(contract.get('footer_sequence'), CORPORATE_L3_FOOTER_URL,
                             contract.get('footer_query_digest'))):
            return False
        # Exact ordered partition, no omitted, duplicated or extra evidence.
        # Each hash consumes only one entry at a time, including large L3-B.
        iterator = iter(values)
        consumed = 0
        # The selected sequence in the compact page/footers must also match
        # each retained direct operand, even when an identical query repeated.
        def direct_entries(entries):
            for entry in entries:
                source = entry['source']
                if source == 'grid':
                    page_index = entry.get('page_index')
                    if type(page_index) is not int or not 0 <= page_index < len(pages):
                        raise ValueError('Invalid L3 evidence page')
                    sequence = pages[page_index]['sequence']
                elif source == 'footer':
                    sequence = contract['footer_sequence']
                elif source == 'current':
                    sequence = primary_sequence
                else:
                    raise ValueError('Invalid L3 evidence source')
                if type(entry.get('response_sequence')) is not int or entry['response_sequence'] != sequence:
                    raise ValueError('Invalid L3 evidence sequence')
                yield entry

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
                expected_indices = ({**_evidence(None, ['Index']), 'response_sequence': page['sequence'],
                    'container': ['Payload'], 'rule': 'unused-null-envelope-index',
                    'destination': {'table': 'L3', 'metadata': 'Index'}}
                    for page in pages if page['has_index'])
                if (count != sum(page['has_index'] for page in pages)
                        or _l3_stream_digest(expected_indices) != part.get('digest')):
                    return False
            if _l3_stream_digest(entries) != part.get('digest'):
                return False
            consumed += count
        return consumed == len(values)
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, RecursionError):
        return False


def project_l3(form, *, pages, footer_payload, headers, footer_spans, tax_type, locale,
               timezone_name, labels):
    """Pure consumer projection; callers must separately prove every packet/owner.

    Normalized page bounds are metadata, never original business identifiers.
    This helper grants no native eligibility or reference/footer transport access.
    """
    spans = _L3_FOOTER_SPANS
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or timezone_name != 'Asia/Jakarta'
            or headers != _L3_HEADERS or footer_spans != spans
            or not isinstance(form, dict) or set(form) - {'IncomeOverseas', *_L3_SCALARS}
            or not ({'IncomeOverseas'} | set(_L3_SCALARS) - {'OverseasRefundPreviousYear'}) <= set(form)
            or not isinstance(labels, dict) or set(labels) != set(_L3_LABELS)
            or any(not isinstance(labels[k], dict) for k in _L3_LABELS)):
        raise _UnsupportedMetadata('unverified_corporate_l3_source_structure')
    overseas = [] if form['IncomeOverseas'] is None else form['IncomeOverseas']
    if not isinstance(overseas, list) or len(overseas) > 100000:
        raise _UnsupportedMetadata('unsupported_corporate_l3_overseas_body')
    if (not isinstance(footer_payload, dict) or set(footer_payload) != {'TaxBase', 'IncomeTax', 'IncomeTaxUsd'}
            or not isinstance(pages, list) or not 1 <= len(pages) <= 1000):
        raise _UnsupportedMetadata('missing_corporate_l3_footer_or_pages')
    provenance, arows, brows = [], [], []

    def evidence(value, path, destination, *, source='current', page_index=None, rule='literal-source', missing=False):
        item = {**_presence_evidence(value, path, missing=missing), 'source': source, 'destination': destination, 'rule': rule}
        if page_index is not None:
            item['page_index'] = page_index
        provenance.append(item)

    def text(value):
        return _CODES.text(value)

    def label(value, kind, *, offline=False):
        if offline and (value is None or type(value) is str and value == ''):
            return ''
        if (type(value) is not str or not value or type(labels[kind].get(value)) is not str
                or not labels[kind][value].strip()):
            raise _UnsupportedMetadata('missing_corporate_l3_reference_label')
        return labels[kind][value]

    def number(value, fraction=0):
        _l3_integer(value)
        return _number(value, fraction, locale=locale)

    for field in _L3_SCALARS:
        value = form.get(field)
        if field.endswith('Usd'):
            _l3_usd(value, nullish=True)
        else:
            _l3_integer(value, nullish=True)
        evidence(value, [_L3_ROOT, field], {'control': field}, missing=field not in form)
    sums = []
    for field, reported in zip(('NetIncome', 'PayableRupiah', 'CreditCalculated'), _L3_SCALARS[:3]):
        if any(not isinstance(row, dict) or set(row) != set(_L3_A_FIELDS) for row in overseas):
            raise _UnsupportedMetadata('unsupported_corporate_l3_overseas_row')
        total = _l3_sum(_l3_integer(row[field]) for row in overseas)
        if _l3_integer(form[reported]) != total:
            raise _UnsupportedMetadata('unreconciled_corporate_l3_overseas_total')
        sums.append(total)
    foreign_credit = _l3_sum([sums[2], -_l3_integer(form.get('OverseasRefundPreviousYear'), nullish=True)])
    for index, row in enumerate(overseas):
        arows.append([str(index + 1), text(row['Name']), label(row['CountryCode'], 'COUNTRY_CODE', offline=True),
            _l3_date(row['DateOfTransaction'], offline=True), label(row['IncomeCode'], 'FOREIGN_INCOME_TYPE_CIT', offline=True),
            number(row['NetIncome']), number(row['PayableRupiah']), label(row['PayableCurrency'], 'CURRENCY', offline=True),
            number(row['AmountForeignCurrency'], 2), number(row['CreditCalculated'])])
        for column, field in enumerate(_L3_A_FIELDS, 1):
            evidence(row[field], [_L3_ROOT, 'IncomeOverseas', index, field],
                     {'table': 'L3/overseas', 'row': index, 'column': column},
                     rule='bound-reference-label' if field in ('CountryCode', 'IncomeCode', 'PayableCurrency')
                     else 'date-id-jakarta' if field == 'DateOfTransaction'
                     else 'number-id-fraction-2' if field == 'AmountForeignCurrency'
                     else 'number-id-fraction-0' if field in ('NetIncome', 'PayableRupiah', 'CreditCalculated')
                     else 'literal-source')
    for field, column in zip(_L3_SCALARS[:3], (5, 6, 9)):
        evidence(form[field], [_L3_ROOT, field], {'table': 'L3/overseas', 'footer': 0, 'column': column},
                 rule='reconciled-model-ordered-sum')
    total = None
    for page_index, page in enumerate(pages):
        if (not isinstance(page, dict) or set(page) != {'offset', 'rows', 'total', 'data'}
                or any(type(page[k]) is not int for k in ('offset', 'rows', 'total'))
                or page['rows'] not in (10, 25, 50, 100, 250, 500)
                or not 0 <= page['total'] <= 100000 or page['offset'] != len(brows)
                or page['offset'] > page['total'] or not isinstance(page['data'], list)
                or len(page['data']) != min(page['rows'], page['total'] - page['offset'])
                or total is not None and total != page['total']
                or page_index and page['offset'] == page['total']):
            raise _UnsupportedMetadata('incomplete_corporate_l3_pages')
        total = page['total']
        for local_index, row in enumerate(page['data']):
            row_values, extended = project_l3_domestic_row(row, len(brows) + 1, labels['TAX_TYPE_BY_OTHER_PARTIES'])
            brows.append(row_values)
            evidence(row['RecordId'], ['Data', local_index, 'RecordId'],
                {'table': 'L3/domestic', 'row': len(brows) - 1}, source='grid', page_index=page_index,
                rule='non-displayed-row-key')
            for column, field in enumerate(_L3_B_FIELDS, 1):
                evidence(row[field], ['Data', local_index, field],
                    {'table': 'L3/domestic', 'row': len(brows) - 1, 'column': column}, source='grid', page_index=page_index,
                    rule='bound-reference-label' if field == 'TaxType' else 'date-id-jakarta'
                    if field == 'WithholdingSlipsDate' else 'number-id-fraction-0'
                    if field in ('TaxBase', 'IncomeTax') else 'literal-source')
            if extended:
                for field in _L3_B_METADATA:
                    path = ['Data', local_index, field]
                    destination = {'table': 'L3/domestic', 'row': len(brows) - 1, 'metadata': field}
                    if field == 'IsManually':
                        # Only the reviewed literal true is admitted above. Do not
                        # widen shared Masa scalar evidence to accept booleans.
                        provenance.append({'path': path, 'type': 'boolean', 'value': row[field],
                            'source': 'grid', 'page_index': page_index, 'destination': destination,
                            'rule': 'non-displayed-domestic-row-metadata'})
                    else:
                        evidence(row[field], path, destination, source='grid', page_index=page_index,
                                 rule='non-displayed-domestic-row-metadata')
    if len(brows) != total:
        raise _UnsupportedMetadata('incomplete_corporate_l3_pages')
    amounts = {key: (_l3_usd_exact(value, nullish=True) if key == 'IncomeTaxUsd'
                     else _l3_integer(value, nullish=True)) for key, value in footer_payload.items()}
    credit = _l3_sum([foreign_credit, amounts['IncomeTax']])
    _l3_sum([foreign_credit, amounts['IncomeTaxUsd']])  # The same callback writes the hidden USD total.
    for field, value in footer_payload.items():
        destination = ({'table': 'L3/domestic', 'footer': 0, 'column': 4 if field == 'TaxBase' else 5}
                       if field != 'IncomeTaxUsd' else {'hidden_control': 'OtherPartiesIncomeTaxWithheldUsd'})
        evidence(value, [field], destination, source='footer', rule='captured-footer-nullish-zero')
    for footer_index in (1, 2):
        destination = {'table': 'L3/domestic', 'footer': footer_index, 'column': 5}
        for index, row in enumerate(overseas):
            evidence(row['CreditCalculated'], [_L3_ROOT, 'IncomeOverseas', index, 'CreditCalculated'],
                     destination, rule='credit-sum-minus-refund')
        evidence(form.get('OverseasRefundPreviousYear'), [_L3_ROOT, 'OverseasRefundPreviousYear'],
                 destination, rule='credit-sum-minus-refund', missing='OverseasRefundPreviousYear' not in form)
        if footer_index == 2:
            evidence(footer_payload['IncomeTax'], ['IncomeTax'], destination, source='footer',
                     rule='overseas-model-plus-footer-income-tax')
    def render(value):
        return _number(str(value), 0, locale=locale)

    afooter = [['', 'JUMLAH', number(form[_L3_SCALARS[0]]), number(form[_L3_SCALARS[1]]),
                '', number(form[_L3_SCALARS[2]])]]
    bfooter = [['JUMLAH', render(amounts['TaxBase']), render(amounts['IncomeTax']), ''],
        ['KREDIT PAJAK LUAR NEGERI', '', render(foreign_credit), ''], ['JUMLAH KREDIT PAJAK', '', render(credit), '']]
    tables = []
    for index, (body, footer) in enumerate(((arows, afooter), (brows, bfooter))):
        tables.append({'name': ('L3/overseas', 'L3/domestic')[index], 'headers': list(headers[index]),
            'rows': body + footer, 'footer': footer, 'footer_spans': deepcopy(spans[index]),
            'body_row_count': len(body), 'source_total': len(body), 'complete': True})
    fields = [{'field': field, 'label': caption,
               'value': ('' if form.get(field) is None else number(form.get(field))),
               'group': 'A. PENGHASILAN DARI LUAR NEGERI'}
              for field, caption in zip(_L3_SCALARS[3:5], _L3_CAPTIONS)]
    return {'tables': tables, 'fields': fields, 'provenance': provenance}


def project_l3_domestic_row(row, ordinal, labels):
    """Render the reviewed L3-B row without granting capture or transport authority."""
    def text(value):
        return _CODES.text(value)

    def number(value):
        _l3_integer(value)
        return _number(value, 0, locale='id-ID')

    def label(value):
        if type(value) is not str or not value or type(labels.get(value)) is not str or not labels[value].strip():
            raise _UnsupportedMetadata('missing_corporate_l3_reference_label')
        return labels[value]

    if not isinstance(row, dict) or set(row) not in (_L3_B_ROW_FIELDS, _L3_B_EXTENDED_FIELDS):
        raise _UnsupportedMetadata('unsupported_corporate_l3_domestic_row')
    extended = set(row) == _L3_B_EXTENDED_FIELDS
    if extended:
        # The pinned grid emits two proved variants: manual rows
        # (IsManually true, a null TableSource) and grid-sourced rows
        # (IsManually false, one of the two pinned source grids) with a
        # bounded nonnegative USD lexeme. Admit exactly those; the
        # cross-product (a manual row naming a grid source, or a
        # grid-sourced row with a null source), negative USD, nonzero
        # Index, non-null Action and malformed/unproved values are
        # inconsistent and refuse. A manually entered USD amount is
        # unproved by the pinned consumer, so manual rows keep the
        # traditional zero-only contract; only grid-sourced rows carry
        # a nonzero (fractional) USD lexeme.
        try:
            usd = _l3_usd_exact(row['IncomeTaxUsd'])
            index_ok = _l3_integer(row['Index']) == 0
        except _UnsupportedMetadata:
            raise _UnsupportedMetadata('unsupported_corporate_l3_domestic_row') from None
        if (type(row['IsManually']) is not bool
                or type(row['TableSource']) not in (str, type(None))
                or row['TableSource'] not in _L3_B_TABLE_SOURCES
                or row['Action'] is not None or not index_ok
                or usd < 0):
            raise _UnsupportedMetadata('unsupported_corporate_l3_domestic_row')
        if row['IsManually'] is True:
            # A manual row has no grid source and no proved USD amount.
            if row['TableSource'] is not None or usd != 0:
                raise _UnsupportedMetadata('unsupported_corporate_l3_domestic_row')
        elif row['TableSource'] not in _L3_B_GRID_SOURCES:
            # A grid-sourced row names one of the two pinned source grids.
            raise _UnsupportedMetadata('unsupported_corporate_l3_domestic_row')
    text(row['RecordId'])
    # Reviewed bare labels use the same verified catalog as literal codes.
    tax_type = row['TaxType']
    tax_type = (_L3_B_TAX_TYPE_BARE_LABELS.get(tax_type, tax_type)
                if type(tax_type) is str else tax_type)
    return [str(ordinal), text(row['Name']), text(row['TIN']),
        label(tax_type), number(row['TaxBase']), number(row['IncomeTax']),
        text(row['WithholdingSlipsNumber']),
        _l3_date(row['WithholdingSlipsDate'], domestic_jakarta_midnight=True)], extended
