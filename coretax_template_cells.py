"""Shared style-preserving primitives for the three approved Masa templates."""
from bisect import bisect_left, bisect_right
from copy import copy
from decimal import Decimal
import math
import re
import sys

from openpyxl import load_workbook


def load_template_workbook(resource, expected_names, reserved_titles):
    workbook = load_workbook(resource)
    if workbook.sheetnames != expected_names:
        workbook.close()
        raise ValueError('Resource format SPT Masa tidak sesuai.')
    templates = {}
    reserved = {title.casefold() for title in reserved_titles}
    counter = 0
    for sheet in workbook.worksheets:
        templates[sheet.title.casefold()] = sheet
        while f'_reference_{counter}'.casefold() in reserved:
            counter += 1
        sheet.title = f'_reference_{counter}'
        reserved.add(sheet.title.casefold())
        counter += 1
    return workbook, templates


def _key(value):
    return re.sub(r'[\W_]+', '', str(value or '').casefold())


def _remove_rows(sheet, first, count):
    """Delete an approved body range while moving merges and row dimensions."""
    last = first + count - 1
    moving = [copy(region) for region in sheet.merged_cells.ranges if region.max_row >= first]
    if any(region.min_row < first <= region.max_row or region.min_row <= last < region.max_row
           for region in moving):
        raise ValueError('Pemadatan body memotong merge template.')
    for region in moving:
        sheet.unmerge_cells(str(region))
    dimensions = [(row, sheet.row_dimensions.pop(row)) for row in list(sheet.row_dimensions) if row >= first]
    sheet.delete_rows(first, count)
    for row, dimension in dimensions:
        if row > last:
            dimension.index = row - count
            sheet.row_dimensions[row - count] = dimension
    for region in moving:
        if region.min_row > last:
            region.shift(row_shift=-count)
            sheet.merge_cells(str(region))


def _write(sheet, row, column, value):
    cell = sheet.cell(row, column)
    cell.value = value if value is not None else ''
    if isinstance(cell.value, str):
        # Excel-injection protection must not replace the user's number format.
        cell.data_type = 's'


def _parse_amount_text(text, *, max_fraction, currency_marker):
    if currency_marker:
        marker = re.fullmatch(r'Rp\.?\s*\|\s*+([^|]+)', text)
        if marker:
            text = marker.group(1)
    fraction = r'(?:,[0-9]{1,' + str(max_fraction) + r'})?'
    pattern = r'-?(?:[1-9][0-9]{0,2}(?:\.[0-9]{3})+|0|[1-9][0-9]*)' + fraction
    if not re.fullmatch(pattern, text):
        return None
    return Decimal(text.replace('.', '').replace(',', '.'))


def _coerce_amount_number(value, *, max_fraction, currency_marker, accept_number_types,
                          blank_strings, normalize_blank_to_none, sheet, row, column):
    if isinstance(value, str):
        if value in blank_strings:
            _write(sheet, row, column, None if normalize_blank_to_none else value)
            return True, None
        number = _parse_amount_text(value, max_fraction=max_fraction, currency_marker=currency_marker)
        if number is None:
            _write(sheet, row, column, value)
            return False, None
        return None, number
    if accept_number_types and type(value) in (int, float):
        return None, Decimal(str(value))
    if value is None:
        _write(sheet, row, column, None)
        return True, None
    _write(sheet, row, column, value)
    return False, None


def _write_amount(sheet, row, column, value, *, subtract=False, number_format=None,
                  max_fraction=2, currency_marker=False, accept_number_types=False,
                  blank_strings=('',), normalize_blank_to_none=False,
                  strict_str_roundtrip=False):
    """Convert verified monetary slots only; retain unsafe source literals."""
    if number_format is not None:
        sheet.cell(row, column).number_format = number_format
    done, number = _coerce_amount_number(
        value, max_fraction=max_fraction, currency_marker=currency_marker,
        accept_number_types=accept_number_types, blank_strings=blank_strings,
        normalize_blank_to_none=normalize_blank_to_none, sheet=sheet, row=row, column=column,
    )
    if done is not None:
        return done
    if not number.is_finite() or Decimal(format(number, '.15g')) != number:
        _write(sheet, row, column, value)
        return False
    converted = float(number)
    if not math.isfinite(converted):
        _write(sheet, row, column, value)
        return False
    if strict_str_roundtrip and Decimal(str(converted)) != number:
        _write(sheet, row, column, value)
        return False
    _write(sheet, row, column, -abs(converted) if subtract else converted)
    return True

