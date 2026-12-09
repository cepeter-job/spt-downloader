"""Synthetic Branch ID Summary JSON and clean layout contracts."""
from copy import deepcopy
import hashlib
import json

import pytest

from coretax_json import JsonSafetyError
from coretax_pph21_json_bindings import (
    BRANCH_SUMMARY_COLUMNS, BRANCH_SUMMARY_ENDPOINT, BRANCH_SUMMARY_HEADERS,
    BRANCH_SUMMARY_NAME,
)
from masa_json_fixtures import RECORD, SCOPE, packet
from pph21_projection_fixture import case
from support_templates import run_for
from test_pph21_template import export
from coretax_masa_json import adapt_masa_detail


def branch_case(count=2):
    record, bodies, forms = case()
    data = []
    for index in range(count):
        row = {'No': str(index + 1), 'NITKU': f'{index + 1:022d}'}
        for key, _ in BRANCH_SUMMARY_COLUMNS[2:]:
            row[key] = '2' if key.startswith('Count') else 123456
        data.append(row)
    request = {'ReturnSheetRecordId': RECORD}
    sequence = len(bodies) + 1
    item = packet('PPh Pasal 21/26', {'Data': data, 'TotalRecords': count, 'Index': None},
                  request=request, sequence=sequence)
    item['context']['url'] = BRANCH_SUMMARY_ENDPOINT
    bodies.append(item)
    fields = [{'field': field, 'label': field, 'group': 'HEADER', 'tag': 'INPUT', 'column_label': ''}
              for field in ('Tin', 'TaxPeriod')]
    forms.append({'name': BRANCH_SUMMARY_NAME, 'fields': fields,
                  'builds': dict(forms[0]['builds']), 'locale': 'id-ID', 'timezone': 'Asia/Jakarta',
                  'tables': [{'name': 'branchid-summary', 'group': 'HEADER',
                              'headers': list(BRANCH_SUMMARY_HEADERS), 'footer_spans': [],
                              'endpoint': BRANCH_SUMMARY_ENDPOINT, 'source_total': count,
                              'requests': [{'request_json': request, 'sequences': [sequence]}]}]})
    return record, bodies, forms


def adapt(record, bodies, forms):
    return adapt_masa_detail(bodies, record=record, scope=SCOPE, observed_forms=forms)


@pytest.mark.parametrize('count', [0, 1, 3])
def test_branch_summary_complete_native_workbook(tmp_path, count):
    record, bodies, forms = branch_case(count)
    before = deepcopy((record, bodies, forms))
    result = adapt(record, bodies, forms)
    assert result['eligible'], result['reason']
    assert len(result['sections']) == 6
    assert result['coverage']['grids'][-1]['source_total'] == count
    assert result['sections'][-1]['tables'][0]['body_row_count'] == count
    assert (record, bodies, forms) == before
    reports = []
    book = export(run_for(result['sections'], key=RECORD), tmp_path, reports=reports)
    try:
        sheet = book[BRANCH_SUMMARY_NAME]
        assert sheet.max_column == 17
        assert all(cell.fill.patternType is None for row in sheet.iter_rows() for cell in row)
        assert sheet['A1'].value == BRANCH_SUMMARY_NAME
        assert sheet['B3'].value == 'Branch ID'
        assert sheet['C3'].value == 'BPMP' and sheet['O3'].value == 'BP26'
        assert sheet['D4'].value == 'Gross Income (Rp)'
        assert all(report['complete'] for report in reports)
        for index in range(count):
            row = index + 5
            assert sheet.cell(row, 2).value == f'{index + 1:022d}'
            assert sheet.cell(row, 2).data_type == 's'
            assert sheet.cell(row, 3).value == 2
            assert sheet.cell(row, 4).value == 123456
            assert sheet.cell(row, 17).value == 123456
    finally:
        book.close()


