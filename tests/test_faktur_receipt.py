"""Offline verification contract for published Faktur audit/workbook bytes."""

import csv
import hashlib

import pytest
from openpyxl import Workbook

from spt_desktop.faktur_excel import _SOURCE_COLUMNS, write_faktur_workbook
from spt_desktop.faktur_receipt import verify_faktur_folder
from spt_desktop.paths import FAKTUR_AUDIT_NAME, FAKTUR_WORKBOOK_NAME

NPWP = '0000000000000001'
YEAR = 2025
HEADER = ('NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
          'Faktur', 'Detil Objek Faktur', 'Keterangan')
ROLES = ('Penjual', 'Pembeli')
SHEETS = ('Faktur Pembelian', 'Faktur Penjualan')
FAKTUR_CSV_COLUMNS = ('TAX_INVOICE_NUMBER', *[f'FAKTUR_FIELD_{index:02d}' for index in range(1, 23)])
DETAIL_CSV_COLUMNS = ('NO_FAKTUR', *[f'DETAIL_FIELD_{index:02d}' for index in range(1, 16)])
JOINED_WORKBOOK_HEADERS = (*_SOURCE_COLUMNS, 'TAX_INVOICE_NUMBER', 'NO_FAKTUR')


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


def with_join_keys(rows):
    for row in rows:
        row.extend(('0007', '0007'))
    return rows


def write_workbook(folder, rows=(), *, headers=_SOURCE_COLUMNS, sheets=SHEETS,
                   text_header_columns=()):
    path = folder / FAKTUR_WORKBOOK_NAME
    workbook = Workbook()
    first = workbook.active
    first.title = sheets[0]
    second = workbook.create_sheet(sheets[1])
    for sheet in (first, second):
        sheet.append([sheet.title])
        sheet.append(list(headers))
        for column in text_header_columns:
            sheet.cell(row=2, column=column + 1).data_type = 's'
    for row in rows:
        target = first if row[2] == 'Pembeli' else second
        target.append(row)
    workbook.save(path)
    workbook.close()
    return path


def _csv_name(month, role, kind):
    return f'{YEAR}-{month:02d}-{role}-{kind}.csv'


def _write_csv(path, columns, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)


def write_real_csv_pair(folder, month, role, *, row_count=1, number=None):
    invoice_name = _csv_name(month, role, 'Faktur')
    detail_name = _csv_name(month, role, 'Detail')
    role_code = {'Penjual': 'S', 'Pembeli': 'B'}[role]
    invoice_rows = []
    detail_rows = []
    for index in range(row_count):
        pair_number = number if number is not None else (
            f'{YEAR}{month:02d}{role_code}{index + 1:07d}')
        invoice_rows.append([pair_number, *[f'F{column:02d}-{index}' for column in range(22)]])
        detail_rows.append([pair_number, *[f'D{column:02d}-{index}' for column in range(15)]])
    _write_csv(folder / invoice_name, FAKTUR_CSV_COLUMNS, invoice_rows)
    _write_csv(folder / detail_name, DETAIL_CSV_COLUMNS, detail_rows)
    return [invoice_name, detail_name]


def write_real_writer_workbook(folder, pairs, *, row_count=1):
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for month, role in pairs:
        files.extend(write_real_csv_pair(folder, month, role, row_count=row_count))
    destination = folder / FAKTUR_WORKBOOK_NAME
    write_faktur_workbook(folder, files, destination, lambda: None)
    return destination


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


