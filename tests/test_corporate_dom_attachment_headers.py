"""Synthetic regression coverage for reviewed DOM attachment headers."""
from copy import deepcopy

import pytest

from coretax_badan_template import _dom_header_extension, render_template_form, template_workbook
from test_corporate_dom_total_footer import synthetic_table


_CASES = [
    ('L2', 'TaxPeriodYear', 'Tahun Pajak/Bagian Tahun Pajak', 'CollectorTin', 'Nomor Identitas WP', 12),
    ('L3', 'TaxPeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'Nomor Identitas WP', 10),
    ('L4', 'TaxYear', 'Tahun Pajak', 'TaxpayerIdentificationNumber', 'Nomor Identitas WP', 7),
    ('L6', 'TaxPeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'Nomor Identitas WP', 2),
    ('L7', 'TaxPeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'Nomor Identitas WP', 9),
    ('L9', 'PeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'NPWP', 9),
    ('L10-A', 'PeriodYear', 'Tahun Pajak', 'CollectorTin', 'Nomor Identitas WP', 9),
    ('L10-C', 'PeriodYear', 'Tahun Pajak', 'CollectorTin', 'Nomor Identitas WP', 5),
    ('L11-A', 'TaxPeriodYear', 'Tahun Pajak/Bagian Tahun Pajak', 'CollectorTin', 'NPWP', 10),
    ('L11-B', 'TaxPeriodYear', 'Tahun Pajak/Bagian Tahun Pajak', 'CollectorTin', 'NPWP', 5),
    ('L11-C', 'TaxPeriodYear', 'Tahun Pajak/Bagian Tahun Pajak', 'CollectorTin', 'Nomor Identitas WP', 16),
]


def source(case, tables=None):
    form, year_name, year_label, tin_name, tin_label, _ = case
    return {
        'name': form, 'text': '', 'tables': (
            tables if tables is not None else [] if form == 'L6' else [{'name': 'Tabel 1'}]),
        'fields': [
            {'group': 'HEADER', 'field': year_name, 'label': year_label, 'value': '2025'},
            {'group': 'HEADER', 'field': tin_name, 'label': tin_label, 'value': '0000000000000001'},
        ],
    }


@pytest.mark.parametrize('case', _CASES, ids=[case[0] for case in _CASES])
def test_dom_header_contract_preserves_original_layout(case):
    form, _, year_label, _, tin_label, width = case
    book, sheets = template_workbook([])
    sheet = sheets[form.lower()]
    section = source(case)
    before = deepcopy(section)
    cells = [(c.row, c.column, c.value, c.data_type)
             for row in sheet.iter_rows() for c in row if c.value is not None]
    merges = {(r.min_row + 2, r.max_row + 2, r.min_col, r.max_col)
              for r in sheet.merged_cells.ranges}
    remaining, mapped = _dom_header_extension(sheet, form.lower(), section['fields'], [section])
    assert mapped and remaining == []
    assert section == before
    assert [sheet.cell(i, 1).value for i in (1, 2)] == [year_label, tin_label]
    for row, value in [(1, '2025'), (2, '0000000000000001')]:
        assert sheet.cell(row, width).value == value
        assert sheet.cell(row, width).data_type == 's'
        assert sheet.cell(row, width).number_format == '@'
        assert sheet.row_dimensions[row].hidden is True
    assert not sheet.row_dimensions[3].hidden
    assert all((sheet.cell(r + 2, c).value, sheet.cell(r + 2, c).data_type) == (v, t)
               for r, c, v, t in cells)
    assert merges == {(r.min_row, r.max_row, r.min_col, r.max_col)
                      for r in sheet.merged_cells.ranges if r.min_row > 2}
    book.close()


@pytest.mark.parametrize('mutation', [
    'duplicate_name', 'duplicate_caption', 'owner', 'caption', 'missing',
    'year_number', 'year_invalid', 'tin_number', 'tin_short', 'formula_literal',
    'native', 'foreign_form', 'unknown_table', 'layout', 'formula', 'consumed',
])
def test_dom_header_refusal_leaves_both_controls_and_layout_unchanged(mutation):
    case = _CASES[0]
    book, sheets = template_workbook([])
    sheet = sheets['l2']
    section = source(case)
    fields = section['fields']
    if mutation == 'duplicate_name':
        fields.append({**fields[0], 'group': 'foreign'})
    elif mutation == 'duplicate_caption':
        fields.append({**fields[0], 'field': 'foreign'})
    elif mutation == 'owner':
        fields[0]['group'] = 'foreign'
    elif mutation == 'caption':
        fields[0]['label'] = 'foreign'
    elif mutation == 'missing':
        fields.pop()
    elif mutation == 'year_number':
        fields[0]['value'] = 2025
    elif mutation == 'year_invalid':
        fields[0]['value'] = '2025/2026'
    elif mutation == 'tin_number':
        fields[1]['value'] = 1000000000000000
    elif mutation == 'tin_short':
        fields[1]['value'] = '1'
    elif mutation == 'formula_literal':
        fields[1]['value'] = '=1+1'
    elif mutation == 'native':
        section['projection_complete'] = True
    elif mutation == 'foreign_form':
        section['name'] = 'L3'
    elif mutation == 'unknown_table':
        section['tables'][0]['name'] = 'L2'
    elif mutation == 'layout':
        sheet['A1'] = 'wrong'
    elif mutation == 'formula':
        sheet['B3'] = '=1+1'
    elif mutation == 'consumed':
        fields = fields[:1]
    before = deepcopy(section)
    layout = (sheet.max_row, sheet['A1'].value, sheet['A2'].value,
              set(map(str, sheet.merged_cells.ranges)))
    remaining, mapped = _dom_header_extension(sheet, 'l2', fields, [section])
    assert not mapped and remaining is fields and section == before
    assert layout == (sheet.max_row, sheet['A1'].value, sheet['A2'].value,
                      set(map(str, sheet.merged_cells.ranges)))
    book.close()


def test_dom_l11b_header_insertion_preserves_derived_formula_and_unrelated_control():
    tables = [
        synthetic_table('L11-B', 11, 1, 1, ['TOTAL', *(['0'] * 12), '75'], [3, *([1] * 13)]),
        synthetic_table('L11-B', 17, 2, 5, ['TOTAL', *(['0'] * 12), '25'], [1] * 14),
        synthetic_table('L11-B', 30, 3, 1, ['TOTAL', *(['0'] * 4)], [1] * 5),
    ]
    section = source(_CASES[-2], tables)
    section['fields'].append({'group': 'III. PENGHITUNGAN BIAYA PINJAMAN',
                              'field': 'IsDocumentListForm', 'label': 'Ya', 'value': '1'})
    before = deepcopy(section)
    book, sheets = template_workbook([])
    sheet = sheets['l11-b']
    report = render_template_form(sheet, 'L11-B', [section])
    assert report['mapped_dom_header_fields'] == 2
    assert report['unmapped_fields'] == 1 and not report['complete']
    assert report['derived_complete']
    assert sheet['P15'].value == 75 and sheet['N25'].value == 25
    assert sheet['C28'].value == '=P15'
    assert sheet['C29'].value == '=N25'
    assert sheet['D28'].value == '=C28/C29'
    assert 'A15:C15' in sheet.merged_cells
    assert section == before
    book.close()
