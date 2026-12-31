"""Offline verification contract for published Faktur audit/workbook bytes."""

import csv
import hashlib

import pytest
from openpyxl import Workbook

from spt_desktop.faktur_excel import _SOURCE_COLUMNS
from spt_desktop.faktur_receipt import verify_faktur_folder
from spt_desktop.paths import FAKTUR_AUDIT_NAME, FAKTUR_WORKBOOK_NAME

NPWP = '0000000000000001'
YEAR = 2025
HEADER = ('NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
          'Faktur', 'Detil Objek Faktur', 'Keterangan')
ROLES = ('Penjual', 'Pembeli')
SHEETS = ('Faktur Pembelian', 'Faktur Penjualan')


def audit_record(month, role, status, *, npwp=NPWP, year=YEAR, faktur='', detail='', note=''):
    if status == 'LENGKAP' and not faktur:
        faktur = f'{year}-{month:02d}-{role}-Faktur.csv'
        detail = f'{year}-{month:02d}-{role}-Detail.csv'
    return [npwp, year, f'{month:02d}', role, status, faktur, detail, note]


def write_audit(folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / FAKTUR_AUDIT_NAME
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def empty_audit_rows():
    return [audit_record(month, role, 'KOSONG')
            for month in range(1, 13) for role in ROLES]


def complete_audit_rows():
    return [audit_record(month, role, 'LENGKAP')
            for month in range(1, 13) for role in ROLES]


def matching_workbook_rows():
    rows = []
    for month in range(1, 13):
        for role in ROLES:
            faktur = f'{YEAR}-{month:02d}-{role}-Faktur.csv'
            detail = f'{YEAR}-{month:02d}-{role}-Detail.csv'
            rows.append([str(YEAR), f'{month:02d}', role, 'Cocok', faktur, detail])
    return rows


def write_workbook(folder, rows=(), *, headers=_SOURCE_COLUMNS, sheets=SHEETS):
    path = folder / FAKTUR_WORKBOOK_NAME
    workbook = Workbook()
    first = workbook.active
    first.title = sheets[0]
    second = workbook.create_sheet(sheets[1])
    for sheet in (first, second):
        sheet.append([sheet.title])
        sheet.append(list(headers))
    for row in rows:
        target = first if row[2] == 'Pembeli' else second
        target.append(row)
    workbook.save(path)
    workbook.close()
    return path


def test_all_empty_audit_and_six_column_workbook_is_complete(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    audit = write_audit(folder, empty_audit_rows())
    workbook = write_workbook(folder)

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is True
    assert receipt.month_role_rows == 24
    assert receipt.complete_rows == 0
    assert receipt.empty_rows == 24
    assert receipt.partial_rows == 0
    assert receipt.audit_sha256 == hashlib.sha256(audit.read_bytes()).hexdigest()
    assert receipt.workbook_sha256 == hashlib.sha256(workbook.read_bytes()).hexdigest()
    assert receipt.audit_bytes == audit.stat().st_size
    assert receipt.workbook_bytes == workbook.stat().st_size


def test_complete_audit_with_matching_workbook_rows_returns_digests(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    audit = write_audit(folder, complete_audit_rows())
    workbook = write_workbook(folder, matching_workbook_rows())

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is True
    assert receipt.complete_rows == 24
    assert receipt.empty_rows == 0
    assert receipt.partial_rows == 0
    assert receipt.workbook_sha256 == hashlib.sha256(workbook.read_bytes()).hexdigest()
    assert receipt.audit_sha256 == hashlib.sha256(audit.read_bytes()).hexdigest()


def test_partial_audit_returns_partial_receipt_without_workbook(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    rows = empty_audit_rows()
    rows[0] = audit_record(1, 'Penjual', 'PARTIAL', note='Unduhan Faktur tidak tersedia')
    write_audit(folder, rows)

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is False
    assert receipt.complete_rows == 0
    assert receipt.empty_rows == 23
    assert receipt.partial_rows == 1
    assert receipt.workbook_sha256 is None
    assert receipt.workbook_bytes is None


def test_belum_diproses_is_an_incomplete_status(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    rows = empty_audit_rows()
    rows[0] = audit_record(1, 'Penjual', 'BELUM DIPROSES')
    write_audit(folder, rows)

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is False
    assert receipt.partial_rows == 1


def test_partial_audit_accepts_one_sided_detail_workbook(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    rows = empty_audit_rows()
    rows[0] = audit_record(
        1, 'Penjual', 'PARTIAL', detail='2025-01-Penjual-Detail.csv')
    write_audit(folder, rows)
    write_workbook(folder, [[
        2025, '01', 'Penjual', 'Faktur tidak ditemukan',
        '', '2025-01-Penjual-Detail.csv', '0000123',
    ]], headers=(*_SOURCE_COLUMNS, 'NO_FAKTUR'))

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is False
    assert receipt.partial_rows == 1
    assert receipt.workbook_sha256 is not None


def test_audit_requires_exact_24_unique_month_role_rows(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    rows = empty_audit_rows()
    write_audit(folder, rows[:-1])
    with pytest.raises(ValueError, match='24'):
        verify_faktur_folder(folder, NPWP, YEAR)

    write_audit(folder, rows + [rows[0]])
    with pytest.raises(ValueError, match='unique|duplicate|month/role'):
        verify_faktur_folder(folder, NPWP, YEAR)


@pytest.mark.parametrize('mutate', [
    lambda rows: rows.__setitem__(0, audit_record(1, 'Penjual', 'KOSONG', npwp='0000000000000002')),
    lambda rows: rows.__setitem__(0, audit_record(1, 'Penjual', 'KOSONG', year=2024)),
    lambda rows: rows.__setitem__(0, audit_record(1, 'Penjual', 'STATUS TIDAK DIKENAL')),
    lambda rows: rows.__setitem__(0, audit_record(
        1, 'Penjual', 'LENGKAP', faktur='wrong.csv', detail='wrong-detail.csv')),
])
def test_audit_rejects_wrong_scope_status_or_filename(tmp_path, mutate):
    folder = tmp_path / 'Detail Faktur'
    rows = empty_audit_rows()
    mutate(rows)
    write_audit(folder, rows)
    with pytest.raises(ValueError):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_complete_audit_requires_valid_workbook(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, empty_audit_rows())
    with pytest.raises((OSError, ValueError)):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_rejects_wrong_sheet_order(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, empty_audit_rows())
    write_workbook(folder, sheets=('Faktur Penjualan', 'Faktur Pembelian'))
    with pytest.raises(ValueError, match='sheet'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_rejects_wrong_fixed_header(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, empty_audit_rows())
    headers = ('Tahun', 'Masa', 'Peran', 'Status', 'CSV Faktur', 'CSV Detil Faktur')
    write_workbook(folder, headers=headers)
    with pytest.raises(ValueError, match='header'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_rejects_row_scope_filename_contradiction(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    rows = matching_workbook_rows()
    rows[0][4] = '2025-02-Penjual-Faktur.csv'
    write_workbook(folder, rows)
    with pytest.raises(ValueError, match='scope|filename|source'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_missing_audit_is_not_a_receipt(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    folder.mkdir()
    with pytest.raises(FileNotFoundError):
        verify_faktur_folder(folder, NPWP, YEAR)
