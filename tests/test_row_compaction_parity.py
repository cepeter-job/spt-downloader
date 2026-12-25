"""Row-compaction parity for Corporate and Masa; synthetic sheets only (#410)."""

from xml.etree import ElementTree
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils.cell import get_column_letter, range_boundaries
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
            cell.number_format = '0.00' if column == 3 else ('#,##0' if column == 2 else '@')
            if row == 1:
                cell.value = f'HEADER {column}'
            elif row == footer:
                cell.value = f'=SUM(C2:C{rows + 1})' if column == 3 else f'TOTAL {column}'
            elif column == 1:
                cell.value = f'SYNTHETIC {row} {column}'
            elif column == 2:
                cell.value = row * 1000 + column
            elif column == 3:
                cell.value = row + 0.25
            elif column == 4:
                cell.value = row % 2 == 0
            elif column == 5:
                cell.value = f'=B{row}+C{row}'
            else:
                cell.value = None if row % 2 else ''


def _decorate(sheet, footer, *, merges=True):
    for row in range(1, footer + 1):
        for column in range(1, COLUMNS + 1):
            cell = sheet.cell(row, column)
            cell.font = Font(name='Consolas', size=13 if row % 5 == 0 else 12,
                             bold=row % 7 == 0 or column == 1, italic=row % 3 == 0,
                             color='FF123456')
            if row % 5 == 0:
                cell.fill = PatternFill(fill_type='solid', start_color='FF00FF00',
                                        end_color='FF00FF00')
            cell.alignment = Alignment(horizontal='right' if column % 2 else 'center',
                                       vertical='center', wrap_text=True)
            cell.border = Border(
                left=Side(style='thick', color='FF0000FF'),
                right=Side(style='medium' if column == 1 else 'dashed', color='FF00FF00'),
                top=Side(style='thin', color='FFFF0000'),
                bottom=Side(style='double', color='FF000000'))
            if row % 9 == 0:
                cell.protection = Protection(locked=False, hidden=True)
    for row in range(2, footer - 1):
        if row % 10 == 3:
            sheet.row_dimensions[row].height = 18.0
            sheet.row_dimensions[row].hidden = row % 20 == 3
        elif row % 10 == 2:
            sheet.row_dimensions[row].height = 24.0
    if merges:
        for row in range(2, footer - 1, 50):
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
    return workbook, deleted, footer


def _build_with_merges(footer, deleted, merges):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'synthetic'
    _populate(sheet, footer - 2, footer)
    for row in deleted:
        for column in range(1, COLUMNS + 1):
            cell = sheet.cell(row, column)
            if not isinstance(cell, MergedCell):
                cell.value = None
    _decorate(sheet, footer, merges=False)
    for merge in merges:
        sheet.merge_cells(merge)
    return workbook, sheet


def _color(color):
    if color is None:
        return None
    if color.type == 'rgb':
        value = color.rgb
    elif color.type == 'theme':
        value = color.theme
    elif color.type == 'indexed':
        value = color.indexed
    else:
        value = color.type
    return (color.type, value, color.tint)


def _border(side):
    return (side.style, _color(side.color)) if side is not None else None


def cell_fingerprint(cell):
    border = cell.border
    return (
        type(cell).__name__, cell.data_type, type(cell.value), cell.value,
        cell.number_format, cell.font.name, cell.font.size, cell.font.bold,
        cell.font.italic, cell.font.underline, cell.font.strike, _color(cell.font.color),
        cell.fill.fill_type, _color(cell.fill.start_color), _color(cell.fill.end_color),
        cell.alignment.horizontal, cell.alignment.vertical, cell.alignment.wrap_text,
        cell.alignment.text_rotation, cell.alignment.shrink_to_fit, cell.alignment.indent,
        cell.protection.locked, cell.protection.hidden,
        _border(border.left), _border(border.right), _border(border.top),
        _border(border.bottom), _border(border.diagonal))


