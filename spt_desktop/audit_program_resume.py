"""Read-only resume.xlsx index reader for the Audit Program suggest action.

The GUI process is stdlib/Tk-only and must never import openpyxl (desktop
boundary), so the resume parsing lives in this worker-side module and runs
only inside the owned worker process. The reader never accepts an arbitrary
path: the workbook location is derived from the operator scope and proven
with the shared safe taxpayer/ancestor directory checks, its administrative
layout must prove the requested NPWP/year, and the parsed index rows stream
to the controller in bounded, self-describing chunks. This mode is strictly
read-only: no browser, no Coretax access and no writes.
"""
import posixpath
import re

from openpyxl import load_workbook
from coretax_browser import CaptureCancelled
from coretax_resume_layout import summary_scope
from . import diagnostics
from .output_windows import locked_file
from .paths import configured_storage_folder, downloads_folder, kkp_ews_scope, kkp_ews_taxpayer, publication_folder

# 20 rows keep the worst-case chunk line (tax text capped at 100 characters,
# JSON escaped to at most six characters per source character) safely below
# the controller's 16384-character protocol line limit.
CHUNK_ROWS = 20
MAX_ROWS = 5000
# A Jenis Pajak cell beyond this bound is not a usable tax-type label; the
# advisory layer could never map it, and unbounded text breaks the chunk
# line budget. Such rows are skipped like rows without usable tax text.
MAX_TAX_TEXT = 100
# ZIP expansion bounds applied before openpyxl opens the workbook (the
# reviewed kkp_ews monitor pattern): the administrative layout and declared
# dimension alone do not bound expansion of a hostile archive.
_MAX_MEMBER_BYTES = 8 * 1024 * 1024
_MAX_EXPANDED_BYTES = 32 * 1024 * 1024
_PERIOD = re.compile(r'([0-9]{4})-(0[1-9]|1[0-2])')
# Reviewed masa text forms (coretax_exporter.in_scope): a single month is
# '<Bulan> <YYYY>' or the migration 'MM-MM-YYYY' digits without separators
# when both months agree. Ranges, annual years and multi-year text never
# become a period: inventing one month would fabricate false masa gaps.
_MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
           'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')
_MONTH_TEXT = {name.lower(): number for number, name in enumerate(_MONTHS, 1)}
_MIGRATION_MONTHS = re.compile(r'(0[1-9]|1[0-2])(0[1-9]|1[0-2])((?:19|20|21)[0-9]{2})')


def _valid_scope(npwp, year):
    return (isinstance(npwp, str) and bool(re.fullmatch(r'[0-9]{16}', npwp))
            and isinstance(year, str) and bool(re.fullmatch(r'[0-9]{4}', year))
            and 1900 <= int(year) <= 2100)


