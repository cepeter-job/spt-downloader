"""Pinned L3 original-packet/footer/catalog integration contracts; runners only."""
from copy import deepcopy
import importlib

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
from coretax_json import JsonSafetyError, adapt_corporate_detail
import support_json_corpus as corpus
from test_corporate_l7_native import bindings as old_bindings, selected
from test_corporate_l11c_native import L11C_PINS
from test_corporate_l1d_native import DETAIL, packet as fresh_packet
from test_corporate_l3_projection import ROOT, HEADERS, SPANS, LABELS, inputs


GRID = corpus.ORIGIN + '/returnsheet/api/loadcit/l3-table-b-grid'
FOOTER = GRID + '/footer'
REFERENCES = {kind: corpus.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
              for kind in LABELS}
OWNERS = ['rsh-citr-l3-grid1', 'rshshr-citr-l3-grid2']
GROUPS = ['A. PENGHASILAN DARI LUAR NEGERI', 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN']


def request(first, record_id=None):
    return {'ReturnSheetRecordId': record_id or corpus.RECORD_ID, 'PeriodYear': '2025', 'First': first,
            'Rows': 10, 'SortField': 'WithholdingSlipsDate', 'SortOrder': 1,
            'Filters': [], 'LanguageId': 'id-ID'}


def envelope(model='Normal', form=None, record_id=None):
    root = corpus.current_form()
    if record_id is not None:
        root['ReturnSheetRecordIdentifier'] = record_id
    root['MainFormData']['IsIncomeTaxOverseas'] = 1
    root[ROOT] = inputs()[0] if form is None else form
    return {'IsSuccessful': True, 'Payload': {'TIN': corpus.NPWP, 'PeriodYear': 2025,
        'IsDraft': True, 'ReturnSheetStatusCode': 'SUBMITTED', 'IsIncomeTaxOverseas': 1,
        'ReturnSheetModel': 'NORMAL' if model == 'Normal' else 'AMENDMENT',
        'PreviousFormData': None, 'LastSubmittedFormData': None,
        'CurrentFormData': corpus.wire(root)}}


def catalog(kind):
    return [{'ReferenceDataType': kind, 'language': 'id-ID', 'Details': [
        {'Code': code, 'CodeDescription': text, 'ValidFrom': None, 'ValidTo': None}
        for code, text in LABELS[kind].items()]}]


def packet(value, sequence, endpoint, body, *, method='POST', status=200):
    item = corpus.packet(value, sequence, endpoint=endpoint, request=body, status=status)
    item['context'].update(frame_url=DETAIL, method=method,
                          component_lifetime=deepcopy(fresh_packet()['context']['component_lifetime']))
    return item


def packets(model='Normal', *, form=None, record_id=None):
    _, pages, footer = inputs()
    values = [fresh_packet(envelope(model, form, record_id)),
        packet({'IsSuccessful': True, 'Payload': footer}, 2, FOOTER,
               {'ReturnSheetRecordId': record_id or corpus.RECORD_ID})]
    for index, page in enumerate(pages):
        values.append(packet({'IsSuccessful': True, 'Payload': {
            'TotalRecords': page['total'], 'Data': page['data']}}, index + 3, GRID,
            request(page['offset'], record_id)))
    values.extend(packet({'IsSuccessful': True, 'Payload': catalog(kind)}, index + 5,
                         url, None, method='GET') for index, (kind, url) in enumerate(REFERENCES.items()))
    return values


def bindings():
    return [old_bindings()[0], {'name': 'L3', 'paths': [[ROOT]], 'grids': [],
        'responses': [{'name': 'L3/domestic', 'endpoint': GRID, 'requests': [request(0), request(10)]}],
        'dependencies': [{'endpoint': FOOTER, 'request_json': {'ReturnSheetRecordId': corpus.RECORD_ID}}],
        'projection': {'kind': 'corporate-l3-v1', 'builds': dict(L11C_PINS), 'route': DETAIL,
            'locale': 'id-ID', 'timezone': 'Asia/Jakarta',
            'references': [{'endpoint': url, 'method': 'GET', 'sequences': [index + 5]}
                           for index, url in enumerate(REFERENCES.values())],
            'tables': [{'component': owner, 'headers': list(HEADERS[index]),
                'footer_spans': deepcopy(SPANS[index]),
                'source_structure': {'form': 'L3', 'component': owner, 'groups': [GROUPS[index]]}}
                for index, owner in enumerate(OWNERS)]}}]


@pytest.mark.parametrize('kind', list(REFERENCES))
def test_l3_each_catalog_uses_sorted_consumer_label_and_original_selected_path(kind):
    raw, observed = packets(), bindings()
    index = list(REFERENCES).index(kind)
    value = catalog(kind)
    first = deepcopy(value[0]['Details'][0])
    first['CodeDescription'] = 'SYNTHETIC ZULU'
    second = {**first, 'CodeDescription': 'SYNTHETIC ALPHA'}
    value[0]['Details'] = [first, second]
    sequence = index + 5
    raw[index + 4] = packet({'IsSuccessful': True, 'Payload': value}, sequence,
                            REFERENCES[kind], None, method='GET')
    before = deepcopy(raw)
    result = adapt_corporate_detail(iter(raw), selected(), corpus.SCOPE, observed)
    assert result['eligible'], result['reason']
    tables = next(s for s in result['sections'] if s['name'] == 'L3')['tables']
    destinations = {'COUNTRY_CODE': (0, 2), 'CURRENCY': (0, 7),
                    'FOREIGN_INCOME_TYPE_CIT': (0, 4), 'TAX_TYPE_BY_OTHER_PARTIES': (1, 3)}
    table, column = destinations[kind]
    assert tables[table]['rows'][0][column] == 'SYNTHETIC ALPHA'
    destination = {'table': 'L3/' + ('overseas' if table == 0 else 'domestic'), 'row': 0, 'column': column}
    evidence = result['provenance']['projections'][0]['values']
    assert any(e['response_sequence'] == sequence and e['container'] == ['Payload']
               and e['path'] == [0, 'Details', 1, 'CodeDescription']
               and e['value'] == 'SYNTHETIC ALPHA' and e['destination'] == destination for e in evidence)
    assert raw == before


@pytest.mark.parametrize('model', ['Normal', 'Amendment 002'])
@pytest.mark.parametrize('order', ['source', 'response-completion'])
def test_l3_original_packets_reach_final_saved_form_with_authoritative_footer_and_provenance(tmp_path, model, order):
    raw, observed, record = packets(model), bindings(), selected(model)
    if order == 'response-completion':
        raw = [raw[0], raw[3], *raw[4:], raw[2], raw[1]]
    before = deepcopy((raw, observed, record))
    result = adapt_corporate_detail(iter(raw), record, corpus.SCOPE, observed)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert (raw, observed, record) == before
    assert driver._reviewed_corporate_field_contracts_complete(forms=observed, decoded=result)
    section, = [s for s in result['sections'] if s['name'] == 'L3']
    assert [t['body_row_count'] for t in section['tables']] == [2, 12]
    assert section['tables'][1]['footer'] == [['JUMLAH', '50', '40', ''],
        ['KREDIT PAJAK LUAR NEGERI', '', '1', ''], ['JUMLAH KREDIT PAJAK', '', '41', '']]
    # NO. runs continuously across pages (1..12); a per-page restart would
    # renumber the second page back to 1.
    assert [r[0] for r in section['tables'][1]['rows'][:12]] == [str(i) for i in range(1, 13)]
    assert section['tables'][1]['rows'][0][2] == '0000000000000002'
    assert {f['field']: f['value'] for f in section['fields']} == {
        'OverseasRefundPreviousYear': '1', 'OverseasTotalCalculatedCurrentYear': '888'}
    evidence, = [p['values'] for p in result['provenance']['projections'] if p['form'] == 'L3']
    assert any(e['response_sequence'] == 2 and e['container'] == ['Payload']
               and e['path'] == ['IncomeTax'] and e['type'] == 'number' and e['value'] == '40'
               for e in evidence)
    assert any(e['response_sequence'] == 4 and e['container'] == ['Payload']
               and e['path'] == ['Data', 0, 'WithholdingSlipsNumber'] and e['value'] == '000001'
               for e in evidence)
    for sequence, kind in enumerate(REFERENCES, 5):
        assert any(e['response_sequence'] == sequence and e['path'] == [0, 'Details', 0, 'CodeDescription']
                   and e['value'] in LABELS[kind].values() for e in evidence)
    record.update(capture_complete=True, sections=result['sections'])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
           'complete': True, 'errors': [], 'records': [record]}
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    assert model in name
    book = load_workbook(tmp_path / name)
    try:
        sheet = book['L3']
        totals = [row[5] for row in sheet if row[0].value in (
            'JUMLAH', 'KREDIT PAJAK LUAR NEGERI', 'JUMLAH KREDIT PAJAK')]
        assert [cell.value for cell in totals[-3:]] == [40, 1, 41]
        assert all('Rp' in cell.number_format and '0.00' not in cell.number_format for cell in totals[-3:])
        assert sheet.max_row < 40 and sheet['D3'].value == '02-12-2025'
        assert not any(cell.value == 'Data sumber tambahan / belum dipetakan' for row in sheet for cell in row)
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'L3']
    assert mapping['unmapped_fields'] == 0 and mapping['complete']
    assert mapping['unmapped_tables'] == mapping['unmapped_rows'] == 0
    induk, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert not induk['complete']  # L3 cannot certify the other form's mapping.


