"""Corporate SPT mappings into KKP Gabungan input cells."""

from datetime import date
import re

from coretax_template_cells import _parse_percent_rate

from spt_desktop.sedotan_kkp_projection import (
    _blocks, _bound_induk, _date, _form, _formula_blank, _get, _id, _numbered, _put, _value, write_table,
)

_CREDIT = ('No. bukti', 'Tanggal', 'Jenis pajak', 'DPP', 'Kredit PPh',
           'Pemotong atau pemungut', 'NPWP', 'Baris')
_ASSETS = ('Kelompok', 'Kode', 'Jenis harta', 'Perolehan', 'Biaya perolehan', 'Buku awal',
           'Penyusutan', 'Komersial', 'Fiskal', 'Keterangan', 'Baris')
_AFFILIATES = ('Nama pihak', 'Negara', 'Transaksi', 'Nilai transaksi', 'NPWP atau TIN',
               'Bentuk hubungan', 'Kegiatan usaha', 'Metode', 'Alasan', 'Baris')
_ENTERTAINMENT = ('Tanggal', 'Jenis', 'Nilai', 'Perusahaan', 'Tempat', 'Alamat', 'Relasi usaha',
                  'Jabatan', 'Bidang usaha', 'Deskripsi', 'Baris')
_REVIEW_TABLES = (
    ('Kredit Pajak', _CREDIT, 4, 'Kredit PPh menurut WP', 'Kredit PPh menurut Pemeriksa'),
    ('Aset', _ASSETS, 6, 'Penyusutan menurut WP', 'Penyusutan menurut Pemeriksa'),
    ('Jamuan', _ENTERTAINMENT, 2, 'Nilai menurut Wajib Pajak', 'Nilai menurut Pemeriksa'),
)


def _matching_rows(sheet, label, col='A'):
    return [cell.row for cell in sheet[col] if isinstance(cell.value, str)
            and cell.value.strip().casefold() == label.casefold()] if sheet is not None else []


def _label_value(sheet, label, column):
    rows = _matching_rows(sheet, label)
    return _value(sheet, f'{column}{rows[0]}') if len(rows) == 1 else None


def _region(sheet, top, bottom, left, width, values):
    values = list(values)
    if len(values) > bottom - top + 1:
        raise ValueError('Corporate SPT data exceed the KKP template capacity')
    for offset, row in enumerate(range(top, bottom + 1)):
        values_for_row = values[offset] if offset < len(values) else (None,) * width
        for column, value in enumerate(values_for_row, left):
            _put(sheet.cell(row, column), value)


def _table_records(sheet, header_col, header, field_order, *, key='A', test=_numbered):
    for row in _blocks(sheet, header_col, header, key=key, test=test):
        yield row, _get(sheet, row, field_order)


