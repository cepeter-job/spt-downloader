"""Exact DOM shapes observed on 9 Dec; all business values synthetic."""
from copy import deepcopy

import pytest
from openpyxl import Workbook

from coretax_badan_template import _dom_induk_choices, _induk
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


@pytest.mark.parametrize('mutation', ['owner', 'ordinal', 'span', 'prefix', 'caption', 'headers'])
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
    elif mutation == 'headers':
        # Casefolded template matching still succeeds; exact DOM footer gate
        # must reject this unreviewed header spelling independently.
        table['headers'][1] = 'Kode'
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


def test_dom_induk_g_answer_heading_and_tariff_order():
    source = _induk_dom()
    group = 'G. PENGHITUNGAN ANGSURAN PPh PASAL 25 TAHUN BERJALAN'
    caption = ('20. Apakah Wajib Pajak merupakan Wajib Pajak tertentu yang harus '
               'menyampaikan Laporan Penghitungan Angsuran PPh Pasal 25?')
    source['fields'] = [
        {'group': group, 'field': 'IsCriteriaObligatedSubmit', 'label': 'Tidak', 'value': '0'},
        {'group': group, 'field': '', 'label': caption + ' * / Tidak / Ya', 'value': '0'},
        {'group': 'D. PENGHITUNGAN PPh', 'field': 'TaxRate',
         'label': '11. Tarif Pajak *', 'value': '1. Tarif umum'},
    ]
    before = deepcopy(source)
    sheet = Workbook().active
    report = _induk(sheet, [source])
    rows = [(a.value, b.value) for a, b in sheet.iter_rows(min_col=1, max_col=2)]
    heading = 'PENGHITUNGAN ANGSURAN PPh PASAL 25 TAHUN BERJALAN'
    captions = [label for label, _ in rows]
    assert captions.count(heading) == 1
    assert captions.count(caption + ' (Jawaban)') == 1
    assert rows[captions.index(heading) + 1] == (caption + ' (Jawaban)', 'Tidak')
    assert rows[-1] == ('Tarif Pajak *', 'Tarif umum')
    assert report['unmapped_fields'] == 1
    assert report['unmapped_field_identities'][0]['field'] == ''
    assert report['unmapped_tables'] == report['unmapped_rows'] == 1
    assert not report['complete']
    assert source == before


def test_dom_induk_c_answer_keeps_independent_monetary_companion():
    source = _induk_dom()
    group = ('C. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN '
             'YANG TIDAK TERMASUK OBJEK PAJAK')
    caption = ('Apakah Wajib Pajak menerima atau memperoleh penghasilan '
               'yang dikenakan PPh yang bersifat final?')
    source['fields'] = [
        {'group': group, 'field': 'IsIncomeSubject', 'label': 'Ya', 'value': '1'},
        {'group': group, 'field': '', 'label': '2. ' + caption + ' * / Tidak / Ya',
         'value': '123.456'},
    ]
    before = deepcopy(source)
    sheet = Workbook().active
    report = _induk(sheet, [source])
    rows = [(a.value, b.value) for a, b in sheet.iter_rows(min_col=1, max_col=2)]
    heading = ('PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN '
               'YANG TIDAK TERMASUK OBJEK PAJAK ')
    assert rows.count((caption, 123456)) == 1
    assert rows.count(('2. ' + caption + ' (Jawaban)', 'Ya')) == 1
    captions = [label for label, _ in rows]
    assert captions.count(heading) == 1
    assert captions.index(heading) < captions.index(caption) < captions.index(
        '2. ' + caption + ' (Jawaban)')
    assert report['unmapped_fields'] == 0
    assert report['unmapped_tables'] == report['unmapped_rows'] == 1
    assert not report['complete']
    assert source == before


@pytest.mark.parametrize('name', [None, 1, True, [], {}, b'Tabel 1'])
def test_dom_induk_choice_rejects_non_string_table_names(name):
    source = _induk_dom()
    source['tables'][0]['name'] = name
    before = deepcopy(source)
    assert _dom_induk_choices(source['fields'], [source]) == {}
    assert source == before


@pytest.mark.parametrize('table', [None, 1, 'Tabel 1', []])
def test_dom_induk_choice_rejects_non_mapping_table_entries(table):
    source = _induk_dom()
    source['tables'].append(table)
    before = deepcopy(source)
    assert _dom_induk_choices(source['fields'], [source]) == {}
    assert source == before