def _period_from_masa(value):
    """Return one 'YYYY-MM' for an unambiguous single-month masa text.

    Everything else (ranges, annual years, migration spans, unknown text)
    returns None and is omitted from the advisory rows.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    literal = _PERIOD.fullmatch(text)
    if literal:
        return text
    match = _MIGRATION_MONTHS.fullmatch(text)
    if match and match[1] == match[2]:
        return f'{match[3]}-{match[1]}'
    parts = text.rsplit(' ', 1)
    if len(parts) == 2 and re.fullmatch(r'(?:19|20|21)[0-9]{2}', parts[1]):
        month = _MONTH_TEXT.get(parts[0].lower())
        if month is not None:
            return f'{parts[1]}-{month:02d}'
    return None


def resolve_resume_path(npwp, year, *, storage_folder=None):
    """Locate a verified taxpayer/year folder under the desktop output root.

    Refuse a missing or ambiguous taxpayer directory and a missing workbook
    instead of guessing which capture the operator meant. The derived
    taxpayer and year folders are re-proven with the shared safe directory
    checks (real directories, no reparse points, safe components).
    """
    if not _valid_scope(npwp, year):
        raise ValueError('Lingkup resume tidak valid.')
    downloads = downloads_folder() if storage_folder is None else storage_folder
    matches = [entry for entry in downloads.iterdir()
               if entry.is_dir() and re.fullmatch(re.escape(npwp) + r' - .+', entry.name)]
    if len(matches) != 1:
        raise ValueError('Folder wajib pajak tidak ditemukan atau ambigu di folder penyimpanan.')
    taxpayer = kkp_ews_taxpayer(downloads, matches[0])
    scope = kkp_ews_scope(downloads, taxpayer / year)
    path = scope / 'resume.xlsx'
    if not path.is_file():
        raise ValueError('resume.xlsx tidak ditemukan pada folder tahun pajak tersebut.')
    return path


_WORKBOOK_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_PACKAGE_REL_NS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
_OFFICE_REL_NS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
_HYPERLINK_REL_TYPE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink'


def _zip_xml(archive, name, maximum):
    """Read one bounded OOXML part, refusing declarations and malformed bytes."""
    import xml.etree.ElementTree as ElementTree  # nosec B405 - bytes are declaration-screened below.

    parts = [entry for entry in archive.infolist() if entry.filename == name]
    if (len(parts) != 1 or not 0 < parts[0].file_size <= maximum
            or parts[0].compress_type not in (0, 8)):
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')
    data = archive.read(parts[0])
    upper = data.upper()
    if b'\x00' in data or b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')
    try:
        return ElementTree.fromstring(data.decode('utf-8'))  # nosec B314
    except (ElementTree.ParseError, UnicodeError, RuntimeError) as error:
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.') from error


def _column_index(cell_ref):
    column = 0
    for character in cell_ref:
        if not character.isalpha():
            break
        column = column * 26 + (ord(character.upper()) - 64)
    return column


def _row_index(cell_ref):
    digits = ''.join(character for character in cell_ref if character.isdigit())
    return int(digits) if digits else 0


def _sheet_part_name(archive, sheet_name):
    """Resolve one worksheet part name from the workbook relationships."""
    book = _zip_xml(archive, 'xl/workbook.xml', 8 * 1024 * 1024)
    relations = _zip_xml(archive, 'xl/_rels/workbook.xml.rels', 256 * 1024)
    rels = {item.get('Id'): item.get('Target', '')
            for item in relations.findall(_PACKAGE_REL_NS + 'Relationship')}
    for sheet in book.findall(f'{_WORKBOOK_NS}sheets/{_WORKBOOK_NS}sheet'):
        if sheet.get('name') != sheet_name:
            continue
        target = rels.get(sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'), '')
        if target.startswith('/'):
            target = target.lstrip('/')
        elif target.startswith('xl/'):
            pass
        elif target:
            target = 'xl/' + target.lstrip('/')
        if not target:
            break
        return target
    raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')


def _local_name(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _load_sheet_xml(archive, sheet_name):
    name = _sheet_part_name(archive, sheet_name)
    return _zip_xml(archive, name, _MAX_MEMBER_BYTES)


def _extent_row_number(row):
    row_ref = row.get('r')
    if row_ref and row_ref.isdigit() and int(row_ref) > 0:
        return int(row_ref)
    # A row without a valid index is not acceptable in this bounded scan.
    if any(_local_name(child) == 'c' for child in row):
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')
    return None


def _verify_cell_extent(cell, row_number, last_row, max_column, *,
                        extra_column=None, extra_row=None):
    ref = cell.get('r', '')
    column = _column_index(ref)
    cell_row = _row_index(ref) or row_number
    if cell_row <= 0 or column <= 0:
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')
    if cell_row > last_row:
        raise ValueError('Jumlah baris resume.xlsx melebihi jumlah yang dideklarasikan.')
    extra_allowed = (extra_column is not None and extra_row is not None
                     and cell_row == extra_row and column == extra_column)
    if column > max_column and not extra_allowed:
        raise ValueError('Jumlah baris resume.xlsx melebihi jumlah yang dideklarasikan.')


def _scan_sheet_extent(sheet, *, last_row, max_column, extra_column=None, extra_row=None):
    for row in sheet.iter():
        if _local_name(row.tag) != 'row':
            continue
        row_number = _extent_row_number(row)
        if row_number is None:
            continue
        if row_number > last_row:
            raise ValueError('Jumlah baris resume.xlsx melebihi jumlah yang dideklarasikan.')
        for cell in row:
            if _local_name(cell.tag) == 'c':
                _verify_cell_extent(cell, row_number, last_row, max_column,
                                     extra_column=extra_column, extra_row=extra_row)


def _verify_mpn_hyperlink_xml(archive, sheet, sheet_part, row, filename):
    """Validate the bounded Ringkasan C-row hyperlink relationship."""
    ref = f'C{row}'
    links = [hyperlink for hyperlink in sheet.iter(_WORKBOOK_NS + 'hyperlink')
             if hyperlink.get('ref') == ref]
    if len(links) != 1:
        raise ValueError('MPN resume link is missing or changed')
    link = links[0]
    relationship_id = link.get(_OFFICE_REL_NS + 'id')
    if (link.get('location') != "'MPN'!A1" or not relationship_id):
        raise ValueError('MPN resume link is missing or changed')

    sheet_path = sheet_part.lstrip('/')
    relationships_name = posixpath.join(
        posixpath.dirname(sheet_path), '_rels',
        posixpath.basename(sheet_path) + '.rels')
    relationships = _zip_xml(archive, relationships_name, _MAX_MEMBER_BYTES)
    matches = [item for item in relationships.findall(_PACKAGE_REL_NS + 'Relationship')
               if item.get('Id') == relationship_id]
    if len(matches) != 1:
        raise ValueError('MPN resume link is missing or changed')
    relationship = matches[0]
    if (relationship.get('Type') != _HYPERLINK_REL_TYPE
            or relationship.get('TargetMode') != 'External'
            or relationship.get('Target') != filename):
        raise ValueError('MPN resume link is missing or changed')


def _verify_sheet_extent(source, record_count, mpn=None):
    """Refuse data outside the declared administrative sheet extents.

    Scans actual worksheet XML on the same locked stream; declared
    dimensions and row iteration alone cannot prove there are no extra rows
    after gaps or no cells outside the approved columns. ``mpn`` is the
    single validated Ringkasan MPN declaration row/filename, whose approved
    contract adds column C for the MPN filename/hyperlink; no other
    out-of-range cell is accepted.
    """
    from zipfile import BadZipFile, ZipFile
    from zlib import error as ZlibError

    mpn_row = mpn['row'] if mpn else None
    mpn_filename = mpn['filename'] if mpn else None
    daftar_last = 4 + record_count
    # Ringkasan layout: labels occupy rows 2-9 (v1) or 4-11 (legacy), fixed
    # rows 1/11/13 are used, counts+mapping occupy from row 14 onward, and an
    # MPN declaration can occupy the next row with an additional column C.
    ringkasan_last = max(13, 14 + record_count)
    if mpn_row is not None:
        if (not isinstance(mpn_row, int) or mpn_row < 14
                or mpn_row > 15 + record_count):
            raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.')
        ringkasan_last = max(ringkasan_last, mpn_row)
    try:
        with ZipFile(source) as archive:
            daftar = _load_sheet_xml(archive, 'Daftar SPT')
            ringkasan_part = _sheet_part_name(archive, 'Ringkasan')
            ringkasan = _zip_xml(archive, ringkasan_part, _MAX_MEMBER_BYTES)
            if mpn_row is not None:
                _verify_mpn_hyperlink_xml(archive, ringkasan, ringkasan_part,
                                         mpn_row, mpn_filename)
    except (BadZipFile, ZlibError, OSError, KeyError) as error:
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.') from error
    _scan_sheet_extent(daftar, last_row=daftar_last, max_column=11)
    _scan_sheet_extent(ringkasan, last_row=ringkasan_last, max_column=2,
                       extra_column=3, extra_row=mpn_row)


def _verify_workbook_bounds(source):
    """Refuse a workbook whose expanded ZIP members exceed fixed bounds.

    Runs on the same locked stream the parse uses, before openpyxl opens
    the archive: declared dimensions and the administrative layout alone do
    not bound expansion, so every member's declared expanded size and the
    archive total are checked first (the reviewed kkp_ews monitor pattern).
    """
    from zipfile import BadZipFile, ZipFile
    from zlib import error as ZlibError

    try:
        with ZipFile(source) as archive:
            expanded = 0
            for info in archive.infolist():
                if not 0 < info.file_size <= _MAX_MEMBER_BYTES:
                    raise ValueError('resume.xlsx melebihi batas ukuran yang didukung.')
                expanded += info.file_size
                if expanded > _MAX_EXPANDED_BYTES:
                    raise ValueError('resume.xlsx melebihi batas ukuran yang didukung.')
    except (BadZipFile, ZlibError, OSError) as error:
        raise ValueError('resume.xlsx tidak dapat dibaca. Periksa folder Downloads lalu coba lagi.') from error


def _resume_rows(workbook, record_count):
    """Parse verified 'Daftar SPT' index rows into advisory suggestion rows.

    Row columns follow the approved layout: row[1] Jenis Pajak, row[3] Masa
    Pajak, row[4] Model SPT. Iteration is bounded by the verified record
    count plus one overflow row, rows without usable bounded tax text are
    skipped, and the parsed row count is enforced against the same cap as
    the declared count. The declared record count is also verified against
    the physical rows actually present, and one row past the declared
    extent must be empty, so a sheet with more data than declared refuses
    instead of being silently truncated by the bounded range.
    """
    rows = []
    physical = 0
    for offset, row in enumerate(workbook['Daftar SPT'].iter_rows(
            min_row=5, max_row=5 + record_count, max_col=11)):
        if offset == record_count:
            # One row past the declared extent: any physical content here
            # means the sheet holds more data than declared.
            if any(cell.value is not None for cell in row):
                raise ValueError('Jumlah baris resume.xlsx melebihi jumlah yang dideklarasikan.')
            break
        if any(cell.value is not None for cell in row):
            physical += 1
        tax = row[1].value
        if not isinstance(tax, str) or not tax.strip() or len(tax.strip()) > MAX_TAX_TEXT:
            continue
        entry = {'tax': tax.strip()}
        period = _period_from_masa(row[3].value)
        if period is not None:
            entry['period'] = period
        model = row[4].value
        if isinstance(model, str) and 'Pembetulan' in model:
            entry['amendment'] = True
        rows.append(entry)
        if len(rows) > MAX_ROWS:
            raise ValueError('Jumlah baris resume melebihi batas yang didukung.')
    if physical != record_count:
        raise ValueError('Jumlah baris resume.xlsx tidak cocok dengan jumlah yang dideklarasikan.')
    return rows


def _read_mpn_declaration(workbook, scope):
    """Read and validate the bounded Ringkasan MPN declaration values."""
    sheet = workbook['Ringkasan']
    last_row = 15 + scope['record_count']
    matches = [row for row in sheet.iter_rows(min_row=14, max_row=last_row,
                                             min_col=1, max_col=3)
               if row and row[0].value == 'MPN']
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError('MPN resume declaration is duplicated')
    cells = matches[0]
    if len(cells) < 3 or cells[0].row is None:
        raise ValueError('MPN resume declaration is invalid')
    status_cell, filename_cell = cells[1], cells[2]
    filename = filename_cell.value
    status = status_cell.value
    expected_filename = f"MPN_{scope['year']}.xlsx"
    if (filename_cell.data_type != 's' or not isinstance(filename, str)
            or filename != expected_filename
            or status not in ('PENDING', 'PARTIAL', 'COMPLETE')):
        raise ValueError('MPN resume declaration is invalid')
    return {'row': cells[0].row, 'filename': filename}


def _read_verified_rows(npwp, year, *, storage_folder=None):
    """Prove the workbook scope, then parse its bounded index rows."""
    path = (resolve_resume_path(npwp, year) if storage_folder is None
            else resolve_resume_path(npwp, year, storage_folder=storage_folder))
    with locked_file(path) as stream:
        # The ZIP preflight runs on the same locked stream the parse uses,
        # so a concurrent replacement cannot slip between the two opens.
        _verify_workbook_bounds(stream)
        stream.seek(0)
        workbook = load_workbook(stream, read_only=True)
        try:
            scope = summary_scope(workbook)
            if scope['npwp'] != npwp or scope['year'] != int(year):
                raise ValueError('Lingkup resume.xlsx tidak cocok dengan NPWP/tahun yang diminta.')
            if scope['record_count'] > MAX_ROWS:
                raise ValueError('Jumlah baris resume melebihi batas yang didukung.')
            rows = _resume_rows(workbook, scope['record_count'])
            year_basis = scope['year_basis']
            mpn = _read_mpn_declaration(workbook, scope)
        finally:
            workbook.close()
        # The XML extent/relationship scan proves no physical data exists
        # outside the declared A-K / row range and validates the MPN hyperlink
        # on the exact same locked bytes, including rows after gaps.
        stream.seek(0)
        _verify_sheet_extent(stream, scope['record_count'], mpn=mpn)
        return rows, year_basis


def _terminal(emit, job_id, status, message):
    emit({'job_id': job_id, 'type': 'terminal', 'stage': 'audit_program',
          'percent': 100 if status == 'COMPLETE' else 0,
          'status': status, 'output': None, 'message': message})


def _emit_rows(job_id, rows, year_basis, emit, check_cancel):
    """Stream rows in self-describing chunks the controller can verify.

    Every chunk declares the total row count, the chunk count and its own
    index, so the consumer can fail closed on missing, duplicate,
    out-of-order or truncated deliveries. An empty index always emits one
    empty chunk so the terminal always follows a complete declaration.
    """
    total = len(rows)
    chunk_count = max(1, (total + CHUNK_ROWS - 1) // CHUNK_ROWS)
    for index in range(chunk_count):
        check_cancel()
        emit({'job_id': job_id, 'type': 'resume_rows', 'stage': 'audit_program',
              'total_rows': total, 'chunk_count': chunk_count, 'index': index,
              'year_basis': year_basis,
              'rows': rows[index * CHUNK_ROWS:(index + 1) * CHUNK_ROWS]})


def run_resume_reader(npwp, year, job_id, emit, check_cancel, *, workspace=None, storage_folder=None):
    """Run one read-only resume read and emit its bounded terminal protocol.

    Locate the scope-derived resume.xlsx, verify its administrative layout
    against the requested NPWP/year, stream parsed index rows in verified
    chunks carrying the workbook's year basis, then send one terminal event.
    Return 0 for COMPLETE, 4 cancellation or 1 failure. No browser is
    started and nothing is written.
    """
    diagnostics.record('operation.started', job_id=job_id, operation='resume_reader')
    try:
        check_cancel()
        storage = (publication_folder(workspace, storage_folder, downloads_folder)
                   if storage_folder is not None
                   else None if workspace is None else configured_storage_folder(workspace))
        rows, year_basis = (_read_verified_rows(npwp, year) if storage is None
                            else _read_verified_rows(npwp, year, storage_folder=storage))
        if storage_folder is not None:
            publication_folder(workspace, storage_folder, downloads_folder)
        _emit_rows(job_id, rows, year_basis, emit, check_cancel)
        diagnostics.record('operation.finished', job_id=job_id,
                           operation='resume_reader', status='COMPLETE',
                           processed=len(rows))
        _terminal(emit, job_id, 'COMPLETE', 'Data resume berhasil dibaca.')
        return 0
    except CaptureCancelled:
        diagnostics.record('operation.cancelled', job_id=job_id,
                           operation='resume_reader', level='INFO')
        _terminal(emit, job_id, 'CANCELLED', 'Pembacaan resume dihentikan.')
        return 4
    except Exception as error:
        diagnostics.record('operation.failed', job_id=job_id,
                           operation='resume_reader', level='ERROR', error=error)
        _terminal(emit, job_id, 'ERROR',
                  'resume.xlsx tidak dapat dibaca. Periksa folder penyimpanan lalu coba lagi.')
        return 1
