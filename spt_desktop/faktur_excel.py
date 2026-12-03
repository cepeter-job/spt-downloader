"""Join verified invoice CSVs on the exact scoped invoice number."""
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
import json
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import IllegalCharacterError, InvalidFileException

from .faktur import FakturIncomplete, open_faktur_csv
from .paths import FAKTUR_CSV_FILENAME


_CAPTIONS = {'Penjual': 'Faktur Penjualan', 'Pembeli': 'Faktur Pembelian'}
_SHEET_ORDER = ('Pembeli', 'Penjual')
_KEYS = {'Faktur': 'TAX_INVOICE_NUMBER', 'Detail': 'NO_FAKTUR'}
_SOURCE_COLUMNS = ('Tahun', 'Masa', 'Peran', 'Status pencocokan', 'CSV Faktur', 'CSV Detil')
_HEADER_FILL = PatternFill('solid', fgColor='F2F2F2')
_HEADER_FONT = Font(name='Calibri', size=10, bold=True, color='233B50')
_HEADER_ALIGNMENT = Alignment(horizontal='center', vertical='center', wrap_text=True)


@dataclass(frozen=True)
class _Report:
    name: str
    scope: tuple[str, str, str]
    header: tuple[str, ...]
    caption: str
    key_index: int


def _append_text(sheet, values, *, header=False):
    row = [None]
    for value in values:
        if len(value) > 16383 and len(value.encode('utf-16-le')) > 65534:
            raise FakturIncomplete('Invoice value exceeds the Excel cell limit')
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = 's'
        if header:
            cell.fill = _HEADER_FILL
            cell.font = _HEADER_FONT
            cell.alignment = _HEADER_ALIGNMENT
        row.append(cell)
    sheet.append(row)


def _sheet(workbook, name, title, header):
    if not header or len(header) >= 16384:
        raise FakturIncomplete('Invoice columns exceed the Excel layout')
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = 'A6'
    sheet.column_dimensions['A'].width = 2
    sheet.row_dimensions[2].height = 20
    sheet.row_dimensions[5].height = 27
    for index, caption in enumerate(header, 2):
        width = max(12, len(caption) + 4)
        if caption in ('CSV Faktur', 'CSV Detil', 'Status pencocokan'):
            width = 34
        elif caption in ('NAMA_BARANG_JASA', 'SELLER_TAXPAYER_NAME', 'BUYER_TAXPAYER_NAME'):
            width = 46
        sheet.column_dimensions[get_column_letter(index)].width = min(width, 52)
    heading = WriteOnlyCell(sheet, value=title)
    heading.font = Font(name='Calibri', size=14, bold=True, color='233B50')
    sheet.append([])
    sheet.append([None, heading])
    _append_text(sheet, [name])
    sheet.append([])
    _append_text(sheet, header, header=True)
    return sheet


def _reports(folder, files, check_cancel):
    reports = {kind: [] for kind in _KEYS}
    for name in files:
        check_cancel()
        match = FAKTUR_CSV_FILENAME.fullmatch(name)
        if match is None:
            continue
        year, month, role, kind = match.groups()
        caption = _CAPTIONS[role] if kind == 'Faktur' else 'Detil Objek Faktur'
        with open_faktur_csv(folder / name, caption) as (columns, _):
            if len(set(columns)) != len(columns) or _KEYS[kind] not in columns:
                raise FakturIncomplete('Invoice join key is unavailable or ambiguous')
            reports[kind].append(_Report(name, (year, month, role), tuple(columns), caption,
                                         columns.index(_KEYS[kind])))
    return reports


def _records(folder, reports, columns, check_cancel):
    for report in reports:
        check_cancel()
        with open_faktur_csv(folder / report.name, report.caption) as (header, records):
            if tuple(header) != report.header:
                raise FakturIncomplete('Invoice columns changed before joining')
            for row in records:
                check_cancel()
                if not row or (len(row) != len(header) and not any(field.strip() for field in row)):
                    continue
                if len(row) != len(header):
                    raise FakturIncomplete('Invoice record width differs from its header')
                fields = dict(zip(header, row, strict=True))
                yield report, row[report.key_index], tuple(fields.get(column, '') for column in columns)


