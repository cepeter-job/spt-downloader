"""Synthetic exporter mapping extensions; source and capture contracts stay intact."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

import coretax_badan_template as template
from test_corporate_compact_export import RESOURCE, export
from support_templates import section


@pytest.mark.parametrize(('form', 'reason', 'year_name', 'year_label', 'column'), [
    ('L2', 'unmapped_l2_header_controls', 'TaxPeriodYear', 'Tahun Pajak/Bagian Tahun Pajak', 'L'),
    ('L10-A', 'l10a_header_slots_omitted', 'PeriodYear', 'Tahun Pajak', 'I'),
])
@pytest.mark.parametrize('defect', [None, 'duplicate', 'wrong-owner', 'bad-year', 'unknown-reason', 'missing', 'extra'])
def test_native_headers_require_exact_two_controls(tmp_path, form, reason, year_name, year_label, column, defect):
    fields = [{'group': 'HEADER', 'field': year_name, 'label': year_label, 'value': '2025'},
              {'group': 'HEADER', 'field': 'CollectorTin', 'label': 'Nomor Identitas WP', 'value': '0000000000000002'}]
    if defect == 'duplicate':
        fields.append(deepcopy(fields[0]))
    elif defect == 'wrong-owner':
        fields[0]['group'] = 'OTHER'
    elif defect == 'bad-year':
        fields[0]['value'] = '2025.0'
    elif defect == 'missing':
        fields.pop()
    elif defect == 'extra':
        fields.append({'group': 'OTHER', 'field': 'Unknown', 'label': 'UNKNOWN', 'value': '7'})
    source = section(form, fields=fields)
    source.update(projection_complete=False, projection_reason='unproved' if defect == 'unknown-reason' else reason)
    book, reports = export(tmp_path, [source])
    try:
        sheet = book[form]
        report = reports[0]
        if defect in (None, 'extra'):
            assert sheet['A1'].value == year_label
            assert sheet[column+'1'].value == '2025' and sheet[column+'1'].data_type == 's'
            assert sheet[column+'2'].value == '0000000000000002'
            assert sheet.row_dimensions[1].hidden is True
            assert sheet.row_dimensions[2].hidden is True
            assert not sheet.row_dimensions[3].hidden
            assert report['mapped_native_header_fields'] == 2
            assert report['complete'] is (defect is None)
            assert report['unmapped_fields'] == (1 if defect else 0)
        else:
            assert sheet['A1'].value != year_label
            assert not report['complete'] and report['unmapped_fields'] == len(fields)
            assert report['derived_reason'] == source['projection_reason']
    finally:
        book.close()


@pytest.mark.parametrize('defect', [None, 'wrong-path', 'duplicate', 'wrong-type', 'incomplete', 'unknown-root'])
def test_retained_evidence_classification_does_not_clear_mapping(defect):
    raw = {'name': '/MainFormData', 'headers': ['JSON path', 'JSON type', 'Source value'],
           'rows': [['/MainFormData/One', 'number', '7'], ['/MainFormData/Two', 'null', None]], 'complete': True}
    if defect == 'wrong-path':
        raw['rows'][0][0] = '/Other/One'
    elif defect == 'duplicate':
        raw['rows'][1][0] = raw['rows'][0][0]
    elif defect == 'wrong-type':
        raw['rows'][0][2] = 7
    elif defect == 'incomplete':
        raw['complete'] = False
    elif defect == 'unknown-root':
        raw['name'] = '/Unknown'
    report = template._clean_report([], [{**raw, 'complete': False}], form='induk',
                                    source_tables=[raw], derived_complete=False,
                                    derived_reason='unprojected_induk_captions')
    assert not report['complete'] and report['unmapped_tables'] == 1 and report['unmapped_rows'] == 2
    if defect is None:
        assert report['retained_evidence_tables'] == 1 and report['retained_evidence_rows'] == 2
    else:
        assert 'retained_evidence_tables' not in report


@pytest.mark.parametrize('defect', ['wrong-group', 'duplicate', 'bad-money', 'wrong-caption'])
def test_l11a_recap_refuses_unproved_values(defect):
    book = load_workbook(RESOURCE)
    try:
        sheet = book['L11-A']
        field = {'group': template._L11A_RECAP_GROUP, 'field': 'ResidencyCost',
                 'label': 'Biaya yang dikeluarkan untuk tempat tinggal, termasuk perumahan untuk pegawai dan keluarganya',
                 'value': '123'}
        source = [field]
        if defect == 'wrong-group':
            field['group'] = 'OTHER'
        elif defect == 'duplicate':
            source.append(deepcopy(field))
        elif defect == 'bad-money':
            field['value'] = '=123'
        else:
            field['label'] += '!'
        assert template._l11a_recap_extension(sheet, source) == source
        assert sheet.max_row == 305
    finally:
        book.close()