@pytest.mark.parametrize('defect', ['missing-lifetime', 'pin', 'route', 'locale', 'timezone', 'owner',
    'group', 'header', 'span', 'missing-table', 'induk-after', 'missing-previous', 'model',
    'missing-page', 'missing-footer', 'failed-footer', 'null-footer', 'footer-shape',
    'page-result-only', 'page-index-shape', 'missing-reference', 'unknown-code',
    'reference-sequence', 'language', 'language-id', 'sort', 'filters', 'extra-footer-request',
    'outer-flag-missing', 'current-flag-missing', 'flags-disabled', 'flags-conflict', 'boolean-flag',
    'wrong-catalog-type', 'extra-catalog-type', 'cross-endpoint-sequence',
    'sort-order-bool', 'sort-order-string', 'missing-request-key', 'extra-request-key'])
def test_unproved_l3_packet_or_owner_dependency_keeps_whole_record_fallback(defect):
    raw, observed = packets(), bindings()
    proof = observed[1]['projection']
    if defect == 'missing-lifetime':
        for item in raw: del item['context']['component_lifetime']
    elif defect == 'pin': proof['builds'][next(iter(proof['builds']))] = '0' * 64
    elif defect == 'route': proof['route'] = DETAIL.replace('?view=true', '?history=true')
    elif defect in ('locale', 'timezone'): proof[defect] = 'SYNTHETIC UNPROVED'
    elif defect == 'owner': proof['tables'][0]['component'] = 'synthetic-foreign-owner'
    elif defect == 'group': proof['tables'][1]['source_structure']['groups'] = [GROUPS[0]]
    elif defect == 'header': proof['tables'][0]['headers'][0] = 'SYNTHETIC UNPROVED'
    elif defect == 'span': proof['tables'][1]['footer_spans'] = [[8]] * 3
    elif defect == 'missing-table': proof['tables'].pop()
    elif defect == 'induk-after': observed.reverse()
    elif defect in ('missing-previous', 'model'):
        value = envelope()
        if defect == 'missing-previous': del value['Payload']['PreviousFormData']
        else: value['Payload']['ReturnSheetModel'] = 'AMENDMENT'
        raw[0] = fresh_packet(value)
    elif defect == 'missing-page': raw.pop(3)
    elif defect == 'missing-footer': raw.pop(1)
    elif defect in ('failed-footer', 'null-footer', 'footer-shape'):
        payload = None if defect == 'null-footer' else {**inputs()[2], **({'Unproved': 0} if defect == 'footer-shape' else {})}
        raw[1] = packet({'IsSuccessful': defect != 'failed-footer', 'Payload': payload}, 2, FOOTER,
                        {'ReturnSheetRecordId': corpus.RECORD_ID}, status=500 if defect == 'failed-footer' else 200)
    elif defect in ('page-result-only', 'page-index-shape'):
        page = inputs()[1][0]
        payload = {'TotalRecords': 12, 'Data': page['data']}
        if defect == 'page-result-only': payload = {'TotalRecords': 12, 'Result': {'Data': page['data']}}
        else: payload['Index'] = 0  # Only a literal-null envelope Index is supported.
        raw[2] = packet({'IsSuccessful': True, 'Payload': payload}, 3, GRID, request(0))
    elif defect == 'missing-reference':
        raw.pop()
        proof['references'].pop()
    elif defect == 'unknown-code':
        form = inputs()[0]
        form['IncomeOverseas'][0]['CountryCode'] = 'SYNTHETIC UNBOUND'
        raw[0] = fresh_packet(envelope(form=form))
    elif defect == 'reference-sequence': proof['references'][0]['sequences'] = [999]
    elif defect in ('language', 'language-id', 'sort', 'filters'):
        key = {'language': 'PeriodYear', 'language-id': 'LanguageId', 'sort': 'SortField', 'filters': 'Filters'}[defect]
        value = [{'PropertyName': 'Name', 'Value': 'SYNTHETIC'}] if defect == 'filters' else 'SYNTHETIC UNPROVED'
        for item in raw:
            if item['context']['url'] == GRID: item['context']['request_json'][key] = deepcopy(value)
        for req in observed[1]['responses'][0]['requests']: req[key] = deepcopy(value)
    elif defect == 'extra-footer-request':
        raw[1]['context']['request_json']['Unproved'] = False
        observed[1]['dependencies'][0]['request_json']['Unproved'] = False
    elif defect in ('outer-flag-missing', 'current-flag-missing', 'flags-disabled', 'flags-conflict', 'boolean-flag'):
        value = envelope()
        if defect == 'outer-flag-missing': del value['Payload']['IsIncomeTaxOverseas']
        else:
            root = corpus.current_form()
            root[ROOT] = inputs()[0]
            if defect != 'current-flag-missing':
                root['MainFormData']['IsIncomeTaxOverseas'] = 0 if defect != 'boolean-flag' else True
            if defect == 'flags-disabled': value['Payload']['IsIncomeTaxOverseas'] = 0
            if defect == 'boolean-flag': value['Payload']['IsIncomeTaxOverseas'] = True
            value['Payload']['CurrentFormData'] = corpus.wire(root)
        raw[0] = fresh_packet(value)
    elif defect in ('wrong-catalog-type', 'extra-catalog-type'):
        kind, url = next(iter(REFERENCES.items()))
        value = catalog(kind)
        if defect == 'wrong-catalog-type': value[0]['ReferenceDataType'] = 'CURRENCY'
        else: value.append(catalog('CURRENCY')[0])
        raw[4] = packet({'IsSuccessful': True, 'Payload': value}, 5, url, None, method='GET')
    elif defect == 'cross-endpoint-sequence':
        proof['references'][0]['sequences'], proof['references'][1]['sequences'] = [6], [5]
    elif defect in ('sort-order-bool', 'sort-order-string', 'missing-request-key', 'extra-request-key'):
        requests = [item['context']['request_json'] for item in raw if item['context']['url'] == GRID]
        requests += observed[1]['responses'][0]['requests']
        for req in requests:
            if defect == 'missing-request-key': del req['Rows']
            elif defect == 'extra-request-key': req['SYNTHETIC_UNPROVED'] = False
            else: req['SortOrder'] = True if defect == 'sort-order-bool' else 'asc'
    before = deepcopy((raw, observed))
    result = adapt_corporate_detail(iter(raw), selected(), corpus.SCOPE, observed)
    assert not result['eligible'] and result['sections'] == []
    assert (raw, observed) == before


