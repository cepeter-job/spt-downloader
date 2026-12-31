"""Offline verification for published Faktur audit and combined workbook."""

from contextlib import ExitStack
from dataclasses import dataclass
import csv
from hashlib import file_digest, sha256
from io import StringIO
import os
from pathlib import Path
import re

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from zipfile import BadZipFile

from .output_windows import DirectoryGuard, locked_file
from .paths import (
    FAKTUR_AUDIT_NAME,
    FAKTUR_CSV_FILENAME,
    FAKTUR_WORKBOOK_NAME,
)
from .sedotan_kkp_package import FAKTUR_LIMITS, check_package


_AUDIT_MAX_BYTES = 256 * 1024
_AUDIT_HEADER = (
    'NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
    'Faktur', 'Detil Objek Faktur', 'Keterangan',
)
_ROLES = ('Penjual', 'Pembeli')
_SHEET_ROLE = (('Faktur Pembelian', 'Pembeli'), ('Faktur Penjualan', 'Penjual'))
_MATCH_STATUSES = frozenset((
    'Cocok', 'Nomor faktur ambigu', 'Faktur tidak ditemukan',
    'Detil tidak ditemukan', 'Nomor faktur kosong',
))
_DETAIL_ONLY_STATUSES = frozenset(('Faktur tidak ditemukan',))
_INVOICE_ONLY_STATUSES = frozenset(('Detil tidak ditemukan', 'Nomor faktur kosong'))
_MONTH = re.compile(r'(0[1-9]|1[0-2])')


class FakturReceiptError(ValueError):
    """Published Faktur evidence is incomplete or inconsistent."""


@dataclass(frozen=True)
class FakturReceipt:
    audit_sha256: str
    audit_bytes: int
    workbook_sha256: str | None
    workbook_bytes: int | None
    audit_complete: bool
    month_role_rows: int
    complete_rows: int
    empty_rows: int
    partial_rows: int


@dataclass(frozen=True)
class _AuditEntry:
    month: int
    role: str
    status: str
    faktur: str
    detail: str


@dataclass(frozen=True)
class _AuditEvidence:
    sha256: str
    byte_count: int
    entries: dict[tuple[int, str], _AuditEntry]
    complete_rows: int
    empty_rows: int
    partial_rows: int


def _pin_folder(stack, folder):
    guard = stack.enter_context(DirectoryGuard())
    identities = {}
    for path in (folder, *folder.parents):
        info = path.lstat()
        identities[path] = (info.st_dev, info.st_ino)
    guard.include(identities)


def _decode_audit(raw):
    try:
        return raw.decode('utf-8-sig', errors='strict')
    except UnicodeDecodeError as error:
        raise FakturReceiptError('Faktur audit is not valid UTF-8') from error


def _audit_header(reader):
    try:
        header = next(reader)
    except StopIteration as error:
        raise FakturReceiptError('Faktur audit header is missing') from error
    if tuple(header) != _AUDIT_HEADER:
        raise FakturReceiptError('Faktur audit header is invalid')


def _expected_audit_name(year, month, role, kind):
    return f'{year}-{month}-{role}-{kind}.csv'


def _validate_partial_audit_names(faktur_file, detail_file, expected_faktur, expected_detail):
    if faktur_file and faktur_file != expected_faktur:
        raise FakturReceiptError('Partial Faktur audit filename does not match its scope')
    if detail_file and detail_file != expected_detail:
        raise FakturReceiptError('Partial Faktur audit filename does not match its scope')
    if faktur_file and detail_file:
        raise FakturReceiptError('Partial Faktur audit row cannot complete both CSV names')