def _parse_percent_rate(value):
    """Return a safe Excel fraction and validity for unsigned percentage points."""
    if value is None or value == '':
        return None, True
    if (type(value) not in (int, float, str)
            or isinstance(value, str) and not re.fullmatch(r'[0-9]+(?:,[0-9]+)?', value)):
        return None, False
    rate = Decimal(str(value).replace(',', '.'))
    # Check source digits before division can discard trailing zeroes or round.
    if (not rate.is_finite() or not 0 <= rate <= 100
            or len(rate.as_tuple().digits) > 15):
        return None, False
    fraction = rate / 100
    converted = float(fraction)
    if (not math.isfinite(converted) or 0 < abs(converted) < sys.float_info.min
            or Decimal(str(converted)) != fraction):
        return None, False
    return converted, True


def _header_key(value):
    # DOM text can include a date-format hint or a tooltip, neither is a column.
    # Raw source headers are retained; only the matching key is transformed.
    text = re.split(r'\bTooltip\s*:', str(value or ''), maxsplit=1, flags=re.I)[0]
    text = re.sub(r'\(dd-mm-yyyy\)$', '', text.rstrip(), flags=re.I)
    return _key(text)


def _mapping(table, labels, aliases=None):
    headers = table.get('headers', [])
    aliases = {_header_key(k): _header_key(v) for k, v in (aliases or {}).items()}
    target = {_header_key(value): index + 1 for index, value in enumerate(labels) if value is not None}
    keys = [_header_key(value) for value in headers]
    # A canonical reference header wins over an alias used by another form.
    keys = [key if key in target else aliases.get(key, key) for key in keys]
    if (not keys or any(not value for value in keys) or len(set(keys)) != len(keys)
            or any(value not in target for value in keys)
            or any(len(row) > len(headers) for row in table.get('rows', []))):
        return None
    return [target[value] for value in keys]


def _body_rows(table):
    """Do not turn footer totals or collapsed physical cells into detail rows."""
    rows = table.get('rows', [])
    count = table.get('body_row_count', len(rows))
    if type(count) is not int or not 0 <= count <= len(rows):
        return [], rows
    width = len(table.get('headers', []))
    body, pending = [], []
    for index, values in enumerate(rows):
        if index < count and len(values) == width and any(v is not None and str(v).strip() for v in values):
            body.append(values)
        else:
            pending.append(values)
    return body, pending


def _table_projection(table, labels, aliases=None, extra_headers=()):
    """Project explicitly supported DOM-only columns, retaining the original raw table."""
    headers = table.get('headers', [])
    target = {_header_key(v) for v in labels if v is not None}
    extras = {_header_key(v) for v in extra_headers} - target
    indices = [i for i, value in enumerate(headers) if _header_key(value) not in extras]
    projected = {**table, 'headers': [headers[i] for i in indices],
                 'rows': [[values[i] for i in indices if i < len(values)] for values in table.get('rows', [])]}
    if any(len(values) != len(headers) for values in table.get('rows', [])):
        return table, None, False
    changed = projected['headers'] != headers
    return projected, _mapping(projected, labels, aliases), changed


def _copy_row_style(sheet, source_row, target_row, width):
    for column in range(1, width + 1):
        sheet.cell(target_row, column)._style = copy(sheet.cell(source_row, column)._style)
    if source_row in sheet.row_dimensions:
        dimension = copy(sheet.row_dimensions[source_row])
        dimension.index = target_row
        sheet.row_dimensions[target_row] = dimension


def _grow(sheet, boundary, count, style_row):
    if not count:
        return
    # openpyxl shifts cells, not row dimensions or merged ranges.
    merged = [copy(region) for region in sheet.merged_cells.ranges]
    if any(region.min_row < boundary <= region.max_row for region in merged):
        raise ValueError('Baris data SPT Masa memotong merge template.')
    moving_merges = [region for region in merged if region.min_row >= boundary]
    for region in moving_merges:
        sheet.unmerge_cells(str(region))
    sheet.insert_rows(boundary, count)
    for row in sorted(list(sheet.row_dimensions), reverse=True):
        if row >= boundary:
            dimension = sheet.row_dimensions.pop(row)
            dimension.index = row + count
            sheet.row_dimensions[row + count] = dimension
    for region in moving_merges:
        region.shift(row_shift=count)
        sheet.merge_cells(str(region))
    for row in range(boundary, boundary + count):
        _copy_row_style(sheet, style_row, row, sheet.max_column)