@pytest.mark.parametrize('bound', [False, True])
@pytest.mark.parametrize('defect', ['changed-footer', 'foreign-footer-id',
    'foreign-grid-id', 'foreign-frame', 'authorization', 'privacy', 'clock', 'lifetime'])
def test_l3_known_source_contradictions_remain_fatal_before_any_semantic_fallback(bound, defect):
    raw = packets()
    if defect == 'changed-footer':
        raw.append(packet({'IsSuccessful': True, 'Payload': {**inputs()[2], 'IncomeTax': 41}},
                          9, FOOTER, {'ReturnSheetRecordId': corpus.RECORD_ID}))
    elif defect in ('foreign-footer-id', 'foreign-grid-id'):
        raw[1 if defect == 'foreign-footer-id' else 2]['context']['request_json']['ReturnSheetRecordId'] = corpus.FOREIGN_ID
    elif defect == 'foreign-frame': raw[1]['context']['frame_url'] = DETAIL.replace(corpus.RECORD_ID, corpus.FOREIGN_ID)
    elif defect == 'authorization': raw[1]['context']['status'] = 403
    elif defect == 'privacy':
        raw[1] = packet({'IsSuccessful': True, 'Payload': {'AccessToken': 'SYNTHETIC PRIVATE BOUNDARY'}},
                        2, FOOTER, {'ReturnSheetRecordId': corpus.RECORD_ID})
    elif defect == 'clock':
        raw[1]['context']['clock_interval'] = {'attempt': corpus.ATTEMPT, 'start_ms': 0,
                                             'end_ms': 1, 'timezone': 'Asia/Jakarta'}
    elif defect == 'lifetime': raw[1]['context']['component_lifetime']['same_document'] = False
    category = ('snapshot' if defect.startswith('changed-') else
        'contradicts selected return' if defect in ('foreign-footer-id', 'foreign-grid-id') else
        'frame' if defect == 'foreign-frame' else 'authorization' if defect == 'authorization' else
        'Authentication material|privacy|forbidden|prohibited secret' if defect == 'privacy' else
        'clock' if defect == 'clock' else 'lifetime')
    with pytest.raises(JsonSafetyError, match=category):
        adapt_corporate_detail(iter(raw), selected(), corpus.SCOPE, bindings() if bound else [])


