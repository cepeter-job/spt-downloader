"""Join verified invoice CSVs on the exact scoped invoice number."""
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import re
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Color, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import IllegalCharacterError, InvalidFileException

from .faktur import FakturIncomplete, open_faktur_csv
from .paths import FAKTUR_CSV_FILENAME


_CAPTIONS = {'Penjual': 'Faktur Penjualan', 'Pembeli': 'Faktur Pembelian'}
_SHEET_ORDER = ('Pembeli', 'Penjual')
_KEYS = {'Faktur': 'TAX_INVOICE_NUMBER', 'Detail': 'NO_FAKTUR'}
_SOURCE_COLUMNS = ('Tahun', 'Masa', 'Peran', 'Status pencocokan', 'CSV Faktur', 'CSV Detil Faktur')
_HEADER_ROW = 2
_TITLE_HEIGHTS = {'Pembeli': 18.75, 'Penjual': 20.1}
_TITLE_FONT = Font(name='Calibri', size=14, bold=True, color='233B50')
_HEADER_FILL = PatternFill('solid', fgColor='F2F2F2')
_HEADER_FONT = Font(name='Calibri', size=10, bold=True, color='233B50')
_HEADER_ALIGNMENT = Alignment(horizontal='center', vertical='center', wrap_text=True)
_THIN_EDGE = Side(style='thin', color=Color(indexed=64))
_CELL_BORDER = Border(left=_THIN_EDGE, right=_THIN_EDGE, top=_THIN_EDGE, bottom=_THIN_EDGE)