def snapshot(sheet):
    values = [[cell_fingerprint(sheet.cell(row, column))
               for column in range(1, sheet.max_column + 1)]
              for row in range(1, sheet.max_row + 1)]
    dimensions = {key: (dimension.height, dimension.hidden, dimension.outlineLevel,
                        dimension.collapsed)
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
        min_col, min_row, max_col, max_row = range_boundaries(region)
        if min_row in mapping and max_row in mapping:
            merges.append(
                f'{get_column_letter(min_col)}{mapping[min_row]}:'
                f'{get_column_letter(max_col)}{mapping[max_row]}')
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


def _sparse_extent_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'synthetic'
    sheet['A1'] = 'HEADER'
    sheet['Z2'].number_format = '@'
    sheet['Z2'].font = Font(bold=True)
    sheet['A3'] = 'SURVIVOR'
    sheet['A5'] = 'TOTAL'
    sheet.row_dimensions[5].height = 22.0
    return workbook, sheet


def _legacy_remove_deleted_runs(sheet, deleted):
    ordered = sorted(deleted)
    runs = []
    for row in ordered:
        if runs and runs[-1][0] + runs[-1][1] == row:
            runs[-1][1] += 1
        else:
            runs.append([row, 1])
    for first, count in reversed(runs):
        cells._remove_rows(sheet, first, count)


def _pre_change_masa_compact_rows(sheet, deleted):
    """Pre-change Masa engine: sheet[row] validation then repeated _remove_rows."""
    ordered = sorted(set(deleted))
    for row in ordered:
        if row < 1 or any(cell.value is not None and str(cell.value).strip()
                          for cell in sheet[row]):
            raise ValueError('Pemadatan template menargetkan baris berisi data.')
    _legacy_remove_deleted_runs(sheet, set(ordered))


def _deleted_widest_merge_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'synthetic'
    sheet['A1'] = 'HEADER'
    sheet['A3'] = 'SURVIVOR'
    sheet['A5'] = 'TOTAL'
    sheet.row_dimensions[5].height = 22.0
    sheet.merge_cells('A4:Z4')
    return workbook, sheet


def raw_used_range(sheet):
    return (sheet.max_row, sheet.max_column, sheet.calculate_dimension(),
            tuple(sorted(sheet._cells)))


def saved_dimension_ref(path):
    with zipfile.ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read('xl/worksheets/sheet1.xml'))
    namespace = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    return root.find('m:dimension', namespace).get('ref')


def sparse_visible_geometry(sheet):
    cells_seen = {coordinate: (sheet[coordinate].value, sheet[coordinate].font.bold,
                               sheet[coordinate].number_format)
                  for coordinate in ('A1', 'A2', 'A3')}
    dimensions = {row: (dimension.height, dimension.hidden)
                  for row, dimension in sorted(sheet.row_dimensions.items())}
    return cells_seen, dimensions


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
@pytest.mark.parametrize('pattern', PATTERNS)
def test_compaction_preserves_values_styles_merges_dimensions_and_footer(
        tmp_path, engine, pattern):
    rows = 120
    workbook, deleted, footer = build_sheet(pattern, rows)
    source = tmp_path / f'{engine}-{pattern}-source.xlsx'
    workbook.save(source)
    workbook.close()
    canonical = load_workbook(source)
    try:
        sheet = canonical.active
        expected = expected_snapshot(sheet, deleted, footer)
        run_engine(sheet, engine, deleted, footer)
        assert snapshot(sheet) == expected
        assert sheet.max_row == footer - len(deleted)
        path = tmp_path / f'{engine}-{pattern}.xlsx'
        canonical.save(path)
    finally:
        canonical.close()
    reopened = load_workbook(path)
    try:
        assert snapshot(reopened.active) == expected
    finally:
        reopened.close()


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_multi_run_bulk_preserves_multirow_merges_and_reopen(tmp_path, engine):
    footer = 10
    deleted = {3, 6, 9}
    merges = ['A2:B2', 'A4:B5', 'A7:B8', 'A10:B10', 'C6:D6']
    workbook, sheet = _build_with_merges(footer, deleted, merges)
    source = tmp_path / f'{engine}-multi-source.xlsx'
    workbook.save(source)
    workbook.close()
    canonical = load_workbook(source)
    try:
        sheet = canonical.active
        expected = expected_snapshot(sheet, deleted, footer)
        run_engine(sheet, engine, deleted, footer)
        assert snapshot(sheet) == expected
        assert sorted(str(region) for region in sheet.merged_cells.ranges) == [
            'A2:B2', 'A3:B4', 'A5:B6', 'A7:B7']
        assert sheet.max_row == footer - len(deleted)
        path = tmp_path / f'{engine}-multi.xlsx'
        canonical.save(path)
    finally:
        canonical.close()
    reopened = load_workbook(path)
    try:
        assert snapshot(reopened.active) == expected
    finally:
        reopened.close()


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_multi_run_partial_merge_refusal_is_atomic(engine):
    workbook, sheet = _build_with_merges(10, {3, 6, 9}, ['A4:B6'])
    try:
        before = snapshot(sheet)
        with pytest.raises(ValueError, match='Pemadatan body memotong merge template'):
            run_engine(sheet, engine, {3, 6, 9}, 10)
        assert snapshot(sheet) == before
    finally:
        workbook.close()


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_sparse_styled_extent_matches_legacy_used_range_and_reopen(tmp_path, engine):
    deleted = {2, 4}
    legacy_book, legacy_sheet = _sparse_extent_workbook()
    engine_book, engine_sheet = _sparse_extent_workbook()
    try:
        if engine == 'masa':
            _pre_change_masa_compact_rows(legacy_sheet, deleted)
        else:
            _legacy_remove_deleted_runs(legacy_sheet, deleted)
        run_engine(engine_sheet, engine, deleted, 5)
        expected_raw = raw_used_range(legacy_sheet)
        assert raw_used_range(engine_sheet) == expected_raw
        assert expected_raw[:3] == (3, 26, 'A1:Z3')
        legacy_path = tmp_path / f'{engine}-sparse-legacy.xlsx'
        engine_path = tmp_path / f'{engine}-sparse-engine.xlsx'
        legacy_book.save(legacy_path)
        engine_book.save(engine_path)
    finally:
        legacy_book.close()
        engine_book.close()
    assert saved_dimension_ref(engine_path) == saved_dimension_ref(legacy_path) == 'A1:Z3'
    legacy_reopen = load_workbook(legacy_path)
    engine_reopen = load_workbook(engine_path)
    try:
        assert raw_used_range(engine_reopen.active) == raw_used_range(legacy_reopen.active)
        assert (sparse_visible_geometry(engine_reopen.active)
                == sparse_visible_geometry(legacy_reopen.active))
    finally:
        legacy_reopen.close()
        engine_reopen.close()