@pytest.mark.parametrize('bound', [False, True])
@pytest.mark.parametrize('kind', list(REFERENCES))
@pytest.mark.parametrize('defect', ['snapshot', 'locale'])
def test_every_l3_catalog_preserves_fatal_snapshot_and_locale_checks_before_fallback(bound, kind, defect):
    raw = packets()
    index = list(REFERENCES).index(kind)
    value = catalog(kind)
    if defect == 'snapshot': value[0]['Details'][0]['CodeDescription'] = 'SYNTHETIC CHANGED'
    else: value[0]['language'] = 'en-US'
    item = packet({'IsSuccessful': True, 'Payload': value}, 9 if defect == 'snapshot' else index + 5,
                  REFERENCES[kind], None, method='GET')
    if defect == 'snapshot': raw.append(item)
    else: raw[index + 4] = item
    with pytest.raises(JsonSafetyError, match=defect):
        adapt_corporate_detail(iter(raw), selected(), corpus.SCOPE, bindings() if bound else [])


@pytest.mark.parametrize('endpoint', [GRID, FOOTER])
def test_known_l3_request_identity_is_fatal_before_observer_or_build_eligibility(endpoint):
    observations = [{'url': endpoint, 'method': 'POST',
                     'request_json': {'ReturnSheetRecordId': corpus.FOREIGN_ID}}]
    with pytest.raises(JsonSafetyError, match='contradicts selected return'):
        driver._check_corporate_request_identities(observations, selected(), corpus.SCOPE)


