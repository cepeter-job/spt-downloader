"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy
from decimal import Decimal, DecimalException
from hashlib import sha256
from itertools import islice

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _corporate_contract_digest,
    _l3_digest_add,
    _l3_stream_digest,
    bind_form_codes,
)
from coretax_json import (
    CORPORATE_L4_FOOTER_URL,
    CORPORATE_L4_GRID_URL,
    CORPORATE_L4_REFERENCE_URLS,
    L4_CATALOG_MAX_BYTES,
    ORIGIN,
    JsonSafetyError,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_integer,
    _corporate_request_key,
)
from coretax_masa_bindings import _decimal, _evidence, _number

_CODES = bind_form_codes(text_code='unsupported_corporate_l4_text')

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins pin/url calls in _apply_l4 (tests monkeypatch
# projection._current_urls/_corporate_pins), for the
# bind_corporate_reference_catalogs observer seam in _apply_l4 (the passive
# catalogs observer test monkeypatches projection.bind_corporate_reference_catalogs,
# so this stays late-bound on _core instead of direct-importing it like l10a), and
# for the inline project_l4 lazy self-call. The endgame removes this bridge once
# the observer/pin/self-call seams repoint.

L4_ROOT = 'ListOfIncomeSubjectToFinalTaxAndNonTaxableObject'
L4_GRID_NAME = 'L4/l4-table-a-grid'
L4_FINAL_TABLE = 'L4/final-income'
L4_EXCLUDED_TABLE = 'L4/non-taxable-object'
# Approved block headers, spelled exactly as the template header rows 2 and 8.
L4_A_HEADERS = ['NPWP PEMOTONG/PEMUNGUT', 'NAMA PEMOTONG/PEMUNGUT', 'KODE OBJEK PAJAK',
    'OBJEK PAJAK', 'DASAR PENGENAAN PAJAK (Rupiah)', 'TINGKAT (%)',
    'PPH FINAL TERUTANG (Rupiah)']
L4_B_HEADERS = ['NO.', 'KODE', 'JENIS PENGHASILAN', 'SUMBER PENGHASILAN',
    'PENGHASILAN BRUTO(Rp)']
# Physical source footer cells, not template-expanded seven/five-cell rows.
# The pinned ui-grid has spacing disabled; the offline B row has a blank No.
# cell followed by the three-column JUMLAH label and its amount.
L4_A_SPANS = [[4, 1, 1, 1]]
L4_B_SPANS = [[1, 3, 1]]
L4_ROOT_FIELDS = frozenset(('TotalTaxBase', 'TotalFinalIncomeTaxPayable',
    'TotalFinalIncomeTaxPayableUsd', 'TotalGrossIncome', 'ListOfIncomeExcludedFromIncomeTax'))
L4_FOOTER_FIELDS = frozenset(('TaxBase', 'IncomeTax', 'TaxBaseUsd', 'IncomeTaxUsd'))
L4_CATALOG_KINDS = ('TAX_OBJECT_CODE', 'INCOME_EXCLUDED_FROM_TAX_FOR_CIT')
L4_REACQUIRED_KIND = 'corporate-l4-reacquired-v1'
_L4_A_COLUMNS = ('TIN', 'Name', 'TaxObjectCode', 'TaxBase', 'TaxRate', 'IncomeTax')
_L4_A_METADATA = frozenset(('TaxObject', 'TaxBaseUsd', 'IncomeTaxUsd', 'Index',
                            'RecordId', 'IsManually', 'TableSource', 'Action'))
# Withholding-slip-sourced L4 A rows carry these extra read-only fields. They are
# not projected into any destination; they are evidenced as unused row metadata
# only, so their presence must not force a whole-record fallback.
_L4_A_EXTRA_METADATA = frozenset(('WithholdingDate', 'WithholdingSlipsAggregateIdentifier'))
_L4_B_COLUMNS = ('TaxObjectCode', 'TypeOfIncome', 'IncomeSource', 'GrossIncome')
# Non-displayed USD metadata (row TaxBaseUsd/IncomeTaxUsd, root
# TotalFinalIncomeTaxPayableUsd/TotalTaxBaseUsd, footer TaxBaseUsd/IncomeTaxUsd)
# carries finite, nonnegative exchange-rate precision up to eight decimal places.
# It is validated but never rendered or summed; the original lexeme is preserved.
_L4_USD_DECIMALS = 8
_L4_REVIEWED_GRID_SIZES = (10, 25, 50, 100, 250, 500)


def _apply_l4(binding, section, observed_forms, *, root, payload, record, event,
              auxiliary_packets, reference_packets=None, contracts=None):
    proof = binding['projection']
    reacquired = isinstance(proof, dict) and proof.get('kind') == L4_REACQUIRED_KIND
    strong = reacquired or (isinstance(proof, dict) and proof.get('kind') == 'corporate-l4-populated-v2')
    builds = proof.get('builds') if isinstance(proof, dict) else None
    # Call-time allowlist for both profiles: the gate may have re-measured the
    # bundle mid-run, so import-time URLs would refuse a fresh proof.
    cit_url, main_url, vendor_url = _core._current_urls()
    urls = {cit_url, main_url, vendor_url} if strong else {cit_url}
    approved = (_core._corporate_pins((cit_url, main_url, vendor_url)) if strong
                else {cit_url: _core._corporate_pins((cit_url,)).get(cit_url)})
    keys = {'kind', 'builds', 'route', 'tables'} | ({'locale', 'timezone', 'references',
        'visibility_binding'} if strong else set())
    if (not isinstance(proof, dict) or set(proof) != keys
            or proof['kind'] not in ('corporate-l4-v1', 'corporate-l4-populated-v2', L4_REACQUIRED_KIND)
            or not isinstance(builds, dict) or set(builds) != urls or set(approved) != urls
            or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value)
                   for mapping in (approved, builds) for value in mapping.values())
            or builds != approved or proof['tables'] != l4_tables()
            or any(type(span) is not int for table in proof['tables']
                   for row in table['footer_spans'] for span in row)
            or proof['route'] != event['frame_url']
            or binding.get('paths') != [[L4_ROOT]] or binding.get('responses')):
        raise _UnsupportedMetadata('unverified_corporate_l4_binding')
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    fields = record.get('source_fields', {})
    period = fields.get('TaxPeriodCode')
    if (record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model
            or fields.get('TaxTypeCode') != 'ICT_RCIT'
            or type(period) is not str or not re.fullmatch(r'0112[0-9]{4}', period)):
        raise _UnsupportedMetadata('unverified_corporate_l4_submitted_lifecycle')
    catalogs, sources, labels = {}, {}, None
    if strong:
        acquired = (event.get('corporate_reference_providers') or {}).get('l4_acquisition', {})
        if bool(acquired) != reacquired:
            raise _UnsupportedMetadata('unverified_corporate_l4_acquisition')
        route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
            str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                    fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
        # Submitted Amendment NNN is source-proven for the current View with
        # observed original catalogs. Active catalog reacquisition remains
        # Normal-only, matching its browser-side owner gate.
        if (proof['route'] != route or proof['locale'] != 'id-ID' or proof['timezone'] != 'Asia/Jakarta'
                or event.get('component_lifetime') is None or (reacquired and model != 'NORMAL')
                or proof['visibility_binding'] != 'current-induk-enabled-v1'
                or fields.get('ReturnSheetTypeCode') != 'ICT_RCITR'
                or fields.get('ReturnSheetModel') != literal
                or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]
                or any(key not in payload or payload[key] is not None
                       for key in ('PreviousFormData', 'LastSubmittedFormData'))):
            raise _UnsupportedMetadata('unverified_corporate_l4_populated_lifecycle')
        from coretax_corporate_projection_l11c import bind_corporate_reference_catalogs
        catalogs = bind_corporate_reference_catalogs(proof['references'], reference_packets or {},
            kinds=L4_CATALOG_KINDS, event=event, builds=builds)
        for kind, catalog in catalogs.items():
            sequence = acquired.get(CORPORATE_L4_REFERENCE_URLS[kind])
            if sequence is not None and (catalog['sequences'] != [sequence]
                                         or catalog['source']['bytes'] > L4_CATALOG_MAX_BYTES):
                raise JsonSafetyError('Corporate L4 acquired response contradicts original custody')
        sources = {kind: catalog['source'] for kind, catalog in catalogs.items()}
        labels = {kind: catalog['lookups'] for kind, catalog in catalogs.items()}
    grids = binding.get('grids')
    if (not isinstance(grids, list) or len(grids) != 1 or not isinstance(grids[0], dict)
            or set(grids[0]) != {'name', 'endpoint', 'pages'}
            or grids[0]['name'] != L4_GRID_NAME or grids[0]['endpoint'] != CORPORATE_L4_GRID_URL
            or not isinstance(grids[0]['pages'], list)
            or not 1 <= len(grids[0]['pages']) <= (1000 if strong else 1)):
        raise _UnsupportedMetadata('unverified_corporate_l4_grid_binding')
    requests = []
    for declaration in grids[0]['pages']:
        if not isinstance(declaration, dict) or set(declaration) != {'request_json', 'offset'}:
            raise _UnsupportedMetadata('unverified_corporate_l4_grid_binding')
        request = declaration['request_json']
        if (not isinstance(request, dict)
                or set(request) != {'ReturnSheetRecordId', 'LanguageId', 'First', 'Rows',
                                    'SortField', 'SortOrder', 'Filters', 'PeriodYear'}
                or request['ReturnSheetRecordId'] != record['record_id']
                or request['LanguageId'] != 'id-ID' or type(request['First']) is not int
                or request['First'] < 0 or (not strong and request['First'] != 0)
                or type(declaration['offset']) is not int or declaration['offset'] != request['First']
                or type(request['Rows']) is not int or request['Rows'] not in (10, 25, 50, 100, 250, 500)
                or request['SortField'] != '' or type(request['SortOrder']) is not int
                or request['SortOrder'] != 1 or request['Filters'] != [] or request['PeriodYear'] != period[-4:]):
            raise _UnsupportedMetadata('unsupported_corporate_l4_page_request')
        requests.append(request)
    requests.sort(key=lambda value: value['First'])
    dependencies = binding.get('dependencies')
    if (not isinstance(dependencies, list) or not 1 <= len(dependencies) <= 2
            or any(not isinstance(item, dict) or set(item) != {'endpoint', 'request_json'}
                   or item['endpoint'] != CORPORATE_L4_FOOTER_URL
                   or item['request_json'] not in ({'ReturnSheetRecordId': record['record_id']},
                       {'ReturnSheetRecordId': record['record_id'], 'PeriodYear': period[-4:]})
                   for item in dependencies)):
        raise _UnsupportedMetadata('unverified_corporate_l4_footer_binding')
    grid_keys = [(CORPORATE_L4_GRID_URL, _corporate_request_key(request)) for request in requests]
    footer_keys = [(CORPORATE_L4_FOOTER_URL, _corporate_request_key(item['request_json']))
                   for item in dependencies]
    if (len(set(grid_keys)) != len(grid_keys) or len(set(footer_keys)) != len(footer_keys)
            or {*grid_keys, *footer_keys} != {key for key in auxiliary_packets
                if key[0] in (CORPORATE_L4_GRID_URL, CORPORATE_L4_FOOTER_URL)}):
        raise _UnsupportedMetadata('incomplete_corporate_l4_auxiliary_packets')
    pages, page_sources, values = [], [], []
    for request, key in zip(requests, grid_keys):
        grid = auxiliary_packets[key]
        source = grid['payload']
        if (not isinstance(source, dict) or set(source) != {'TotalRecords', 'Data', 'Index'}
                or source['Index'] is not None or not isinstance(source['Data'], list)):
            raise _UnsupportedMetadata('unsupported_corporate_l4_page_payload')
        pages.append({'offset': request['First'], 'rows': request['Rows'],
                      'total': _corporate_integer(source['TotalRecords']), 'data': source['Data']})
        page_sources.append(grid['event'])
        for field in ('TotalRecords', 'Index'):
            values.append({**_evidence(source[field], [field]), 'source': 'grid',
                'response_sequence': grid['event']['sequence'], 'container': ['Payload'],
                'rule': 'original-grid-envelope'})
        if not source['Data']:
            values.append({'path': ['Data'], 'type': 'array', 'value': [], 'source': 'grid',
                'response_sequence': grid['event']['sequence'], 'container': ['Payload'],
                'rule': 'original-empty-grid-body'})
    for key in footer_keys:
        footer = auxiliary_packets[key]
        result = project_l4(root.get(L4_ROOT), footer=footer['payload'], pages=pages,
                            tax_type=fields['TaxTypeCode'], locale='id-ID', labels=labels)
        for entry in result['provenance']:
            source = (event if entry['source'] == 'current' else
                      page_sources[entry['page_index']] if entry['source'] == 'grid' else footer['event'])
            entry.update(response_sequence=source['sequence'],
                         container=['Payload', 'CurrentFormData'] if source is event else ['Payload'])
            if key == footer_keys[0] or entry['source'] == 'footer':
                values.append(entry)
            kind = entry.get('reference_kind')
            if kind is not None and key == footer_keys[0]:
                values.append({**deepcopy(catalogs[kind]['selected'][entry['value']]),
                    'response_sequence': sources[kind]['sequence'], 'container': ['Payload'],
                    'destination': deepcopy(entry['destination'])})
    for kind, catalog in catalogs.items():
        values.extend({**entry, 'response_sequence': sources[kind]['sequence'],
            'container': ['Payload'], 'destination': {'form': 'L4', 'reference': kind}}
            for entry in catalog['provenance'])
    # All validation precedes replacement, including every declared footer.
    if contracts is not None:
        contracts['L4'] = _l4_source_contract(root[L4_ROOT], pages=pages,
            page_sources=[auxiliary_packets[key] for key in grid_keys],
            footers=[auxiliary_packets[key] for key in footer_keys], event=event,
            catalogs=catalogs, sources=sources, labels=labels, kind=proof['kind'])
    section['tables'], section['fields'] = result['tables'], result['fields']
    return {'form': 'L4', 'kind': proof['kind'], 'builds': dict(builds),
            'route': proof['route'], 'scope': ('source-bound-populated-both-blocks' if strong else
                                              'empty-both-blocks-only'), 'values': values}


