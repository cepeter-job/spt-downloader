"""Row-compaction parity for Corporate and Masa; synthetic sheets only (#410)."""

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
import pytest

import coretax_badan_template as corporate
import coretax_template_cells as cells

PATTERNS = ('contiguous', 'alternating', 'sparse', 'no-delete')
COLUMNS = 6


def deleted_rows(pattern, rows):
    body = range(2, rows + 2)
    if pattern == 'contiguous':
        return set(body)
    if pattern == 'alternating':
        return {row for row in body if row % 2 == 0}
    if pattern == 'sparse':
        return {row for row in body if row % 10 != 2}
    return set()


def _populate(sheet, rows, footer):
    for row in range(1, footer + 1):
        for column in range(1, COLUMNS + 1):
            cell = sheet.cell(row, column)
            cell.number_format = '0.00' if column == 3 else '@'
            if row == 1:
                cell.value = f'HEADER {column}'
            elif row == footer:
                cell.value = f'=SUM(C2:C{rows + 1})' if column == 3 else f'TOTAL {column}'
            else:
                cell.value = f'SYNTHETIC {row} {column}'


def _decorate(sheet, footer):
    for row in range(2, footer + 1):
        if row % 10 == 3:
            sheet.row_dimensions[row].height = 18.0
            sheet.row_dimensions[row].hidden = row % 20 == 3
        elif row % 10 == 2:
            sheet.row_dimensions[row].height = 24.0
    for row in range(2, footer + 1, 50):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=2)
    sheet.merge_cells(start_row=footer, start_column=1, end_row=footer, end_column=2)


def build_sheet(pattern, rows):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'synthetic'
    footer = rows + 2
    _populate(sheet, rows, footer)
    _decorate(sheet, footer)
    deleted = deleted_rows(pattern, rows)
    for row in deleted:
        for column in range(1, COLUMNS + 1):
            cell = sheet.cell(row, column)
            if not isinstance(cell, MergedCell):
                cell.value = None
    return sheet, deleted, footer


def snapshot(sheet):
    values = []
    for row in range(1, sheet.max_row + 1):
        cells_in_row = []
        for column in range(1, sheet.max_column + 1):
            cell = sheet.cell(row, column)
            style = None if isinstance(cell, MergedCell) else (
                cell.number_format, cell.font.bold, cell.fill.fill_type,
                cell.border.left.style, cell.border.bottom.style)
            cells_in_row.append((type(cell.value), cell.value, style))
        values.append(tuple(cells_in_row))
    dimensions = {key: (dimension.height, dimension.hidden)
                  for key, dimension in sorted(sheet.row_dimensions.items())}
    merges = sorted(str(region) for region in sheet.merged_cells.ranges)
    return values, dimensions, merges


def expected_snapshot(sheet, deleted, footer):
    original = snapshot(sheet)
    survivors = [row for row in range(1, footer + 1) if row not in deleted]
    mapping = {old: new for new, old in enumerate(survivors, 1)}
    values = [original[0][old - 1] for old in survivors]
    dimensions = {}
    for old, dimension in original[1].items():
        if old in mapping:
            dimensions[mapping[old]] = dimension
    merges = []
    for region in original[2]:
        start, end = region.split(':')
        start_row = int(start[1:])
        end_row = int(end[1:])
        if start_row in mapping and end_row in mapping:
            merges.append(f'A{mapping[start_row]}:B{mapping[end_row]}')
    return values, dimensions, sorted(merges)


def run_engine(sheet, engine, deleted, footer):
    if engine == 'corporate':
        der_row, averages = corporate._compact_layout(
            sheet, 'l2', set(deleted), footer, {'0': f'C{footer}', '1': f'D{footer}'})
        moved_footer = footer - sum(old < footer for old in deleted)
        assert der_row == moved_footer
        assert averages == {'0': f'C{moved_footer}', '1': f'D{moved_footer}'}
        return
    cells._compact_rows(sheet, set(deleted))


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
@pytest.mark.parametrize('pattern', PATTERNS)
def test_compaction_preserves_values_styles_merges_dimensions_and_footer(tmp_path, engine, pattern):
    rows = 120
    sheet, deleted, footer = build_sheet(pattern, rows)
    expected = expected_snapshot(sheet, deleted, footer)
    run_engine(sheet, engine, deleted, footer)
    assert snapshot(sheet) == expected
    assert sheet.max_row == footer - len(deleted)
    path = tmp_path / f'{engine}-{pattern}.xlsx'
    sheet.parent.save(path)
    reopened = load_workbook(path)
    try:
        assert snapshot(reopened.active) == expected
    finally:
        reopened.close()


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_partial_merge_intersection_is_refused(engine):
    workbook = Workbook()
    sheet = workbook.active
    for row in range(1, 8):
        for column in range(1, 4):
            sheet.cell(row, column).value = None
    sheet['A1'] = 'TITLE'
    sheet['A7'] = 'TOTAL'
    sheet.merge_cells('A1:B1')
    sheet.merge_cells('A5:A6')
    with pytest.raises(ValueError, match='Pemadatan body memotong merge template'):
        run_engine(sheet, engine, {5}, 7)


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_merge_fully_inside_deleted_range_is_removed(engine):
    workbook = Workbook()
    sheet = workbook.active
    sheet['A1'] = 'TITLE'
    sheet['A7'] = 'TOTAL'
    sheet.merge_cells('A1:B1')
    sheet.merge_cells('A4:B5')
    sheet.merge_cells('A7:B7')
    run_engine(sheet, engine, {4, 5}, 7)
    assert sorted(str(region) for region in sheet.merged_cells.ranges) == ['A1:B1', 'A5:B5']
    assert sheet['A5'].value == 'TOTAL'


def test_merge_spanning_deleted_and_kept_rows_is_refused():
    workbook = Workbook()
    sheet = workbook.active
    sheet['A1'] = 'TITLE'
    sheet['A7'] = 'TOTAL'
    sheet.merge_cells('A1:B1')
    sheet.merge_cells('A4:B5')
    with pytest.raises(ValueError, match='Pemadatan body memotong merge template'):
        cells._compact_rows(sheet, {5})
    assert 'A4:B5' in {str(region) for region in sheet.merged_cells.ranges}


def test_masa_refuses_deleting_a_row_with_content():
    workbook = Workbook()
    sheet = workbook.active
    sheet['A1'] = 'TITLE'
    sheet['A4'] = 'SYNTHETIC'
    sheet['A7'] = 'TOTAL'
    with pytest.raises(ValueError, match='Pemadatan template menargetkan baris berisi data'):
        cells._compact_rows(sheet, {4})
    assert sheet['A4'].value == 'SYNTHETIC'


def test_corporate_allows_reviewed_layout_deletion_of_nonempty_rows():
    workbook = Workbook()
    sheet = workbook.active
    sheet['A1'] = 'TITLE'
    sheet['A4'] = 'SYNTHETIC'
    sheet['A7'] = 'TOTAL'
    corporate._compact_layout(sheet, 'l2', {4}, 7, {'0': 'C7'})
    assert sheet['A3'].value is None and sheet['A6'].value == 'TOTAL'


def test_corporate_l1d_deletion_plan_remaps_der_and_averages():
    workbook = Workbook()
    sheet = workbook.active
    for row in range(1, 15):
        sheet.cell(row, 1).value = None
    sheet['A14'] = 'TOTAL'
    der_row, averages = corporate._compact_layout(
        sheet, 'l1-d', {6, 8}, 14, {'0': 'C12', '1': 'C13'})
    assert der_row == 8
    assert averages == {'0': 'C6', '1': 'C7'}