@pytest.mark.parametrize('bound', [False, True])
def test_l3_changed_cross_page_count_is_fatal_before_any_semantic_fallback(bound):
    raw = packets()
    rows = deepcopy(inputs()[1][1]['data'])
    rows.append(deepcopy(rows[-1]))
    # Both pages are individually complete for their own declared total. The
    # same selected query changed12->13 between First0 and First10.
    raw[3] = packet({'IsSuccessful': True, 'Payload': {'TotalRecords': 13, 'Data': rows}},
                    4, GRID, request(10))
    before = deepcopy(raw)
    with pytest.raises(JsonSafetyError, match='snapshot|count'):
        adapt_corporate_detail(iter(raw), selected(), corpus.SCOPE, bindings() if bound else [])
    assert raw == before


def contract_bindings():
    # The original adapter-only L3 fixture deliberately leaves Induk as
    # audit evidence. For the admission-seam tests, bind the existing reviewed
    # identity projector to the same synthetic primary (including TaxYear,
    # Tin and Name). Do not mock the legacy gate or fabricate its DTO fields.
    observed = bindings()
    observed[0]['projection'] = corpus.induk_projection(route=DETAIL)
    return observed


def contract_case(*, empty=False, overseas=None, model='Normal', extended=False, large=False, refund_missing=False):
    form, pages, footer = inputs()
    if empty:
        form.update(IncomeOverseas=overseas, OverseasTotalNetIncome=0, OverseasTotalTaxPayable=0,
                    OverseasTotalTaxCredit=0, OverseasRefundPreviousYear=None)
        pages = [{'offset': 0, 'rows': 10, 'total': 0, 'data': []}]
        footer = {'TaxBase': 0, 'IncomeTax': 0, 'IncomeTaxUsd': 0}
    if refund_missing:
        form.pop('OverseasRefundPreviousYear')
    if large:
        row = pages[0]['data'][0]
        pages = [{'offset': n, 'rows': 10, 'total': 4654,
                  'data': [deepcopy(row) for _ in range(min(10, 4654 - n))]}
                 for n in range(0, 4654, 10)]
    if extended:
        for page in pages:
            for row in page['data']:
                row.update(IncomeTaxUsd=16.50003087, IsManually=False, TableSource='EBUPOTBPU_GRID',
                           Index=0, Action=None, TaxType='Pasal 23',
                           WithholdingSlipsDate='2024-02-29T00:00:00+07:00')
        footer['IncomeTaxUsd'] = 10736.41742465
    raw = [fresh_packet(envelope(model, form)),
           packet({'IsSuccessful': True, 'Payload': footer}, 2, FOOTER,
                  {'ReturnSheetRecordId': corpus.RECORD_ID})]
    raw.extend(packet({'IsSuccessful': True, 'Payload': {'TotalRecords': page['total'],
                    'Data': page['data'], **({'Index': None} if extended else {})}},
                  index + 3, GRID, request(page['offset'])) for index, page in enumerate(pages))
    first_reference = len(raw) + 1
    raw.extend(packet({'IsSuccessful': True, 'Payload': catalog(kind)}, first_reference + index,
                      url, None, method='GET') for index, (kind, url) in enumerate(REFERENCES.items()))
    observed = contract_bindings()
    observed[1]['responses'][0]['requests'] = [request(page['offset']) for page in pages]
    for index, ref in enumerate(observed[1]['projection']['references']):
        ref['sequences'] = [first_reference + index]
    result = adapt_corporate_detail(iter(raw), selected(model), corpus.SCOPE, observed)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    induk = next(section for section in result['sections'] if section['name'] == 'Induk')
    assert {field['field']: field['value'] for field in induk['fields']} == {
        'TaxYear': '2025', 'Tin': corpus.NPWP, 'Name': 'SYNTHETIC COMPANY'}
    report = next(item for item in result['provenance']['projections'] if item['form'] == 'Induk')
    assert report['kind'] == 'corporate-induk-v1'
    assert all(entry['response_sequence'] == result['provenance']['primary_sequence']
               and entry['container'] == ['Payload', 'CurrentFormData'] for entry in report['values'])
    assert driver._corporate_contract_complete(forms=observed, decoded=result)
    assert driver._reviewed_corporate_field_contracts_complete(forms=observed, decoded=result)
    return result, observed