def _l4_label(value, kind, labels):
    if type(value) is not str or not value or not isinstance(labels.get(kind), dict):
        raise _UnsupportedMetadata('unverified_corporate_l4_labels')
    text = labels[kind].get(value)
    if type(text) is not str or not text.strip():
        raise _UnsupportedMetadata('unverified_corporate_l4_labels')
    return text


def _l4_metadata(value, key, path):
    if key == 'IsManually':
        if type(value) is not bool:
            raise _UnsupportedMetadata('unsupported_corporate_l4_row_metadata')
        return {'path': path, 'type': 'boolean', 'value': value}
    if key in ('TaxBaseUsd', 'IncomeTaxUsd'):
        _l4_usd(value)
    elif key == 'Index':
        _l4_numeric(value, nullable=False)
    elif key == 'Action':
        if value is not None:
            raise _UnsupportedMetadata('unsupported_corporate_l4_row_metadata')
    else:
        _l4_text(value)
    return _evidence(value, path)


def _l4_numeric(value, digits=0, *, nullable=False, exact_sum=False):
    # Direct DecimalPipe output, not the editor's Math.round(base*rate/100).
    # Number2 sums additionally require binary-exact operands/intermediates.
    if nullable and value is None:
        return None
    try:
        if type(value) is not _CorporateNumber:
            raise _UnsupportedMetadata('unsupported_corporate_l4_number')
        number = _decimal(value)
        if (number < 0 or number > _MAX_INTEGER or (number == 0 and number.is_signed())
                or number != number.quantize(Decimal(1).scaleb(-digits))
                or (exact_sum and number != Decimal.from_float(float(number)))):
            raise _UnsupportedMetadata('unsupported_corporate_l4_number_precision')
        return number
    except DecimalException:
        raise _UnsupportedMetadata('unsupported_corporate_l4_number_precision') from None


