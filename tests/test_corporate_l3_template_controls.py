"""Issue #385: only exact, safe overseas L3 controls gain worksheet slots."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

import coretax_badan_template as template
from support_templates import section
from test_corporate_compact_export import RESOURCE, export, table


GROUP = 'A. PENGHASILAN DARI LUAR NEGERI'
CAPTIONS = (
    'PENGEMBALIAN/PENGURANGAN PAJAK PENGHASILAN LUAR NEGERI (PASAL 24) YANG TELAH DIKREDITKAN UNTUK TAHUN SEBELUMNYA',
    'JUMLAH PAJAK PENGHASILAN YANG DIBAYAR DI LUAR NEGERI YANG DAPAT DIPERHITUNGKAN DALAM TAHUN BERJALAN',
)
NAMES = ('OverseasRefundPreviousYear', 'OverseasTotalCalculatedCurrentYear')


def fields(values):
    return [{'group': GROUP, 'field': name, 'label': caption, 'value': value}
            for name, caption, value in zip(NAMES, CAPTIONS, values)]


@pytest.mark.parametrize(('overseas_count', 'domestic_count'), [(0, 0), (1, 60), (3, 4656)])
def test_controls_follow_overseas_growth_and_domestic_compaction(tmp_path, overseas_count, domestic_count):
    overseas = [[str(i), 'SYNTHETIC', 'COUNTRY', '01-01-2025', 'INCOME',
                 '100', '10', 'XXX', '20,00', '5'] for i in range(overseas_count)]
    domestic = [[str(i), 'SYNTHETIC', '0000000000000002', 'TAX',
                 '100', '10', f'000{i}', '01-01-2025'] for i in range(domestic_count)]
    a = table('L3', 2, overseas, footer=[['', 'JUMLAH', '300', '30', '', '15']],
              spans=[[1, 4, 1, 1, 2, 1]])
    b = table('L3', 7, domestic, footer=[['JUMLAH', '999', '888', ''],
              ['KREDIT PAJAK LUAR NEGERI', '', '15', ''], ['JUMLAH KREDIT PAJAK', '', '903', '']],
              spans=[[4, 1, 1, 2]] * 3)
    # Deliberately different from footer values: never derive either control.
    book, reports = export(tmp_path, [section('L3', tables=[a, b],
                                  fields=fields(['-1.234', '999.999.999.999.999']))])
    try:
        sheet = book['L3']
        first = 4 + max(1, overseas_count)
        assert sheet.cell(first, 1).value == CAPTIONS[0]
        assert sheet.cell(first, 10).value == -1234
        assert sheet.cell(first + 1, 1).value == CAPTIONS[1]
        assert sheet.cell(first + 1, 10).value == 999_999_999_999_999
        assert sheet.cell(first, 10).data_type == sheet.cell(first + 1, 10).data_type == 'n'
        assert f'A{first}:I{first}' in sheet.merged_cells
        assert f'A{first + 1}:I{first + 1}' in sheet.merged_cells
        assert sheet.cell(first + 2, 1).value is None
        assert sheet.cell(first + 3, 1).value == 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN'
        assert sheet.cell(first - 1, 10).value == 15
        last = first + 4 + max(1, domestic_count)
        assert sheet.cell(last + 1, 5).value == 999
        assert sheet.cell(last + 1, 6).value == 888
        assert sheet.cell(last + 2, 6).value == 15
        assert sheet.cell(last + 3, 6).value == 903
        if domestic_count:
            assert sheet.cell(last, 7).value == f'000{domestic_count - 1}'
        assert reports[0]['complete'] and reports[0]['unmapped_fields'] == 0
    finally:
        book.close()


@pytest.mark.parametrize('blank', [None, ''])
def test_blank_and_explicit_zero_are_distinct(tmp_path, blank):
    book, reports = export(tmp_path, [section('L3', fields=fields([blank, '0']))])
    try:
        sheet = book['L3']
        assert sheet['A5'].value == CAPTIONS[0] and sheet['J5'].value in (None, '')
        assert sheet['A6'].value == CAPTIONS[1] and sheet['J6'].value == 0
        assert reports[0]['complete']
    finally:
        book.close()


@pytest.mark.parametrize('defect', ['duplicate', 'caption-duplicate', 'wrong-group', 'wrong-caption',
                                    'missing-value', 'boolean', 'fraction', 'unsafe-precision',
                                    'formula', 'malformed', 'unknown-field'])
def test_ambiguous_or_unsafe_control_stays_unmapped(tmp_path, defect):
    source = fields(['1', '2'])
    if defect == 'duplicate':
        source.append(deepcopy(source[0]))
    elif defect == 'caption-duplicate':
        source.append({**source[0], 'field': 'Unknown'})
    elif defect == 'wrong-group':
        source[0]['group'] = 'HEADER'
    elif defect == 'wrong-caption':
        source[0]['label'] += ' altered'
    elif defect == 'missing-value':
        source[0].pop('value')
    elif defect == 'unknown-field':
        source[0]['field'] = 'Unknown'
    else:
        source[0]['value'] = {'boolean': True, 'fraction': '1,5',
                              'unsafe-precision': '1000000000000000',
                              'formula': '=1+2', 'malformed': '1.00'}[defect]
    book, reports = export(tmp_path, [section('L3', fields=source)])
    try:
        sheet = book['L3']
        assert sheet['A5'].value == CAPTIONS[1] and sheet['J5'].value == 2
        assert all(cell.value != CAPTIONS[0] for row in sheet for cell in row)
        assert not reports[0]['complete']
        assert reports[0]['unmapped_fields'] == len(source) - 1
    finally:
        book.close()


@pytest.mark.parametrize('defect', ['occupied-spacer', 'changed-heading', 'changed-footer-merge'])
def test_unknown_template_geometry_is_not_overwritten(defect):
    book = load_workbook(RESOURCE)
    try:
        sheet = book['L3']
        if defect == 'occupied-spacer':
            sheet['J5'] = 'KEEP'
        elif defect == 'changed-heading':
            sheet['A6'] = 'OTHER GROUP'
        else:
            sheet.unmerge_cells('A4:E4')
        source = fields(['1', '2'])
        before = [(c.coordinate, c.value) for row in sheet.iter_rows(min_row=1, max_row=8) for c in row]
        pending, deleted = template._l3_overseas_controls(sheet, source, 5, {20})
        assert pending == source and deleted == {20}
        assert before == [(c.coordinate, c.value) for row in sheet.iter_rows(min_row=1, max_row=8) for c in row]
    finally:
        book.close()