def _credits(credit):
    rows = []
    base = None
    entries = list(_table_records(
        credit, 'G', 'BUKTI POTONG/SSP/SSPCP - NOMOR', 'GHDEFBC'))
    for row, (doc, day, tax, basis, amount, name, identity) in entries:
        rows.append((_id(doc), _date(day), tax, basis, amount, name, _id(identity), row))
    headings = _matching_rows(credit, 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN')
    if len(headings) == 1:
        totals = [row for row in _matching_rows(credit, 'JUMLAH') if row > headings[0]]
        if len(totals) == 1:
            base = _value(credit, f'E{totals[0]}')
    return rows, base


def _assets(asset):
    group = None
    for row in range(1, asset.max_row + 1 if asset is not None else 1):
        heading = _value(asset, f'A{row}')
        if isinstance(heading, str):
            match = re.fullmatch(r'HARTA BERWUJUD KELOMPOK ([1-4])', heading.strip())
            if match:
                group = int(match[1])
            elif heading.startswith(('HARTA ', 'JUMLAH', 'SELISIH')):
                group = None
        if group is not None and _numbered(heading):
            kind, date_text, cost, book, commercial, fiscal, depreciation, note = _get(asset, row, 'BCDEFGHI')
            if kind is not None and date_text is not None:
                yield (group, _id(heading), kind, _date(date_text, '%m-%Y'), cost, book, depreciation,
                       commercial, fiscal, note, row)


def _affiliates(sheet):
    for row, values in _table_records(sheet, 'A', 'Nama', 'ACFGBDEHI', test=bool):
        name, country, kind, amount, identity, relationship, activity, method, rationale = values
        if amount is not None and kind is not None:
            yield name, country, kind, amount, _id(identity), relationship, activity, method, rationale, row


def _entertainment(sheet):
    for row, values in _table_records(sheet, 'A', 'TANGGAL PEMBERIAN ENTERTAINMENT', 'ADEHBCFGIJ',
                                      test=bool):
        day, *rest = values
        if rest[1] is not None:
            yield (_date(day), *rest, row)


def _four_digits(value):
    text = _id(value)
    return text if isinstance(text, str) and re.fullmatch(r'[0-9]{4}', text) else None


def _account_slots(target, row_shift):
    slots = {}
    for row in range(6 + row_shift, 101 + row_shift):
        code = _four_digits(_value(target, f'B{row}'))
        if code is not None:
            if code in slots:
                raise ValueError('Duplicate account slot in KKP template')
            slots[code] = (row, 8 if row <= 39 + row_shift else 1)
    return slots


def _source_accounts(source):
    accounts = {}
    if source is not None:
        for row in range(2, source.max_row + 1):
            code = _four_digits(_value(source, f'A{row}'))
            if code is not None:
                # _value treats formula/error cells as unavailable. Reject them
                # here while the raw cell type is still visible; otherwise a
                # failed formula would project as a true blank and be zeroed.
                for column in 'CDEFGHJ':
                    if source[f'{column}{row}'].data_type in ('f', 'e'):
                        raise ValueError('L1-D amount cells must contain literal values')
                entries = _get(source, row, 'CDEFGHIJ')
                if any(value is not None for value in entries):
                    if code in accounts:
                        raise ValueError('Duplicate populated account in L1-D')
                    accounts[code] = entries
    return accounts


def _account_values(target, source, row_shift):
    slots = _account_slots(target, row_shift)
    accounts = _source_accounts(source)
    for code, entries in accounts.items():
        if code not in slots or any(value is not None for value in entries[slots[code][1]:]):
            raise ValueError('Populated L1-D account has no KKP slot for all values')
    for code, (row, width) in slots.items():
        for column, value in enumerate(accounts.get(code, (None,) * 8)[:width], 4):
            _put(target.cell(row, column), value)


def _debt_and_capital(target, source):
    debt_totals = [row for row in _matching_rows(source, 'JUMLAH') if
                   _value(source, f'P{row}') is not None]
    debt = debt_totals[0] if len(debt_totals) == 1 else None
    capital = [_matching_rows(source, label) for label in
               ('Modal Saham', 'Agio Saham', 'Laba Ditahan', 'Saldo Laba')]
    # Capital labels are followed by the interest-free loan line and total.
    total = [row for row in _matching_rows(source, 'JUMLAH') if _value(source, f'O{row}') is None
             and _value(source, f'N{row}') is not None]
    columns = list(zip('DEFGHIJKLMNOP', 'BCDEFGHIJKLMN'))
    for target_row, (debt_col, capital_col) in enumerate(columns, 34):
        values = [_value(source, f'{debt_col}{debt}') if debt else None,
                  _value(source, f'{capital_col}{total[0]}') if len(total) == 1 else None]
        values.extend(_value(source, f'{capital_col}{rows[0]}') if len(rows) == 1 else None
                      for rows in capital)
        for column, value in enumerate(values, 3):
            _put(target.cell(target_row, column), value)


def _modal(target, equity, debt, foreign, year):
    shareholders = ((name, job, country, _id(identity), amount, share, dividend)
                    for _, (name, job, country, identity, amount, share, dividend) in _table_records(
                        equity, 'G', 'Modal Disetor / NILAI (Rp)', 'BFDEGHI'))
    related_debt = ((name, country, year, amount, interest, claim, _id(identity))
                    for _, (name, country, year, amount, interest, claim, identity) in _table_records(
                        equity, 'G', 'UTANG / NILAI (Rp)', 'BCHGIJD'))
    _region(target, 6, 11, 2, 7, shareholders)
    _region(target, 16, 24, 2, 7, related_debt)
    loan = [row for row in _blocks(foreign, 'J', 'POKOK UTANG (Rp) / AKHIR TAHUN')]
    if len(loan) > 1:
        raise ValueError('Foreign loans exceed the KKP template capacity')
    row = loan[0] if loan else 0
    debt_values = _get(foreign, row, 'BGHIJN') if row else (None,) * 6
    rate = _value(foreign, f'M{row}') if row else None
    converted, valid = _parse_percent_rate(rate)
    _region(target, 29, 29, 2, 7, [(*debt_values, converted if valid else rate)])
    starts, ends, currency, purpose = _get(foreign, row, 'KLEP') if row else (None,) * 4
    for column, value in (('C30', _date(starts)), ('E30', _date(ends)), ('F30', currency), ('G30', purpose)):
        _put(target[column], value)
    for month in range(1, 13):
        _put(target.cell(33 + month, 2), date(year, month, 1))
    _debt_and_capital(target, debt)


def _loss_rows(sheet, year):
    by_year = {}
    for row in _blocks(sheet, 'A', 'NO.'):
        text = _four_digits(_value(sheet, f'B{row}'))
        fiscal_year = int(text) if text is not None else None
        if fiscal_year is None or not year - 3 <= fiscal_year <= year:
            # L7 includes older empty/zero rows as placeholders.
            if any(value is not None and (type(value) not in (int, float) or value != 0)
                   for value in _get(sheet, row, 'CDEFGHI')):
                raise ValueError('Fiscal loss has no KKP slot')
            continue
        if fiscal_year in by_year:
            raise ValueError('Duplicate fiscal loss year in L7')
        by_year[fiscal_year] = (fiscal_year, *_get(sheet, row, 'CHI'), 'L7')
    return (by_year.get(yr, (None,) * 5) for yr in range(year - 3, year + 1))


def _final_and_losses(target, annual, year, row_shift):
    final = _form(annual, 'L4')
    final_rows = [row for row in _blocks(final, 'C', 'KODE OBJEK PAJAK', key='C',
                                        test=lambda value: isinstance(value, str)
                                        and bool(re.fullmatch(r'[0-9]{2}-[0-9]{3}-[0-9]{2}', value)))]
    def final_entry(row):
        name, code, basis, rate, tax = _get(final, row, 'BCEFG')
        fraction, valid = _parse_percent_rate(rate)
        return name, code, basis, fraction if valid else None, tax

    _region(target, 34 + row_shift, 34 + row_shift, 2, 5, (final_entry(row) for row in final_rows))
    _region(target, 38 + row_shift, 41 + row_shift, 2, 5, _loss_rows(_form(annual, 'L7'), year))
    _put(target[f'D{37 + row_shift}'], f'Dipakai {year}')
    _put(target[f'E{37 + row_shift}'], f'Untuk {year + 1}')


def _detail_tables(output, credits, assets, entertainment, review):
    if review:
        for (name, headers, index, wp, examiner), rows in zip(
                _REVIEW_TABLES, (credits, assets, entertainment), strict=True):
            write_table(output[name], (*headers[:index], wp, examiner, *headers[index + 1:]),
                        rows, examiner=index + 1)
    else:
        write_table(output['Kredit'], _CREDIT, credits)
        write_table(output['Aset'], _ASSETS, assets)
        write_table(output['Jamuan'], _ENTERTAINMENT, entertainment)


def _review_badan_inputs(target):
    for destination, wp in (('B34', 'B78'), ('C34', 'C78'), ('D37', 'D81'), ('E37', 'E81')):
        _put(target[destination], target[wp].value)
    for row in range(38, 42):
        for column in 'BF':
            _put(target[f'{column}{row}'], target[f'{column}{row + 44}'].value)
    _put(target['D97'], None)


def _review_account_formulas(akun):
    subtotals = {
        9: 'COUNT({c}6:{c}8)=3', 24: 'COUNT({c}12:{c}23)=12', 25: 'COUNT({c}9,{c}10,{c}24)=3',
        31: 'COUNT({c}27:{c}30)=4', 37: 'COUNT({c}33:{c}36)=4', 38: 'COUNT({c}31,{c}37)=2',
        39: 'COUNT({c}25,{c}38)=2',
    }
    detail_rows = {15: 148, 21: 149, 22: 150}
    for row in range(6, 40):
        if row in subtotals:
            for column in 'DEFGHIK':
                _formula_blank(akun[f'{column}{row}'], subtotals[row].format(c=column))
        else:
            _review_account_leaf(akun, row, detail_rows.get(row))


def _formula_optional_zero(cell, wp_row):
    """Default a blank optional split to zero on a reported account.

    L1-D leaves non-applicable Nonobjek/Final/adjustment cells empty. The leaf
    formula references that WP cell directly; wrapping a blank as "" makes the
    strict COUNT gates and parent sums collapse even though the account and its
    WP totals exist. Keep a numeric source, use zero only for a truly blank
    source on a reported account, and keep "" for invalid text or a missing
    account.
    """
    if cell.data_type != 'f':
        return
    source = cell.value[1:]
    cell.value = (f'=IF(ISNUMBER({source}),{source},'
                  f'IF(AND(ISBLANK({source}),ISNUMBER(D{wp_row})),0,""))')


def _review_account_leaf(akun, row, detail):
    wp = row + 38
    _formula_blank(akun[f'D{row}'], f'ISNUMBER(D{wp})')
    for column in 'EF':
        _formula_optional_zero(akun[f'{column}{row}'], wp)
    if detail is not None:
        # The leaf reads the detail total, not the WP adjustment directly.
        # Keep that strict so a failed detail guard cannot be masked by zero.
        _formula_blank(akun[f'H{row}'], f'ISNUMBER(H{detail})')
        _formula_blank(akun[f'I{row}'], f'ISNUMBER(I{detail})')
        # Blank base adjustments are zero, while enabled Aset/Jamuan detail
        # corrections remain in F/G and flow through the detail total.
        _formula_optional_zero(akun[f'D{detail}'], wp)
        _formula_optional_zero(akun[f'E{detail}'], wp)
        _formula_blank(akun[f'H{detail}'], f'COUNT(D{detail},F{detail})=2')
        _formula_blank(akun[f'I{detail}'], f'COUNT(E{detail},G{detail})=2')
    else:
        for column in 'HI':
            _formula_optional_zero(akun[f'{column}{row}'], wp)
    _formula_blank(akun[f'G{row}'], f'COUNT(D{row}:F{row})=3')
    _formula_blank(akun[f'K{row}'], f'COUNT(G{row}:I{row})=3')


def _review_badan_account_links(target):
    examiner_sources = ('D6', 'D8', 'D9', 'D24', 'D25', 'D38', None, 'E39', 'F39', 'H39', 'I39')
    wp_sources = ('D44', 'D46', 'D47', 'D62', 'D63', 'D76', 'D77', 'E77', 'F77', 'H77', 'I77')
    for row, source in enumerate(examiner_sources, 6):
        if source is not None:
            _formula_blank(target[f'D{row}'], f'ISNUMBER(Akun!{source})')
    for row, source in enumerate(wp_sources, 50):
        _formula_blank(target[f'D{row}'], f'ISNUMBER(Akun!{source})')
    checks = {
        52: 'ISNUMBER(Akun!D9)', 53: 'ISNUMBER(Akun!D24)',
        54: 'COUNT(D52,D53,Akun!D48)=3', 55: 'COUNT(Akun!D69,Akun!D75)=2',
        56: 'COUNT(D54:D55)=2', 59: 'ISNUMBER(Akun!H39)', 60: 'ISNUMBER(Akun!I39)',
        61: 'COUNT(D56:D60)=5', 62: 'ISNUMBER(Akun!K77)',
    }
    for row, condition in checks.items():
        _formula_blank(target[f'E{row}'], condition)
        _formula_blank(target[f'F{row}'], f'COUNT(D{row}:E{row})=2')


def _review_badan_calculations(target):
    _review_badan_account_links(target)
    checks = {
        'D12': 'COUNT(D10:D11)=2',
        'D17': 'AND(COUNT(D12:D16)=5,COUNT(Akun!D77:F77,Akun!H77:I77)=5)',
        'D18': 'COUNT(D17,D61:D62)=3',
        'D19': 'ISNUMBER(D98)',
        'E19': 'ISNUMBER(D63)',
    }
    for address, condition in checks.items():
        _formula_blank(target[address], condition)
    for row in (*range(38, 41), 42, *range(92, 96), 98, 99):
        _formula_blank(target[f'D{row}'], 'ISNUMBER(D18)')
    for row in (*range(38, 41), 42, 44):
        _formula_blank(target[f'E{row}'], 'ISNUMBER(D18)')
    for row in (*range(6, 20), 24):
        _formula_blank(target[f'F{row}'], f'COUNT(D{row}:E{row})=2')


def populate_badan(output, annual, year, review):
    target = output['Badan']
    row_shift = 44 if review else 0
    induk = _bound_induk(annual, 'PPh Badan')
    credit, asset, debt = (_form(annual, name) for name in ('L3', 'L9', 'L11-B'))
    credits, base = _credits(credit)
    _account_values(output['Akun'], _form(annual, 'L1-D'), 38 if review else 0)
    entertainment = list(_entertainment(_form(annual, 'L11-A')))
    _detail_tables(output, credits, list(_assets(asset)), entertainment, review)
    write_table(output['Afiliasi'], _AFFILIATES, list(_affiliates(_form(annual, 'L10-A'))))
    _modal(output['Modal'], _form(annual, 'L2'), debt, _form(annual, 'L11-C'), year)
    _final_and_losses(target, annual, year, row_shift)
    if review:
        _review_badan_inputs(target)
        _review_account_formulas(output['Akun'])
        _review_badan_calculations(target)
    for row, source in {17: 17, 18: 18, 19: 19, 20: 21, 21: 22, 22: 23, 23: 24, 24: 26, 26: 14}.items():
        _put(target[f'D{row + row_shift}'], _value(induk, f'B{source}'))
    cost_rows = _matching_rows(debt, 'Biaya Pinjaman Yang Tidak Dapat Diperhitungkan', 'E')
    finance_cost = _value(debt, f'E{cost_rows[0] + 2}') if len(cost_rows) == 1 else None
    advance = _form(annual, 'L6')
    for (column, row), value in {
            ('D', 27): base, ('D', 28): _label_value(asset, 'JUMLAH PENYUSUTAN FISKAL', 'H'),
            ('D', 29): _label_value(asset, 'JUMLAH PENYUSUTAN KOMERSIAL', 'H'),
            ('D', 32): finance_cost, ('C', 44): _value(advance, 'B3'), ('C', 45): _value(advance, 'B8'),
    }.items():
        _put(target[f'{column}{row + row_shift}'], value)
    if annual is None:
        sheets = (target, output['Modal'], output['Akun']) if review else (target, output['Modal'])
        for sheet in sheets:
            for row in sheet.iter_rows():
                for cell in row:
                    _formula_blank(cell, 'ISNUMBER(Sumber!$C$40)')
