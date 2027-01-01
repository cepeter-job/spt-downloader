"""Mappings for the inspected KKP Gabungan layout and exported SPT forms."""

from datetime import date, datetime
import re

from openpyxl.utils.cell import range_boundaries

from coretax_template_cells import _write as _write_literal

SHEETS = (
    'Induk', 'Badan', 'Akun', 'Kredit', 'Aset', 'Modal', 'Afiliasi', 'Jamuan',
    'PPh 21', 'BP 21', 'PPh 23', 'BP 23', 'PPh 4(2)', 'BP 4(2)', 'PPh 26',
    'BP 26', 'PPN', 'Faktur', 'Sumber',
)
_REVIEW_SHEETS = (*SHEETS[:3], 'Kredit Pajak', *SHEETS[4:])
_WP_SECTIONS = {
    'Badan': 'B47', 'Akun': 'B41', 'PPh 21': 'B29', 'PPh 23': 'B12',
    'PPh 4(2)': 'B12', 'PPh 26': 'B12', 'PPN': 'B59',
}
SOURCE_HEADERS = ('Jenis SPT', 'Dari', 'Sampai', 'Status SPT', 'Pembetulan', 'Berkas', 'Lembar')
BP21_HEADERS = ('Masa', 'Lamp.', 'No. bukti', 'Tanggal', 'Kode objek', 'Bruto', 'Tarif', 'PPh',
                'Nama', 'NIK atau NPWP', 'Status bukti', 'KAP-KJS', 'NITKU', 'Fasilitas', 'Negara', 'Baris')
UNIFICATION_HEADERS = ('Masa', 'Jenis pajak', 'Kode objek', 'No. bukti', 'Tanggal', 'DPP', 'Tarif',
                       'PPh', 'Penerima', 'NIK atau NPWP', 'Status bukti', 'KAP-KJS', 'NITKU',
                       'Fasilitas', 'Negara', 'Objek pajak', 'Baris')
INVOICE_HEADERS = ('Masa', 'Lamp.', 'No. dokumen', 'Tanggal', 'Harga / DPP', 'DPP nilai lain', 'PPN',
                   'PPnBM', 'Lawan transaksi', 'NPWP atau ID', 'No. referensi', 'Keterangan B-1', 'Baris')

_ARTICLES = {
    'Pasal 23': ('23', 21),
    'Pasal 4 Ayat 2': ('4(2)', 10),
    'Pasal 26': ('26', 23),
}
_INDUK_LAYOUTS = {
    'PPh Badan': ('Induk', {
        'A6': '1. NPWP',
        'A7': '2. Nama',
        'A17': 'Penghasilan Neto Fiskal sebelum Fasilitas Pajak',
        'A26': 'PPh yang Kurang/Lebih Bayar',
    }),
    'PPh Pasal 21/26': ('Induk', {
        'B12': 'PPH PASAL 21 YANG DIPOTONG',
        'B26': 'PAJAK PENGHASILAN PASAL 26 YANG DIPOTONG',
    }),
    'PPh Unifikasi': ('INDUK', {
        'A25': 'TOTAL OF INCOME TAX', 'B14': 'Pasal 15', 'B17': 'Pasal 22',
        **{f'B{row}': article for article, (_, row) in _ARTICLES.items()},
    }),
    'PPN': ('INDUK', {
        'B22': 'Jumlah seluruh penyerahan barang dan jasa (I.A + I.B)',
        'B43': 'PPN kurang atau (lebih) bayar (III.A - III.B - III.C - III.D)',
    }),
}

_INDUK_EXPORT_LAYOUT = {
    'PPh Badan': ('Induk', {
        'A6': '1. NPWP',
        'A7': '2. Nama',
        'A16': 'PENGHITUNGAN PPh',
        'A17': 'Penghasilan Neto Fiskal sebelum Fasilitas Pajak',
        'A21': 'PENGURANG PPh TERUTANG ',
        'A26': 'PPh KURANG/LEBIH BAYAR ',
        'A27': 'PPh yang Kurang/Lebih Bayar',
    }),
}