# Reviewed column widths in purchase, sales order. Unknown source fields use a caption-based width.
_COLUMN_WIDTHS = {
    'Tahun': (11.28515625, 11.28515625),
    'Masa': (11.28515625, 10.5703125),
    'Peran': (12, 11),
    'Status pencocokan': (34, 21.140625),
    'CSV Faktur': (34, 25.5703125),
    'CSV Detil Faktur': (34, 25.5703125),
    'FMSFA': (12, 11.85546875),
    'SELLER_TIN': (17.28515625, 17.5703125),
    'SELLER_TAXPAYER_NAME': (46, 26.7109375),
    'BUYER_TIN': (17.28515625, 17.5703125),
    'BUYER_TAXPAYER_NAME': (43.140625, 26.5703125),
    'TAX_INVOICE_CODE': (20, 22),
    'TAX_INVOICE_NUMBER': (22, 24.85546875),
    'TAX_INVOICE_DATE': (20, 21.85546875),
    'TAX_INVOICE_PERIOD': (22.7109375, 23.7109375),
    'TAX_INVOICE_YEAR': (20, 21.85546875),
    'TAX_INVOICE_STATUS': (22, 23.7109375),
    'BUYER_STATUS': (16, 18.140625),
    'SELLING_PRICE': (17, 18),
    'OTHER_TAX_BASE': (18, 20.28515625),
    'VAT': (12, 12.5703125),
    'STLG': (12, 10.28515625),
    'SIGNER': (27.42578125, 20.85546875),
    'REFERNCE': (28, 14.140625),
    'REPORTED_BY_SELLER': (22, 23.42578125),
    'REPORTED_BY_BUYER': (21, 23.5703125),
    'TABEL': (12, 15),
    'CEK_PKPM': (12, 15),
    'ID_DOCUMENT_NUMBER': (22, 26.140625),
    'DPP_OBJEK_FAKTUR': (20, 22.28515625),
    'NO_FAKTUR': (18.28515625, 18.5703125),
    'SK_TGL_FAKTUR': (18.140625, 19.140625),
    'SK_TIPE_TRANSAKSI': (21, 22),
    'NAMA_BARANG_JASA': (46, 91.42578125),
    'KD_BARANG_JASA': (18, 21.140625),
    'NIL_JML_TRANSAKSI_ASLI': (26, 27.140625),
    'SATUAN_TRANSAKSI': (20, 22.42578125),
    'NIL_HARGA_SATUAN': (20, 23.140625),
    'NIL_TTL_HARGA': (17, 19.140625),
    'NIL_DISKON': (14, 15.7109375),
    'NIL_DPP': (12, 13.140625),
    'NIL_DPP_LAIN': (16, 17.5703125),
    'NIL_PPN': (12, 13.140625),
    'TARIF_PPNBM': (15, 17.5703125),
    'NIL_PPNBM': (13, 15.7109375),
}
_INVOICE_AMOUNTS = frozenset(('SELLING_PRICE', 'OTHER_TAX_BASE', 'VAT', 'STLG'))
_DETAIL_AMOUNTS = frozenset((
    'DPP_OBJEK_FAKTUR', 'NIL_HARGA_SATUAN', 'NIL_TTL_HARGA', 'NIL_DISKON',
    'NIL_DPP', 'NIL_DPP_LAIN', 'NIL_PPN', 'TARIF_PPNBM', 'NIL_PPNBM',
))
_ACCOUNTING_FORMAT = r'_-* #,##0_-;\-* #,##0_-;_-* "-"??_-;_-@_-'
_DATE_FORMAT = 'mm-dd-yy'
_DECIMAL = re.compile(r'-?(0|[1-9][0-9]{0,14})(?:,([0-9]{1,14}))?')
_INVOICE_DATE = re.compile(r'([0-9]{2})-([A-Za-z]{3})-([0-9]{2})')
_DETAIL_DATE = re.compile(r'([0-9]{4})([0-9]{2})([0-9]{2})')
_MONTHS = {name: i for i, name in enumerate(
    ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'), 1)}


@dataclass(frozen=True)
class _Report:
    name: str
    scope: tuple[str, str, str]
    header: tuple[str, ...]
    caption: str
    key_index: int


def _excel_amount(value):
    match = _DECIMAL.fullmatch(value)
    if match is None or len(match[1]) + len(match[2] or '') > 15:
        return value
    amount = Decimal(value.replace(',', '.'))
    number = float(amount)
    if (amount.is_zero() and amount.is_signed()) or Decimal(str(number)) != amount:
        return value
    return int(amount) if amount == amount.to_integral_value() else number


def _excel_date(value, source, year):
    if source == 'Faktur':
        match = _INVOICE_DATE.fullmatch(value)
        if match is None or match[3] != year[-2:] or match[2].upper() not in _MONTHS:
            return value
        parts = int(year), _MONTHS[match[2].upper()], int(match[1])
    else:
        match = _DETAIL_DATE.fullmatch(value)
        if match is None:
            return value
        parts = tuple(map(int, match.groups()))
    try:
        result = datetime(*parts)
    except ValueError:
        return value
    return result if result >= datetime(1900, 3, 1) else value


def _column_formats(role, columns):
    invoice_formats = dict.fromkeys(_INVOICE_AMOUNTS, ('Faktur', _ACCOUNTING_FORMAT))
    if role == 'Pembeli':
        invoice_formats['TAX_INVOICE_DATE'] = ('Faktur', _DATE_FORMAT)
    detail_formats = dict.fromkeys(_DETAIL_AMOUNTS, ('Detail', _ACCOUNTING_FORMAT))
    detail_formats['SK_TGL_FAKTUR'] = ('Detail', _DATE_FORMAT)
    return (
        (None,) * len(_SOURCE_COLUMNS)
        + tuple(invoice_formats.get(label) for label in columns['Faktur'])
        + tuple(detail_formats.get(label) for label in columns['Detail'])
    )


def _excel_value(value, column_format, year):
    if column_format is None:
        return value
    source, number_format = column_format
    if number_format == _ACCOUNTING_FORMAT:
        return _excel_amount(value)
    return _excel_date(value, source, year)


def _append_row(sheet, values, *, formats=None, header=False):
    row = []
    for value, column_format in zip(values, formats or (None,) * len(values), strict=True):
        if isinstance(value, str) and len(value) > 16383 and len(value.encode('utf-16-le')) > 65534:
            raise FakturIncomplete('Invoice value exceeds the Excel cell limit')
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = 's'
        if column_format is not None:
            cell.number_format = column_format[1]
        cell.border = _CELL_BORDER
        if header:
            cell.fill = _HEADER_FILL
            cell.font = _HEADER_FONT
            cell.alignment = _HEADER_ALIGNMENT
        row.append(cell)
    sheet.append(row)


def _sheet(workbook, role, header):
    if not header or len(header) > 16384:
        raise FakturIncomplete('Invoice columns exceed the Excel layout')
    name = _CAPTIONS[role]
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = f'A{_HEADER_ROW + 1}'
    sheet.row_dimensions[1].height = _TITLE_HEIGHTS[role]
    role_index = _SHEET_ORDER.index(role)
    for index, caption in enumerate(header, 1):
        widths = _COLUMN_WIDTHS.get(caption)
        width = widths[role_index] if widths is not None else min(max(12, len(caption) + 4), 52)
        sheet.column_dimensions[get_column_letter(index)].width = width
    heading = WriteOnlyCell(sheet, value=name)
    heading.font = _TITLE_FONT
    sheet.append([heading])
    _append_row(sheet, header, header=True)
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
        with open_faktur_csv(folder / name, caption, check=check_cancel) as (columns, _):
            if len(set(columns)) != len(columns) or _KEYS[kind] not in columns:
                raise FakturIncomplete('Invoice join key is unavailable or ambiguous')
            reports[kind].append(_Report(name, (year, month, role), tuple(columns), caption,
                                         columns.index(_KEYS[kind])))
    return reports


def _records(folder, reports, columns, check_cancel):
    for report in reports:
        check_cancel()
        with open_faktur_csv(folder / report.name, report.caption, check=check_cancel) as (header, records):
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
        if invoice_counts[role] > 1048576 - _HEADER_ROW:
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
    values = [(value.isoformat(),) if isinstance(value, datetime) else value for value in row]
    digest.update(json.dumps(values, ensure_ascii=True, separators=(',', ':')).encode('ascii'))
    digest.update(b'\n')


def _verify_workbook(path, expected, width, check_cancel):
    try:
        workbook = load_workbook(path, read_only=True, keep_links=False)
        try:
            if workbook.sheetnames != list(expected):
                raise FakturIncomplete('Invoice workbook sheets differed after saving')
            for name, fingerprint in expected.items():
                actual = sha256()
                for cells in workbook[name].iter_rows(min_row=_HEADER_ROW, max_col=width):
                    check_cancel()
                    if any(cell.value is not None and cell.data_type not in ('s', 'n', 'd') for cell in cells):
                        raise FakturIncomplete('Invoice workbook contains an unexpected cell type')
                    _hash_row(actual, [cell.value if cell.value is not None else '' for cell in cells])
                if actual.digest() != fingerprint.digest():
                    raise FakturIncomplete('Invoice workbook rows differed after saving')
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, SyntaxError, ValueError) as error:
        raise FakturIncomplete('Invoice workbook could not be read back') from error


def write_faktur_workbook(folder, files, destination, check_cancel):
    """Write and verify the purchase and sales layouts over the exact scoped join."""
    workbook = Workbook(write_only=True)
    try:
        reports = _reports(folder, files, check_cancel)
        columns = {kind: tuple(dict.fromkeys(label for report in entries for label in report.header))
                   for kind, entries in reports.items()}
        header = (*_SOURCE_COLUMNS, *columns['Faktur'], *columns['Detail'])
        sheets = {role: _sheet(workbook, role, header) for role in _SHEET_ORDER}
        workbook.active = sheets['Penjual']
        column_formats = {role: _column_formats(role, columns) for role in sheets}
        last_rows = dict.fromkeys(sheets, _HEADER_ROW)
        fingerprints = {sheet.title: sha256() for sheet in sheets.values()}
        for digest in fingerprints.values():
            _hash_row(digest, header)
        for row in _joined_records(folder, reports, columns, check_cancel):
            role = row[2]
            last_rows[role] += 1
            if last_rows[role] > 1048576:
                raise FakturIncomplete('Joined invoice records exceed the Excel row limit')
            formats = column_formats[role]
            values = [_excel_value(value, spec, row[0])
                      for value, spec in zip(row, formats, strict=True)]
            _append_row(sheets[role], values, formats=formats)
            _hash_row(fingerprints[sheets[role].title], values)
        last_column = get_column_letter(len(header))
        for role, sheet in sheets.items():
            sheet.auto_filter.ref = f'A{_HEADER_ROW}:{last_column}{last_rows[role]}'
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