def _audit_status_category(status, faktur_file, detail_file, year, month, role):
    expected_faktur = _expected_audit_name(year, month, role, 'Faktur')
    expected_detail = _expected_audit_name(year, month, role, 'Detail')
    if status == 'LENGKAP':
        if faktur_file != expected_faktur or detail_file != expected_detail:
            raise FakturReceiptError('Faktur audit filename does not match its scope')
        return 'complete'
    if status == 'KOSONG':
        if faktur_file or detail_file:
            raise FakturReceiptError('Empty Faktur audit row cannot name a CSV')
        return 'empty'
    if status == 'BELUM DIPROSES':
        if faktur_file or detail_file:
            raise FakturReceiptError('Unprocessed Faktur audit row cannot name a CSV')
        return 'partial'
    if status == 'PARTIAL':
        _validate_partial_audit_names(
            faktur_file, detail_file, expected_faktur, expected_detail)
        return 'partial'
    raise FakturReceiptError('Faktur audit status is invalid')


def _audit_row(row, line_number, npwp, year, entries):
    if len(row) != len(_AUDIT_HEADER):
        raise FakturReceiptError(f'Faktur audit row {line_number} has an invalid width')
    row_npwp, row_year, month, role, status, faktur_file, detail_file, note = row
    if row_npwp != npwp or row_year != str(year):
        raise FakturReceiptError('Faktur audit scope mismatch')
    if not _MONTH.fullmatch(month) or role not in _ROLES:
        raise FakturReceiptError('Faktur audit month or role is invalid')
    key = (int(month), role)
    if key in entries:
        raise FakturReceiptError('Faktur audit contains a duplicate month/role row')
    if len(note) > 500:
        raise FakturReceiptError('Faktur audit note exceeds its bound')
    category = _audit_status_category(
        status, faktur_file, detail_file, year, month, role)
    entries[key] = _AuditEntry(int(month), role, status, faktur_file, detail_file)
    return category


def _parse_audit(raw, npwp, year):
    reader = csv.reader(StringIO(_decode_audit(raw)), strict=True)
    _audit_header(reader)

    entries = {}
    counts = {'complete': 0, 'empty': 0, 'partial': 0}
    for line_number, row in enumerate(reader, start=2):
        counts[_audit_row(row, line_number, npwp, year, entries)] += 1

    expected = {(month, role) for month in range(1, 13) for role in _ROLES}
    if set(entries) != expected or len(entries) != 24:
        raise FakturReceiptError('Faktur audit must contain exactly 24 unique month/role rows')
    return entries, counts


def _read_audit_stream(stream, npwp, year):
    raw = stream.read(_AUDIT_MAX_BYTES + 1)
    if len(raw) > _AUDIT_MAX_BYTES:
        raise FakturReceiptError('Faktur audit exceeds its byte budget')
    if b'\x00' in raw:
        raise FakturReceiptError('Faktur audit contains a NUL byte')
    info = os.fstat(stream.fileno())
    if info.st_size != len(raw):
        raise FakturReceiptError('Faktur audit changed while being read')
    entries, counts = _parse_audit(raw, npwp, year)
    return _AuditEvidence(
        sha256(raw).hexdigest(), len(raw), entries,
        counts['complete'], counts['empty'], counts['partial'])


def _required_join_keys(entries):
    required = set()
    for entry in entries.values():
        if entry.faktur:
            required.add('TAX_INVOICE_NUMBER')
        if entry.detail:
            required.add('NO_FAKTUR')
    return required


def _validate_workbook_header(header, required_keys):
    header_values = tuple('' if value is None else str(value) for value in header)
    if header_values[:6] != (
            'Tahun', 'Masa', 'Peran', 'Status pencocokan',
            'CSV Faktur', 'CSV Detil Faktur'):
        raise FakturReceiptError('Faktur workbook fixed header is invalid')
    if len(header_values) != len(set(header_values)):
        raise FakturReceiptError('Faktur workbook header contains duplicates')
    if not required_keys:
        if len(header_values) != 6:
            raise FakturReceiptError('Empty Faktur workbook cannot carry source columns')
        return {}
    missing = required_keys.difference(header_values)
    if missing:
        raise FakturReceiptError('Faktur workbook is missing a required join key')
    return {name: index for index, name in enumerate(header_values)}


