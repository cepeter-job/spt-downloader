"""Verified MPN inputs and the offline KKP reconciliation schedules."""

import re
from collections import Counter, defaultdict
from copy import copy
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries

from coretax_mpn_export import _excel_number, _row_values, read_mpn_proof
from spt_desktop.output_windows import locked_file
from spt_desktop.sedotan_kkp_package import check_package
from spt_desktop.sedotan_kkp_projection import _put

_FIRST_DETAIL = 121
_LAST_DETAIL = 628
SCHEDULE_STARTS = {
    'Induk': 52, 'Badan': 103, 'PPh 21': 54, 'PPh 23': 74,
    'PPh 4(2)': 27, 'PPh 26': 29, 'PPN': 114,
}
_MONTHLY_STARTS = (5, 17, 29, 41, 53, 65, 77, 89)
_ANNUAL_ROWS = (101, 102, 105, 106, 107)
_UNALLOCATED = 'Tidak dialokasikan'
_RETURNS = {
    '411121': 'PPh 21', '411124': 'PPh 23', '411128': 'PPh 4(2)',
    '411211': 'PPN DN', '411126': 'PPh Badan setoran',
}
_OTHER = {
    ('411211', 'Adjustment', 'CF'): 'PPN CF',
    ('411212', 'OtherTaxReturn', 'DBP'): 'PPN LN',
    ('411126', 'Adjustment', 'AIP'): 'PPh Badan AIP',
    ('411121', 'TaxNotice', 'NOTC'): 'Tagihan pajak',
    ('411618', 'Adjustment', 'BT'): 'Deposit BT',
}
# Structured Nomor Transaksi, ASCII digits only:
# KAP(6) + KJS(3) + masa(8) + nomor urut(1-3). The 8-digit masa is the tax
# period as MM awal + MM akhir + YYYY: a single month duplicates the month
# (01012025 = Januari 2025), while 01032025 is a Januari-Maret range. It is a
# masa-range code, not a calendar DDMMYYYY date. fullmatch with [0-9] rejects
# extra characters, separators and Unicode digits.
_TRANSACTION_NUMBER = re.compile(r'([0-9]{6})([0-9]{3})([0-9]{8})([0-9]{1,3})')
# KAP 411127 PPh Pasal 26 return family by Kode Jenis Setoran (KJS). KJS 100 is
# PPh 26 from SPT Masa PPh Pasal 21/26 and 110 is PPh 26 selain PPh Pasal
# 21/26 from SPT Masa Unifikasi (PER-10/PJ/2024 KAP-KJS book p.11; the current
# PER-8/PJ/2026 annex keeps the same 100/110 mapping). KJS 300/500/520/521 are
# non-SPT tagihan/ketetapan/pengungkapan and intentionally have no SPT owner.
_PPH26_KJS_CATEGORY = {
    '100': 'PPh 26 SPT 21/26',
    '110': 'PPh 26 Unifikasi',
}
# PER-10/PJ/2024 applies to tax periods from 1 January 2025. Earlier periods
# remain under PER-09/PJ/2020 as amended by PER-22/PJ/2021, where 411127/100
# had a different return meaning; the deterministic 100/110 split is not proven
# for those legacy years, so pre-2025 payments keep the unallocated fallback.
_PPH26_KJS_EFFECTIVE_YEAR = 2025
_STYLE_FIELDS = ('font', 'fill', 'border', 'alignment', 'number_format', 'protection')


class InvalidMpnInput(ValueError):
    pass


def read_mpn_source(path, npwp, year):
    from spt_desktop.output import _safe_path

    path = _safe_path(path)
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    with locked_file(path) as stream:
        return checked_mpn_rows(stream, npwp, year)


def checked_mpn_rows(stream, npwp, year):
    check_package(stream)
    workbook = load_workbook(stream, read_only=True, keep_links=False)
    try:
        proof = read_mpn_proof(workbook)
    finally:
        workbook.close()
    if (not proof or proof['scope'] != [npwp, year, 'period'] or proof['status'] != 'COMPLETE'
            or len(proof['rows']) > _LAST_DETAIL - _FIRST_DETAIL + 1):
        raise InvalidMpnInput('MPN scope, completion or row capacity could not be verified')
    return proof['rows']