def _compact_rows(sheet, deleted):
    """Validate and remove declared empty rows via the shared run-removal primitive."""
    ordered = _ordered_deleted_rows(deleted)
    _preflight_deleted_rows(sheet, ordered)
    _materialize_deleted_rows(sheet, ordered)
    _remove_deleted_runs(sheet, ordered)


def _ordered_deleted_rows(deleted):
    return sorted(set(deleted))


def _validate_deleted_rows(sheet, ordered):
    """Check deleted rows for content without materializing blank cells."""
    deleted = set(ordered)
    if any(row < 1 for row in ordered):
        raise ValueError('Pemadatan template menargetkan baris berisi data.')
    if any(row in deleted and cell.value is not None and str(cell.value).strip()
           for (row, _), cell in sheet._cells.items()):
        raise ValueError('Pemadatan template menargetkan baris berisi data.')


def _bulk_remap_is_exact(sheet, ordered):
    """Return whether openpyxl delete_rows would not materialize missing cells.

    Repeated delete_rows calls materialize every missing cell in moved rows
    across the current sheet width. Bulk remapping only relocates existing
    cells, so it is equivalent only when every surviving row below the first
    deleted row already has cells across that width.
    """
    deleted = set(ordered)
    columns = range(1, sheet.max_column + 1)
    for row in range(ordered[0] + 1, sheet.max_row + 1):
        if row in deleted:
            continue
        if any((row, column) not in sheet._cells for column in columns):
            return False
    return True


def _remove_deleted_runs(sheet, ordered):
    runs = []
    for row in ordered:
        if runs and runs[-1][0] + runs[-1][1] == row:
            runs[-1][1] += 1
        else:
            runs.append([row, 1])
    if len(runs) > 1:
        moved_merges, removed_merges = _classify_deleted_merges(sheet, ordered)
        if _bulk_remap_is_exact(sheet, ordered):
            _bulk_remove_deleted_rows(sheet, ordered, moved_merges, removed_merges)
        else:
            for first, count in reversed(runs):
                _remove_rows(sheet, first, count)
        return
    for first, count in reversed(runs):
        _remove_rows(sheet, first, count)


def _classify_deleted_merges(sheet, ordered):
    moved_merges = []
    removed_merges = []
    for region in list(sheet.merged_cells.ranges):
        count = (bisect_right(ordered, region.max_row)
                 - bisect_left(ordered, region.min_row))
        if count == 0:
            if ordered[0] < region.min_row:
                moved_merges.append(copy(region))
        elif count == region.max_row - region.min_row + 1:
            removed_merges.append(region)
        else:
            raise ValueError('Pemadatan body memotong merge template.')
    return moved_merges, removed_merges


def _preflight_deleted_rows(sheet, ordered):
    """Run every nonmutating refusal check before materializing or deleting."""
    _validate_deleted_rows(sheet, ordered)
    if ordered:
        _classify_deleted_merges(sheet, ordered)


def _materialize_deleted_rows(sheet, ordered):
    """Replay legacy Masa validation materialization after preflight passes.

    The pre-change validator read each deleted row through Worksheet.__getitem__,
    which materialized missing cells across the current width. Successful-path
    geometry can depend on those blank cells (for example a deleted widest
    merge), so replay it only after data and merge preflight has passed.
    """
    for row in ordered:
        _ = sheet[row]


def _remap_surviving_rows(sheet, ordered):
    deleted = set(ordered)
    shifts = {}

    def shift(row):
        value = shifts.get(row)
        if value is None:
            value = bisect_left(ordered, row)
            shifts[row] = value
        return value

    cells = {}
    for (row, column), cell in sheet._cells.items():
        if row in deleted:
            continue
        new_row = row - shift(row)
        if new_row != row:
            cell.row = new_row
        cells[(new_row, column)] = cell
    sheet._cells = cells

    dimensions = list(sheet.row_dimensions.items())
    sheet.row_dimensions.clear()
    for row, dimension in sorted(dimensions):
        if row in deleted:
            continue
        new_row = row - shift(row)
        dimension.index = new_row
        sheet.row_dimensions[new_row] = dimension
    return shift