_INDUK_VALUE_ROWS = {
    'PPh Badan': {
        'legacy': {17: 17, 18: 18, 19: 19, 20: 21, 21: 22, 22: 23, 23: 24, 24: 26, 26: 14},
        'export': {17: 17, 18: 18, 19: 20, 20: 22, 21: 23, 22: 24, 23: 25, 24: 27, 26: 14},
    },
}

# Target KKP row -> accepted source captions for the mapped amount. Compacted
# exports can align the sparse legacy anchors while shifting another row into
# a mapped slot, so check each present source label before binding the layout.
_INDUK_SOURCE_LABELS = {
    'PPh Badan': {
        17: ('Penghasilan Neto Fiskal sebelum Fasilitas Pajak',),
        18: ('Penghasilan Neto Fiskal Setelah Fasilitas Pajak',),
        19: ('PPh Terutang',),
        20: ('Apakah terdapat kredit pajak yang dibayarkan di luar negeri dan/atau dipotong/pungut oleh pihak lain?',),
        21: ('Angsuran PPh Pasal 25',),
        22: ('Surat Tagihan Pajak PPh Pasal 25 (hanya pokok pajak)',),
        23: ('Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan?',),
        24: ('PPh yang Kurang/Lebih Bayar',),
        26: ('Apakah Wajib Pajak menerima atau memperoleh penghasilan yang dikenakan PPh yang bersifat final?',
             'Bunga tabungan atau deposito', 'Bunga tabungan'),
    },
}


def _put(cell, value):
    if cell.data_type == 'f':
        raise ValueError('KKP data slot overlaps a template formula')
    if value is None:
        cell.value = None
    else:
        number_format = cell.number_format
        _write_literal(cell.parent, cell.row, cell.column, value)
        if cell.number_format != number_format:
            cell.number_format = number_format


def write_table(sheet, headers, values, *, examiner=None):
    """Fill the existing styled table slots, keeping its range and formulas fixed."""
    tables = list(sheet.tables.values())
    if len(tables) != 1:
        raise ValueError('A KKP input table is missing or ambiguous')
    table = tables[0]
    left, top, right, bottom = range_boundaries(table.ref)
    actual = tuple(sheet.cell(top, column).value for column in range(left, right + 1))
    width = len(headers) - (examiner is not None)
    if actual != headers or len(values) > bottom - top or any(len(row) != width for row in values):
        raise ValueError('Unsupported KKP table layout or row capacity exceeded')
    for row in range(top + 1, bottom + 1):
        entry = values[row - top - 1] if row - top <= len(values) else (None,) * width
        if examiner is not None:
            _examiner_amount(sheet.cell(row, left + examiner), entry[examiner - 1])
            entry = (*entry[:examiner], None, *entry[examiner:])
        for column, value in enumerate(entry, left):
            if column - left != examiner:
                _put(sheet.cell(row, column), value)


def _examiner_amount(cell, source_value):
    if cell.data_type != 'f':
        raise ValueError('KKP examiner table has a missing formula')
    if source_value is None:
        source = cell.offset(column=-1).coordinate
        _formula_blank(cell, f'ISNUMBER({source})')


def _value(sheet, address):
    if sheet is not None:
        cell = sheet[address]
        if cell.data_type not in ('f', 'e') and cell.value != '':
            return cell.value
    return None


def _form(book, name):
    return book[name] if book is not None and name in book else None