@pytest.mark.parametrize('defect', [
    'missing-contract', 'contract-version', 'missing-table', 'duplicate-table', 'unknown-kind',
    'missing-overseas-row', 'missing-domestic-row', 'consistent-short-domestic', 'short-column',
    'changed-value', 'reordered-row', 'missing-field', 'changed-header', 'wrong-structure',
    'missing-footer', 'changed-footer', 'changed-footer-in-both', 'wrong-span',
    'missing-scalar', 'missing-row-key', 'missing-grid-cell', 'missing-hidden-metadata',
    'missing-selected-description', 'missing-catalog-inventory', 'missing-index',
    'wrong-grid-sequences', 'wrong-footer-sequence', 'wrong-primary-sequence',
    'missing-page', 'wrong-offset', 'wrong-query', 'wrong-page-sequence', 'wrong-page-index-state',
    'wrong-observed-request', 'wrong-event-request', 'wrong-event-status',
    'malformed-ledger', 'malformed-page', 'duplicate-report', 'duplicate-section',
])
def test_l3_final_contract_rejects_incomplete_dto(defect):
    result, forms = contract_case(extended=True)
    section = next(s for s in result['sections'] if s['name'] == 'L3')
    a, b = section['tables']
    reports = result['provenance']['projections']
    report = next(r for r in reports if r['form'] == 'L3')
    values = report['values']
    contract = result['provenance']['field_contracts']['L3']
    if defect == 'missing-contract':
        result['provenance'].pop('field_contracts')
    elif defect == 'contract-version':
        contract['version'] = 2
    elif defect == 'missing-table':
        section['tables'].pop()
    elif defect == 'duplicate-table':
        section['tables'].append(deepcopy(b))
    elif defect == 'unknown-kind':
        report['kind'] = 'unreviewed'
    elif defect == 'missing-overseas-row':
        a['rows'].pop(0)
    elif defect == 'missing-domestic-row':
        b['rows'].pop(0)
    elif defect == 'consistent-short-domestic':
        b['rows'].pop(0)
        b['body_row_count'] -= 1
        b['source_total'] -= 1
    elif defect == 'short-column':
        b['rows'][0].pop()
    elif defect == 'changed-value':
        b['rows'][0][4] = '999'
    elif defect == 'reordered-row':
        b['rows'][0], b['rows'][1] = b['rows'][1], b['rows'][0]
    elif defect == 'missing-field':
        section['fields'].pop()
    elif defect == 'changed-header':
        a['headers'][0] = 'SYNTHETIC CHANGED'
    elif defect == 'wrong-structure':
        b['source_structure']['component'] = 'unknown'
    elif defect == 'missing-footer':
        b['footer'].pop()
    elif defect == 'changed-footer':
        b['footer'][0] = ['JUMLAH', '0', '0', '']
    elif defect == 'changed-footer-in-both':
        b['footer'][0][1] = b['rows'][b['body_row_count']][1] = '0'
    elif defect == 'wrong-span':
        b['footer_spans'][0][0] = 3
    elif defect == 'missing-scalar':
        values.remove(next(e for e in values if e['destination'] == {'control': 'OtherPartiesTotalCreditUsd'}))
    elif defect == 'missing-row-key':
        values.remove(next(e for e in values if e.get('rule') == 'non-displayed-row-key'))
    elif defect == 'missing-grid-cell':
        values.remove(next(e for e in values if e.get('source') == 'grid' and 'column' in e['destination']))
    elif defect == 'missing-hidden-metadata':
        values.remove(next(e for e in values if e.get('rule') == 'non-displayed-domestic-row-metadata'))
    elif defect == 'missing-selected-description':
        values.remove(next(e for e in values if 'source' not in e and 'row' in e.get('destination', {})))
    elif defect == 'missing-catalog-inventory':
        values.remove(next(e for e in values if 'reference' in e.get('destination', {})))
    elif defect == 'missing-index':
        values.remove(next(e for e in values if e.get('rule') == 'unused-null-envelope-index'))
    elif defect == 'wrong-grid-sequences':
        for e in values:
            if e.get('source') == 'grid':
                e['response_sequence'] = 2
    elif defect == 'wrong-footer-sequence':
        contract['footer_sequence'] = 3
    elif defect == 'wrong-primary-sequence':
        contract['primary_sequence'] = 2
    elif defect == 'missing-page':
        contract['pages'].pop()
    elif defect == 'wrong-offset':
        contract['pages'][1]['offset'] = 9
    elif defect == 'wrong-query':
        contract['pages'][0]['query_digest'] = '0' * 64
    elif defect == 'wrong-page-sequence':
        contract['pages'][0]['sequence'] = contract['pages'][1]['sequence']
    elif defect == 'wrong-page-index-state':
        contract['pages'][0]['has_index'] = False
    elif defect == 'wrong-observed-request':
        forms[1]['responses'][0]['requests'][0]['First'] = 1
    elif defect in ('wrong-event-request', 'wrong-event-status'):
        event = next(e for e in result['provenance']['events'] if e['sequence'] == contract['pages'][0]['sequence'])
        if defect == 'wrong-event-request':
            event['request_json']['First'] = 2
        else:
            event['status'] = 400
    elif defect == 'malformed-ledger':
        contract['ledger'][0] = None
    elif defect == 'malformed-page':
        contract['pages'][0] = 1
    elif defect == 'duplicate-report':
        reports.append(deepcopy(report))
    elif defect == 'duplicate-section':
        result['sections'].append(deepcopy(section))
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize('overseas', [None, []])
@pytest.mark.parametrize('defect', [None, 'missing-contract', 'fabricated-row', 'missing-footer',
                                    'wrong-total', 'missing-page'])
