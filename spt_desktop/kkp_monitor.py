"""KKP-EWS monitor.xlsx proof: write, bounded read and coordinate checks.

One module owns the monitor index invariants -- headers, literal cell
types, canonical coordinates and package bounds -- for both the writer
that emits ``monitor.xlsx`` and the bounded reader that verifies an
existing one before resume. Refusals raise ``_MonitorRefused``
internally; ``read_monitor`` translates them to the caller's
``EwsRefused('existing_output')`` at the module boundary.
"""
import io
import xml.etree.ElementTree as ElementTree  # nosec B405 - bounded monitor index written by this build
from zipfile import BadZipFile
from zlib import error as ZlibError

from .output_windows import locked_file

_MAX_CASE_ROWS = 2000
_MAX_MONITOR_BYTES = 8 * 1024 * 1024
# The monitor is a tiny derived index; bound the expanded OOXML parts so a
# hostile package cannot allocate unbounded padded grids before row checks.
_MAX_MONITOR_MEMBER_BYTES = 8 * 1024 * 1024
_MAX_MONITOR_EXPANDED_BYTES = 32 * 1024 * 1024
_MONITOR_HEADERS = ('no', 'file name', 'Jenis Pajak', 'Masa Pajak')


class _MonitorRefused(Exception):
    """Internal monitor proof refusal, translated at the module boundary."""


def write_monitor(path, rows, check_cancel):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = 'Monitor'
    thin = Side(style='thin')
    borders = Border(left=thin, right=thin, top=thin, bottom=thin)

    header_font = Font(name='Arial', size=10, bold=True)
    header_align = Alignment(horizontal='center', vertical='center')
    header_style = (header_font, header_align, borders)

    body_font = Font(name='Arial', size=10)
    body_align = Alignment(horizontal='general', vertical='bottom')
    body_style = (body_font, body_align, borders)

    # Column widths are in characters; floors match the approved Monitor
    # layout (4, 112, 23 and 15 characters).
    headers = _MONITOR_HEADERS
    widths = (
        min(255, max(4, len(str(len(rows))) + 2)),
        min(255, max(112, max((len(file.filename) for file in rows), default=0) + 4)),
        min(255, max(23, max((len(file.tax) for file in rows), default=0) + 3)),
        min(255, max(15, max((len(file.period) for file in rows), default=0) + 3)),
    )
    for column, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    for column, caption in enumerate(headers, 1):
        cell = sheet.cell(row=1, column=column, value=caption)
        cell.font, cell.alignment, cell.border = header_style
    for index, file in enumerate(rows, 1):
        for column, value in enumerate((index, file.filename, file.tax, file.period), 1):
            cell = sheet.cell(row=index + 1, column=column, value=value)
            if isinstance(value, str):
                # Keep literal text such as '=SUM(A1)' as text, never a formula.
                cell.data_type = 's'
            cell.font, cell.alignment, cell.border = body_style
    buffer = io.BytesIO()
    book.save(buffer)
    payload = buffer.getvalue()

    def write_once():
        with path.open('xb') as stream:
            stream.write(payload)

    from .kkp_ews import _retry_transient_lock

    _retry_transient_lock(write_once, check_cancel)


def _monitor_package_bounds(payload):
    """Refuse packages whose expanded ZIP members exceed the fixed monitor bounds."""
    from io import BytesIO
    from zipfile import BadZipFile, ZipFile

    try:
        with ZipFile(BytesIO(payload)) as package:
            expanded = 0
            for info in package.infolist():
                if not 0 < info.file_size <= _MAX_MONITOR_MEMBER_BYTES:
                    raise _MonitorRefused('existing_output')
                expanded += info.file_size
                if expanded > _MAX_MONITOR_EXPANDED_BYTES:
                    raise _MonitorRefused('existing_output')
    except (BadZipFile, ZlibError, OSError, ValueError) as error:
        raise _MonitorRefused('existing_output') from error


def _monitor_dimension(sheet):
    """Refuse declared worksheet dimensions the writer never emits; return its row bound."""
    from openpyxl.utils.cell import range_boundaries

    try:
        min_col, min_row, max_col, max_row = range_boundaries(sheet.calculate_dimension())
    except (ValueError, TypeError) as error:
        raise _MonitorRefused('existing_output') from error
    if (min_col, min_row) != (1, 1) or max_col != len(_MONITOR_HEADERS) \
            or not 1 <= max_row <= _MAX_CASE_ROWS + 1:
        raise _MonitorRefused('existing_output')
    return max_row


def _monitor_cell_coordinates(element, number, seen):
    """Refuse cell coordinates outside the bounded monitor layout of one row.

    Coordinates must use the writer's canonical text: one column letter
    from A-D and the row number without leading zeros, so equivalent
    aliases like ``B02`` cannot bypass uniqueness.
    """
    tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'
    for cell in element.findall(tag):
        reference = cell.get('r') or ''
        letters, digits = reference[:1], reference[1:]
        if (letters not in ('A', 'B', 'C', 'D') or digits != str(number)
                or reference in seen):
            raise _MonitorRefused('existing_output')
        seen.add(reference)