def _l4_reviewed_query(query, record_id, offset, period):
    """Admit the exact observed L4 unfiltered read and one stable page size."""
    if (not isinstance(query, dict) or type(offset) is not int or offset < 0
            or type(period) is not str or not re.fullmatch(r'0112[0-9]{4}', period)
            or type(query.get('Rows')) is not int or query['Rows'] not in _L4_REVIEWED_GRID_SIZES
            or offset % query['Rows']):
        raise _UnsupportedMetadata('unsupported_corporate_l4_page_request')
    expected = {'ReturnSheetRecordId': record_id, 'LanguageId': 'id-ID', 'First': offset,
                'Rows': query['Rows'], 'SortField': '', 'SortOrder': 1, 'Filters': [],
                'PeriodYear': period[-4:]}
    if _corporate_request_key(query) != _corporate_request_key(expected):
        raise _UnsupportedMetadata('unsupported_corporate_l4_page_request')
    return expected


def _l4_source_contract(form, *, pages, page_sources, footers, event, catalogs, sources, labels, kind):
    """Independent L4 required rows and ordered ledger from admitted originals.

    Source shape, arithmetic and catalog authorization have already passed the
    existing projector and adapter. Enumerate required slots independently of
    the resulting DTO. No additional source access or full ledger copy.
    """
    excluded = form['ListOfIncomeExcludedFromIncomeTax']
    strong = labels is not None
    primary = event['sequence']
    ledger = sha256()
    count = 0

    def add(entry, source, sequence, *, page_index=None):
        nonlocal count
        item = {**entry, 'source': source, 'response_sequence': sequence,
                'container': ['Payload', 'CurrentFormData'] if source == 'current' else ['Payload']}
        if page_index is not None:
            item['page_index'] = page_index
        _l3_digest_add(ledger, item)
        count += 1
        ref_kind = item.get('reference_kind')
        if ref_kind is not None:
            _l3_digest_add(ledger, {**catalogs[ref_kind]['selected'][item['value']],
                'response_sequence': sources[ref_kind]['sequence'], 'container': ['Payload'],
                'destination': item['destination']})
            count += 1

    def number(value, digits=0):
        return '' if value is None else _number(value, digits, locale='id-ID')

    page_contracts = []
    # Envelope operands occur before all projected cells, including empty Data.
    for page, packet in zip(pages, page_sources, strict=True):
        seq = packet['event']['sequence']
        original = packet['payload']
        for field in ('TotalRecords', 'Index'):
            add({**_evidence(original[field], [field]), 'rule': 'original-grid-envelope'}, 'grid', seq)
        if not original['Data']:
            add({'path': ['Data'], 'type': 'array', 'value': [], 'rule': 'original-empty-grid-body'}, 'grid', seq)
    for pi, (page, packet) in enumerate(zip(pages, page_sources, strict=True)):
        seq = packet['event']['sequence']
        body = sha256()
        for index, row in enumerate(page['data']):
            absolute = page['offset'] + index
            _l3_digest_add(body, [_l4_text(row['TIN']), _l4_text(row['Name']), row['TaxObjectCode'],
                _l4_label(row['TaxObjectCode'], L4_CATALOG_KINDS[0], labels),
                number(row['TaxBase']), number(row['TaxRate'], 2), number(row['IncomeTax'])])
            columns = {'TIN': 0, 'Name': 1, 'TaxObjectCode': 2, 'TaxBase': 4, 'TaxRate': 5, 'IncomeTax': 6}
            for key, value in row.items():
                path = ['Data', index, key]
                entry = {**_evidence(value, path), 'rule': 'original-unused-row-metadata'}
                if key in columns:
                    column = columns[key]
                    entry.update(destination={'table': L4_FINAL_TABLE, 'row': absolute, 'column': column},
                                 rule='literal-text' if column < 3 else 'submitted-number-null-blank'
                                 if value is None else 'angular-number-1.2-2-id' if key == 'TaxRate'
                                 else 'angular-number-1.0-0-id')
                add(entry, 'grid', seq, page_index=pi)
                if key == 'TaxObjectCode':
                    add({**_evidence(value, path), 'rule': 'bound-reference-label',
                        'reference_kind': L4_CATALOG_KINDS[0],
                        'destination': {'table': L4_FINAL_TABLE, 'row': absolute, 'column': 3}},
                        'grid', seq, page_index=pi)
        page_contracts.append({'sequence': seq, 'offset': page['offset'], 'rows': len(page['data']),
            'total': page['total'], 'page_size': page['rows'],
            'query_digest': _corporate_contract_digest(packet['event']['request_json']),
            'body_digest': body.hexdigest()})

    bbody = sha256()
    gross = None
    for index, row in enumerate(excluded or []):
        amount = _l4_numeric(row['GrossIncome'], 2, nullable=True, exact_sum=True)
        gross = amount if index == 0 else (gross or 0) + (amount or 0)
        _l3_digest_add(bbody, [str(index + 1), _l4_text(row['TaxObjectCode']),
            _l4_label(row['TypeOfIncome'], L4_CATALOG_KINDS[1], labels),
            _l4_text(row['IncomeSource']), number(row['GrossIncome'], 2)])
        for column, key in enumerate(_L4_B_COLUMNS, 1):
            entry = {**_evidence(row[key], [L4_ROOT, 'ListOfIncomeExcludedFromIncomeTax', index, key]),
                'destination': {'table': L4_EXCLUDED_TABLE, 'row': index, 'column': column},
                'rule': 'literal-text'}
            if key == 'TypeOfIncome':
                entry.update(rule='bound-reference-label', reference_kind=L4_CATALOG_KINDS[1])
            elif key == 'GrossIncome':
                entry['rule'] = 'angular-number-null-blank' if amount is None else 'angular-number-1.2-2-id'
            add(entry, 'current', primary)
    for key in sorted(set(form) - {'ListOfIncomeExcludedFromIncomeTax'}):
        entry = {**_evidence(form[key], [L4_ROOT, key]), 'rule': 'original-stored-total'
                 if strong else 'original-empty-block-zero-total'}
        if strong and key == 'TotalGrossIncome':
            entry.update(destination={'table': L4_EXCLUDED_TABLE, 'footer': 0, 'column': 4},
                rule='null-singleton-stored-zero/display-blank' if excluded and gross is None
                else 'exact-ordered-reduce/angular-number-1.0-3-id')
        add(entry, 'current', primary)
    if strong and 'TotalTaxBaseUsd' not in form:
        add({'path': [L4_ROOT, 'TotalTaxBaseUsd'], 'type': 'missing', 'value': None,
             'rule': 'absent-unused-usd-root-total'}, 'current', primary)
    if not excluded:
        add({'path': [L4_ROOT, 'ListOfIncomeExcludedFromIncomeTax'],
             'type': 'null' if excluded is None else 'array', 'value': excluded,
             'rule': 'original-inert-empty-block-b'}, 'current', primary)

    footer_contracts = []
    for packet in footers:
        seq, amounts = packet['event']['sequence'], packet['payload']
        for key in sorted(amounts):
            entry = {**_evidence(amounts[key], [key]), 'rule': 'original-reconciled-grid-footer'
                     if strong else 'original-reconciled-empty-grid-footer'}
            if strong and key in ('TaxBase', 'IncomeTax'):
                entry['destination'] = {'table': L4_FINAL_TABLE, 'footer': 0,
                                        'column': 4 if key == 'TaxBase' else 6}
            add(entry, 'footer', seq)
        footer_contracts.append({'sequence': seq,
            'query_digest': _corporate_contract_digest(packet['event']['request_json'])})
    for ref_kind, catalog in catalogs.items():
        for entry in catalog['provenance']:
            _l3_digest_add(ledger, {**entry, 'response_sequence': sources[ref_kind]['sequence'],
                'container': ['Payload'], 'destination': {'form': 'L4', 'reference': ref_kind}})
            count += 1
    amounts = footers[-1]['payload']
    render_footer = number if strong else _l4_zero
    afooter = [['TOTAL', render_footer(amounts['TaxBase']), '', render_footer(amounts['IncomeTax'])]]
    bfooter = [['', 'JUMLAH', ('' if excluded and gross is None else
               _number(str(gross or 0), 3, locale='id-ID', trim=True)) if strong
               else _l4_zero(form['TotalGrossIncome'])]]
    return {'version': 1, 'kind': kind, 'primary_sequence': primary, 'pages': page_contracts,
            'footers': footer_contracts, 'excluded': {'state': 'null' if excluded is None else 'array',
                'rows': len(excluded or []), 'body_digest': bbody.hexdigest()},
            'footer_digest': _corporate_contract_digest([afooter, bfooter]),
            'ledger_count': count, 'ledger_digest': ledger.hexdigest()}