def test_complete_audit_with_real_writer_rows_returns_digests(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    pairs = [(month, role) for month in range(1, 13) for role in ROLES]
    workbook = write_real_writer_workbook(folder, pairs)
    audit = write_audit(folder, complete_audit_rows())

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is True
    assert receipt.complete_rows == 24
    assert receipt.empty_rows == 0
    assert receipt.partial_rows == 0
    assert receipt.workbook_sha256 == hashlib.sha256(workbook.read_bytes()).hexdigest()
    assert receipt.audit_sha256 == hashlib.sha256(audit.read_bytes()).hexdigest()


def test_complete_audit_with_six_column_populated_rows_is_rejected(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    write_workbook(folder, matching_workbook_rows())

    with pytest.raises(ValueError, match='join key'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_real_writer_accepts_7000_by_45_boundary(tmp_path):
    from openpyxl import load_workbook

    from spt_desktop.sedotan_kkp_package import check_package

    folder = tmp_path / 'Detail Faktur'
    workbook = write_real_writer_workbook(folder, [(1, 'Penjual')], row_count=7000)
    with workbook.open('rb') as stream:
        with pytest.raises(ValueError, match='XLSX layout exceeds'):
            check_package(stream)

    rows = empty_audit_rows()
    rows[0] = audit_record(1, 'Penjual', 'LENGKAP')
    write_audit(folder, rows)

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.complete_rows == 1
    assert receipt.empty_rows == 23
    assert receipt.workbook_bytes == workbook.stat().st_size
    checked = load_workbook(workbook, read_only=True)
    try:
        sales_rows = list(checked['Faktur Penjualan'].iter_rows(values_only=True))
        purchase_rows = list(checked['Faktur Pembelian'].iter_rows(values_only=True))
        assert len(sales_rows) == 7002
        assert len(sales_rows[1]) == 45
        assert len(purchase_rows) == 2
    finally:
        checked.close()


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
    lambda rows: rows.__setitem__(0, audit_record(
        1, 'Penjual', 'PARTIAL',
        faktur='2025-01-Penjual-Faktur.csv', detail='2025-01-Penjual-Detail.csv')),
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


def test_joined_matching_workbook_fixture_passes(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    rows = with_join_keys(matching_workbook_rows())
    write_workbook(folder, rows, headers=JOINED_WORKBOOK_HEADERS)

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is True
    assert receipt.complete_rows == 24


def test_workbook_rejects_row_scope_filename_contradiction(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    rows = matching_workbook_rows()
    rows[0][4] = '2025-02-Penjual-Faktur.csv'
    with_join_keys(rows)
    write_workbook(folder, rows, headers=JOINED_WORKBOOK_HEADERS)
    with pytest.raises(ValueError, match='scope|filename|source'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_missing_audit_is_not_a_receipt(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    folder.mkdir()
    with pytest.raises(FileNotFoundError):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_rejects_row_for_kosong_month_role(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, empty_audit_rows())
    write_workbook(folder, [[
        YEAR, '01', 'Penjual', 'Cocok',
        '2025-01-Penjual-Faktur.csv', '2025-01-Penjual-Detail.csv',
    ]])

    with pytest.raises(ValueError, match='KOSONG'):
        verify_faktur_folder(folder, NPWP, YEAR)


@pytest.mark.parametrize('status,faktur,detail,message', [
    ('Cocok', '', '2025-01-Penjual-Detail.csv', 'both CSV names'),
    ('Faktur tidak ditemukan', '2025-01-Penjual-Faktur.csv',
     '2025-01-Penjual-Detail.csv', 'Detail-only'),
    ('Detil tidak ditemukan', '2025-01-Penjual-Faktur.csv',
     '2025-01-Penjual-Detail.csv', 'Invoice-only'),
    ('Nomor faktur ambigu', '2025-01-Penjual-Faktur.csv',
     '2025-01-Penjual-Detail.csv', 'exactly one CSV side'),
])
def test_workbook_validates_status_filename_presence(tmp_path, status, faktur, detail, message):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    write_workbook(
        folder, [[YEAR, '01', 'Penjual', status, faktur, detail]],
        headers=JOINED_WORKBOOK_HEADERS)

    with pytest.raises(ValueError, match=message):
        verify_faktur_folder(folder, NPWP, YEAR)


@pytest.mark.parametrize(('invoice_key', 'detail_key', 'message'), [
    ('0007', '7', 'inconsistent join keys'),
    ('', '', 'inconsistent join keys'),
    ('   ', '   ', 'inconsistent join keys'),
    (7, 7, 'literal text'),
    ('=1+1', '=1+1', 'formula or unsupported'),
])
def test_cocok_join_keys_must_match_exact_literal_text(
        tmp_path, invoice_key, detail_key, message):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    write_workbook(folder, [[
        YEAR, '01', 'Penjual', 'Cocok',
        '2025-01-Penjual-Faktur.csv', '2025-01-Penjual-Detail.csv',
        invoice_key, detail_key,
    ]], headers=JOINED_WORKBOOK_HEADERS)

    with pytest.raises(ValueError, match=message):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_rejects_formula_in_extra_header(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    headers = (*JOINED_WORKBOOK_HEADERS, '=UNSAFE_HEADER')
    write_workbook(folder, [[
        YEAR, '01', 'Penjual', 'Cocok',
        '2025-01-Penjual-Faktur.csv', '2025-01-Penjual-Detail.csv',
        '0007', '0007',
    ]], headers=headers)

    with pytest.raises(ValueError, match='formula or unsupported'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_accepts_text_header_starting_with_equals(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    headers = (*JOINED_WORKBOOK_HEADERS, '=LITERAL_HEADER')
    write_workbook(folder, [[
        YEAR, '01', 'Penjual', 'Cocok',
        '2025-01-Penjual-Faktur.csv', '2025-01-Penjual-Detail.csv',
        '0007', '0007',
    ]], headers=headers, text_header_columns=(8,))

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is True
    assert receipt.workbook_sha256 is not None


def test_real_writer_accepts_leading_zero_cocok_key(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    folder.mkdir(parents=True)
    names = write_real_csv_pair(folder, 1, 'Penjual', number='0007')
    workbook = folder / FAKTUR_WORKBOOK_NAME
    write_faktur_workbook(folder, names, workbook, lambda: None)
    write_audit(folder, complete_audit_rows())

    receipt = verify_faktur_folder(folder, NPWP, YEAR)

    assert receipt.audit_complete is True
    assert receipt.complete_rows == 24
    assert receipt.workbook_sha256 is not None


def test_workbook_rejects_csv_kind_in_wrong_column(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    write_audit(folder, complete_audit_rows())
    rows = matching_workbook_rows()
    rows[0][4] = '2025-01-Penjual-Detail.csv'
    with_join_keys(rows)
    write_workbook(folder, rows, headers=JOINED_WORKBOOK_HEADERS)

    with pytest.raises(ValueError, match='column or scope'):
        verify_faktur_folder(folder, NPWP, YEAR)


def test_workbook_rejects_filename_not_bound_to_audit(tmp_path):
    folder = tmp_path / 'Detail Faktur'
    rows = empty_audit_rows()
    rows[0] = audit_record(1, 'Penjual', 'PARTIAL', detail='2025-01-Penjual-Detail.csv')
    write_audit(folder, rows)
    write_workbook(folder, [[
        YEAR, '01', 'Penjual', 'Faktur tidak ditemukan',
        '', '2025-02-Penjual-Detail.csv',
    ]], headers=(*_SOURCE_COLUMNS, 'NO_FAKTUR'))

    with pytest.raises(ValueError, match='audit row|column or scope'):
        verify_faktur_folder(folder, NPWP, YEAR)