def test_l3_final_contract_requires_positive_empty_tables(overseas, defect):
    result, forms = contract_case(empty=True, overseas=overseas)
    section = next(s for s in result['sections'] if s['name'] == 'L3')
    contract = result['provenance']['field_contracts']['L3']
    assert contract['overseas']['state'] == ('null' if overseas is None else 'array')
    assert [t['body_row_count'] for t in section['tables']] == [0, 0]
    assert len(contract['pages']) == 1 and contract['pages'][0]['total'] == 0
    if defect == 'missing-contract':
        result['provenance'].pop('field_contracts')
    elif defect == 'fabricated-row':
        section['tables'][0]['rows'].insert(0, [''] * 10)
    elif defect == 'missing-footer':
        section['tables'][1]['footer'].clear()
    elif defect == 'wrong-total':
        contract['pages'][0]['total'] = 1
    elif defect == 'missing-page':
        contract['pages'].clear()
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result) is (defect is None)


def test_l3_final_contract_large_extended_pages_with_authoritative_footer():
    result, forms = contract_case(large=True, extended=True)
    contract = result['provenance']['field_contracts']['L3']
    b = next(s for s in result['sections'] if s['name'] == 'L3')['tables'][1]
    assert b['body_row_count'] == 4654 and len(contract['pages']) == 466
    assert b['rows'][4653][0] == '4654'
    assert b['footer'] == [['JUMLAH', '50', '40', ''],
        ['KREDIT PAJAK LUAR NEGERI', '', '1', ''], ['JUMLAH KREDIT PAJAK', '', '41', '']]
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    # All earlier gates still see a section and a ledger; a lost last cell
    # cannot hide behind the correct row count and footer.
    b['rows'][4653][7] = ''
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def test_l3_contract_not_derived_from_projector_output(monkeypatch):
    import coretax_corporate_projection as projection
    original = projection.project_l3

    def omit_slot(*args, **kwargs):
        result = original(*args, **kwargs)
        result['tables'][1]['rows'][0][4] = ''
        result['provenance'].remove(next(e for e in result['provenance']
            if e.get('source') == 'grid' and e['destination'] == {'table': 'L3/domestic', 'row': 0, 'column': 4}))
        return result

    monkeypatch.setattr(projection, 'project_l3', omit_slot)
    forms = contract_bindings()
    result = adapt_corporate_detail(iter(packets()), selected(), corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete']
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize('mode,used', [('json-first', 'dom'), ('json-only', 'none')])
@pytest.mark.parametrize('defect', ['missing-row', 'missing-footer', 'missing-evidence', 'missing-contract'])
def test_l3_final_contract_whole_return_dispatch(monkeypatch, mode, used, defect):
    adapter = importlib.import_module('coretax_json')
    result, forms = contract_case()
    section = next(s for s in result['sections'] if s['name'] == 'L3')
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L3')
    if defect == 'missing-row':
        section['tables'][1]['rows'].pop(0)
    elif defect == 'missing-footer':
        section['tables'][1]['footer'].pop()
    elif defect == 'missing-evidence':
        report['values'].pop()
    else:
        result['provenance'].pop('field_contracts')
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert not adapter.has_audit_dump_tables(result['sections'], provenance=result['provenance'])
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)

    class Capture:
        def request_observations(self):
            return []

        def drain(self, **kwargs):
            return {'complete': True, 'reasons': []}

        def iter_bodies(self, **kwargs):
            return iter(())

    dom_calls, events = [], []
    sentinel = {'name': 'DOM SENTINEL'}

    def dom(*args, **kwargs):
        dom_calls.append(True)
        return {'sections': [sentinel], 'capture_complete': True, 'attachments': [], 'errors': []}

    def unexpected_financial(*args, **kwargs):
        pytest.fail('Incomplete L3 reached native publication')

    monkeypatch.setattr(driver, 'observe_corporate_forms', lambda *args, **kwargs: forms)
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', lambda *args, **kwargs: result)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    monkeypatch.setattr(driver, 'capture_financial_detail', unexpected_financial)
    monkeypatch.setattr(driver.diagnostics, 'record', lambda event, **kwargs: events.append((event, kwargs)))
    actual = driver._hybrid_detail(None, selected(), corpus.SCOPE, None, Capture(), 1, None, detail_source=mode)
    audit = actual['detail_source']
    assert audit['used'] == used and audit['coverage']['complete'] is True
    assert audit['projection']['complete'] is False
    assert dom_calls == ([True] if mode == 'json-first' else [])
    assert actual['sections'] == ([sentinel] if mode == 'json-first' else [])
    assert actual['capture_complete'] is (mode == 'json-first')
    assert any(event == 'detail.source' and data.get('source_reason') == 'projection_incomplete'
               for event, data in events)