@pytest.mark.parametrize('defect', ['missing-tab', 'missing-packet', 'extra-request', 'wrong-header',
                                   'fractional-money', 'numeric-tin', 'extra-key', 'bad-count',
                                   'count-mismatch', 'display-count', 'duplicate-tin', 'foreign-request',
                                   'duplicate-control', 'unknown-control'])
def test_branch_summary_rejects_unproved_or_contradictory_evidence(defect):
    record, bodies, forms = branch_case()
    table = forms[-1]['tables'][0]
    packet = bodies[-1]
    envelope = json.loads(packet['body'])
    data = envelope['Payload']['Data']
    if defect == 'missing-tab':
        forms.pop()
    elif defect == 'missing-packet':
        bodies.pop()
    elif defect == 'extra-request':
        table['requests'][0]['request_json']['First'] = 0
        packet['context']['request_json']['First'] = 0
    elif defect == 'wrong-header':
        table['headers'][2] = 'UNREVIEWED'
    elif defect == 'fractional-money':
        data[0]['SumGrossIncomeBpmp'] = 123.5
    elif defect == 'numeric-tin':
        data[0]['NITKU'] = 1
    elif defect == 'extra-key':
        data[0]['Unexpected'] = 1
    elif defect == 'bad-count':
        data[0]['CountBpmp'] = -1
    elif defect == 'count-mismatch':
        envelope['Payload']['TotalRecords'] = 99
    elif defect == 'display-count':
        table['source_total'] = 1
    elif defect == 'duplicate-control':
        forms[-1]['fields'][1] = deepcopy(forms[-1]['fields'][0])
    elif defect == 'unknown-control':
        forms[-1]['fields'][0]['field'] = 'Unknown'
    elif defect == 'duplicate-tin':
        data[1]['NITKU'] = data[0]['NITKU']
    else:
        packet['context']['request_json']['ReturnSheetRecordId'] = 'synthetic-foreign'
    raw = json.dumps(envelope).encode()
    packet.update(body=raw)
    packet['context'].update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    if defect in ('count-mismatch', 'duplicate-tin', 'foreign-request'):
        with pytest.raises(JsonSafetyError):
            adapt(record, bodies, forms)
    else:
        result = adapt(record, bodies, forms)
        assert not result['eligible'] and result['sections'] == []


def test_branch_summary_dom_workbook_same_layout(tmp_path):
    record, bodies, forms = branch_case(1)
    result = adapt(record, bodies, forms)
    section = deepcopy(result['sections'][-1])
    section['tables'][0]['name'] = 'Tabel 1'
    section['fields'] = [
        {'field': 'Tin', 'label': 'Nomor Identitas WP', 'group': 'HEADER', 'value': '0000000000000001'},
        {'field': 'TaxPeriod', 'label': 'Tax Period (MM-YYYY)', 'group': 'HEADER', 'value': '01-2025'},
    ]
    reports = []
    before = deepcopy(section)
    book = export(run_for([section]), tmp_path, reports=reports)
    try:
        assert section == before
        assert reports[0]['complete']
        assert book[BRANCH_SUMMARY_NAME]['B5'].value == '0000000000000000000001'
        assert book[BRANCH_SUMMARY_NAME]['Q5'].value == 123456
    finally:
        book.close()

def test_unreviewed_branch_dom_table_retains_raw_evidence(tmp_path):
    record, bodies, forms = branch_case(1)
    result = adapt(record, bodies, forms)
    section = deepcopy(result['sections'][-1])
    section['tables'][0]['headers'][-1] = 'UNREVIEWED'
    reports = []
    book = export(run_for([section]), tmp_path, reports=reports)
    try:
        assert not reports[0]['complete']
        assert reports[0]['unmapped_tables'] == 1
        values = {cell.value for row in book[BRANCH_SUMMARY_NAME] for cell in row}
        assert 'UNREVIEWED' in values and '0000000000000000000001' in values
    finally:
        book.close()