_l4_text = _CODES.text


def _l4_usd(value):
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l4_number')
    number = _decimal(value)
    if (number < 0 or number > _MAX_INTEGER or (number == 0 and number.is_signed())
            or number != number.quantize(Decimal(1).scaleb(-_L4_USD_DECIMALS))):
        raise _UnsupportedMetadata('unsupported_corporate_l4_number_precision')
    return number


def _l4_zero(value):
    # No rounding, coercion, null->zero or binary-float calculations. This
    # subset emits only original numeric zero, so it needs no locale RPC.
    try:
        if type(value) is not _CorporateNumber:
            raise _UnsupportedMetadata('unsupported_corporate_l4_empty_total')
        number = _decimal(value)
        if number != 0 or number.is_signed():
            raise _UnsupportedMetadata('unsupported_corporate_l4_empty_total')
    except (DecimalException, _UnsupportedMetadata):
        raise _UnsupportedMetadata('unsupported_corporate_l4_empty_total') from None
    return '0'


def _project_l4_populated(form, *, footer, pages, tax_type, locale, labels):
    """Bound Rupiah subset of IE/W1/pE, preserving both original blocks.

    A money is integral; A rates have at most two decimal places and no
    reconstruction. B Number2 accepts only binary-exact <=2-place operands,
    with every ordered JS-add intermediate exact. Unsupported precision keeps
    whole-record fallback. A null body cells are blank via checkIsString;
    B null Number2 cells are blank via DecimalPipe (never invented zero rows).
    """
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or not isinstance(form, dict)
            or set(form) not in (L4_ROOT_FIELDS, L4_ROOT_FIELDS | {'TotalTaxBaseUsd'})
            or not isinstance(footer, dict) or set(footer) != L4_FOOTER_FIELDS
            or not isinstance(labels, dict) or not isinstance(pages, list) or not pages):
        raise _UnsupportedMetadata('unsupported_corporate_l4_source_shape')
    excluded = form['ListOfIncomeExcludedFromIncomeTax']
    if excluded is not None and (not isinstance(excluded, list) or len(excluded) > 10000):
        raise _UnsupportedMetadata('unsupported_corporate_l4_excluded_body')
    excluded = [] if excluded is None else excluded
    evidence, arows, brows, cursor, total = [], [], [], 0, None
    for page_index, page in enumerate(pages):
        if (not isinstance(page, dict) or set(page) != {'offset', 'rows', 'total', 'data'}
                or any(type(page[key]) is not int for key in ('offset', 'rows', 'total'))
                or page['offset'] != cursor or page['rows'] not in (10, 25, 50, 100, 250, 500)
                or not isinstance(page['data'], list) or not 0 <= page['total'] <= 10000
                or len(page['data']) != min(page['rows'], page['total'] - cursor)
                or (total is not None and page['total'] != total)):
            raise _UnsupportedMetadata('incomplete_corporate_l4_pages')
        total = page['total']
        for index, row in enumerate(page['data']):
            if (not isinstance(row, dict) or not set(_L4_A_COLUMNS) <= set(row)
                    or set(row) - {*_L4_A_COLUMNS, *_L4_A_METADATA, *_L4_A_EXTRA_METADATA}):
                raise _UnsupportedMetadata('unsupported_corporate_l4_row')
            rendered = [_l4_text(row['TIN']), _l4_text(row['Name']),
                        _l4_text(row['TaxObjectCode']),
                        _l4_label(row['TaxObjectCode'], L4_CATALOG_KINDS[0], labels)]
            for key, digits in (('TaxBase', 0), ('TaxRate', 2), ('IncomeTax', 0)):
                number = _l4_numeric(row[key], digits, nullable=True)
                if key == 'TaxRate' and number is not None and number > 100:
                    raise _UnsupportedMetadata('unsupported_corporate_l4_rate')
                rendered.append('' if number is None else _number(row[key], digits, locale=locale))
            arows.append(rendered)
            for key in row:
                path = ['Data', index, key]
                entry = (_l4_metadata(row[key], key, path) if key in _L4_A_METADATA
                         else _evidence(row[key], path))
                entry.update(source='grid', page_index=page_index,
                             rule='original-unused-row-metadata')
                if key in _L4_A_COLUMNS:
                    column = {'TIN': 0, 'Name': 1, 'TaxObjectCode': 2,
                              'TaxBase': 4, 'TaxRate': 5, 'IncomeTax': 6}[key]
                    entry.update(destination={'table': L4_FINAL_TABLE, 'row': cursor + index,
                                              'column': column},
                        rule=('literal-text' if column < 3 else
                              'submitted-number-null-blank' if row[key] is None else
                              'angular-number-1.2-2-id' if key == 'TaxRate' else
                              'angular-number-1.0-0-id'))
                evidence.append(entry)
                if key == 'TaxObjectCode':
                    evidence.append({**_evidence(row[key], path), 'source': 'grid',
                        'page_index': page_index, 'rule': 'bound-reference-label',
                        'reference_kind': L4_CATALOG_KINDS[0],
                        'destination': {'table': L4_FINAL_TABLE, 'row': cursor + index, 'column': 3}})
        cursor += len(page['data'])
    if cursor != total:
        raise _UnsupportedMetadata('incomplete_corporate_l4_pages')
    # JS reduce has no initializer: one null remains null, whereas a later +
    # coerces a null accumulator/operand to zero. getFormData serializes ??0.
    gross = None
    for index, row in enumerate(excluded):
        if not isinstance(row, dict) or set(row) != set(_L4_B_COLUMNS):
            raise _UnsupportedMetadata('unsupported_corporate_l4_excluded_row')
        amount = _l4_numeric(row['GrossIncome'], 2, nullable=True, exact_sum=True)
        gross = amount if index == 0 else (gross or 0) + (amount or 0)
        if gross is not None:
            _l4_numeric(_CorporateNumber(str(gross)), 2, exact_sum=True)
        brows.append([str(index + 1), _l4_text(row['TaxObjectCode']),
            _l4_label(row['TypeOfIncome'], L4_CATALOG_KINDS[1], labels),
            _l4_text(row['IncomeSource']),
            '' if amount is None else _number(row['GrossIncome'], 2, locale=locale)])
        for column, key in enumerate(_L4_B_COLUMNS, 1):
            entry = _evidence(row[key], [L4_ROOT, 'ListOfIncomeExcludedFromIncomeTax', index, key])
            entry.update(source='current', destination={'table': L4_EXCLUDED_TABLE,
                'row': index, 'column': column}, rule='literal-text')
            if key == 'TypeOfIncome':
                entry.update(rule='bound-reference-label', reference_kind=L4_CATALOG_KINDS[1])
            elif key == 'GrossIncome':
                entry['rule'] = 'angular-number-null-blank' if amount is None else 'angular-number-1.2-2-id'
            evidence.append(entry)
    for key in sorted(set(form) - {'ListOfIncomeExcludedFromIncomeTax'}):
        number = (_l4_usd(form[key]) if key in ('TotalFinalIncomeTaxPayableUsd', 'TotalTaxBaseUsd')
                  else _l4_numeric(form[key], 2 if key == 'TotalGrossIncome' else 0,
                                   exact_sum=key == 'TotalGrossIncome'))
        if key == 'TotalGrossIncome' and number != (gross or 0):
            raise _UnsupportedMetadata('unreconciled_corporate_l4_gross_total')
        entry = {**_evidence(form[key], [L4_ROOT, key]), 'source': 'current',
                 'rule': 'original-stored-total'}
        if key == 'TotalGrossIncome':
            entry.update(destination={'table': L4_EXCLUDED_TABLE, 'footer': 0, 'column': 4},
                rule=('null-singleton-stored-zero/display-blank' if excluded and gross is None else
                      'exact-ordered-reduce/angular-number-1.0-3-id'))
        evidence.append(entry)
    if 'TotalTaxBaseUsd' not in form:
        evidence.append({'path': [L4_ROOT, 'TotalTaxBaseUsd'], 'type': 'missing', 'value': None,
                         'source': 'current', 'rule': 'absent-unused-usd-root-total'})
    if not excluded:
        value = form['ListOfIncomeExcludedFromIncomeTax']
        evidence.append({'path': [L4_ROOT, 'ListOfIncomeExcludedFromIncomeTax'],
            'type': 'null' if value is None else 'array', 'value': deepcopy(value),
            'source': 'current', 'rule': 'original-inert-empty-block-b'})
    for key in sorted(footer):
        number = _l4_usd(footer[key]) if key in ('TaxBaseUsd', 'IncomeTaxUsd') else _l4_numeric(footer[key])
        stored_key = {'TaxBase': 'TotalTaxBase', 'IncomeTax': 'TotalFinalIncomeTaxPayable',
                      'TaxBaseUsd': 'TotalTaxBaseUsd', 'IncomeTaxUsd': 'TotalFinalIncomeTaxPayableUsd'}[key]
        if stored_key in form:
            # USD footer carries full precision; the root USD total is stored at
            # two decimals. Reconcile at the root's proven two-decimal precision
            # while preserving each original lexeme in provenance.
            stored = _l4_usd(form[stored_key]) if key in ('TaxBaseUsd', 'IncomeTaxUsd') else _l4_numeric(form[stored_key])
            quantum = Decimal(1).scaleb(-2)
            if number.quantize(quantum) != stored.quantize(quantum):
                raise _UnsupportedMetadata('unreconciled_corporate_l4_footer_total')
        entry = {**_evidence(footer[key], [key]), 'source': 'footer',
                 'rule': 'original-reconciled-grid-footer'}
        if key in ('TaxBase', 'IncomeTax'):
            entry['destination'] = {'table': L4_FINAL_TABLE, 'footer': 0,
                                    'column': 4 if key == 'TaxBase' else 6}
        evidence.append(entry)
    afooter = [['TOTAL', _number(footer['TaxBase'], 0, locale=locale), '',
                _number(footer['IncomeTax'], 0, locale=locale)]]
    bfooter = [['', 'JUMLAH', '' if excluded and gross is None else
                _number(str(gross or 0), 3, locale=locale, trim=True)]]
    return {'tables': [
        {'name': L4_FINAL_TABLE, 'headers': list(L4_A_HEADERS), 'rows': arows + afooter,
         'footer': afooter, 'footer_spans': deepcopy(L4_A_SPANS),
         'body_row_count': len(arows), 'source_total': len(arows), 'complete': True},
        {'name': L4_EXCLUDED_TABLE, 'headers': list(L4_B_HEADERS), 'rows': brows + bfooter,
         'footer': bfooter, 'footer_spans': deepcopy(L4_B_SPANS),
         'body_row_count': len(brows), 'source_total': len(brows), 'complete': True}],
        'fields': [], 'provenance': evidence}