def _induk_label_text(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = re.sub(r'^[0-9]+(?:\.[a-z])?\.\s*', '', value.strip())
    text = text.removesuffix(' / Tidak / Ya').strip()
    return text.removesuffix('*').rstrip()


def _induk_labels_match(sheet, family, layout, value_rows):
    expected = _INDUK_SOURCE_LABELS.get(family, {})
    allow_blank = layout == 'legacy'
    for target, source in value_rows.items():
        labels = expected.get(target)
        if labels is None:
            continue
        cell = sheet[f'A{source}']
        if cell.data_type in ('f', 'e'):
            return False
        raw = _value(sheet, f'A{source}')
        if raw is None:
            if not allow_blank:
                return False
            continue
        if _induk_label_text(raw) not in labels:
            return False
    return True


def _bound_induk_layout(book, family):
    layouts = [('legacy', _INDUK_LAYOUTS[family])]
    if family in _INDUK_EXPORT_LAYOUT:
        layouts.append(('export', _INDUK_EXPORT_LAYOUT[family]))
    for layout, (name, anchors) in layouts:
        sheet = _form(book, name)
        if sheet is not None and all(
                _value(sheet, cell) == label for cell, label in anchors.items()):
            value_rows = _INDUK_VALUE_ROWS.get(family, {}).get(layout, {})
            if not _induk_labels_match(sheet, family, layout, value_rows):
                continue
            return sheet, value_rows
    return None, None


def _bound_induk(book, family):
    return _bound_induk_layout(book, family)[0]


def _get(sheet, row, columns):
    return tuple(_value(sheet, f'{column}{row}') for column in columns if column != ' ')


def source_layout_matches(book, family, npwp):
    """Check required layouts before a return can count as a source."""
    induk = _bound_induk(book, family)
    if induk is None:
        return False
    if family != 'PPh Badan':
        return True
    accounts = _form(book, 'L1-D')
    return _value(induk, 'B6') == npwp and (
        accounts is None or _get(accounts, 1, 'ABC') == ('KODE AKUN', 'NAMA AKUN', 'NILAI KOMERSIAL'))


def _id(value):
    return str(value) if type(value) is int else value


def _date(value, pattern='%d-%m-%Y'):
    if isinstance(value, str):
        try:
            parsed = datetime.strptime(value, pattern)
        except ValueError:
            return value
        if parsed.strftime(pattern) == value:
            return parsed.date()
    return value


def _numbered(value):
    return type(value) is int and value > 0 or isinstance(value, str) and bool(
        re.fullmatch(r'[0-9]+\.?', value))


def _blocks(sheet, header_column, header, *, key='A', test=_numbered):
    """Admit consecutive detail rows under the observed column header(s)."""
    if sheet is None:
        return
    active = False
    for row in range(1, sheet.max_row + 1):
        if _value(sheet, f'{header_column}{row}') == header:
            active = True
        elif active and test(_value(sheet, f'{key}{row}')):
            yield row
        else:
            active = False


def _formula_blank(cell, condition):
    if cell.data_type == 'f':
        cell.value = f'=IF({condition},{cell.value[1:]},"")'


def _project_pph21(book, sheet, month, column, row_shift):
    induk = _bound_induk(book, 'PPh Pasal 21/26')
    for row, source in {15: 12, 16: 26, 20: 13, 21: 14, 22: 15, 23: 16, 24: 17}.items():
        _put(sheet.cell(row + row_shift, column), _value(induk, f'D{source}'))
    for lamp in ('L-IA', 'L-IB', 'L-II', 'L-III'):
        detail = _form(book, lamp)
        for row in _blocks(detail, 'D', 'NOMOR BUKTI POTONG'):
            doc, day, code, gross = _get(detail, row, 'DEFG')
            if lamp == 'L-IA':
                rate, tax, facility, country, subunit, account, status = _get(detail, row, 'HIJKLMN')
            else:
                tax, facility, country, subunit, account, status = _get(detail, row, 'HIJKLM')
                rate = None
            identity, name = _get(detail, row, 'BC')
            yield (month, lamp, _id(doc), _date(day), code, gross, rate, tax, name, _id(identity),
                   status, account, _id(subunit), facility, country, row)


_MONTHLY = (
    ('PPh Pasal 21/26', ('PPh 21',), 3, 3),
    ('PPh Unifikasi', ('PPh 23', 'PPh 4(2)', 'PPh 26'), 4, 15),
    ('PPN', ('PPN',), 4, 27),
)


def _project_unification(book, output, month, column, detail_rows, input_row):
    induk = _bound_induk(book, 'PPh Unifikasi')
    control = output['Sumber']
    for index, source in enumerate((14, 17, 25), 3):
        _put(control.cell(40 + column, index), _value(induk, f'F{source}'))
    for suffix, source in _ARTICLES.values():
        _put(output[f'PPh {suffix}'].cell(input_row, column), _value(induk, f'F{source}'))
    detail = _form(book, 'DAFTAR-I')
    for row in _blocks(detail, 'D', 'NOMOR BUKTI POTONG', key='D', test=bool):
        identity, name, doc, day, article, code, caption, basis, rate, tax = _get(detail, row, 'BCDEFGHIJK')
        if article not in _ARTICLES:
            continue
        facility, country, subunit, account, status = _get(detail, row, 'LMNOP')
        suffix, _ = _ARTICLES[article]
        detail_rows[suffix].append((month, article, code, _id(doc), _date(day), basis, rate, tax,
                                    name, _id(identity), status, account, _id(subunit), facility,
                                    country, caption, row))


_PPN_ROWS = {
    6: 'E22', 7: 'E26', 8: 'E27', 9: 'E33', 10: 'E35', 12: 'E39', 13: 'G26',
    14: 'G27', 16: 'G33', 17: 'G30', 18: 'G31', 19: 'E41', 20: 'E40', 21: 'E43',
    22: 'E44', 23: 'E45', 24: 'D46', 25: 'G15', 26: 'G16', 28: 'E42',
}


def _project_ppn(record, sheet, month, column, row_shift=0):
    book = record.workbook if record else None
    induk = _bound_induk(book, 'PPN')
    for row, source in _PPN_ROWS.items():
        value = _value(induk, source)
        if row in (22, 23) and record and not record.rank[0]:
            value = None
        _put(sheet.cell(row + row_shift, column), value)
    facilities = (_value(induk, 'G17'), _value(induk, 'G18'))
    _put(sheet.cell(27 + row_shift, column),
         sum(facilities) if all(type(value) in (int, float) for value in facilities) else None)
    yield from _invoices(book, month)


def _invoices(book, month):
    for lamp in ('A-2', 'B-1', 'B-2', 'B-3'):
        detail = _form(book, lamp)
        header = ('Dokumen Tertentu - Nomor' if lamp == 'B-1'
                  else 'Faktur Pajak/Dokumen Tertentu/Nota Retur/Nota Pembatalan - Nomor')
        for row in _blocks(detail, 'D', header):
            name, identity, doc, day, gross = _get(detail, row, 'BCDEF')
            if lamp == 'B-1':
                tax, luxury, note = _get(detail, row, 'GHI')
                alternate, reference = None, None
            else:
                alternate, tax, luxury, reference = _get(detail, row, 'GHIJ')
                note = None
            yield (month, lamp, _id(doc), _date(day), gross, alternate, tax, luxury, name,
                   _id(identity), _id(reference), note, row)


_WP_MONTH_HEADERS = {'PPh Pasal 21/26': 30, 'PPh Unifikasi': 13, 'PPN': 60}


def _month_headers(output, sources, period, column, review):
    # Keep the calculation, but suppress zero results for a missing return.
    for family, titles, header, offset in _MONTHLY:
        for title in titles:
            sheet = output[title]
            first_header = 4 if review else header
            _put(sheet.cell(first_header, column), period)
            if review:
                _put(sheet.cell(_WP_MONTH_HEADERS[family], column), period)
            if (family, period.month) not in sources:
                for row in range(first_header + 1, sheet.max_row + 1):
                    _formula_blank(sheet.cell(row, column), f'ISNUMBER(Sumber!C{period.month + offset})')
            last = offset + 12
            if period.month == 12 and not any((family, month) in sources for month in range(1, 13)):
                for row in range(first_header + 1, sheet.max_row + 1):
                    _formula_blank(sheet.cell(row, 16), f'COUNT(Sumber!C{offset + 1}:C{last})')


def _source_book(sources, family, month):
    record = sources.get((family, month))
    return record.workbook if record else None


def _monthly(output, sources, year, review):
    bp21, invoices = [], []
    unification = {suffix: [] for suffix, _ in _ARTICLES.values()}
    for month in range(1, 13):
        period, column = date(year, month, 1), month + 3
        _month_headers(output, sources, period, column, review)
        pph21 = _source_book(sources, 'PPh Pasal 21/26', month)
        unifikasi = _source_book(sources, 'PPh Unifikasi', month)
        ppn = sources.get(('PPN', month))
        bp21.extend(_project_pph21(pph21, output['PPh 21'], period, column, 27 if review else 0))
        _project_unification(unifikasi, output, period, column, unification, 17 if review else 8)
        invoices.extend(_project_ppn(ppn, output['PPN'], period, column, 56 if review else 0))
        if unifikasi is None:
            for target in (2, 6, 7, 8):
                _formula_blank(output['Sumber'].cell(month + 43, target), f'ISNUMBER(C{month + 15})')
            if review:
                for target in range(2, 9):
                    _formula_blank(output['Sumber'].cell(month + 60, target), f'ISNUMBER(C{month + 15})')
    _blank_missing_totals(output, sources, review)
    write_table(output['BP 21'], BP21_HEADERS, bp21)
    for suffix, values in unification.items():
        write_table(output[f'BP {suffix}'], UNIFICATION_HEADERS, values)
    write_table(output['Faktur'], INVOICE_HEADERS, invoices)


def _blank_missing_totals(output, sources, review):
    unification = output['Sumber']
    for column in 'CDE':
        if all(type(unification[f'{column}{row}'].value) not in (int, float) for row in range(44, 56)):
            _formula_blank(unification[f'{column}56'], f'COUNT({column}44:{column}55)')
    if not any(('PPh Unifikasi', month) in sources for month in range(1, 13)):
        for column in 'FG':
            _formula_blank(unification[f'{column}56'], f'COUNT({column}44:{column}55)')
        if review:
            for column in 'CDEFGH':
                _formula_blank(unification[f'{column}73'], 'COUNT(C16:C27)')
    ppn = output['PPN']
    if review:
        for row in (21, 77):
            _formula_blank(ppn[f'P{row}'], 'ISNUMBER(O77)')
    elif ppn['O21'].value is None and any(('PPN', month) in sources for month in range(1, 13)):
        _formula_blank(ppn['P21'], 'ISNUMBER(O21)')


def _source_entry(record, label, year, month):
    if record is None:
        return (None,) * len(SOURCE_HEADERS)
    digits = record.rank[1]
    amendment = (int(digits) if len(digits) <= 9 else digits) if digits else 0
    return (label, date(year, month or 1, 1), date(year, month or 12, 1),
            'Pembetulan' if digits else record.meta['Model SPT'], amendment,
            record.relative_path.name, len(record.workbook.sheetnames))


def _source_table(output, sources, year):
    sheet = output['Sumber']
    if len(sheet.tables) != 1 or next(iter(sheet.tables.values())).ref != 'B3:H40':
        raise ValueError('Unsupported KKP source table range')
    values = []
    for family, label in (('PPh Pasal 21/26', 'PPh 21/26'), ('PPh Unifikasi', 'Unifikasi'), ('PPN', 'PPN')):
        values.extend(_source_entry(sources.get((family, month)), label, year, month) for month in range(1, 13))
    values.append(_source_entry(sources.get(('PPh Badan', 0)), 'Badan', year, 0))
    write_table(sheet, SOURCE_HEADERS, values)


def _induk_formulas(induk, sources):
    for rows, family, marker in (
            (range(9, 15), 'PPh Badan', '$C$40'), (range(16, 19), 'PPh Pasal 21/26', '$C$4:$C$15'),
             (range(19, 28), 'PPh Unifikasi', '$C$16:$C$27'), (range(29, 32), 'PPN', '$C$28:$C$39'),
            ((38, 39), 'PPh Badan', '$C$40')):
        if not any(key[0] == family for key in sources):
            for row in rows:
                for column in ('E', 'F', 'G'):
                    _formula_blank(induk[f'{column}{row}'], f'COUNT(Sumber!{marker})')
    _formula_blank(induk['E32'], 'ISNUMBER(PPN!P21)')
    _formula_blank(induk['G32'], 'ISNUMBER(E32)')
    _induk_comparisons(induk, sources)


def _induk_comparisons(induk, sources):
    if ('PPh Badan', 0) not in sources:
        _formula_blank(induk['E35'], 'ISNUMBER(Sumber!C40)')
    if not any(key[0] == 'PPN' for key in sources):
        _formula_blank(induk['F35'], 'COUNT(Sumber!$C$28:$C$39)')
        for row in (36, 37):
            for column in ('E', 'F', 'G'):
                _formula_blank(induk[f'{column}{row}'], 'COUNT(Sumber!$C$28:$C$39)')
    _formula_blank(induk['G35'], 'COUNT(E35:F35)=2')


def _review_induk_formulas(induk, sources):
    groups = (
        (range(16, 21), 'PPh Pasal 21/26', '$C$4:$C$15'),
        ((*range(22, 26), *range(27, 31), *range(32, 36)), 'PPh Unifikasi', '$C$16:$C$27'),
        ((*range(37, 40), 44, 45), 'PPN', '$C$28:$C$39'),
        ((46, 47), 'PPh Badan', '$C$40'),
    )
    for rows, family, marker in groups:
        if not any(key[0] == family for key in sources):
            for row in rows:
                for column in 'EFG':
                    _formula_blank(induk[f'{column}{row}'], f'COUNT(Sumber!{marker})')
    _review_induk_badan(induk)
    for column, source in (('E', 'P77'), ('F', 'P21')):
        _formula_blank(induk[f'{column}40'], f'ISNUMBER(PPN!{source})')
    _formula_blank(induk['G40'], 'COUNT(E40:F40)=2')
    for column, condition in (('E', 'COUNT(E9:F9)'), ('F', 'ISNUMBER(F37)'),
                              ('G', 'COUNT(E43:F43)=2')):
        _formula_blank(induk[f'{column}43'], condition)


def _review_induk_badan(induk):
    for row, wp, examiner in (
            (9, 50, 6), (10, 56, 12), (11, 61, 17), (12, 63, 19), (13, 64, 20), (14, 68, 24)):
        for column, source in (('E', wp), ('F', examiner)):
            _formula_blank(induk[f'{column}{row}'], f'ISNUMBER(Badan!D{source})')
        _formula_blank(induk[f'G{row}'], f'COUNT(E{row}:F{row})=2')


def populate(output, sources, npwp, year):
    names = tuple(output.sheetnames)
    if names not in (SHEETS, _REVIEW_SHEETS) or any(sheet.sheet_state != 'visible' for sheet in output):
        raise ValueError('Unsupported KKP Gabungan worksheet layout')
    if output['Induk']['B4'].value != 'Nama' or output['Induk']['D4'].value != 'NPWP':
        raise ValueError('Unsupported KKP Gabungan identity layout')
    from spt_desktop.sedotan_kkp_badan import populate_badan

    review = names == _REVIEW_SHEETS
    if review and any(output[sheet][address].value != 'Menurut Wajib Pajak'
                      for sheet, address in _WP_SECTIONS.items()):
        raise ValueError('Unsupported KKP Wajib Pajak section layout')
    badan = _source_book(sources, 'PPh Badan', 0)
    induk = output['Induk']
    annual_identity = _bound_induk(badan, 'PPh Badan')
    _put(induk['C4'], _value(annual_identity, 'B7'))
    _put(induk['E4'], npwp if sources else None)
    _put(induk['C5'], f'Januari s.d. Desember {year}')
    _put(induk['B1'], f'Kertas kerja pemeriksaan gabungan {year} (Rp)')
    _put(output['Badan']['B1'], f'PPh Badan tahun pajak {year} (Rp)')
    _put(output['Sumber']['B1'], f'Daftar SPT tahun {year}')
    _put(output['Sumber']['B57'], 'Rincian BP hanya mencakup PPh 23, 4(2), dan 26.')
    if not review:
        _put(output['PPN']['B55'], 'G15–G18 dan D46 diisi jika tersedia. E44/E45 hanya untuk pembetulan.')
    _source_table(output, sources, year)
    populate_badan(output, badan, year, review)
    _monthly(output, sources, year, review)
    (_review_induk_formulas if review else _induk_formulas)(induk, sources)