def _monitor_actual_coordinates(payload, sheet, declared_rows):
    """Validate actual worksheet coordinates independently of the declared dimension.

    Read-only iteration trusts the declared dimension, so an understated
    dimension could hide trailing rows or cells. The raw worksheet XML is
    scanned instead: rows must be contiguous from the header up to the
    declared bound, and every cell coordinate must sit in columns A-D of
    its own row without duplicates or conflicts.
    """
    from io import BytesIO
    from xml.etree import ElementTree  # nosec B405 - bounded monitor index written by this build
    from zipfile import BadZipFile, ZipFile

    tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row'
    expected = 0
    seen = set()
    try:
        with ZipFile(BytesIO(payload)) as package:
            with package.open(sheet._worksheet_path) as member:
                for _, element in ElementTree.iterparse(  # nosec B314 - bounded monitor index written by this build
                        member, events=('end',)):
                    if element.tag != tag:
                        continue
                    expected += 1
                    number = element.get('r') or ''
                    if not number.isdigit() or int(number) != expected \
                            or expected > declared_rows:
                        raise _MonitorRefused('existing_output')
                    _monitor_cell_coordinates(element, expected, seen)
                    element.clear()
    except (BadZipFile, ZlibError, OSError, ValueError, KeyError,
            ElementTree.ParseError) as error:
        raise _MonitorRefused('existing_output') from error
    if expected != declared_rows:
        raise _MonitorRefused('existing_output')


def _monitor_literal_row(row, index):
    """Return the literal (filename, tax, period) of one streamed data row or refuse.

    Cell types are checked directly: formula and error cells are refused
    while literal strings (including '='-prefixed source text the writer
    stores with data_type 's') are kept.
    """
    if len(row) != len(_MONITOR_HEADERS):
        raise _MonitorRefused('existing_output')
    if any(cell.data_type in ('f', 'e') for cell in row):
        raise _MonitorRefused('existing_output')
    number, filename, tax, period = (cell.value for cell in row)
    # Blank cells read back as None; normalize them to ''.
    filename, tax, period = (value if value is not None else ''
                             for value in (filename, tax, period))
    if isinstance(number, bool) or not isinstance(number, (int, float)) or number != index:
        raise _MonitorRefused('existing_output')
    if not all(isinstance(value, str) for value in (filename, tax, period)):
        raise _MonitorRefused('existing_output')
    return filename, tax, period


def _monitor_recorded_rows(sheet, check_cancel):
    """Stream bounded, literal monitor rows; refuse anything the writer never emits.

    The declared dimension is preflighted, actual coordinates are validated
    against it independently, and every row is validated as it streams, so
    a hostile padded grid allocates at most one row before refusal.
    """
    recorded = []
    header_seen = False
    for index, row in enumerate(sheet.iter_rows(), 1):
        check_cancel()
        if index == 1:
            if tuple(cell.value for cell in row) != _MONITOR_HEADERS:
                raise _MonitorRefused('existing_output')
            header_seen = True
            continue
        if index > _MAX_CASE_ROWS + 1:
            raise _MonitorRefused('existing_output')
        recorded.append(_monitor_literal_row(row, index - 1))
    if not header_seen:
        raise _MonitorRefused('existing_output')
    return recorded

def read_monitor(monitor, check_cancel):
    """Read the OOXML monitor index written by the current build.

    Custody stays here: the file is read under ``locked_file`` and
    fingerprinted from the same path observation. The package is bounded
    before parsing (compressed and expanded member sizes), rows stream
    with an explicit cap and Stop checks, and only literal cell types are
    accepted: formulas are refused instead of trusting cached values.
    Returns ``(monitor_state, recorded_rows)``.
    """
    from io import BytesIO

    from openpyxl import load_workbook

    from .output import _fingerprint

    try:
        with locked_file(monitor) as stream:
            monitor_state = _fingerprint(monitor)
            if not 0 < monitor_state[2] <= _MAX_MONITOR_BYTES:
                raise _MonitorRefused
            payload = stream.read(_MAX_MONITOR_BYTES + 1)
        _monitor_package_bounds(payload)
        try:
            book = load_workbook(BytesIO(payload), read_only=True, data_only=False)
            try:
                if book.sheetnames != ['Monitor']:
                    raise _MonitorRefused
                sheet = book['Monitor']
                declared_rows = _monitor_dimension(sheet)
                _monitor_actual_coordinates(payload, sheet, declared_rows)
                recorded = _monitor_recorded_rows(sheet, check_cancel)
            finally:
                book.close()
        except (BadZipFile, ZlibError, OSError, ValueError, KeyError,
                ElementTree.ParseError) as error:
            # openpyxl signals damaged packages through several exception
            # types, including malformed worksheet XML found mid-iteration.
            raise _MonitorRefused from error
    except _MonitorRefused as error:
        from .kkp_ews import EwsRefused

        raise EwsRefused('existing_output') from error
    return monitor_state, recorded