def l4_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    """Require both reviewed L4 blocks and exact source-derived evidence."""
    if (not isinstance(section, dict) or section.get('name') != 'L4'
            or not isinstance(report, dict) or report.get('form') != 'L4'
            or report.get('kind') not in ('corporate-l4-v1', 'corporate-l4-populated-v2', L4_REACQUIRED_KIND)
            or not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1
            or contract.get('kind') != report['kind']
            or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence
            or not isinstance(coverage, dict) or coverage.get('complete') is not True
            or not isinstance(events, list) or not isinstance(binding, dict)):
        return False
    tables, values = section.get('tables'), report.get('values')
    pages, footers, excluded = contract.get('pages'), contract.get('footers'), contract.get('excluded')
    if (not isinstance(tables, list) or len(tables) != 2 or section.get('fields') != []
            or not isinstance(values, list) or not isinstance(pages, list) or not 1 <= len(pages) <= 1000
            or not isinstance(footers, list) or not 1 <= len(footers) <= 2
            or not isinstance(excluded, dict) or excluded.get('state') not in ('null', 'array')):
        return False
    try:
        totals, actual_footers = [], []
        for table, name, headers, spans in zip(tables, (L4_FINAL_TABLE, L4_EXCLUDED_TABLE),
                (L4_A_HEADERS, L4_B_HEADERS), (L4_A_SPANS, L4_B_SPANS), strict=True):
            rows, footer, count = table['rows'], table['footer'], table['body_row_count']
            if (table.get('name') != name or table.get('headers') != headers or table.get('footer_spans') != spans
                    or table.get('complete') is not True or type(count) is not int or not 0 <= count <= 10000
                    or type(table.get('source_total')) is not int or table['source_total'] != count
                    or not isinstance(rows, list) or not isinstance(footer, list) or len(footer) != 1
                    or len(rows) != count + 1 or _corporate_contract_digest(rows[count:]) != _corporate_contract_digest(footer)):
                return False
            totals.append(count)
            actual_footers.append(footer)
        if (type(excluded.get('rows')) is not int or excluded['rows'] != totals[1]
                or excluded['state'] == 'null' and totals[1] != 0
                or report['kind'] == 'corporate-l4-v1' and totals != [0, 0]
                or _l3_stream_digest(islice(tables[1]['rows'], totals[1])) != excluded.get('body_digest')
                or _corporate_contract_digest(actual_footers) != contract.get('footer_digest')):
            return False
        matched = [g for g in coverage['grids'] if isinstance(g, dict) and g.get('name') == L4_GRID_NAME]
        if (len(matched) != 1 or matched[0].get('complete') is not True
                or any(type(matched[0].get(k)) is not int or matched[0][k] != totals[0] for k in ('total', 'received'))):
            return False
        expected_scope = ('empty-both-blocks-only' if report['kind'] == 'corporate-l4-v1'
                          else 'source-bound-populated-both-blocks')
        if (binding.get('projection', {}).get('kind') != report['kind']
                or report.get('scope') != expected_scope):
            return False
        declared, dependencies = binding['grids'], binding['dependencies']
        if (len(declared) != 1 or declared[0]['name'] != L4_GRID_NAME
                or declared[0]['endpoint'] != CORPORATE_L4_GRID_URL or len(dependencies) != len(footers)):
            return False
        requests = sorted(declared[0]['pages'], key=lambda item: item['offset'])
        if len(requests) != len(pages):
            return False
        event_map = {}
        for item in events:
            if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
                return False
            event_map[item['sequence']] = item
        if primary_sequence not in event_map:
            return False
        seen = {primary_sequence}
        def bound(item, url, query):
            sequence = item['sequence']
            if type(sequence) is not int or sequence <= 0 or sequence in seen:
                return False
            source = event_map.get(sequence, {})
            digest = item['query_digest']
            if (source.get('url') != url or source.get('method') != 'POST'
                    or type(source.get('status')) is not int or not 200 <= source['status'] < 300
                    or _corporate_contract_digest(query) != digest
                    or _corporate_contract_digest(source.get('request_json')) != digest):
                return False
            seen.add(sequence)
            return True
        cursor = 0
        for page, request in zip(pages, requests, strict=True):
            query = request['request_json']
            count, offset, total, size = (page[k] for k in ('rows', 'offset', 'total', 'page_size'))
            if (any(type(v) is not int for v in (count, offset, total, size))
                    or offset != cursor or total != totals[0] or size not in (10, 25, 50, 100, 250, 500)
                    or type(query.get('First')) is not int or query['First'] != cursor
                    or type(request.get('offset')) is not int or request['offset'] != cursor
                    or type(query.get('Rows')) is not int or query['Rows'] != size
                    or not 0 <= count == min(size, total - cursor)
                    or count == 0 and (total != 0 or len(pages) != 1)
                    or not bound(page, CORPORATE_L4_GRID_URL, query)
                    or _l3_stream_digest(tables[0]['rows'][cursor:cursor + count]) != page.get('body_digest')):
                return False
            cursor += count
        if cursor != totals[0] or any(dep['endpoint'] != CORPORATE_L4_FOOTER_URL
                or not bound(foot, CORPORATE_L4_FOOTER_URL, dep['request_json'])
                for foot, dep in zip(footers, dependencies, strict=True)):
            return False
        # Cross-bind selected page/footer sequences to the direct ledger even
        # if another identical request was captured. Envelope controls precede
        # rows; the independent digest fixes their exact order and operands.
        page_sequences = {page['sequence'] for page in pages}
        footer_sequences = {foot['sequence'] for foot in footers}
        envelopes = {sequence: set() for sequence in page_sequences}
        footer_fields = {sequence: set() for sequence in footer_sequences}
        for entry in values:
            source = entry.get('source')
            sequence = entry.get('response_sequence')
            if type(sequence) is not int:
                return False
            if source == 'current':
                if sequence != primary_sequence:
                    return False
            elif source == 'grid':
                if sequence not in page_sequences:
                    return False
                if 'page_index' in entry:
                    pi = entry['page_index']
                    if type(pi) is not int or not 0 <= pi < len(pages) or pages[pi]['sequence'] != sequence:
                        return False
                else:
                    path = entry['path']
                    if len(path) != 1 or path[0] not in ('TotalRecords', 'Index', 'Data'):
                        return False
                    envelopes[sequence].add(path[0])
            elif source == 'footer':
                if sequence not in footer_sequences or len(entry['path']) != 1:
                    return False
                footer_fields[sequence].add(entry['path'][0])
            elif source is not None:
                return False
        if any(envelopes[page['sequence']] != ({'TotalRecords', 'Index'} if page['rows']
                else {'TotalRecords', 'Index', 'Data'}) for page in pages):
            return False
        if any(fields != L4_FOOTER_FIELDS for fields in footer_fields.values()):
            return False
        # Exact independent ledger digest includes sequence, original lexeme,
        # required destinations, selected catalog descriptions and inventories.
        if type(contract.get('ledger_count')) is not int or contract['ledger_count'] != len(values):
            return False
        return _l3_stream_digest(values) == contract.get('ledger_digest')
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        return False