def test_masa_deleted_widest_merge_matches_pre_change_engine_geometry(tmp_path):
    deleted = {2, 4}
    legacy_book, legacy_sheet = _deleted_widest_merge_workbook()
    engine_book, engine_sheet = _deleted_widest_merge_workbook()
    try:
        _pre_change_masa_compact_rows(legacy_sheet, deleted)
        cells._compact_rows(engine_sheet, deleted)
        expected_raw = raw_used_range(legacy_sheet)
        assert raw_used_range(engine_sheet) == expected_raw
        assert expected_raw[:3] == (3, 26, 'A1:Z3')
        legacy_path = tmp_path / 'masa-widest-merge-legacy.xlsx'
        engine_path = tmp_path / 'masa-widest-merge-engine.xlsx'
        legacy_book.save(legacy_path)
        engine_book.save(engine_path)
    finally:
        legacy_book.close()
        engine_book.close()
    assert saved_dimension_ref(engine_path) == saved_dimension_ref(legacy_path) == 'A1:Z3'
    legacy_reopen = load_workbook(legacy_path)
    engine_reopen = load_workbook(engine_path)
    try:
        assert raw_used_range(engine_reopen.active) == raw_used_range(legacy_reopen.active)
        assert (sparse_visible_geometry(engine_reopen.active)
                == sparse_visible_geometry(legacy_reopen.active))
    finally:
        legacy_reopen.close()
        engine_reopen.close()


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_sparse_multi_run_merge_refusal_preserves_raw_cells(engine):
    workbook = Workbook()
    sheet = workbook.active
    sheet['A1'] = 'TITLE'
    sheet['Z4'].number_format = '@'
    sheet.merge_cells('C5:D6')
    try:
        before = raw_used_range(sheet)
        with pytest.raises(ValueError, match='Pemadatan body memotong merge template'):
            run_engine(sheet, engine, {3, 5}, 7)
        assert raw_used_range(sheet) == before
    finally:
        workbook.close()


def test_masa_layout_preflight_refusal_preserves_sparse_raw_cells():
    workbook = Workbook()
    sheet = workbook.active
    sheet['A1'] = 'TITLE'
    sheet['Z4'].number_format = '@'
    sheet.merge_cells('C5:D6')
    try:
        before = raw_used_range(sheet)
        with pytest.raises(ValueError, match='Pemadatan body memotong merge template'):
            cells._compact_layout(sheet, {3, 5}, whole_accounting=True, validate=True)
        assert raw_used_range(sheet) == before
    finally:
        workbook.close()


@pytest.mark.parametrize('engine', ['corporate', 'masa'])
def test_formula_references_stay_literal_after_compaction_and_reopen(tmp_path, engine):
    workbook = Workbook()
    sheet = workbook.active
    for row in range(1, 9):
        sheet.cell(row, 1).value = f'ROW {row}'
        sheet.cell(row, 2).value = row
        sheet.cell(row, 3).value = f'=B{row}+B{row + 1}'
    sheet['A8'] = 'TOTAL'
    sheet['C8'] = '=SUM(C2:C7)'
    for row in (3, 5):
        for column in range(1, 4):
            sheet.cell(row, column).value = None
    formulas = {cell.coordinate: cell.value for row in sheet for cell in row
                if cell.data_type == 'f'}
    assert formulas == {'C1': '=B1+B2', 'C2': '=B2+B3', 'C4': '=B4+B5',
                        'C6': '=B6+B7', 'C7': '=B7+B8', 'C8': '=SUM(C2:C7)'}
    run_engine(sheet, engine, {3, 5}, 8)
    moved = {cell.coordinate: cell.value for row in sheet for cell in row
             if cell.data_type == 'f'}
    assert moved == {'C1': '=B1+B2', 'C2': '=B2+B3', 'C3': '=B4+B5',
                     'C4': '=B6+B7', 'C5': '=B7+B8', 'C6': '=SUM(C2:C7)'}
    path = tmp_path / f'{engine}-formulas.xlsx'
    sheet.parent.save(path)
    reopened = load_workbook(path)
    try:
        again = {cell.coordinate: cell.value for row in reopened.active for cell in row
                 if cell.data_type == 'f'}
        assert again == moved
        assert reopened.active['C6'].value == '=SUM(C2:C7)'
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