def _validate_source_filename(name, column_kind, year, month, role):
    match = FAKTUR_CSV_FILENAME.fullmatch(str(name))
    if match is None:
        raise FakturReceiptError('Faktur workbook source filename is invalid')
    file_year, file_month, file_role, file_kind = match.groups()
    if (file_year != str(year) or file_month != str(month)
            or file_role != role or file_kind != column_kind):
        raise FakturReceiptError('Faktur workbook source filename contradicts its column or scope')


def _validate_row_file_presence(status, faktur_file, detail_file):
    has_faktur = bool(faktur_file)
    has_detail = bool(detail_file)
    if status == 'Cocok':
        if not has_faktur or not has_detail:
            raise FakturReceiptError('Matched Faktur workbook row requires both CSV names')
    elif status in _DETAIL_ONLY_STATUSES:
        if has_faktur or not has_detail:
            raise FakturReceiptError('Detail-only Faktur status has the wrong CSV names')
    elif status in _INVOICE_ONLY_STATUSES:
        if not has_faktur or has_detail:
            raise FakturReceiptError('Invoice-only Faktur status has the wrong CSV names')
    elif status == 'Nomor faktur ambigu':
        if has_faktur == has_detail:
            raise FakturReceiptError('Ambiguous Faktur status must name exactly one CSV side')
    else:
        raise FakturReceiptError('Faktur workbook match status is invalid')


def _validate_row_audit_filenames(faktur_name, detail_name, entry, year, month, role):
    if faktur_name:
        _validate_source_filename(faktur_name, 'Faktur', year, month, role)
        if faktur_name != entry.faktur:
            raise FakturReceiptError('Faktur workbook CSV does not match its audit row')
    if detail_name:
        _validate_source_filename(detail_name, 'Detail', year, month, role)
        if detail_name != entry.detail:
            raise FakturReceiptError('Faktur workbook detail CSV does not match its audit row')


def _join_key_cell(cells, header_index, key):
    index = header_index.get(key)
    if index is None or index >= len(cells):
        raise FakturReceiptError('Faktur workbook join-key cell is missing')
    return cells[index]


def _validate_typed_cells(cells):
    for cell in cells:
        if cell.value is not None and cell.data_type not in ('s', 'n', 'd'):
            raise FakturReceiptError('Faktur workbook contains a formula or unsupported cell value')


def _literal_join_key(cell):
    if cell.value is None:
        return ''
    if not isinstance(cell.value, str) or cell.data_type != 's':
        raise FakturReceiptError('Faktur workbook join key must be a literal text value')
    if not cell.value.strip():
        return ''
    return cell.value


def _validate_cocok_join_keys(cells, header_index, match_status):
    if match_status != 'Cocok':
        return
    invoice_key = _literal_join_key(
        _join_key_cell(cells, header_index, 'TAX_INVOICE_NUMBER'))
    detail_key = _literal_join_key(
        _join_key_cell(cells, header_index, 'NO_FAKTUR'))
    if not invoice_key or not detail_key or invoice_key != detail_key:
        raise FakturReceiptError('Matched Faktur workbook row has inconsistent join keys')


def _validate_data_row(cells, sheet_role, year, entries, header_index):
    if not cells:
        return
    values = tuple(cell.value for cell in cells)
    if all(value in (None, '') for value in values):
        return
    if len(cells) < 6:
        raise FakturReceiptError('Faktur workbook row is too short')
    _validate_typed_cells(cells)
    row_year, month, role, match_status, faktur_file, detail_file = values[:6]
    if str(row_year) != str(year) or not _MONTH.fullmatch(str(month)) or role != sheet_role:
        raise FakturReceiptError('Faktur workbook row scope is inconsistent')
    entry = entries.get((int(month), role))
    if entry is None:
        raise FakturReceiptError('Faktur workbook row has no audit month/role pair')
    if entry.status == 'KOSONG':
        raise FakturReceiptError('Faktur workbook row cannot belong to a KOSONG audit pair')
    if match_status not in _MATCH_STATUSES:
        raise FakturReceiptError('Faktur workbook match status is invalid')

    faktur_name = '' if faktur_file is None else str(faktur_file)
    detail_name = '' if detail_file is None else str(detail_file)
    _validate_row_file_presence(match_status, faktur_name, detail_name)
    _validate_row_audit_filenames(
        faktur_name, detail_name, entry, year, month, role)
    _validate_cocok_join_keys(cells, header_index, match_status)