def _tax_return(row):
    return row['accounting_type'] == 'TaxReturn' and row['accounting_detail'] in ('N', 'A')


def _period_code(year, month):
    return f'{month:02d}{month:02d}{year}'


def _month_code(row, year):
    code = row['period_code']
    month = int(code[:2])
    return month if code == _period_code(year, month) else None


def _pph26_owner(row, code):
    """Return the PPh 26 return family for a KAP 411127 SPT setoran.

    Admits a row only when every identifier is consistent and in scope:

    - Nomor Transaksi is ASCII ``KAP(6)+KJS(3)+masa(8)+nomor`` with no extra
      characters (``fullmatch``; ``[0-9]`` rejects Unicode digits).
    - The embedded KAP equals the literal row KAP.
    - The embedded masa equals the independently verified row period and is a
      single monthly masa (MM awal == MM akhir, months 01-12). A contradictory,
      impossible or multi-month period fails closed.
    - The tax period is 2025 or later (PER-10/PJ/2024 effective date; pre-2025
      periods under PER-22/PJ/2021 keep the unallocated fallback).
    - The KJS is a mapped SPT setoran family (100/110).

    Anything else returns None so the row stays unallocated and the overlap
    guard keeps both PPh 26 schedules blank for an ambiguous period.
    """
    number = row.get('transaction_number')
    if not isinstance(number, str):
        return None
    match = _TRANSACTION_NUMBER.fullmatch(number.strip())
    if match is None or match.group(1) != str(code).strip():
        return None
    masa = match.group(3)
    period = str(row.get('period_code', '')).strip()
    if masa != period:
        return None
    try:
        start_month = int(masa[0:2])
        end_month = int(masa[2:4])
        tax_year = int(masa[4:8])
    except ValueError:
        return None
    if not (1 <= start_month <= 12 and start_month == end_month):
        return None
    if tax_year < _PPH26_KJS_EFFECTIVE_YEAR:
        return None
    return _PPH26_KJS_CATEGORY.get(match.group(2))


def _category(row, year):
    code = row['revenue_code']
    if _tax_return(row):
        category = _RETURNS.get(code)
        if category is None and code == '411127':
            # KAP 411127 alone does not identify which SPT owns the payment;
            # the embedded KJS names SPT 21/26 vs Unifikasi, and anything the
            # code book does not map to an SPT setoran stays unallocated.
            category = _pph26_owner(row, code)
    else:
        category = _OTHER.get((code, row['accounting_type'], row['accounting_detail']))
    if not row['period_code'].endswith(str(year)):
        return _UNALLOCATED
    if category in ('PPh Badan AIP', 'PPh Badan setoran', 'Tagihan pajak', 'Deposit BT'):
        return category
    return category if category and _month_code(row, year) else _UNALLOCATED


def _invoice_key(month, reference, amount):
    if isinstance(month, datetime):
        month = month.date()
    if isinstance(month, date) and isinstance(reference, str) and reference and type(amount) in (int, float):
        return month, reference, Decimal(str(amount))
    return None


def _payment_key(row, year):
    month = _month_code(row, year)
    if month is not None and row['reference'] and _excel_number(row['amount'])[1]:
        return date(year, month, 1), row['reference'], Decimal(row['amount']).copy_negate()
    return None


def _b1_links(sheet, first_row, last_row, payments, year):
    invoices = defaultdict(list)
    body = sheet.iter_rows(min_row=first_row, max_row=last_row, min_col=2, max_col=8, values_only=True)
    for row, (month, form, reference, _, _, _, amount) in enumerate(body, first_row):
        if form == 'B-1' and (key := _invoice_key(month, reference, amount)) is not None:
            invoices[key].append(row)
    keys = {row: _payment_key(payment, year) for row, payment in payments}
    occurrences = Counter(keys.values())
    return {row: invoices[key][0] for row, key in keys.items()
            if key is not None and len(invoices[key]) == occurrences[key] == 1}