def l4_tables():
    return [{'component': 'rshshr-citr-l4-grid1', 'headers': list(L4_A_HEADERS),
             'footer_spans': deepcopy(L4_A_SPANS)},
            {'component': 'rsh-citr-l4-grid2', 'headers': list(L4_B_HEADERS),
             'footer_spans': deepcopy(L4_B_SPANS)}]


def project_l4(form, *, footer, pages, tax_type, locale, labels=None):
    """Empty legacy branch or independently bound populated renderers.

    ``labels`` is pure input, never catalog acquisition/native permission.
    The caller must bind it to original same-attempt catalogs and loaded pins.
    """
    if labels is not None:
        return _project_l4_populated(form, footer=footer, pages=pages,
            tax_type=tax_type, locale=locale, labels=labels)
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or not isinstance(form, dict)
            or set(form) not in (L4_ROOT_FIELDS, L4_ROOT_FIELDS | {'TotalTaxBaseUsd'})
            or not isinstance(footer, dict) or set(footer) != L4_FOOTER_FIELDS
            or not isinstance(pages, list) or len(pages) != 1):
        raise _UnsupportedMetadata('unsupported_corporate_l4_source_shape')
    excluded = form['ListOfIncomeExcludedFromIncomeTax']
    if excluded is not None and not isinstance(excluded, list):
        raise _UnsupportedMetadata('unsupported_corporate_l4_excluded_body')
    if excluded:
        raise _UnsupportedMetadata('unverified_corporate_l4_income_type_labels')
    page = pages[0]
    if (not isinstance(page, dict) or set(page) != {'offset', 'rows', 'total', 'data'}
            or any(type(page[key]) is not int for key in ('offset', 'rows', 'total'))
            or page['offset'] != 0 or page['rows'] not in (10, 25, 50, 100, 250, 500)
            or not isinstance(page['data'], list)):
        raise _UnsupportedMetadata('incomplete_corporate_l4_pages')
    if page['data']:
        raise _UnsupportedMetadata('unverified_corporate_l4_tax_object_labels')
    if page['total'] != 0:
        raise _UnsupportedMetadata('incomplete_corporate_l4_pages')
    provenance = []
    for key in sorted(set(form) - {'ListOfIncomeExcludedFromIncomeTax'}):
        _l4_zero(form[key])
        provenance.append({**_evidence(form[key], [L4_ROOT, key]), 'source': 'current',
                           'rule': 'original-empty-block-zero-total'})
    provenance.append({'path': [L4_ROOT, 'ListOfIncomeExcludedFromIncomeTax'],
        'type': 'null' if excluded is None else 'array', 'value': deepcopy(excluded),
        'source': 'current', 'rule': 'original-inert-empty-block-b'})
    for key in sorted(footer):
        _l4_zero(footer[key])
        provenance.append({**_evidence(footer[key], [key]), 'source': 'footer',
                           'rule': 'original-reconciled-empty-grid-footer'})
    afooter = [['TOTAL', _l4_zero(footer['TaxBase']), '', _l4_zero(footer['IncomeTax'])]]
    bfooter = [['', 'JUMLAH', _l4_zero(form['TotalGrossIncome'])]]
    return {'tables': [
        {'name': L4_FINAL_TABLE, 'headers': list(L4_A_HEADERS), 'rows': afooter,
         'footer': afooter, 'footer_spans': deepcopy(L4_A_SPANS),
         'body_row_count': 0, 'source_total': 0, 'complete': True},
        {'name': L4_EXCLUDED_TABLE, 'headers': list(L4_B_HEADERS), 'rows': bfooter,
         'footer': bfooter, 'footer_spans': deepcopy(L4_B_SPANS),
         'body_row_count': 0, 'source_total': 0, 'complete': True}],
        'fields': [], 'provenance': provenance}