def _bulk_remove_deleted_rows(sheet, ordered, moved_merges, removed_merges):
    """Relocate survivors once for fragmented runs instead of per-run delete_rows.

    Merge geometry was validated before mutation. Surviving cells, row
    dimensions and fully surviving merges move by the number of deleted rows
    above them; merges wholly inside deleted rows are removed. Moved survivor
    merges are unmerged and remerged as in _remove_rows. Cells retain their
    literal formula text, matching openpyxl delete_rows.
    """
    for region in moved_merges:
        sheet.unmerge_cells(str(region))
    for region in removed_merges:
        sheet.unmerge_cells(str(region))
    shift = _remap_surviving_rows(sheet, ordered)
    for region in moved_merges:
        region.shift(row_shift=-shift(region.min_row))
        sheet.merge_cells(str(region))
    sheet._current_row = sheet.max_row
    if not sheet._cells:
        sheet._current_row = 0


def _remap_compacted_layout(der_row, averages, ordered):
    def moved(row):
        return row - sum(old < row for old in ordered)
    new_averages = {}
    if averages:
        for index, address in averages.items():
            new_averages[index] = re.sub(
                r'[0-9]+$', lambda match: str(moved(int(match.group(0)))), address)
    return moved(der_row), new_averages


def _compact_layout(sheet, deleted, *, der_row=None, averages=None,
                    whole_accounting=False, validate=False):
    """Shared compaction: remove deleted rows, optionally accounting + DER remap."""
    ordered = _ordered_deleted_rows(deleted)
    if validate:
        _preflight_deleted_rows(sheet, ordered)
    if whole_accounting:
        _whole_accounting(sheet)
    if validate:
        _materialize_deleted_rows(sheet, ordered)
    _remove_deleted_runs(sheet, ordered)
    if der_row is None:
        return None
    return _remap_compacted_layout(der_row, averages, ordered)


def _whole_accounting(sheet):
    # Change display precision only, never stored amounts or percentage formats.
    for row in sheet:
        for cell in row:
            if '"Rp"' in cell.number_format and '* ' in cell.number_format:
                cell.number_format = cell.number_format.replace('#,##0.00', '#,##0')


def _unmapped_identities(fields, unresolved):
    """Persist which captured fields/tables the template did not place.

    Identities only, never values: values already live in the job checkpoint
    and reports must stay compact and free of amounts. Returns {} when nothing
    is unmapped, so COMPLETE reports are unchanged.
    """
    extra = {}
    if fields:
        extra['unmapped_field_identities'] = [
            {'label': f.get('label'), 'field': f.get('field'), 'group': f.get('group')}
            for f in fields]
    if unresolved:
        extra['unmapped_table_identities'] = [
            {'name': t.get('name'), 'group': t.get('group'),
             'headers': list(t.get('headers') or []), 'complete': t.get('complete', True),
             'row_count': len(t.get('rows', [])), 'body_row_count': t.get('body_row_count')}
            for t in unresolved]
    return extra


def _raw_evidence(sheet, sections, fields, tables, style_row):
    unresolved = [t for t in tables if t.get('rows') or not t.get('complete', True)]
    report = {'complete': not fields and not unresolved, 'unmapped_fields': len(fields),
              'unmapped_tables': len(unresolved),
              'unmapped_rows': sum(len(t.get('rows', [])) for t in unresolved),
              **_unmapped_identities(fields, unresolved)}
    texts = [section.get('text', '') for section in sections if section.get('text')]
    if not fields and not tables and not texts:
        return report
    row = sheet.max_row + 2
    original_width = sheet.max_column
    def append(values):
        nonlocal row
        width = max(original_width, len(values))
        for column in range(1, width + 1):
            sheet.cell(row, column)._style = copy(sheet.cell(style_row, min(column, original_width))._style)
        if style_row in sheet.row_dimensions:
            dimension = copy(sheet.row_dimensions[style_row])
            dimension.index = row
            sheet.row_dimensions[row] = dimension
        for column, value in enumerate(values, 1):
            _write(sheet, row, column, value)
        row += 1
    # Unsupported or ambiguous content is still visible source evidence. It must
    # not be guessed into the wrong BPA/BP group, lost, or duplicated as amounts.
    append(['Data sumber tambahan / belum dipetakan'])
    for field in fields:
        append([field.get('label') or field.get('field', ''), field.get('value', '')])
    for table in tables:
        append([table.get('name', 'Tabel')])
        if table.get('headers'):
            append(table['headers'])
        for values in table.get('rows', []):
            append(values)
        if not table.get('complete', True):
            append(['PARTIAL: paginasi tidak selesai'])
    for text in texts:
        append(['Teks halaman / konteks sumber'])
        for start in range(0, len(text), 30000):
            append([text[start:start + 30000]])
    return report
