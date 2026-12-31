"""Offline verification for published Faktur audit and combined workbook."""

from dataclasses import dataclass
import csv
from hashlib import file_digest
from io import StringIO
from pathlib import Path
import re

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from zipfile import BadZipFile

from .output_windows import locked_file
from .paths import (
    FAKTUR_AUDIT_NAME,
    FAKTUR_CSV_FILENAME,
    FAKTUR_WORKBOOK_NAME,
)
from .sedotan_kkp_package import check_package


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


def _sha256(path):
    with locked_file(path) as stream:
        return file_digest(stream, 'sha256').hexdigest()


def _read_audit_bytes(path):
    with locked_file(path) as stream:
        raw = stream.read(_AUDIT_MAX_BYTES + 1)
    if len(raw) > _AUDIT_MAX_BYTES:
        raise FakturReceiptError('Faktur audit exceeds its byte budget')
    if b'\x00' in raw:
        raise FakturReceiptError('Faktur audit contains a NUL byte')
    return raw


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


def _audit_status_category(status, faktur_file, detail_file, year, month, role):
    if status == 'LENGKAP':
        expected_faktur = f'{year}-{month}-{role}-Faktur.csv'
        expected_detail = f'{year}-{month}-{role}-Detail.csv'
        if faktur_file != expected_faktur or detail_file != expected_detail:
            raise FakturReceiptError('Faktur audit filename does not match its scope')
        return 'complete'
    if status == 'KOSONG':
        if faktur_file or detail_file:
            raise FakturReceiptError('Empty Faktur audit row cannot name a CSV')
        return 'empty'
    if status in ('PARTIAL', 'BELUM DIPROSES'):
        for name in (faktur_file, detail_file):
            if name and not FAKTUR_CSV_FILENAME.fullmatch(name):
                raise FakturReceiptError('Partial Faktur audit names an invalid CSV')
        return 'partial'
    raise FakturReceiptError('Faktur audit status is invalid')


def _audit_row(row, line_number, npwp, year, rows):
    if len(row) != len(_AUDIT_HEADER):
        raise FakturReceiptError(f'Faktur audit row {line_number} has an invalid width')
    row_npwp, row_year, month, role, status, faktur_file, detail_file, note = row
    if row_npwp != npwp or row_year != str(year):
        raise FakturReceiptError('Faktur audit scope mismatch')
    if not _MONTH.fullmatch(month) or role not in _ROLES:
        raise FakturReceiptError('Faktur audit month or role is invalid')
    key = (int(month), role)
    if key in rows:
        raise FakturReceiptError('Faktur audit contains a duplicate month/role row')
    rows[key] = status
    if len(note) > 500:
        raise FakturReceiptError('Faktur audit note exceeds its bound')
    return _audit_status_category(
        status, faktur_file, detail_file, year, month, role)


def _read_audit(folder, npwp, year):
    path = Path(folder) / FAKTUR_AUDIT_NAME
    reader = csv.reader(StringIO(_decode_audit(_read_audit_bytes(path))), strict=True)
    _audit_header(reader)

    rows = {}
    counts = {'complete': 0, 'empty': 0, 'partial': 0}
    for line_number, row in enumerate(reader, start=2):
        counts[_audit_row(row, line_number, npwp, year, rows)] += 1

    expected = {(month, role) for month in range(1, 13) for role in _ROLES}
    if set(rows) != expected or len(rows) != 24:
        raise FakturReceiptError('Faktur audit must contain exactly 24 unique month/role rows')
    return counts['complete'], counts['empty'], counts['partial']