def _verify_workbook_sheet(sheet, sheet_name, role, year, entries, required_keys):
    rows = sheet.iter_rows(min_row=1)
    try:
        title = next(rows)
        header = next(rows)
    except StopIteration as error:
        raise FakturReceiptError('Faktur workbook header is missing') from error
    if not title or title[0].value != sheet_name:
        raise FakturReceiptError('Faktur workbook title is invalid')
    _validate_typed_cells(header)
    header_index = _validate_workbook_header(
        tuple(cell.value for cell in header), required_keys)
    for row in rows:
        _validate_data_row(row, role, year, entries, header_index)


def _verify_workbook_stream(stream, year, entries):
    try:
        check_package(stream, limits=FAKTUR_LIMITS)
        stream.seek(0)
        workbook_sha256 = file_digest(stream, 'sha256').hexdigest()
        workbook_bytes = os.fstat(stream.fileno()).st_size
        stream.seek(0)
        workbook = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
        try:
            expected_sheets = tuple(name for name, _role in _SHEET_ROLE)
            if tuple(workbook.sheetnames) != expected_sheets:
                raise FakturReceiptError('Faktur workbook sheet order is invalid')
            required_keys = _required_join_keys(entries)
            for sheet_name, role in _SHEET_ROLE:
                _verify_workbook_sheet(
                    workbook[sheet_name], sheet_name, role, year, entries, required_keys)
        finally:
            workbook.close()
        return workbook_sha256, workbook_bytes
    except FakturReceiptError:
        raise
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError) as error:
        raise FakturReceiptError('Faktur workbook could not be verified') from error


def _verify_faktur_folder(stack, faktur_folder, npwp, year):
    folder = Path(faktur_folder).absolute()
    year_text = str(year)
    _pin_folder(stack, folder)

    audit_path = folder / FAKTUR_AUDIT_NAME
    audit_stream = stack.enter_context(locked_file(audit_path))
    try:
        audit = _read_audit_stream(audit_stream, npwp, year_text)
    except csv.Error as error:
        raise FakturReceiptError('Faktur audit CSV is malformed') from error

    workbook_path = folder / FAKTUR_WORKBOOK_NAME
    workbook_sha256 = None
    workbook_bytes = None
    try:
        workbook_stream = stack.enter_context(locked_file(workbook_path))
    except FileNotFoundError:
        workbook_stream = None
    if workbook_stream is not None:
        workbook_sha256, workbook_bytes = _verify_workbook_stream(
            workbook_stream, year_text, audit.entries)
    elif audit.partial_rows == 0:
        raise FakturReceiptError('Complete Faktur audit requires the combined workbook')

    return FakturReceipt(
        audit_sha256=audit.sha256,
        audit_bytes=audit.byte_count,
        workbook_sha256=workbook_sha256,
        workbook_bytes=workbook_bytes,
        audit_complete=audit.partial_rows == 0,
        month_role_rows=24,
        complete_rows=audit.complete_rows,
        empty_rows=audit.empty_rows,
        partial_rows=audit.partial_rows,
    )


def verify_faktur_folder(faktur_folder, npwp, year):
    with ExitStack() as stack:
        return _verify_faktur_folder(stack, faktur_folder, npwp, year)


def hold_faktur_receipt(stack, faktur_folder, npwp, year):
    """Verify Faktur evidence and leave its directory/file handles in ``stack``."""
    return _verify_faktur_folder(stack, faktur_folder, npwp, year)