def _joined_records(folder, reports, columns, check_cancel):
    invoices = []
    invoice_counts = Counter()
    by_number = defaultdict(list)
    paired = set()
    blank_invoice = ('',) * len(columns['Faktur'])
    blank_detail = ('',) * len(columns['Detail'])
    for report, number, fields in _records(folder, reports['Faktur'], columns['Faktur'], check_cancel):
        role = report.scope[2]
        invoice_counts[role] += 1
        if invoice_counts[role] > 1048571:
            raise FakturIncomplete('Invoice records exceed the Excel row limit')
        if number.strip():
            by_number[report.scope, number].append(len(invoices))
        invoices.append((report, number, fields))

    for detail, number, fields in _records(folder, reports['Detail'], columns['Detail'], check_cancel):
        candidates = by_number.get((detail.scope, number), ())
        if len(candidates) == 1:
            index, = candidates
            paired.add(index)
            invoice, _, invoice_fields = invoices[index]
            yield (*detail.scope, 'Cocok', invoice.name, detail.name, *invoice_fields, *fields)
        else:
            status = 'Nomor faktur ambigu' if candidates else 'Faktur tidak ditemukan'
            yield (*detail.scope, status, '', detail.name, *blank_invoice, *fields)

    for index, (invoice, number, fields) in enumerate(invoices):
        check_cancel()
        if index in paired:
            continue
        status = 'Detil tidak ditemukan'
        if not number.strip():
            status = 'Nomor faktur kosong'
        elif len(by_number[invoice.scope, number]) > 1:
            status = 'Nomor faktur ambigu'
        yield (*invoice.scope, status, invoice.name, '', *fields, *blank_detail)


def _hash_row(digest, row):
    digest.update(json.dumps(row, ensure_ascii=True, separators=(',', ':')).encode('ascii'))
    digest.update(b'\n')


def _verify_workbook(path, expected, width, check_cancel):
    try:
        workbook = load_workbook(path, read_only=True, keep_links=False)
        try:
            if workbook.sheetnames != list(expected):
                raise FakturIncomplete('Invoice workbook sheets differed after saving')
            for name, fingerprint in expected.items():
                actual = sha256()
                for cells in workbook[name].iter_rows(min_row=5, min_col=2, max_col=width + 1):
                    check_cancel()
                    if any(cell.value is not None and cell.data_type != 's' for cell in cells):
                        raise FakturIncomplete('Invoice workbook contains non-text source values')
                    _hash_row(actual, [cell.value if cell.value is not None else '' for cell in cells])
                if actual.digest() != fingerprint.digest():
                    raise FakturIncomplete('Invoice workbook rows differed after saving')
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, ParseError, ValueError) as error:
        raise FakturIncomplete('Invoice workbook could not be read back') from error


def write_faktur_workbook(folder, files, destination, check_cancel):
    """Write separate linked purchase and sales sheets with literal source text."""
    workbook = Workbook(write_only=True)
    try:
        reports = _reports(folder, files, check_cancel)
        columns = {kind: tuple(dict.fromkeys(label for report in entries for label in report.header))
                   for kind, entries in reports.items()}
        header = (*_SOURCE_COLUMNS, *columns['Faktur'], *columns['Detail'])
        sheets = {role: _sheet(workbook, _CAPTIONS[role], _CAPTIONS[role], header) for role in _SHEET_ORDER}
        last_rows = dict.fromkeys(sheets, 5)
        fingerprints = {sheet.title: sha256() for sheet in sheets.values()}
        for digest in fingerprints.values():
            _hash_row(digest, header)
        for row in _joined_records(folder, reports, columns, check_cancel):
            role = row[2]
            last_rows[role] += 1
            if last_rows[role] > 1048576:
                raise FakturIncomplete('Joined invoice records exceed the Excel row limit')
            _append_text(sheets[role], row)
            _hash_row(fingerprints[sheets[role].title], row)
        last_column = get_column_letter(len(header) + 1)
        for role, sheet in sheets.items():
            sheet.auto_filter.ref = f'B5:{last_column}{last_rows[role]}'
        check_cancel()
        workbook.save(destination)
        _verify_workbook(destination, fingerprints, len(header), check_cancel)
    except (csv.Error, IllegalCharacterError, UnicodeError) as error:
        raise FakturIncomplete('Invoice CSV cannot be represented in Excel') from error
    finally:
        for sheet in workbook.worksheets:
            if not sheet.closed:
                sheet.close()
        workbook.close()