def _validate_data_row(values, sheet_role, year):
    if not values or all(value in (None, '') for value in values):
        return
    if len(values) < 6:
        raise FakturReceiptError('Faktur workbook row is too short')
    row_year, month, role, match_status, faktur_file, detail_file = values[:6]
    if str(row_year) != str(year) or not _MONTH.fullmatch(str(month)) or role != sheet_role:
        raise FakturReceiptError('Faktur workbook row scope is inconsistent')
    if match_status not in _MATCH_STATUSES:
        raise FakturReceiptError('Faktur workbook match status is invalid')
    names = [name for name in (faktur_file, detail_file) if name not in (None, '')]
    if not names:
        raise FakturReceiptError('Faktur workbook row has no source filename')
    for name in names:
        match = FAKTUR_CSV_FILENAME.fullmatch(str(name))
        if match is None:
            raise FakturReceiptError('Faktur workbook source filename is invalid')
        file_year, file_month, file_role, _kind = match.groups()
        if (file_year != str(year) or file_month != str(month)
                or file_role != role):
            raise FakturReceiptError('Faktur workbook source filename scope contradicts its row')


def _validate_workbook_header(header, audit_complete):
    header_values = tuple('' if value is None else str(value) for value in header)
    if header_values[:6] != (
            'Tahun', 'Masa', 'Peran', 'Status pencocokan',
            'CSV Faktur', 'CSV Detil Faktur'):
        raise FakturReceiptError('Faktur workbook fixed header is invalid')
    if len(header_values) != len(set(header_values)):
        raise FakturReceiptError('Faktur workbook header contains duplicates')
    if len(header_values) <= 6:
        return
    join_keys = {'TAX_INVOICE_NUMBER', 'NO_FAKTUR'}
    present = join_keys.intersection(header_values)
    if audit_complete and present != join_keys:
        raise FakturReceiptError('Complete Faktur workbook is missing a join key')
    if not audit_complete and not present:
        raise FakturReceiptError('Faktur workbook join key is missing')


def _verify_workbook_sheet(sheet, sheet_name, role, year, audit_complete):
    rows = sheet.iter_rows(min_row=1, values_only=True)
    try:
        title = next(rows)
        header = next(rows)
    except StopIteration as error:
        raise FakturReceiptError('Faktur workbook header is missing') from error
    if not title or title[0] != sheet_name:
        raise FakturReceiptError('Faktur workbook title is invalid')
    _validate_workbook_header(header, audit_complete)
    for row in rows:
        _validate_data_row(row, role, year)


def _verify_workbook(path, year, audit_complete):
    try:
        with locked_file(path) as stream:
            check_package(stream)
            stream.seek(0)
            workbook = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
            try:
                expected_sheets = tuple(name for name, _role in _SHEET_ROLE)
                if tuple(workbook.sheetnames) != expected_sheets:
                    raise FakturReceiptError('Faktur workbook sheet order is invalid')
                for sheet_name, role in _SHEET_ROLE:
                    _verify_workbook_sheet(
                        workbook[sheet_name], sheet_name, role, year, audit_complete)
            finally:
                workbook.close()
    except FakturReceiptError:
        raise
    except (BadZipFile, InvalidFileException, KeyError, ValueError, OSError) as error:
        raise FakturReceiptError('Faktur workbook could not be verified') from error


def verify_faktur_folder(faktur_folder, npwp, year):
    folder = Path(faktur_folder)
    year_text = str(year)
    try:
        complete_rows, empty_rows, partial_rows = _read_audit(folder, npwp, year_text)
    except csv.Error as error:
        raise FakturReceiptError('Faktur audit CSV is malformed') from error
    audit_path = folder / FAKTUR_AUDIT_NAME
    audit_digest = _sha256(audit_path)
    audit_bytes = audit_path.stat().st_size

    workbook_path = folder / FAKTUR_WORKBOOK_NAME
    workbook_digest = None
    workbook_bytes = None
    if workbook_path.exists():
        _verify_workbook(workbook_path, year_text, partial_rows == 0)
        workbook_digest = _sha256(workbook_path)
        workbook_bytes = workbook_path.stat().st_size
    elif partial_rows == 0:
        raise FakturReceiptError('Complete Faktur audit requires the combined workbook')

    return FakturReceipt(
        audit_sha256=audit_digest,
        audit_bytes=audit_bytes,
        workbook_sha256=workbook_digest,
        workbook_bytes=workbook_bytes,
        audit_complete=partial_rows == 0,
        month_role_rows=24,
        complete_rows=complete_rows,
        empty_rows=empty_rows,
        partial_rows=partial_rows,
    )