def _copy_schedule_style(source, target, styles):
    style_id = source.style_id
    if style_id in styles:
        target._style = styles[style_id]
    else:
        for field in _STYLE_FIELDS:
            setattr(target, field, copy(getattr(source, field)))
        styles[style_id] = target._style


def _copy_schedule(source, destination, styles):
    for row in source.iter_rows():
        for cell in row:
            if not cell.has_style and cell.value is None:
                continue
            target = destination[cell.coordinate]
            if target.value is not None:
                raise ValueError('MPN schedule overlaps the KKP template')
            target.value = cell.value
            if cell.hyperlink:
                target.hyperlink = copy(cell.hyperlink)
            if cell.has_style:
                _copy_schedule_style(cell, target, styles)
    for row, dimension in source.row_dimensions.items():
        if dimension.height is not None:
            destination.row_dimensions[row].height = dimension.height


def _add_schedules(workbook, supplement, review):
    with locked_file(supplement) as stream:
        check_package(stream, template=True)
        layout = load_workbook(stream, keep_links=False)
    try:
        sheet = workbook.create_sheet('MPN')
        styles = {}
        _copy_schedule(layout['MPN'], sheet, styles)
        sheet.freeze_panes = layout['MPN'].freeze_panes
        sheet.auto_filter.ref = layout['MPN'].auto_filter.ref
        for column, dimension in layout['MPN'].column_dimensions.items():
            sheet.column_dimensions[column].width = dimension.width
        if review:
            for name in SCHEDULE_STARTS:
                _copy_schedule(layout[name], workbook[name], styles)
        return sheet
    finally:
        layout.close()


def _summary(sheet, year, first_invoice, last_invoice):
    for start in _MONTHLY_STARTS:
        for month in range(1, 13):
            _put(sheet[f'C{start + month - 1}'], _period_code(year, month))
    for row in _ANNUAL_ROWS:
        _put(sheet[f'C{row}'], str(year))
    sheet['F112'] = f'=COUNTIF(Faktur!$C${first_invoice}:$C${last_invoice},"B-1")'


def _write_payment(sheet, row, payment, category, invoice):
    for column, value in enumerate(_row_values(payment), 2):
        _put(sheet.cell(row, column), value)
    _put(sheet[f'Q{row}'], category)
    sheet[f'R{row}'] = f'=IF(ISNUMBER(L{row}),-L{row},"")'
    if invoice is not None:
        _put(sheet[f'S{row}'], invoice)
        sheet[f'T{row}'] = (
            f'=IF(AND(Faktur!B{invoice}=DATE(VALUE(RIGHT(C{row},4)),VALUE(LEFT(C{row},2)),1),'
            f'Faktur!C{invoice}="B-1",EXACT(Faktur!D{invoice},M{row}),'
            f'COUNT(R{row},Faktur!H{invoice})=2,Faktur!H{invoice}=R{row}),"Cocok","Periksa")'
        )
    elif category == 'PPN LN':
        _put(sheet[f'T{row}'], 'Periksa')


def integrate_mpn(workbook, rows, npwp, year, cancelled, *, review):
    supplement = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt_mpn.xlsx'
    sheet = _add_schedules(workbook, supplement, review)
    invoice_sheet = workbook['Faktur']
    _, header, _, last_invoice = range_boundaries(next(iter(invoice_sheet.tables.values())).ref)
    _put(sheet['B1'], f'Rekonsiliasi saldo Debit Coretax (MPN) tahun {year}')
    _put(sheet['D2'], f'MPN_{year}.xlsx')
    _put(workbook['Induk']['E4'], npwp)
    _summary(sheet, year, header + 1, last_invoice)
    payments = [(index, row, _category(row, year)) for index, row in enumerate(rows, _FIRST_DETAIL)]
    links = _b1_links(invoice_sheet, header + 1, last_invoice,
                      ((index, row) for index, row, category in payments if category == 'PPN LN'), year)
    for index, row, category in payments:
        if cancelled():
            raise InterruptedError('KKP merge cancelled')
        _write_payment(sheet, index, row, category, links.get(index))