def test_l3_contract_refuses_rebinding_to_other_identical_request_event():
    result, forms = contract_case()
    contract = result['provenance']['field_contracts']['L3']
    events = result['provenance']['events']
    page = contract['pages'][0]
    repeated = deepcopy(next(e for e in events if e['sequence'] == page['sequence']))
    repeated['sequence'] = max(e['sequence'] for e in events) + 1
    events.append(repeated)
    page['sequence'] = repeated['sequence']
    # Correct query and HTTP metadata are insufficient: the direct ledger
    # must still refer to the selected original event.
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize('disabled', [False, True])
def test_l3_unprojected_enabled_form_requires_contract(disabled):
    result, forms = contract_case()
    forms[1]['disabled'] = disabled
    result['provenance']['field_contracts'].pop('L3')
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result) is disabled


@pytest.mark.parametrize('missing', [False, True])
def test_l3_optional_refund_preserves_all_three_original_destinations(missing):
    result, forms = contract_case(empty=True, refund_missing=missing)
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L3']
    entries = [e for e in report['values'] if e['path'] == [ROOT, 'OverseasRefundPreviousYear']]
    assert len(entries) == 3
    assert all(e['type'] == ('missing' if missing else 'null') and e['value'] is None for e in entries)
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    entries[-1]['type'] = 'null' if missing else 'missing'
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)



@pytest.mark.parametrize('defect', ['none', 'row', 'total', 'binding', 'sequence'])
def test_l3_initialization_packet_is_reconciled_not_published(defect):
    # Reproduce the observed old 500/4500 request plus the complete new
    # native request partition. Use smaller fixtures for negative variants.
    total = 4654 if defect == 'none' else 12
    offset = 4500 if defect == 'none' else 0
    row = inputs()[1][0]['data'][0]
    rows = [{**row, 'RecordId': f'fixture-{i}', 'WithholdingSlipsNumber': f'SLIP-{i}'}
            for i in range(total)]
    old_query = {**request(offset), 'Rows': 500}
    old_rows = deepcopy(rows[offset:offset+500])
    if defect == 'row':
        old_rows[0]['IncomeTax'] = 999
    initial = packet({'IsSuccessful': True, 'Payload': {
        'TotalRecords': total + (defect == 'total'), 'Data': old_rows, 'Index': None}},
        3 if defect != 'sequence' else 1000, GRID, old_query)
    raw = [fresh_packet(envelope()), packet({'IsSuccessful': True, 'Payload': inputs()[2]},
        2, FOOTER, {'ReturnSheetRecordId': corpus.RECORD_ID}), initial]
    queries = [request(i) for i in range(0, total, 10)]
    raw.extend(packet({'IsSuccessful': True, 'Payload': {
        'TotalRecords': total, 'Data': rows[q['First']:q['First']+10], 'Index': None}},
        i+4, GRID, q) for i,q in enumerate(queries))
    first_reference = len(raw)+1
    raw.extend(packet({'IsSuccessful': True, 'Payload': catalog(kind)}, first_reference+i,
        url, None, method='GET') for i,(kind,url) in enumerate(REFERENCES.items()))
    forms = contract_bindings()
    forms[1]['responses'][0]['requests'] = sorted(queries+[old_query], key=lambda q:q['First'])
    for i, ref in enumerate(forms[1]['projection']['references']):
        ref['sequences'] = [first_reference+i]
    if defect != 'binding':
        forms[1]['projection']['pagination_initialization'] = [old_query]
    result = adapt_corporate_detail(iter(raw), selected(), corpus.SCOPE, forms)
    if defect != 'none':
        assert not result['eligible']
        return
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    contract = result['provenance']['field_contracts']['L3']
    assert len(contract['pages']) == 466
    assert contract['pagination_initialization'][0]['sequence'] == 3
    b = next(s for s in result['sections'] if s['name'] == 'L3')['tables'][1]
    assert b['body_row_count'] == 4654
    assert b['rows'][4500][6] == 'SLIP-4500'
    assert b['rows'][4653][6] == 'SLIP-4653'
    contract['pagination_initialization'][0]['sequence'] = 4
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
