"""Exact DOM shapes observed on 9 Dec; all business values synthetic."""
from copy import deepcopy

import pytest
from openpyxl import Workbook

from coretax_badan_template import _induk
from support_templates import section
from test_corporate_dom_total_footer import synthetic_table, workbook


_L4_GROUP = 'B. PENGHASILAN YANG TIDAK TERMASUK OBJEK PAJAK'


def _l4():
    table = synthetic_table('L4', 8, 2, 1, ['', 'TOTAL', '123.456'], [1, 3, 1])
    table['group'] = _L4_GROUP
    table['rows'][0] = ['1', 'SYNTHETIC', 'SYNTHETIC INCOME', 'SYNTHETIC SOURCE', '123.456']
    return table


def test_dom_l4_excluded_income_footer_binds_reviewed_merged_label(tmp_path):
    table = _l4()
    book, report = workbook(tmp_path, 'L4', [table])
    try:
        sheet = book['L4']
        assert sheet['A9'].value == '1'
        assert sheet['B9'].value == 'SYNTHETIC'
        assert sheet['E9'].value == 123456
        assert sheet['A10'].value == 'JUMLAH'
        assert sheet['E10'].value == 123456
        assert 'A10:D10' in sheet.merged_cells
        assert report['unmapped_rows'] == report['unmapped_tables'] == 0
    finally:
        book.close()


@pytest.mark.parametrize('mutation', ['owner', 'ordinal', 'span', 'prefix', 'caption'])
def test_dom_l4_unreviewed_footer_remains_pending(tmp_path, mutation):
    table = _l4()
    if mutation == 'owner':
        table['group'] = 'foreign'
    elif mutation == 'ordinal':
        table['name'] = 'Tabel 3'
    elif mutation == 'span':
        table['footer_spans'][0] = [2, 2, 1]
    elif mutation == 'prefix':
        table['footer'][0][0] = 'unexpected'
    else:
        table['footer'][0][1] = 'total'
    table['rows'][-1] = table['footer'][0].copy()
    book, report = workbook(tmp_path, 'L4', [table])
    try:
        assert report['complete'] is False
        assert report['unmapped_tables'] == 1
        assert report['unmapped_rows'] == 2
        assert book['L4']['B9'].value != 'SYNTHETIC'
    finally:
        book.close()


_GROUP = 'D. PENGHITUNGAN PPh'
_CAPTION = '8. Apakah terdapat kerugian fiskal yang dapat dikompensasikan? * / Tidak / Ya'
_ANSWER = '8. Apakah terdapat kerugian fiskal yang dapat dikompensasikan? (Jawaban)'


def _induk_dom():
    return section('Induk', fields=[
        {'group': _GROUP, 'field': 'IsCarriedForward', 'label': 'Ya', 'value': '1'},
        {'group': _GROUP, 'field': '', 'label': _CAPTION, 'value': '0'},
    ], tables=[{'name': 'Tabel 1', 'group': 'I. LAMPIRAN LAINNYA',
                'headers': ['NO.', 'NAMA DOKUMEN', 'TINDAKAN'],
                'rows': [['1', 'SYNTHETIC', 'Unduh']], 'footer': [],
                'footer_spans': [], 'body_row_count': 1, 'complete': True, 'pages': 1}])


def test_dom_induk_named_answer_is_not_the_composite_value():
    source = _induk_dom()
    before = deepcopy(source)
    sheet = Workbook().active
    report = _induk(sheet, [source])
    rows = {a.value: b.value for a, b in sheet.iter_rows(min_col=1, max_col=2)}
    assert rows[_ANSWER] == 'Ya'
    assert source == before
    assert report['unmapped_fields'] == 1
    assert report['unmapped_field_identities'][0]['field'] == ''
    assert report['unmapped_tables'] == report['unmapped_rows'] == 1
    assert not report['complete']


@pytest.mark.parametrize('mutation', ['owner', 'value', 'label', 'duplicate',
                                     'companion', 'duplicate_companion', 'native', 'foreign_table'])
def test_dom_induk_choice_requires_independent_exact_identity(mutation):
    source = _induk_dom()
    fields = source['fields']
    if mutation == 'owner':
        fields[0]['group'] = 'foreign'
    elif mutation == 'value':
        fields[0]['value'] = '0'
    elif mutation == 'label':
        fields[0]['label'] = 'yes'
    elif mutation == 'duplicate':
        fields.append(deepcopy(fields[0]))
    elif mutation == 'companion':
        fields[1]['label'] = 'unknown question'
    elif mutation == 'duplicate_companion':
        fields.append(deepcopy(fields[1]))
    elif mutation == 'native':
        source['projection_complete'] = True
    else:
        source['tables'][0]['name'] = '/MainFormData'
    before = deepcopy(source)
    sheet = Workbook().active
    report = _induk(sheet, [source])
    assert _ANSWER not in [cell.value for cell in sheet['A']]
    assert report['unmapped_fields'] == len(fields)
    assert source == before
    assert not report['complete']
