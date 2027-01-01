"""Approved corporate layout; ambiguous source blocks remain visible evidence."""
from coretax_contract_literals import (
    BALANCE_SHEET_SECTION,
    INDUK_ACCOUNTING_METHOD_FIELD,
    INDUK_V10_FIELD_CAPTIONS,
    PPH_UNDER_OVERPAYMENT_SECTION,
    TAX_YEAR_OR_PART_LABEL,
)
from copy import copy
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import math
import re

from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Border, Color, Side

from coretax_template_cells import (load_template_workbook, _write, _grow,
                                    _raw_evidence, _unmapped_identities,
                                    _compact_layout as _shared_compact_layout,
                                    _write_amount as _shared_write_amount)

FORMS = ['L1-D', 'L2', 'L3', 'L4', 'L6', 'L7', 'L9', 'L10-A', 'L10-C',
         'L11-A', 'L11-B', 'L11-C']
ACCOUNTING = '_-[$Rp-421]* #,##0_-;\\-[$Rp-421]* #,##0_-;_-[$Rp-421]* "-"??_-;_-@_-'
ACCOUNTING_LITERAL = '_-"Rp"* #,##0_-;\\-"Rp"* #,##0_-;_-"Rp"* "-"??_-;_-@_-'
ACCOUNTING_WHOLE = ACCOUNTING_LITERAL
# Header and reserved body boundaries in the approved, sanitized reference.
BLOCKS = {
    'l1-d': [(5, 6, 39), (42, 43, 68), (71, 72, 100)],
    'l2': [(2, 3, 8), (12, 13, 21)],
    'l3': [(2, 3, 3), (7, 8, 4661)],
    'l4': [(2, 3, 3), (8, 9, 9)],
    'l6': [], 'l7': [(2, 3, 12)],
    'l9': [(4, 5, 187), (192, 193, 193), (198, 199, 199),
           (204, 205, 205), (210, 211, 211), (216, 217, 217),
           (222, 223, 223), (231, 232, 232), (237, 238, 238),
           (243, 244, 244), (249, 250, 250), (255, 256, 256)],
    'l10-a': [(2, 3, 33)], 'l10-c': [(2, 3, 3)],
    'l11-a': [(3, 4, 4), (7, 8, 292), (296, 297, 297),
              (300, 301, 301), (304, 305, 305)],
    'l11-b': [(11, 12, 12), (17, 18, 22), (30, 31, 31)],
    'l11-c': [(2, 3, 3)],
}


def template_workbook(reserved_titles):
    reserved_titles = list(reserved_titles)
    resource = Path(__file__).resolve().parent / 'resources/corporate_format.xlsx'
    workbook, templates = load_template_workbook(resource, FORMS, reserved_titles)
    reserved = {title.casefold() for title in [*reserved_titles, *workbook.sheetnames]}
    for form in ('induk', 'l8'):
        counter = 0
        while f'_reference_{counter}'.casefold() in reserved:
            counter += 1
        sheet = workbook.create_sheet(f'_reference_{counter}')
        reserved.add(sheet.title.casefold())
        templates[form] = sheet
    return workbook, templates


def _present(value):
    return value is not None and bool(str(value).strip())


def _reviewed_omissions(form, fields, source_tables):
    """Annotate the reviewed display exceptions, never resolve their binding."""
    headers = {
        'l2': ('TaxPeriodYear', TAX_YEAR_OR_PART_LABEL, 'Nomor Identitas WP'),
        'l3': ('TaxPeriodYear', 'TAHUN PAJAK', 'Nomor Identitas WP'),
        'l6': ('TaxPeriodYear', 'TAHUN PAJAK', 'Nomor Identitas WP'),
        'l8': ('TaxPeriodYear', 'TAHUN PAJAK', 'NPWP'),
        'l9': ('PeriodYear', 'TAHUN PAJAK', 'NPWP'),
        'l10-a': ('PeriodYear', 'Tahun Pajak', 'Nomor Identitas WP'),
        'l11-c': ('TaxPeriodYear', TAX_YEAR_OR_PART_LABEL, 'Nomor Identitas WP'),
    }
    unnamed = {
        'l2': {'A. DAFTAR PEMEGANG SAHAM/PEMILIK MODAL DAN JUMLAH DIVIDEN/PEMBAGIAN LABA YANG DIBAGIKAN SERTA DAFTAR SUSUNAN PENGURUS DAN KOMISARIS',
               'B. DAFTAR PENYERTAAN MODAL, UTANG, DAN/ATAU PIUTANG PADA PERUSAHAAN AFILIASI'},
        'l3': {'A. PENGHASILAN DARI LUAR NEGERI', 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN'},
        'l9': {'KELOMPOK 1', 'KELOMPOK 2', 'KELOMPOK 3', 'KELOMPOK 4',
               'KELOMPOK LAINNYA', 'PERMANEN', 'TIDAK PERMANEN'},
        'l10-a': {'Daftar Transaksi Yang Dipengaruhi Hubungan Istimewa'},
    }
    signatures = set()
    if form in headers:
        year, caption, tin_caption = headers[form]
        signatures.update({('HEADER', year, caption), ('HEADER', 'CollectorTin', tin_caption)})
    signatures.update((group, '', 'Unnamed field') for group in unnamed.get(form, ()))
    reviewed_fields = sum((f.get('group'), f.get('field', ''), f.get('label')) in signatures for f in fields)
    reviewed_tables = sum(
        form == 'l3' and t.get('name') == 'Tabel 2'
        and t.get('group') == 'A. PENGHASILAN DARI LUAR NEGERI'
        and t.get('complete') is True and t.get('headers') == [] and t.get('rows') == []
        and type(t.get('body_row_count')) is int and t['body_row_count'] == 0
        and t.get('footer', []) == [] and t.get('source_total') in (None, 0)
        for t in source_tables)
    return ({'reviewed_redundant_fields': reviewed_fields, 'reviewed_redundant_tables': reviewed_tables}
            if reviewed_fields or reviewed_tables else {})


def _retained_evidence(form, unresolved, source_tables):
    root = {'induk': '/MainFormData', 'l11-b': '/L11BFormData'}.get(form)
    if root is None:
        return {}
    matches = [table for table in source_tables if table.get('name') == root]
    if len(matches) != 1:
        return {}
    table = matches[0]
    rows = table.get('rows')
    pending = [t for t in unresolved if t.get('name') == root]
    if (table.get('complete') is not True or table.get('headers') != ['JSON path', 'JSON type', 'Source value']
            or not isinstance(rows, list) or not rows
            or table.get('footer') or table.get('footer_spans') or len(pending) != 1
            or {k: v for k, v in pending[0].items() if k != 'complete'}
               != {k: v for k, v in table.items() if k != 'complete'}):
        return {}
    paths = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            return {}
        path, kind, value = row
        if (not isinstance(path, str) or not (path == root or path.startswith(root + '/'))
                or path in paths or kind not in ('number', 'string', 'boolean', 'null', 'array', 'object')):
            return {}
        if (kind in ('number', 'string') and type(value) is not str
                or kind == 'number' and not re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?', value)
                or kind == 'boolean' and type(value) is not bool
                or kind == 'null' and value is not None
                or kind == 'array' and value != '[]' or kind == 'object' and value != '{}'):
            return {}
        paths.add(path)
    # This count is a subset of unresolved tables/rows, not a certification
    # that every raw leaf is redundant or has a proved display interpretation.
    return {'retained_evidence_tables': 1, 'retained_evidence_rows': len(rows)}


def _clean_report(fields, tables, *, form=None, source_tables=(), **derived):
    unresolved = [table for table in tables if table.get('rows') or not table.get('complete', True)]
    retained = _retained_evidence(form, unresolved, source_tables)
    # The existing totals/COMPLETE contract remain conservative. Separately
    # show which pending rows are custody-only candidates; no blanket waiver.
    other = ({'other_unmapped_tables': len(unresolved) - retained['retained_evidence_tables'],
              'other_unmapped_rows': sum(len(t.get('rows', [])) for t in unresolved)
                                     - retained['retained_evidence_rows']} if retained else {})
    return {'complete': not fields and not unresolved and derived.get('derived_complete', True),
            'unmapped_fields': len(fields), 'unmapped_tables': len(unresolved),
            'unmapped_rows': sum(len(table.get('rows', [])) for table in unresolved),
            **_unmapped_identities(fields, unresolved),
            **_reviewed_omissions(form, fields, source_tables),
            **retained, **other, **derived}


# Approved clean Induk captions. Match the observed owner, field and caption
# together; an ordinal, repeated value or JSON alias is never binding evidence.
_INDUK_IDENTITY = [
    ('HEADER', 'TaxYear', TAX_YEAR_OR_PART_LABEL),
    ('HEADER', 'Status', 'Status'),
    ('HEADER', 'AccountingPeriodStart', 'Periode Pembukuan'),
    ('HEADER', 'AccountingPeriodEnd', 'Periode Pembukuan'),
    ('A. IDENTITAS WAJIB PAJAK', 'Tin', '1. NPWP'),
    ('A. IDENTITAS WAJIB PAJAK', 'Name', '2. Nama'),
    ('B. INFORMASI LAPORAN KEUANGAN', 'TinAccountant', '2.b. NPWP Kantor Akuntan Publik'),
    ('B. INFORMASI LAPORAN KEUANGAN', 'NameAccountant', '2.c. Nama Kantor Akuntan Publik'),
    ('A. IDENTITAS WAJIB PAJAK', 'EmailAddress', '3. Alamat Email'),
    ('A. IDENTITAS WAJIB PAJAK', 'PhoneNumber', '4. Nomor Telepon'),
]
_INDUK_INCOME_GROUP = ('C. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN '
                      'YANG TIDAK TERMASUK OBJEK PAJAK')
_INDUK_INCOME = [
    (_INDUK_INCOME_GROUP, '', '2. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang dikenakan PPh yang bersifat final? * / Tidak / Ya'),
    (_INDUK_INCOME_GROUP, '', '3. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang tidak termasuk objek pajak? * / Tidak / Ya'),
]
_INDUK_CALCULATIONS = [
    ('D. PENGHITUNGAN PPh', '', '4. Penghasilan Neto Fiskal sebelum Fasilitas Pajak'),
    ('D. PENGHITUNGAN PPh', '', '7. Penghasilan Neto Fiskal Setelah Fasilitas Pajak'),
    ('D. PENGHITUNGAN PPh', '', '9. Penghasilan Kena Pajak'),
    ('D. PENGHITUNGAN PPh', '', '12. PPh Terutang'),
    ('E. PENGURANG PPh TERUTANG', '', '13. Apakah terdapat kredit pajak yang dibayarkan di luar negeri dan/atau dipotong/pungut oleh pihak lain? / Tidak / Ya'),
    ('E. PENGURANG PPh TERUTANG', '', '14. Angsuran PPh Pasal 25'),
    ('E. PENGURANG PPh TERUTANG', '', '15. Surat Tagihan Pajak PPh Pasal 25 (hanya pokok pajak)'),
    ('E. PENGURANG PPh TERUTANG', '', '16. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan? * / Tidak / Ya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, '', '17.a. PPh yang Kurang/Lebih Bayar'),
    (PPH_UNDER_OVERPAYMENT_SECTION, '', '17.b. Apakah terdapat Surat Keputusan Persetujuan Pengangsuran atau Penundaan Pembayaran Pajak? / Tidak / Ya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, '', '17.c. PPh yang masih harus dibayar atau lebih dibayar'),
    (PPH_UNDER_OVERPAYMENT_SECTION, '', 'Ganti SPT sebelumnya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, '', '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan / Ganti SPT sebelumnya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, '', '18.b. PPh yang kurang atau lebih bayar karena pembetulan'),
    ('D. PENGHITUNGAN PPh', 'TaxRate', '11. Tarif Pajak *'),
]
_INDUK_V10_CAPTION_ALIASES = {
    _INDUK_INCOME[0][2]: INDUK_V10_FIELD_CAPTIONS['TotalIncomeSubject'],
    _INDUK_INCOME[1][2]: INDUK_V10_FIELD_CAPTIONS['TotalIncomeExcluded'],
    _INDUK_CALCULATIONS[4][2]: INDUK_V10_FIELD_CAPTIONS['TotalIncomeTaxOverseas'],
    _INDUK_CALCULATIONS[7][2]: INDUK_V10_FIELD_CAPTIONS['TotalIncomeTaxDeduction'],
    _INDUK_CALCULATIONS[9][2]: INDUK_V10_FIELD_CAPTIONS['TotalApprovalInstallment'],
    _INDUK_CALCULATIONS[12][2]: INDUK_V10_FIELD_CAPTIONS['UnderpaymentIncomeInAmended'],
}
_L8_GROUP = ('PERHITUNGAN FASILITAS PENGURANGAN TARIF PPh BAGI WAJIB PAJAK BADAN '
             'DALAM NEGERI BERDASARKAN PASAL 31E AYAT (1) UNDANG-UNDANG PPh')
_L8_HEADERS = ['NO.', 'DESKRIPSI', 'AMOUNT (Rupiah)']


def _clean_page(sheet, widths):
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    sheet.page_setup.paperSize = '8'
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.fitToHeight = 0


def _thin_grid(sheet, first, last, width):
    side = Side(style='thin', color=Color(indexed=64))
    border = Border(left=side, right=side, top=side, bottom=side)
    for cells in sheet.iter_rows(min_row=first, max_row=last, min_col=1, max_col=width):
        for cell in cells:
            if not isinstance(cell, MergedCell):
                cell.border = border


def _induk_slot_variants(caption):
    alias = _INDUK_V10_CAPTION_ALIASES.get(caption)
    return (caption, alias or caption)


def _induk_slot_matches(fields, group, name, caption):
    variants = _induk_slot_variants(caption)
    return [(index, field) for index, field in enumerate(fields)
            if field.get('group') == group and field.get('field', '') == name
            and field.get('label') in variants]


def _induk_display_label(group, caption, strip_number):
    label = re.sub(r'^[0-9]+(?:\.[a-z])?\.\s+', '', caption) if strip_number else caption
    if group == _INDUK_INCOME_GROUP and caption in (_INDUK_INCOME[0][2], _INDUK_INCOME[1][2]):
        label = label.removesuffix(' * / Tidak / Ya')
        if caption == _INDUK_INCOME[1][2]:
            label = ' ' + label
    return label


def _induk_field_kind(strip_number, name, caption):
    if not strip_number:
        return 'identity'
    if name == 'TaxRate':
        return 'tariff'
    if caption == 'Ganti SPT sebelumnya':
        return 'choice'
    return 'money'


def _induk_caption_report(sections):
    for section in sections:
        if isinstance(section, dict) and isinstance(section.get('unprojected_captions'), list):
            return {'unprojected_captions': section['unprojected_captions']}
    return {}


def _induk_slot_dispositions(fields, used, section=None):
    """Approved worksheet slots only; not a census of every portal control.

    An exact consumed blank is bound but not populated. The source contract
    owns the meaning of a blank (e.g. absent replacement or Normal F18b).
    Missing identities are separate from captured-but-rejected values;
    optional identity slots are not automatically production defects.
    """
    unprojected = section.get('unprojected_captions') if isinstance(section, dict) else None
    missing_unprojected = set(unprojected) if isinstance(unprojected, list) else None
    dispositions = []
    for group, name, caption in (*_INDUK_IDENTITY, *_INDUK_INCOME, *_INDUK_CALCULATIONS):
        matches = _induk_slot_matches(fields, group, name, caption)
        reported = caption
        if not matches:
            if (caption == 'Ganti SPT sebelumnya'
                    and missing_unprojected is not None
                    and not any(variant in missing_unprojected
                                for variant in _induk_slot_variants(caption))):
                status = 'not_applicable'
            else:
                status = 'unbound'
        elif len(matches) != 1:
            status = 'ambiguous'
        else:
            index, field = matches[0]
            reported = field.get('label', caption)
            if index not in used:
                status = 'rejected'
            elif _present(field.get('value')):
                status = 'rendered'
            else:
                status = 'bound_blank'
        dispositions.append({'group': group, 'field': name, 'label': reported, 'status': status})
    counts = {status: sum(item['status'] == status for item in dispositions)
              for status in ('rendered', 'bound_blank', 'not_applicable', 'unbound',
                             'ambiguous', 'rejected')}
    resolved = counts['rendered'] + counts['bound_blank'] + counts['not_applicable']
    return {'reviewed_slot_count': len(dispositions),
            'resolved_slot_count': resolved,
            'rendered_slot_count': counts['rendered'],
            'bound_blank_slot_count': counts['bound_blank'],
            'not_applicable_slot_count': counts['not_applicable'],
            'unresolved_slot_count': counts['unbound'] + counts['ambiguous'] + counts['rejected'],
            'reviewed_slot_dispositions': dispositions}


# DOM captures the selected radio separately from the blank-name composite
# control (which can contain a monetary amount, not the selected radio).
# Only the reviewed owner/name/question triples below are admitted.
_DOM_INDUK_G_GROUP = 'G. PENGHITUNGAN ANGSURAN PPh PASAL 25 TAHUN BERJALAN'
_DOM_INDUK_G_HEADING = 'PENGHITUNGAN ANGSURAN PPh PASAL 25 TAHUN BERJALAN'
_DOM_INDUK_CHOICES = (
    (_INDUK_INCOME_GROUP, 'IsIncomeSubject', _INDUK_INCOME[0][2]),
    (_INDUK_INCOME_GROUP, 'IsIncomeExcluded', _INDUK_INCOME[1][2]),
    ('D. PENGHITUNGAN PPh', 'IsNetIncomeReduction',
     '5. Apakah Wajib Pajak memperoleh Fasilitas Perpajakan Dalam Rangka Penanaman Modal berupa pengurangan penghasilan neto? * / Tidak / Ya'),
    ('D. PENGHITUNGAN PPh', 'IsGrossIncomeVocational',
     '6. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan Penghasilan Bruto untuk Kegiatan Praktik Kerja, Pemagangan, dan/atau Pembelajaran Dalam Rangka Pembinaan dan Pengembangan Sumber daya Manusia Berbasis Kompetensi Tertentu? * / Tidak / Ya'),
    ('D. PENGHITUNGAN PPh', 'IsCarriedForward',
     '8. Apakah terdapat kerugian fiskal yang dapat dikompensasikan? * / Tidak / Ya'),
    ('D. PENGHITUNGAN PPh', 'IsGrossIncomeResearch',
     '10. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan Penghasilan Bruto untuk Kegiatan Penelitian dan Pengembangan Tertentu? * / Tidak / Ya'),
    ('E. PENGURANG PPh TERUTANG', 'IsIncomeTaxOverseas', _INDUK_CALCULATIONS[4][2]),
    ('E. PENGURANG PPh TERUTANG', 'IsIncomeTaxDeduction', _INDUK_CALCULATIONS[7][2]),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'IsApprovalInstallment', _INDUK_CALCULATIONS[9][2]),
    (_DOM_INDUK_G_GROUP, 'IsCriteriaObligatedSubmit',
     '20. Apakah Wajib Pajak merupakan Wajib Pajak tertentu yang harus menyampaikan Laporan Penghitungan Angsuran PPh Pasal 25? * / Tidak / Ya'),
)


def _dom_induk_shape(sections):
    # DOM form and original document grids independently establish the owner.
    # A projected section or the native raw ledger cannot authorize this path.
    if len(sections) != 1 or not isinstance(sections[0], dict):
        return False
    section = sections[0]
    tables = section.get('tables')
    return (set(section) == {'name', 'fields', 'text', 'tables'}
            and section['name'] == 'Induk' and type(section['text']) is str
            and isinstance(tables, list) and bool(tables) and all(
                isinstance(table, dict) and isinstance(table.get('name'), str)
                and re.fullmatch(r'Tabel [1-9][0-9]*', table['name'])
                and table.get('group') == 'I. LAMPIRAN LAINNYA'
                and table.get('headers') == ['NO.', 'NAMA DOKUMEN', 'TINDAKAN']
                for table in tables))


def _dom_induk_choices(fields, sections):
    if not _dom_induk_shape(sections):
        return {}
    result = {}
    for group, name, caption in _DOM_INDUK_CHOICES:
        controls = [(i, field) for i, field in enumerate(fields) if field.get('field') == name]
        companions = [field for field in fields
                      if (field.get('group'), field.get('field'), field.get('label'))
                      == (group, '', caption)]
        if len(controls) != 1 or len(companions) != 1:
            continue
        index, field = controls[0]
        if (field.get('group') != group or type(field.get('value')) is not str
                or {'0': 'Tidak', '1': 'Ya'}.get(field['value']) != field.get('label')
                or field.get('label') not in ('Ya', 'Tidak')):
            continue
        question = caption.removesuffix(' / Tidak / Ya').removesuffix(' *')
        result.setdefault(group, []).append((index, question + ' (Jawaban)',
                                             field['label'], 'choice'))
    return result


_DOM_INDUK_FINANCIAL = 'B. INFORMASI LAPORAN KEUANGAN'
_DOM_INDUK_TRANSACTIONS = 'H. PERNYATAAN TRANSAKSI'
_DOM_INDUK_DECLARATION = 'J. PERNYATAAN'
_DOM_INDUK_DECLARATION_LABEL = (
    'Dengan menyadari sepenuhnya akan segala akibatnya termasuk sanksi-sanksi sesuai dengan '
    'ketentuan perundang-undangan yang berlaku, Saya menyatakan bahwa apa yang telah Saya '
    'beritahukan di atas adalah benar, lengkap, dan jelas.'
)
_DOM_INDUK_REFUND_LABEL = (
    '21.j. Kelebihan PPh yang bersifat final atas penghasilan dari usaha dengan peredaran '
    'bruto tertentu yang dapat diajukan pengembalian pajak *'
)
_DOM_INDUK_EXTRA_BLOCKS = (
    ('INFORMASI LAPORAN KEUANGAN', (
        ('HEADER', 'AccountingMethod', 'Metode Pembukuan/Pencatatan', 'Metode Pembukuan/Pencatatan', 'literal'),
        (_DOM_INDUK_FINANCIAL, '', '1. Sektor Usaha Laporan Keuangan pada Lampiran 1 *',
         '1. Sektor Usaha Laporan Keuangan pada Lampiran 1', 'literal'),
        (_DOM_INDUK_FINANCIAL, 'AuditedFinancialStatements', None, '2. Laporan Keuangan Diaudit', 'radio'),
        (_DOM_INDUK_FINANCIAL, '', '2.a. Opini Auditor', '2.a. Opini Auditor', 'literal'),
    )),
    (_INDUK_INCOME_GROUP[3:], (
        (_INDUK_INCOME_GROUP, 'IsIncomeUnder', None,
         '1.a. Penghasilan peredaran bruto tertentu yang dikenakan PPh final', 'radio'),
    )),
    (_DOM_INDUK_TRANSACTIONS[3:], (
        (_DOM_INDUK_TRANSACTIONS, 'IsTransactionWithRelated', None,
         '21.a. Transaksi hubungan istimewa atau dengan penduduk tax haven country', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsObligationTransferPricing', None,
         '21.b. Kewajiban menyampaikan Dokumen Penentuan Harga Transfer', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsCapitalInvestmentAffilated', None,
         '21.c. Penanaman modal pada perusahaan afiliasi', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsDebtFromShareholders', None,
         '21.d. Utang dari atau piutang kepada pemilik modal atau perusahaan afiliasi', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsDeclareFiscalDepreciation', None,
         '21.e. Pembebanan biaya penyusutan atau amortisasi fiskal', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsDeclareEntertainmentExpense', None,
         '21.f. Biaya entertainment, promosi dan penjualan, natura, atau piutang tak tertagih', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsInvestmentOtherIncome', None,
         '21.g. Fasilitas penanaman modal selain pengurangan penghasilan neto', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsRemainingExcess', None,
         '21.h. Sisa lebih untuk pembangunan dan pengadaan sarana dan prasarana', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, 'IsReceiveDividendIncome', None,
         '21.i. Dividen luar negeri yang dilaporkan sebagai bukan objek pajak', 'radio'),
        (_DOM_INDUK_TRANSACTIONS, '', _DOM_INDUK_REFUND_LABEL,
         _DOM_INDUK_REFUND_LABEL.removesuffix(' *'), 'money'),
    )),
    (_DOM_INDUK_DECLARATION[3:], (
        (_DOM_INDUK_DECLARATION, 'CheckboxDeclaration', _DOM_INDUK_DECLARATION_LABEL,
         'Persetujuan pernyataan SPT', 'checkbox'),
        (_DOM_INDUK_DECLARATION, 'SignBy', None, 'Penandatangan', 'signer'),
        (_DOM_INDUK_DECLARATION, 'SignerTin', 'NPWP', 'NPWP Penandatangan', 'tin'),
        (_DOM_INDUK_DECLARATION, 'SignerName', 'Nama', 'Nama Penandatangan', 'literal'),
        (_DOM_INDUK_DECLARATION, 'SignerPosition', 'Jabatan', 'Jabatan Penandatangan', 'literal'),
    )),
)


def _dom_induk_extra_value(field, mode):
    value, label = field.get('value'), field.get('label')
    if type(value) is not str or not value.strip():
        return None
    if mode == 'radio':
        return label if label in ('Tidak', 'Ya') and {'0': 'Tidak', '1': 'Ya'}.get(value) == label else None
    if mode == 'checkbox':
        return {'false': 'Tidak', 'true': 'Ya'}.get(value)
    if mode == 'signer':
        return label if label in ('Wajib Pajak', 'Kuasa Wajib Pajak') and value in ('0', '1') else None
    if mode == 'tin' and not re.fullmatch(r'[0-9]{16}', value):
        return None
    return value


def _dom_induk_extra(fields):
    for heading, slots in _DOM_INDUK_EXTRA_BLOCKS:
        entries = []
        for group, name, label, destination, mode in slots:
            matches = [(i, f) for i, f in enumerate(fields) if f.get('group') == group
                       and f.get('field') == name and (label is None or f.get('label') == label)]
            if len(matches) != 1:
                continue
            index, field = matches[0]
            value = _dom_induk_extra_value(field, mode)
            if value is not None:
                kind = 'money' if mode == 'money' else 'identity'
                entries.append((index, destination, value, kind))
        yield heading, entries


def _induk_declarations(dom_shape, dom_choices):
    declarations = [('', _INDUK_IDENTITY),
        (_INDUK_INCOME_GROUP[3:] + ' ', _INDUK_INCOME),
        ('PENGHITUNGAN PPh', _INDUK_CALCULATIONS[:4]),
        ('PENGURANG PPh TERUTANG ', _INDUK_CALCULATIONS[4:8]),
        ('PPh KURANG/LEBIH BAYAR ', _INDUK_CALCULATIONS[8:-1]),
        (None, _INDUK_CALCULATIONS[-1:])]
    if not dom_shape:
        declarations.append(('', [INDUK_ACCOUNTING_METHOD_FIELD]))
    if dom_choices.get(_DOM_INDUK_G_GROUP):
        declarations.insert(-1, (_DOM_INDUK_G_HEADING, []))
    return declarations


def _induk_block_items(fields, slots, heading, dom_choices, used):
    strip_number = heading != ''
    output = []
    for group, name, caption in slots:
        matches = _induk_slot_matches(fields, group, name, caption)
        if len(matches) != 1:
            continue
        index, field = matches[0]
        used.add(index)
        if _present(field.get('value')):
            actual = field.get('label', caption)
            label = _induk_display_label(group, actual, strip_number)
            kind = _induk_field_kind(strip_number, name, actual)
            output.append((index, label, field['value'], kind))
    # Add the independently captured answer without consuming or
    # rewriting its monetary/composite companion. Keep tariff last.
    group = slots[0][0] if slots and heading else (
        _DOM_INDUK_G_GROUP if heading == _DOM_INDUK_G_HEADING else None)
    for item in dom_choices.get(group, []):
        used.add(item[0])
        output.append(item)
    return output


def _induk_blocks(fields, declarations, dom_choices):
    used, blocks = set(), []
    for heading, slots in declarations:
        blocks.append((heading, _induk_block_items(
            fields, slots, heading, dom_choices, used)))
    return used, blocks


def _induk_heading(sheet, row, heading, declarations):
    _write(sheet, row, 1, heading)
    horizontal = Side(style='thin', color=Color(indexed=64))
    bordered = heading != declarations[1][0]
    for column in (1, 2):
        cell = sheet.cell(row, column)
        font = copy(cell.font)
        font.bold = True
        cell.font = font
        if bordered:
            cell.border = Border(left=Side(), right=Side(),
                                 top=horizontal, bottom=horizontal)
    if bordered:
        sheet.cell(row, 2).number_format = ACCOUNTING_LITERAL
    return row + 1


def _induk_field(sheet, row, field_index, caption, value, kind, used):
    _write(sheet, row, 1, caption)
    if kind == 'money':
        if not _write_amount(sheet, row, 2, value):
            used.remove(field_index)
        sheet.cell(row, 2).number_format = ACCOUNTING_LITERAL
    else:
        if kind == 'tariff' and isinstance(value, str):
            value = re.sub(r'^[0-9]+\.(?=\s*[A-Za-z])\s*', '', value, count=1)
        _write(sheet, row, 2, value)
        if kind == 'choice':
            sheet.cell(row, 2).number_format = ACCOUNTING_LITERAL
    return row + 1


def _induk_write_blocks(sheet, blocks, declarations, used):
    row = 2
    separated = False
    for block_index, (heading, block) in enumerate(blocks):
        if not block:
            continue
        if block_index and blocks[0][1] and not separated:
            row += 1  # Reviewed single identity/section separator.
            separated = True
        if heading:
            row = _induk_heading(sheet, row, heading, declarations)
        first = row
        for field_index, caption, value, kind in block:
            row = _induk_field(sheet, row, field_index, caption, value, kind, used)
        _thin_grid(sheet, first, row - 1, 2)


def _induk_derived(sections, fields, used):
    reason = next((section.get('projection_reason') for section in sections
                   if section.get('projection_complete') is False), None)
    if reason is None:
        return {}
    # A projected section that is still partial must never be reported as a
    # complete worksheet; keep the derivation signal separate from counts.
    derived = {'derived_complete': False, 'derived_reason': reason}
    if reason == 'unprojected_induk_captions':
        derived.update(_induk_slot_dispositions(
            fields, used, sections[0] if len(sections) == 1 else None))
    derived.update(_induk_caption_report(sections))
    return derived


def _induk_mapping_flags(report):
    complete = (
        report['unresolved_slot_count'] == 0 and report['unmapped_fields'] == 0
        and report.get('retained_evidence_tables') == 1
        and report.get('other_unmapped_tables') == report.get('other_unmapped_rows') == 0)
    return {'reviewed_slot_mapping_complete': complete,
            'reviewed_mapping_complete': complete,
            'reviewed_mapping_status': ('complete_with_retained_evidence'
                                        if complete else 'unresolved')}


def _induk_report(sections, fields, used):
    derived = _induk_derived(sections, fields, used)
    source_tables = [table for section in sections for table in section.get('tables', [])]
    report = _clean_report([field for index, field in enumerate(fields) if index not in used],
                           [{**table, 'complete': False} for table in source_tables],
                           form='induk', source_tables=source_tables, **derived)
    if 'reviewed_slot_count' in report:
        # This is a distinct worksheet disposition metric, never a promotion
        # of the historical source/derived/raw-custody completeness contract.
        report.update(_induk_mapping_flags(report))
    return report


def _induk(sheet, sections):
    _clean_page(sheet, {'A': 110.7109375, 'B': 49.7109375, 'C': 36})
    sheet.column_dimensions['B'].bestFit = True
    _write(sheet, 1, 1, 'INDUK')
    _write(sheet, 1, 2, None)
    title_font = copy(sheet['A1'].font)
    title_font.bold = True
    sheet['A1'].font = title_font
    fields = [field for section in sections for field in section.get('fields', [])]
    dom_shape = _dom_induk_shape(sections)
    dom_choices = _dom_induk_choices(fields, sections)
    declarations = _induk_declarations(dom_shape, dom_choices)
    used, blocks = _induk_blocks(fields, declarations, dom_choices)
    if dom_shape:
        extra = list(_dom_induk_extra(fields))
        used.update(index for _, block in extra for index, *_ in block)
        blocks.extend(extra)
    _induk_write_blocks(sheet, blocks, declarations, used)
    return _induk_report(sections, fields, used)


def _l8_body(table, count):
    rows = table['rows'][:count]
    if not any(key in table for key in ('source_structure', 'body_spans', 'body_rowspans')):
        return [(list(values), False) for values in rows] if all(len(values) == 3 for values in rows) else None
    if (table.get('source_structure') != {'form': 'L8', 'component': 'rsh-citr-l8-form-grid1', 'groups': [_L8_GROUP]}
            or type(table.get('pages')) is not int or table['pages'] != 1):
        return None
    spans, rowspans = table.get('body_spans'), table.get('body_rowspans')
    if (not isinstance(spans, list) or not isinstance(rowspans, list)
            or len(spans) != count or len(rowspans) != count):
        return None
    result = []
    for values, columns, heights in zip(rows, spans, rowspans):
        if (not isinstance(columns, list) or not isinstance(heights, list)
                or len(columns) != len(values) or len(heights) != len(values)
                or any(type(span) is not int for span in columns)
                or any(type(span) is not int or span != 1 for span in heights)):
            return None
        if columns == [1, 2]:
            # C belongs to the observed merged caption; it is not a missing amount.
            result.append(([values[0], values[1], None], True))
        elif columns == [1, 1, 1]:
            result.append((list(values), False))
        else:
            return None
    return result


def _l8(sheet, sections):
    _clean_page(sheet, {'A': 4.42578125, 'B': 96.28515625, 'C': 36})
    for column in ('A', 'B'):
        sheet.column_dimensions[column].bestFit = True
    for column, caption in enumerate(_L8_HEADERS, 1):
        _write(sheet, 1, column, caption)
        _write(sheet, 2, column, None)
    sheet['C2'].number_format = ACCOUNTING_WHOLE
    fields = [field for section in sections for field in section.get('fields', [])]
    tables = [table for section in sections for table in section.get('tables', [])]
    matches = [table for table in tables if table.get('group') == _L8_GROUP
               and table.get('headers') == _L8_HEADERS]
    pending = [{**table, 'complete': False} for table in tables]
    merges = []
    if len(matches) == 1:
        table = matches[0]
        rows, footer = table.get('rows', []), table.get('footer', [])
        count = table.get('body_row_count', len(rows))
        if (table.get('complete', True) and type(count) is int and 0 <= count <= len(rows)
                and rows[count:] == footer and len(rows) == count + len(footer)
                and table.get('source_total', count) in (None, count)
                and len(footer) <= 1 and table.get('footer_spans', []) == [[1, 1, 1]] * len(footer)
                and all(len(values) == 3 for values in footer)):
            body = _l8_body(table, count)
        else:
            body = None
        if body is not None:
            pending = [{**item, 'complete': False} for item in tables if item is not table]
            body = [(values, merged) for values, merged in body if any(map(_present, values))]
            output = body + ([(['', '', ''], False)] if not body else []) + [(values, False) for values in footer]
            for row, (values, merged) in enumerate(output, 2):
                _write(sheet, row, 1, values[0])
                _write(sheet, row, 2, values[1])
                if merged:
                    merges.append(row)
                    continue
                safe = _write_amount(sheet, row, 3, values[2])
                sheet.cell(row, 3).number_format = ACCOUNTING_WHOLE
                if not safe:
                    pending.append({**table, 'rows': [values], 'complete': False})
    _thin_grid(sheet, 1, sheet.max_row, 3)
    for row in merges:
        sheet.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
    return _clean_report(fields, pending, form='l8', source_tables=tables)



def _compact_layout(sheet, form, deleted, der_row, averages):
    # Mapping is completed against original reference geometry first. Remove
    # only known body empties, in descending runs, so account-heading merges
    # travel with their captured rows instead of being guessed at a new index.
    if form == 'l1-d':
        deleted.update(range(1, 5))
    return _shared_compact_layout(sheet, deleted, der_row=der_row, averages=averages,
                                 whole_accounting=False, validate=False)


def _label(value):
    return ' '.join(str(value or '').split()).casefold()


def _columns(table, sheet, header):
    labels = {column: _label(sheet.cell(header, column).value)
              for column in range(1, sheet.max_column + 1)
              if sheet.cell(header, column).value is not None}
    keys = [_label(value) for value in table.get('headers', [])]
    if (not keys or not all(keys) or len(keys) != len(set(keys))
            or len(labels) != len(set(labels.values())) or set(keys) != set(labels.values())):
        return None
    targets = {value: column for column, value in labels.items()}
    return [targets[key] for key in keys]


def _write_amount(sheet, row, column, value, *, subtract=False, number_default=False):
    # Display precision never rounds or rewrites the captured numeric value.
    return _shared_write_amount(
        sheet, row, column, value,
        subtract=subtract,
        number_format=ACCOUNTING,
        max_fraction=3 if number_default is True else 2,
        currency_marker=True,
        accept_number_types=True,
        blank_strings=('', 'Rp.', 'Rp'),
        normalize_blank_to_none=True,
        strict_str_roundtrip=False,
    )


def _write_l2_number(sheet, row, column, value, *, monetary=True, subtract=False):
    """L2's reviewed offline Number has 0..3, not the generic money's 0..2.

    Called only after binding the approved L2 block headers. Preserve legacy
    currency-marker handling and all other forms' original two-digit grammar.
    Non-money interest cells retain the approved General style, not Rp or %.
    """
    style = sheet.cell(row, column).number_format
    parsed = value
    if isinstance(value, str) and re.fullmatch(
            r'-?(?:[1-9][0-9]{0,2}(?:\.[0-9]{3})+|0|[1-9][0-9]*)(?:,[0-9]{1,3})?', value):
        number = Decimal(value.replace('.', '').replace(',', '.'))
        converted = float(number)
        if (not number.is_finite() or Decimal(format(number, '.15g')) != number
                or not math.isfinite(converted) or Decimal(str(converted)) != number):
            _write(sheet, row, column, value)
            sheet.cell(row, column).number_format = ACCOUNTING if monetary else style
            return False
        parsed = converted
    safe = _write_amount(sheet, row, column, parsed, subtract=subtract)
    if not monetary:
        sheet.cell(row, column).number_format = style
    return safe


def _write_percentage(sheet, row, column, value):
    # Captured L2 values are percentage points, including four decimal places.
    # Currency markers and malformed locale syntax are not percentage aliases.
    if value is None or value == '':
        _write(sheet, row, column, None)
        return True
    if isinstance(value, str):
        if not re.fullmatch(r'-?(?:[1-9][0-9]{0,2}(?:\.[0-9]{3})+|0|[1-9][0-9]*)(?:,[0-9]{1,4})?', value):
            _write(sheet, row, column, value)
            return False
        number = Decimal(value.replace('.', '').replace(',', '.'))
    elif type(value) in (int, float):
        number = Decimal(str(value))
    else:
        _write(sheet, row, column, value)
        return False
    # Guard before division, so Decimal context cannot round a long source.
    if not number.is_finite() or Decimal(format(number, '.15g')) != number:
        _write(sheet, row, column, value)
        return False
    fraction = number / 100
    converted = float(fraction)
    if not math.isfinite(converted) or (converted == 0 and fraction != 0):
        _write(sheet, row, column, value)
        return False
    _write(sheet, row, column, converted)
    return True


def _l1d_role(table):
    structure = table.get('source_structure')
    if structure is None:
        return None
    if not isinstance(structure, dict) or structure.get('form') != 'L1-D':
        return -1
    roles = {
        'rsh-citr-l1d-grid1': (0, ['A. LAPORAN LABA RUGI']),
        'rsh-citr-l1d-grid2': (1, [BALANCE_SHEET_SECTION]),
        'rsh-citr-l1d-grid3': (2, [BALANCE_SHEET_SECTION]),
    }
    index, groups = roles.get(structure.get('component'), (-1, None))
    return index if structure.get('groups') == groups else -1


def _l9_role(table):
    structure = table.get('source_structure')
    if structure is None:
        return None
    if not isinstance(structure, dict) or structure.get('form') != 'L9':
        return -1
    groups = ['KELOMPOK 1', 'KELOMPOK 2', 'KELOMPOK 3', 'KELOMPOK 4', 'LAINNYA']
    roles = [('grid1', 'HARTA BERWUJUD', group) for group in groups]
    roles += [('grid2', 'BANGUNAN', 'PERMANEN'), ('grid2', 'BANGUNAN', 'TIDAK PERMANEN')]
    roles += [('grid3', 'HARTA TIDAK BERWUJUD', group) for group in groups]
    for index, (component, outer, inner) in enumerate(roles):
        inspected_groups = [[outer, inner]]
        if inner == 'LAINNYA':
            inspected_groups.append([outer, 'KELOMPOK LAINNYA'])
        if (structure.get('component') == 'rshshr-citr-l9-form-' + component
                and structure.get('groups') in inspected_groups):
            return index
    return -1


# The sanitized L3 reference has no standalone overseas-control value cells.
# The approved #385 presentation extension inserts only these two exact
# source-bound controls beneath the overseas total, ahead of the blank spacer.
_L3_OVERSEAS_GROUP = 'A. PENGHASILAN DARI LUAR NEGERI'
_L3_OVERSEAS_CONTROLS = (
    ('OverseasRefundPreviousYear',
     'PENGEMBALIAN/PENGURANGAN PAJAK PENGHASILAN LUAR NEGERI (PASAL 24) YANG TELAH DIKREDITKAN UNTUK TAHUN SEBELUMNYA'),
    ('OverseasTotalCalculatedCurrentYear',
     'JUMLAH PAJAK PENGHASILAN YANG DIBAYAR DI LUAR NEGERI YANG DAPAT DIPERHITUNGKAN DALAM TAHUN BERJALAN'),
)


def _l3_control_amount(value):
    # The native controls are whole Rupiah. Blank is distinct from zero;
    # no recomputation from the overseas total or domestic credit footer.
    if value is None or value == '':
        return True, None
    if type(value) is str:
        if len(value) > 20 or not re.fullmatch(
                r'-?(?:[1-9][0-9]{0,2}(?:\.[0-9]{3})+|0|[1-9][0-9]*)', value):
            return False, None
        value = int(value.replace('.', ''))
    if type(value) is not int or abs(value) > 999_999_999_999_999:
        return False, None
    return True, value


def _l3_overseas_controls(sheet, fields, boundary, deleted):
    # Bind all three identity components, never a similarly worded footer,
    # ordinal, or numeric value. Duplicate controls remain unresolved.
    bound = []
    for name, caption in _L3_OVERSEAS_CONTROLS:
        matches = [(index, field) for index, field in enumerate(fields)
                   if field.get('field') == name]
        if len(matches) != 1:
            continue
        index, field = matches[0]
        if (field.get('group') != _L3_OVERSEAS_GROUP or field.get('label') != caption
                or 'value' not in field
                or sum(f.get('group') == _L3_OVERSEAS_GROUP and f.get('label') == caption
                       for f in fields) != 1):
            continue
        valid, amount = _l3_control_amount(field['value'])
        if valid:
            bound.append((index, caption, amount))
    if not bound:
        return fields, deleted

    # Require the inspected reference anchors, including the existing overseas
    # footer merge, its numeric column, the spacer and the domestic heading.
    # The boundary already follows any growth of the overseas body.
    footer = boundary - 1
    if (sheet['A1'].value != _L3_OVERSEAS_GROUP
            or sheet.cell(footer, 1).value != 'JUMLAH'
            or f'A{footer}:E{footer}' not in sheet.merged_cells
            or isinstance(sheet.cell(footer, 10), MergedCell)
            or any(cell.value not in ('', None) for cell in sheet[boundary])
            or sheet.cell(boundary + 1, 1).value != 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN'
            or sheet.cell(boundary + 2, 1).value != 'NO.'
            or any(region.min_row <= boundary <= region.max_row for region in sheet.merged_cells.ranges)):
        return fields, deleted

    # Grow after body/footer binding, but before compaction, shifting the
    # deletion plan with the original domestic rows. Keep the bundled resource
    # unchanged; other forms and L3 without these controls retain their layout.
    count = len(bound)
    _grow(sheet, boundary, count, footer)
    for row, (_, caption, amount) in enumerate(bound, boundary):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=9)
        _write(sheet, row, 1, caption)
        alignment = copy(sheet.cell(row, 1).alignment)
        alignment.wrap_text = True
        alignment.horizontal = 'left'
        sheet.cell(row, 1).alignment = alignment
        sheet.row_dimensions[row].height = max(sheet.row_dimensions[row].height or 0, 36)
        # Numeric conversion was checked before any layout changes.
        _write(sheet, row, 10, amount)
        sheet.cell(row, 10).number_format = ACCOUNTING_LITERAL
    used = {index for index, _, _ in bound}
    return ([field for index, field in enumerate(fields) if index not in used],
            {row + count if row >= boundary else row for row in deleted})


# Only these native header shortfalls have an already reviewed projection.
# Keep DOM omissions and the historical checkpoint projection facts unchanged.
_HEADER_EXTENSIONS = {
    'l2': ('unmapped_l2_header_controls', 'TaxPeriodYear', TAX_YEAR_OR_PART_LABEL,
           'A. DAFTAR PEMEGANG SAHAM/PEMILIK MODAL DAN JUMLAH DIVIDEN/PEMBAGIAN LABA YANG DIBAGIKAN SERTA DAFTAR SUSUNAN PENGURUS DAN KOMISARIS',
           'NO.'),
    'l10-a': ('l10a_header_slots_omitted', 'PeriodYear', 'Tahun Pajak',
              'Daftar Transaksi Yang Dipengaruhi Hubungan Istimewa', 'Nama'),
}


def _exact_control(fields, group, name, caption):
    matches = [(i, f) for i, f in enumerate(fields) if f.get('field') == name]
    if len(matches) != 1:
        return None
    index, field = matches[0]
    if (field.get('group') != group or field.get('label') != caption or 'value' not in field
            or sum(f.get('group') == group and f.get('label') == caption for f in fields) != 1):
        return None
    return index, field['value']


def _literal_control(value):
    if value is None:
        return True, None
    if type(value) is not str or len(value) > 32767 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', value):
        return False, None
    return True, value


def _write_control_row(sheet, row, caption, value, *, money=False, width=10, hidden=False):
    if width > 2:
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=width - 1)
    _write(sheet, row, 1, caption)
    _write(sheet, row, width, value)
    for column in (1, width):
        cell = sheet.cell(row, column)
        alignment = copy(cell.alignment)
        alignment.wrap_text = True
        alignment.horizontal = 'right' if money and column == width else 'left'
        cell.alignment = alignment
    sheet.cell(row, width).number_format = ACCOUNTING_LITERAL if money else '@'
    sheet.row_dimensions[row].height = max(sheet.row_dimensions[row].height or 0, 36)
    sheet.row_dimensions[row].hidden = hidden


def _native_header_extension(sheet, form, fields, sections):
    config = _HEADER_EXTENSIONS.get(form)
    if config is None or len(sections) != 1:
        return fields, False
    reason, year_name, year_caption, title, first_header = config
    section = sections[0]
    if (section.get('projection_complete') is not False or section.get('projection_reason') != reason
            or section.get('projection_unresolved_fields') or section.get('unprojected_grids')
            or sheet.max_column != (12 if form == 'l2' else 9)
            or _label(sheet['A1'].value) != _label(title) or sheet['A2'].value != first_header
            or any(region.min_row == 1 for region in sheet.merged_cells.ranges)):
        return fields, False
    bound = []
    for name, caption in ((year_name, year_caption), ('CollectorTin', 'Nomor Identitas WP')):
        match = _exact_control(fields, 'HEADER', name, caption)
        if match is None:
            return fields, False
        index, value = match
        valid, literal = _literal_control(value)
        if not valid or not isinstance(literal, str) or not literal.strip() or (
                name == year_name and not re.fullmatch(r'[0-9]{4}', literal)):
            return fields, False
        bound.append((index, caption, literal))
    # Both owner controls are required before the historical display-only
    # reason can be resolved. Existing table errors still determine PARTIAL.
    _grow(sheet, 1, 2, 1 + 2)
    # _grow copies from the shifted original heading (row 3).
    for row, (_, caption, value) in enumerate(bound, 1):
        _write_control_row(sheet, row, caption, value, width=sheet.max_column, hidden=True)
    used = {index for index, _, _ in bound}
    return [field for index, field in enumerate(fields) if index not in used], True


# DOM-only header identities and destination anchors inspected on the strict
# 9 December baseline. Do not use these to admit native or unknown projections.
# (year name, year caption, identity name, identity caption, width, A1, A2)
_DOM_HEADER_LAYOUTS = {
    'l2': ('TaxPeriodYear', TAX_YEAR_OR_PART_LABEL, 'CollectorTin', 'Nomor Identitas WP', 12,
           _HEADER_EXTENSIONS['l2'][3], 'NO.'),
    'l3': ('TaxPeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'Nomor Identitas WP', 10,
           'A. PENGHASILAN DARI LUAR NEGERI', 'NO.'),
    'l4': ('TaxYear', 'Tahun Pajak', 'TaxpayerIdentificationNumber', 'Nomor Identitas WP', 7,
           'A. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL', 'NPWP PEMOTONG/PEMUNGUT'),
    'l6': ('TaxPeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'Nomor Identitas WP', 2,
           'ANGSURAN PAJAK PENGHASILAN TAHUN PAJAK BERJALAN',
           '1. PENGHASILAN YANG MENJADI DASAR PENGHITUNGAN ANGSURAN'),
    'l7': ('TaxPeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'Nomor Identitas WP', 9,
           'PENGHITUNGAN KOMPENSASI KERUGIAN FISKAL', 'NO.'),
    'l9': ('PeriodYear', 'TAHUN PAJAK', 'CollectorTin', 'NPWP', 9,
           'DAFTAR PENYUSUTAN DAN AMORTISASI FISKAL', None),
    'l10-a': ('PeriodYear', 'Tahun Pajak', 'CollectorTin', 'Nomor Identitas WP', 9,
              _HEADER_EXTENSIONS['l10-a'][3], 'Nama'),
    'l10-c': ('PeriodYear', 'Tahun Pajak', 'CollectorTin', 'Nomor Identitas WP', 5,
              'DALAM HAL WAJIB PAJAK DALAM TAHUN PAJAK INI MELAKUKAN TRANSAKSI DENGAN '
              'PIHAK-PIHAK YANG MERUPAKAN PENDUDUK TAX HAVEN COUNTRY', 'NO.'),
    'l11-a': ('TaxPeriodYear', TAX_YEAR_OR_PART_LABEL, 'CollectorTin', 'NPWP', 10,
              'RINCIAN BIAYA TERTENTU',
              ' I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN '),
    'l11-b': ('TaxPeriodYear', TAX_YEAR_OR_PART_LABEL, 'CollectorTin', 'NPWP', 16,
              'I. PERHITUNGAN EBITDA', '1. PENGHASILAN NETO KOMERSIAL'),
    'l11-c': ('TaxPeriodYear', TAX_YEAR_OR_PART_LABEL, 'CollectorTin', 'Nomor Identitas WP', 16,
              'LAPORAN UTANG SWASTA LUAR NEGERI', 'NO.'),
}


def _dom_header_extension(sheet, form, fields, sections):
    config = _DOM_HEADER_LAYOUTS.get(form)
    if config is None or len(sections) != 1:
        return fields, False
    section = sections[0]
    if (not isinstance(section, dict)
            or set(section) != {'name', 'fields', 'text', 'tables'}
            or section['name'] != form.upper() or type(section['text']) is not str
            or not isinstance(section['fields'], list)
            or any(not isinstance(field, dict) for field in section['fields'])
            or not isinstance(section['tables'], list)):
        return fields, False
    tables = section['tables']
    if ((form == 'l6') != (not tables) or any(
            not isinstance(table, dict) or table.get('name') != f'Tabel {index}'
            for index, table in enumerate(tables, 1))):
        return fields, False
    year_name, year_caption, tin_name, tin_caption, width, title, second = config
    if (sheet.max_column != width or _label(sheet['A1'].value) != _label(title)
            or sheet['A2'].value != second
            or form == 'l9' and sheet['A3'].value != 'HARTA BERWUJUD KELOMPOK 1'
            or any(cell.data_type == 'f' for cell in sheet._cells.values())):
        return fields, False
    bound = []
    # Check the original inventory, not just the remaining fields, so a
    # duplicate that was consumed by another mapper cannot certify a header.
    for name, caption, pattern in ((year_name, year_caption, r'[0-9]{4}'),
                                   (tin_name, tin_caption, r'[0-9]{16}')):
        match = _exact_control(section['fields'], 'HEADER', name, caption)
        if match is None:
            return fields, False
        index, value = match
        original = section['fields'][index]
        pending = [i for i, field in enumerate(fields) if field is original]
        if (len(pending) != 1 or type(value) is not str
                or not re.fullmatch(pattern, value)):
            return fields, False
        bound.append((pending[0], caption, value))
    # Shift intact table/merge geometry before any DER formulas are emitted.
    _grow(sheet, 1, 2, 3)
    for row, (_, caption, value) in enumerate(bound, 1):
        _write_control_row(sheet, row, caption, value,
                           width=5 if form == 'l11-b' else width, hidden=True)
    used = {index for index, _, _ in bound}
    return [field for index, field in enumerate(fields) if index not in used], True


_L11A_RECAP_GROUP = ('IV.B RINCIAN PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN '
                     'YANG DIBERIKAN BERKENAAN DENGAN PELAKSANAAN PEKERJAAN DI DAERAH TERTENTU')
_L11A_RECAP_CONTROLS = (
    ('LocationAddress', 'Alamat Lokasi'),
    ('NumberOfDecreeOfSpecificAreasDetermination', 'Nomor Surat Keputusan Penetapan Daerah Tertentu'),
    ('DateOfDecreeOfSpecificAreasDetermination', 'Tanggal Surat Keputusan Penetapan Daerah Tertentu'),
    ('NumberOfDecreeOfExtensificationOfSpecificAreasDetermination', 'Nomor Surat Keputusan Perpanjangan Penetapan Daerah Tertentu'),
    ('DateOfDecreeOfExtensificationOfSpecificAreasDetermination', 'Tanggal Surat Keputusan Perpanjangan Penetapan Daerah Tertentu'),
    ('ResidencyCost', 'Biaya yang dikeluarkan untuk tempat tinggal, termasuk perumahan untuk pegawai dan keluarganya'),
    ('HealthServiceCost', 'Biaya yang dikeluarkan untuk pelayanan kesehatan'),
    ('EducationCost', 'Biaya yang dikeluarkan untuk pendidikan bagi pegawai dan keluarganya'),
    ('WorshipCost', 'Biaya yang dikeluarkan untuk peribadatan'),
    ('TransportationCost', 'Biaya yang dikeluarkan untuk pengangkutan bagi pegawai dan keluarganya'),
    ('SportsCost', 'Biaya yang dikeluarkan untuk olahraga bagi pegawai dan keluarganya, tidak termasuk golf, power boating, pacuan kuda, dan terbang layang'),
    ('TotalAmountofCosts', 'Jumlah Biaya yang dikeluarkan'),
)


_DOM_ATTACHMENT_TABLES = {
    'l10-c': (('HEADER', 5),),
    'l11-a': (
        ('I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN', 10),
        ('II. DAFTAR NOMINATIF BIAYA ENTERTAINMENT', 10),
        ('III. DAFTAR PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH', 8),
        ('IV.A DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA', 7),
        ('V. DAFTAR DEBITUR NON-PERFORMING LOAN', 8),
    ),
    'l11-b': (('A. PENGHITUNGAN RATA-RATA SALDO UTANG', 16),
              ('B. PENGHITUNGAN SALDO RATA-RATA MODAL', 14),
              ('III. PENGHITUNGAN BIAYA PINJAMAN', 5)),
}


def _dom_attachment_section(form, sections, header_mapped, pending):
    # Header admission has already checked the exact DOM section keys,
    # table ordinals and unique header fields. Additional controls require
    # the observed owner inventory and successfully mapped tables.
    if not header_mapped or pending or len(sections) != 1:
        return None
    section = sections[0]
    expected = _DOM_ATTACHMENT_TABLES[form]
    tables = section['tables']
    if len(tables) != len(expected) or any(
            table.get('group') != group or table.get('complete') is not True
            or not isinstance(table.get('headers'), list) or len(table['headers']) != width
            for table, (group, width) in zip(tables, expected)):
        return None
    return section


def _dom_pending_control(fields, section, group, name, caption):
    # For unnamed controls, the exact owner/caption pair is the identity.
    # Inspect the original inventory to detect already consumed duplicates.
    matches = [field for field in section['fields']
               if field.get('group') == group and field.get('label') == caption]
    if len(matches) != 1 or matches[0].get('field') != name or 'value' not in matches[0]:
        return None
    if name and sum(field.get('field') == name for field in section['fields']) != 1:
        return None
    pending = [index for index, field in enumerate(fields) if field is matches[0]]
    return (pending[0], matches[0]['value']) if len(pending) == 1 else None


def _l11a_recap_extension(sheet, fields, *, dom_section=None):
    bound = []
    for ordinal, (name, caption) in enumerate(_L11A_RECAP_CONTROLS):
        match = _exact_control(fields, _L11A_RECAP_GROUP, name, caption)
        if match is None and dom_section is not None and ordinal in (2, 4, 5, 6, 7, 8, 9, 10, 11):
            match = _dom_pending_control(fields, dom_section, _L11A_RECAP_GROUP, '', caption)
            if match is not None:
                # A named conflicting identity anywhere in the section is not
                # authority to use the unnamed control instead.
                if (any(field.get('field') == name for field in dom_section['fields'])
                        or type(match[1]) is not str):
                    match = None
                elif ordinal in (2, 4) and match[1]:
                    try:
                        datetime.strptime(match[1], '%d-%m-%Y')
                    except ValueError:
                        match = None
        if match is None:
            continue
        index, value = match
        money = ordinal >= 5
        valid, amount = (_l3_control_amount(value) if money else _literal_control(value))
        if (not valid or (name.startswith('DateOfDecree') and amount not in ('', None)
                          and not re.fullmatch(r'[0-9]{2}-[0-9]{2}-[0-9]{4}', amount))):
            continue
        bound.append((index, caption, amount, money))
    if not bound:
        return fields
    # Reference IV.A and V titles must occur exactly once and in order.
    iv = [cell.row for cell in sheet['A'] if _label(cell.value) == _label(
        'IV. RINCIAN BAGI WAJIB PAJAK PEMBERI NATURA DAN/ATAU KENIKMATAN - DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA')]
    v = [cell.row for cell in sheet['A'] if _label(cell.value) == _label('V. DAFTAR DEBITUR NON-PERFORMING LOAN')]
    if (len(iv) != 1 or len(v) != 1 or iv[0] >= v[0] - 2 or sheet.cell(v[0] + 1, 1).value != 'No.'
            or any(region.min_row < v[0] <= region.max_row for region in sheet.merged_cells.ranges)):
        return fields
    boundary = v[0]
    count = len(bound) + 2
    _grow(sheet, boundary, count, iv[0])
    sheet.merge_cells(start_row=boundary, start_column=1, end_row=boundary, end_column=10)
    _write(sheet, boundary, 1, _L11A_RECAP_GROUP)
    alignment = copy(sheet.cell(boundary, 1).alignment)
    alignment.wrap_text = True
    sheet.cell(boundary, 1).alignment = alignment
    sheet.row_dimensions[boundary].height = 36
    for row, (_, caption, value, money) in enumerate(bound, boundary + 1):
        _write_control_row(sheet, row, caption, value, money=money)
    used = {index for index, _, _, _ in bound}
    return [field for index, field in enumerate(fields) if index not in used]


_L10C_CONTROL_QUESTION = ('II. PENENTUAN HARGA TRANSAKSI DI ATAS, DITENTUKAN DENGAN MENGGUNAKAN '
                          'PRINSIP KEWAJARAN DAN KELAZIMAN USAHA')
_L10C_CONTROL_HEADING = ('DALAM HAL WAJIB PAJAK DALAM TAHUN PAJAK INI MELAKUKAN TRANSAKSI DENGAN '
                         'PIHAK-PIHAK YANG MERUPAKAN PENDUDUK TAX HAVEN COUNTRY')
_L10C_CONTROL_HEADERS = ['NO.', 'NAMA MITRA TRANSAKSI', 'Jenis Transaksi', 'NEGARA', 'NILAI TRANSAKSI (RUPIAH)']


def _l10c_control_extension(sheet, fields, sections):
    # Legacy and DOM paths retain their existing presentation. Only the
    # complete reviewed three-control DTO can extend the reference layout.
    if (len(sections) != 1 or sections[0].get('name') != 'L10-C'
            or sections[0].get('projection_complete') is not True
            or sections[0].get('projection_reason') is not None
            or sections[0].get('projection_unresolved_fields') != []
            or len(fields) != 3 or sheet.max_column != 5
            or sheet['A1'].value != _L10C_CONTROL_HEADING
            or [sheet.cell(2, c).value for c in range(1, 6)] != _L10C_CONTROL_HEADERS
            or sheet.merged_cells.ranges):
        return fields
    tables = sections[0].get('tables', [])
    if (len(tables) != 1 or tables[0].get('name') != 'L10-C'
            or tables[0].get('headers') != _L10C_CONTROL_HEADERS or tables[0].get('footer') != []
            or tables[0].get('footer_spans') != []):
        return fields
    bound = []
    for group, name, caption in (
            ('HEADER', 'PeriodYear', 'Tahun Pajak'), ('HEADER', 'CollectorTin', 'Nomor Identitas WP'),
            ('', 'Question', _L10C_CONTROL_QUESTION)):
        match = _exact_control(fields, group, name, caption)
        if match is None:
            return fields
        _, value = match
        safe, literal = _literal_control(value)
        if (not safe or type(literal) is not str or not literal.strip()
                or name == 'PeriodYear' and not re.fullmatch(r'[0-9]{4}', literal)
                or name == 'Question' and literal not in ('Ya', 'Tidak')):
            return fields
        bound.append((caption, literal))
    # Shift the already bound/compacted transaction table intact; append the
    # question after its last body row and one spacer. No transaction footer.
    _grow(sheet, 1, 2, 3)
    for row, (caption, value) in enumerate(bound[:2], 1):
        _write_control_row(sheet, row, caption, value, width=5, hidden=True)
    row = sheet.max_row + 2
    _grow(sheet, row, 1, 3)
    _write_control_row(sheet, row, *bound[2], width=5)
    return []


_L11B_CONTROL_QUESTION = 'Apakah Anda mempunyai utang swasta luar negeri?'


def _dom_attachment_question(sheet, form, fields, section):
    if section is None:
        return fields, False
    if form == 'l10-c':
        group = 'PERNYATAAN TRANSAKSI DENGAN PIHAK YANG MERUPAKAN PENDUDUK TAX HAVEN COUNTRY'
        name, question = 'Question', _L10C_CONTROL_QUESTION
        if (sheet.max_column != 5 or sheet['A3'].value != _L10C_CONTROL_HEADING
                or [sheet.cell(4, c).value for c in range(1, 6)] != _L10C_CONTROL_HEADERS
                or section['tables'][0].get('headers') != _L10C_CONTROL_HEADERS
                or section['tables'][0].get('footer') != []
                or section['tables'][0].get('footer_spans') != []):
            return fields, False
    else:
        group = 'III. PENGHITUNGAN BIAYA PINJAMAN'
        name, question = 'IsDocumentListForm', _L11B_CONTROL_QUESTION
        if (sheet.max_column != 16 or _label(sheet['A3'].value) != _label('I. PERHITUNGAN EBITDA')
                or sheet['A4'].value != '1. PENGHASILAN NETO KOMERSIAL'
                or sheet['A9'].value != '6. EBITDA (25%)'
                or sum(_label(cell.value) == _label(group) for cell in sheet['A']) != 1
                or _label(sheet.cell(sheet.max_row, 1).value) != 'jumlah'):
            return fields, False
    text = ' '.join(section['text'].split())
    if text.count(question) != 1:
        return fields, False
    candidates = [field for field in section['fields'] if field.get('field') == name]
    if len(candidates) != 1:
        return fields, False
    label = candidates[0].get('label')
    if label not in ('Ya', 'Tidak'):
        return fields, False
    match = _dom_pending_control(fields, section, group, name, label)
    if match is None or type(match[1]) is not str or match[1] != ('1' if label == 'Ya' else '0'):
        return fields, False
    instruction = 'Ya, silakan mengisi lampiran 11C'
    if form == 'l11-b' and text.count(instruction) != (1 if label == 'Ya' else 0):
        return fields, False
    # Append only; never relocate the existing DER operands or formulas.
    row = sheet.max_row + 2
    _grow(sheet, row, 1, 3)
    _write_control_row(sheet, row, question, label, width=5)
    if form == 'l11-b' and label == 'Ya':
        _grow(sheet, row + 1, 1, 3)
        sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=5)
        _write(sheet, row + 1, 1, instruction)
    return [field for index, field in enumerate(fields) if index != match[0]], True


def _l11b_control_extension(sheet, fields, sections):
    # The already bound scalar amounts and table geometry must survive
    # header insertion. This runs BEFORE the DER references are generated.
    if (len(sections) != 1 or sections[0].get('name') != 'L11-B'
            or not (sections[0].get('projection_complete') is True
                    and sections[0].get('projection_reason') is None
                    or sections[0].get('projection_complete') is False
                    and sections[0].get('projection_reason') == 'unprojected_l11b_der_precision')
            or len(fields) != 3 or sheet.max_column != 16
            or _label(sheet['A1'].value) != _label('I. PERHITUNGAN EBITDA')
            or sheet['A2'].value != '1. PENGHASILAN NETO KOMERSIAL'
            or sheet['A7'].value != '6. EBITDA (25%)'
            or any(region.min_row == 1 for region in sheet.merged_cells.ranges)
            or sum(_label(cell.value) == _label('III. PENGHITUNGAN BIAYA PINJAMAN')
                   for cell in sheet['A']) != 1
            or _label(sheet.cell(sheet.max_row, 1).value) != 'jumlah'):
        return fields, False
    bound = []
    for group, name, caption in (
            ('HEADER', 'TaxPeriodYear', TAX_YEAR_OR_PART_LABEL),
            ('HEADER', 'CollectorTin', 'NPWP'), ('', 'IsDocumentListForm', _L11B_CONTROL_QUESTION)):
        match = _exact_control(fields, group, name, caption)
        if match is None:
            return fields, False
        _, value = match
        safe, literal = _literal_control(value)
        if (not safe or type(literal) is not str or not literal.strip()
                or name == 'TaxPeriodYear' and not re.fullmatch(r'[0-9]{4}', literal)
                or name == 'IsDocumentListForm' and literal not in ('Ya', 'Tidak')):
            return fields, False
        bound.append((caption, literal))
    _grow(sheet, 1, 2, 3)
    for row, (caption, value) in enumerate(bound[:2], 1):
        _write_control_row(sheet, row, caption, value, width=5, hidden=True)
    row = sheet.max_row + 2
    _grow(sheet, row, 1, 3)
    _write_control_row(sheet, row, *bound[2], width=5)
    if bound[2][1] == 'Ya':
        # Exact conditional presentation from the reviewed template. This
        # is an instruction, never a claim that L11-C data exists.
        _grow(sheet, row + 1, 1, 3)
        sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=5)
        _write(sheet, row + 1, 1, 'Ya, silakan mengisi lampiran 11C')
    return [], True


def _scalar_fields(sheet, form, fields):
    anchors = {
        'l1-d': [(2, 2), (3, 2)],
        'l6': [(row, 2) for row in range(2, 9)],
        'l11-b': [(row, 2) for row in range(2, 8)],
        'l9': [(row, 8) for row in (226, 227, 228, 259, 260, 261)],
    }
    slots = {}
    for row, column in anchors.get(form, []):
        label = _label(sheet.cell(row, 1).value)
        if label:
            slots.setdefault(label, []).append((row, column))
    grouped = {}
    for field in fields:
        grouped.setdefault(_label(field.get('label')), []).append(field)
    pending = []
    for label, items in grouped.items():
        matches = slots.get(label, [])
        if len(items) != 1 or len(matches) != 1 or type(items[0].get('value')) is bool:
            pending.extend(items)
            continue
        row, column = matches[0]
        if form == 'l1-d':
            _write(sheet, row, column, items[0].get('value'))
        elif not _write_amount(sheet, row, column, items[0].get('value')):
            pending.extend(items)
    return pending


def _money_columns(sheet, form, header, columns, block):
    if form == 'l1-d':
        return {3, 4, 5, 6, 7, 8, 10} if sheet.cell(header, 4).value else {3}
    # These approved captions omit a normal currency marker. This is reached
    # only after exact template-header binding, never by fuzzy source aliases.
    explicit = {('l11-a', 1): {5}, ('l11-b', 2): {2, 3, 4, 5}}
    return explicit.get((form, block), set()) | {
        column for column in columns
        if re.search(r'\((?:rp\.?|rupiah)\)', str(sheet.cell(header, column).value), re.I)}


# Additional observed DOM footer forms are not a generic TOTAL/JUMLAH alias.
# Each entry names exactly one form, matched template block, footer row,
# physical label start/span, the complete source colspan signature and the
# independently reviewed reference merge (None = unmerged A cell).
_DOM_TOTAL_FOOTER_SHAPES = {
    ('l2', 0, 0, 2, 5): ([1, 5, 1, 1, 1], (1, 6)),
    ('l2', 1, 0, 2, 5): ([1, 5, 1, 2, 1, 2], (1, 6)),
    ('l3', 0, 0, 2, 4): ([1, 4, 1, 1, 2, 1], (1, 5)),
    ('l3', 1, 0, 1, 4): ([4, 1, 1, 2], (1, 4)),
    ('l4', 1, 0, 2, 3): ([1, 3, 1], (1, 4)),
    ('l11-b', 0, 0, 1, 3): ([3, *([1] * 13)], (1, 3)),
    ('l11-b', 1, 0, 1, 1): ([1] * 14, None),
    ('l11-b', 2, 0, 1, 1): ([1] * 5, None),
}


def _footer_plan(sheet, form, block, table, target, money, columns):
    footer = table.get('footer', [])
    if not footer:
        return []
    # Colspans describe physical source columns; do not reorder them by guess.
    if columns != list(range(1, len(table['headers']) + 1)):
        return None
    spans = table.get('footer_spans', [])
    # The reviewed L9 ui-grid emits a leading zero-cell tFoot row. It has no
    # worksheet cells: retain it in original section custody, but map its sole
    # real TOTAL to the approved one-row footer. No other form/shape is relaxed.
    if form == 'l9' and len(footer) == 2 and footer[0] == [] and spans == [[], [7, 1, 1]]:
        footer, spans = footer[1:], spans[1:]
    capacity = 3 if (form, block) == ('l3', 1) else 1
    if len(footer) > capacity or len(spans) != len(footer):
        return None
    result = []
    for index, (values, widths) in enumerate(zip(footer, spans)):
        row = target + index
        if (len(values) != len(widths)
                or any(type(span) is not int or span < 1 for span in widths)
                or sum(widths) != len(table['headers'])):
            return None
        if not any(value not in ('', None) for value in values):
            continue
        # These captions were sanitized out of the reference. Accept only the
        # observed form/slot caption, never an arbitrary label in a blank cell.
        captions = {}
        if form == 'l1-d':
            caption = ['Laba (Rugi) Sebelum Pajak', 'Jumlah Aset',
                       'Jumlah Liabilitas dan Ekuitas'][block]
            if widths != [1] * len(columns) or _label(values[1]) != _label(caption):
                return None
            captions[2] = caption
        elif (form, block, index) == ('l3', 1, 1):
            captions[1] = 'KREDIT PAJAK LUAR NEGERI'
        column, claimed = 1, set()
        for value, span in zip(values, widths):
            if value not in ('', None):
                if ((form, block, index, column, span) == ('l11-c', 0, 0, 2, 5)
                        and value == 'TOTAL'):
                    # The observed DOM footer has a blank A prefix and TOTAL
                    # spanning B:F; the reviewed reference merges A:F as JUMLAH.
                    # This exception is exact-shape and L11-C only. Source
                    # text/colspans remain untouched in the saved checkpoint.
                    if (widths != [1, 5, *([1] * 10)] or values[0] != ''
                            or sheet.cell(row, 1).value != 'JUMLAH'
                            or not any(region.min_row == region.max_row == row
                                       and region.min_col == 1 and region.max_col == 6
                                       for region in sheet.merged_cells.ranges)):
                        return None
                    destination, numeric = 1, False
                    value = sheet.cell(row, 1).value
                elif (value == 'TOTAL' and
                      (form, block, index, column, span) in _DOM_TOTAL_FOOTER_SHAPES):
                    expected_spans, expected_merge = _DOM_TOTAL_FOOTER_SHAPES[
                        (form, block, index, column, span)]
                    # Only the observed literal source spelling and physical
                    # footer geometry can bind the reviewed JUMLAH caption.
                    # Preserve the exact captured TOTAL and spans in checkpoints.
                    merges = [(region.min_col, region.max_col)
                              for region in sheet.merged_cells.ranges
                              if region.min_row <= row <= region.max_row]
                    if (form == 'l4' and (
                            table.get('name') != 'Tabel 2'
                            or table.get('group') != 'B. PENGHASILAN YANG TIDAK TERMASUK OBJEK PAJAK'
                            or table.get('headers') != ['NO.', 'KODE', 'JENIS PENGHASILAN',
                                                        'SUMBER PENGHASILAN', 'PENGHASILAN BRUTO(Rp)'])):
                        return None
                    if (widths != expected_spans
                            or (column > 1 and values[0] != '')
                            or sheet.cell(row, 1).value != 'JUMLAH'
                            or (merges != [expected_merge] if expected_merge
                                is not None else bool(merges))):
                        return None
                    destination, numeric = 1, False
                    value = sheet.cell(row, 1).value
                elif span == 1 and column in money:
                    destination, numeric = column, True
                elif form == 'l1-d' and column == 1 and span == 1:
                    destination, numeric = column, False
                else:
                    # A blank source prefix may share the template's merged
                    # label. A second nonempty value may not claim that label.
                    candidates = set(range(column, column + span))
                    for region in sheet.merged_cells.ranges:
                        if (region.min_row == region.max_row == row
                                and region.min_col <= column
                                and column + span - 1 <= region.max_col):
                            candidates.add(region.min_col)
                    labels = [c for c in candidates
                              if not isinstance(sheet.cell(row, c), MergedCell)
                              and (sheet.cell(row, c).value or captions.get(c))
                              and _label(sheet.cell(row, c).value or captions.get(c)) == _label(value)]
                    if len(labels) != 1:
                        return None
                    destination, numeric = labels[0], False
                if destination in claimed or isinstance(sheet.cell(row, destination), MergedCell):
                    return None
                claimed.add(destination)
                result.append((index, destination, value, numeric))
            column += span
    return result


def _accounting_format(sheet, form):
    for row in sheet:
        for cell in row:
            if not isinstance(cell, MergedCell) and 'Rp' in cell.number_format and '*' in cell.number_format:
                cell.number_format = cell.number_format.replace('0.00', '0')
    ranges = {
        'l2': ['E13:E21', 'G13:G22', 'J13:J22', 'G3:G9', 'I3:I9'],
        'l3': ['E8:E4662', 'F8:F4664'],
        'l6': ['B2:B8'], 'l7': ['C1:I13'],
        'l9': ['D5:E187', 'H5:H188', 'D193:E193', 'G193:H194',
               'H226:H228', 'H259:H261'],
        'l10-a': ['G3:G33'], 'l10-c': ['E3:E3'], 'l11-a': ['E8:E292'],
        'l11-b': ['B2:B7', 'D12:P13', 'B18:N23'],
    }
    # The approved reference's rupiah accounting display; only number format
    # changes. Apply before growth so copied rows inherit these formats.
    for area in ranges.get(form, []):
        for row in sheet[area]:
            for cell in row:
                if not isinstance(cell, MergedCell):
                    cell.number_format = ACCOUNTING
    if form == 'l2':
        for area in ('H3:H9', 'F1:F21'):
            for row in sheet[area]:
                for cell in row:
                    if not isinstance(cell, MergedCell):
                        cell.number_format = '0.00%'
    elif form == 'l3':
        for address in ('F4', 'G4', 'J4'):
            sheet[address].number_format = ACCOUNTING_LITERAL


def _l11b_der(sheet, row, averages, *, receipt=None):
    if receipt is not None:
        # New reviewed native descriptor only. Legacy DOM/v1-v3 retain their
        # original formula behavior. Never divide rounded footer cells here.
        status = receipt.get('status') if isinstance(receipt, dict) else None
        if receipt == {'status': 'hidden'} and not averages:
            return {'derived_complete': True, 'der_disposition': 'hidden',
                    'der_formula_available': False}
        operands = receipt.get('operands') if isinstance(receipt, dict) else None
        if (status not in ('rendered', 'not_applicable') or set(averages) != {0, 1}
                or not isinstance(operands, list) or len(operands) != 2
                or any(type(v) is not str or not re.fullmatch(
                    r'-?[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?', v) for v in operands)):
            return {'derived_complete': False, 'derived_reason': 'unprojected_l11b_der_precision'}
        nums = list(map(float, operands))
        if (any(not math.isfinite(n) or abs(n) > 9007199254740991 for n in nums)
                or (status == 'not_applicable') != (0 in nums)
                or any(type(sheet[averages[i]].value) not in (int, float)
                       for i in (0, 1))):
            return {'derived_complete': False, 'derived_reason': 'unprojected_l11b_der_precision'}
        # Reconcile both exact-precision operands with the already mapped
        # whole-Rupiah footers before writing any DER cells.
        from decimal import ROUND_HALF_UP
        if any(Decimal(str(n)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
               != Decimal(str(sheet[averages[i]].value)) for i, n in enumerate(nums)):
            return {'derived_complete': False, 'derived_reason': 'unprojected_l11b_der_precision'}
        if status == 'rendered':
            ratio = nums[0] / nums[1]
            if not math.isfinite(ratio) or abs(ratio * 100) > 9007199254740991:
                return {'derived_complete': False, 'derived_reason': 'unprojected_l11b_der_precision'}
            from coretax_masa_bindings import _number
            if (set(receipt) != {'status', 'operands', 'display'}
                    or receipt['display'] != _number(str(ratio), 2, locale='id-ID')):
                return {'derived_complete': False, 'derived_reason': 'unprojected_l11b_der_precision'}
        elif set(receipt) != {'status', 'operands'}:
            return {'derived_complete': False, 'derived_reason': 'unprojected_l11b_der_precision'}
        for i, number in enumerate(nums):
            sheet.cell(row + i, 3).value = number
            sheet.cell(row + i, 3).number_format = ACCOUNTING
        if status == 'not_applicable':
            _write(sheet, row, 4, 'N/A')
            return {'derived_complete': True, 'der_disposition': 'not_applicable',
                    'der_formula_available': False}
        sheet.cell(row, 4).value = f'=C{row}/C{row + 1}'
        sheet.cell(row, 4).number_format = '0.00'
        return {'derived_complete': True, 'der_disposition': 'rendered',
                'der_formula_available': True}

    cells = [sheet[averages[index]] if index in averages else None for index in (0, 1)]
    values = [cell.value if cell is not None else None for cell in cells]
    if any(value in (None, '') for value in values):
        reason = 'missing_average'
    elif any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
        reason = 'unsafe_average'
    elif values[1] == 0:
        reason = 'zero_capital_average'
    else:
        # Formula references are generated only from verified captured footer
        # cells, never source formula strings or recomputed body totals.
        sheet.cell(row, 3).value = '=' + cells[0].coordinate
        sheet.cell(row + 1, 3).value = '=' + cells[1].coordinate
        sheet.cell(row, 4).value = f'=C{row}/C{row + 1}'
        return {'derived_complete': True}
    # Keep derivation availability separate from actual unmapped source counts.
    return {'derived_complete': False, 'derived_reason': reason}


def _l1d_growth(sheet, table, first, last, columns, rows):
    """The reviewed 35-slot source adds account5322 inside the 34-slot reference."""
    order = ['Pendapatan:', '4021', '4013', '5020', '4300', '4199', 'Beban Usaha',
        *[str(code) for code in range(5311, 5323)], '5399', '5400', '4500',
        'Pendapatan Non Usaha', '4501', '4503', '4511', '4599', '4600',
        'Beban Non Usaha', '5405', '5409', '5421', '5499', '5500', '4700']
    if (_l1d_role(table) != 0 or (first, last) != (6, 39)
            or columns != list(range(1, 11)) or len(rows) != len(order)):
        return None
    for values, key in zip(rows, order):
        if key.isdecimal():
            if values[0] != key:
                return None
        elif (values[0] not in ('', None) or values[1] != key
              or any(value not in ('', None) for value in values[2:])):
            return None
    merges = {str(region) for region in sheet.merged_cells.ranges
              if region.min_row <= last and region.max_row >= first}
    if merges != {'A6:B6', 'A12:B12', 'A27:B27', 'A33:B33'}:
        return None
    return first + 18


def _body_plan(sheet, form, first, last, columns, rows, *, growth=None):
    merges = [copy(region) for region in sheet.merged_cells.ranges]
    style_row = next((row for row in range(first, last + 1)
                      if not any(region.min_row <= row <= region.max_row for region in merges)), first)
    if growth is not None:
        for region in merges:
            if region.min_row >= growth:
                region.shift(row_shift=1)
        last += 1
    result = []
    for index, values in enumerate(rows):
        row = first + index if first + index <= last else style_row
        cells = dict(zip(columns, values))
        for region in merges:
            if not region.min_row <= row <= region.max_row:
                continue
            # The inspected account heading is blank code + one description.
            # Do not collapse two nonempty account values into a merged cell.
            if (form != 'l1-d' or region.min_row != region.max_row
                    or (region.min_col, region.max_col) != (1, 2)
                    or cells.get(1) not in ('', None) or 2 not in cells):
                return None, style_row
            cells[1] = cells.pop(2)
        result.append(cells)
    return result, style_row


def _current_l7_header(sheet, sections, period):
    match = re.fullmatch(r'(?:Januari - Desember |0112)([0-9]{4})', period or '')
    if not match:
        return
    caption = f'KOMPENSASI KERUGIAN FISKAL / {match[1]} / TAHUN PAJAK INI - NILAI (Rp)'
    tables = [table for section in sections for table in section.get('tables', [])]
    # The reference's year-bearing slot is blank deliberately. Populate it only
    # from the single captured table whose other headers and literal year agree.
    if len(tables) != 1 or not tables[0].get('complete', True):
        return
    headers = tables[0].get('headers', [])
    reference = [sheet.cell(2, column).value for column in range(1, 10)]
    if reference[7] is not None:
        return
    reference[7] = caption
    if (len(headers) == 9 and len(set(map(_label, headers))) == 9
            and set(map(_label, headers)) == set(map(_label, reference))):
        captured_caption = next(header for header in headers if _label(header) == _label(caption))
        _write(sheet, 2, 8, captured_caption)


def _table_candidates(form, sheet, table, blocks):
    candidates = [(index, _columns(table, sheet, header))
                  for index, (header, _, _) in enumerate(blocks)]
    candidates = [(index, columns) for index, columns in candidates if columns]
    role = (_l1d_role(table) if form == 'l1-d' else
            _l9_role(table) if form == 'l9' else None)
    if role is not None:
        candidates = [(index, columns) for index, columns in candidates if index == role]
    return candidates


def _table_rows_valid(table, rows, count, footer):
    return (rows[count:] == footer and len(rows) == count + len(footer)
            and table.get('source_total', count) in (None, count)
            and not any(len(row) != len(table.get('headers', [])) for row in rows[:count]))


def _table_compatible(table, candidates, rows, count, footer):
    return (table.get('complete', True) and len(candidates) == 1
            and type(count) is int and 0 <= count <= len(rows)
            and _table_rows_valid(table, rows, count, footer))


def _classify_tables(form, sheet, sections, blocks):
    pending = []
    grouped = [[] for _ in blocks]
    source_tables = []
    for section in sections:
        for table in section.get('tables', []):
            source_tables.append(table)
            rows = table.get('rows', [])
            count = table.get('body_row_count', len(rows))
            footer = table.get('footer', [])
            candidates = _table_candidates(form, sheet, table, blocks)
            if not _table_compatible(table, candidates, rows, count, footer):
                pending.append({**table, 'complete': False})
                continue
            index, columns = candidates[0]
            grouped[index].append((table, columns, rows[:count]))
    return pending, grouped, source_tables


def _block_footer_values(sheet, form, header, columns, block):
    money = _money_columns(sheet, form, header, columns, block)
    percentages = {column for column in columns
                   if form == 'l2' and '%' in str(sheet.cell(header, column).value)}
    return money, percentages


def _write_block_body(sheet, form, block, table, rows, body, first, money, percentages, pending):
    for index, cells in enumerate(body):
        row, safe = first + index, True
        for column, value in cells.items():
            if column in percentages:
                safe = _write_percentage(sheet, row, column, value) and safe
            elif column in money:
                subtract = (form == 'l1-d' and _l1d_role(table) == 1 and column == 3
                            and _label(cells.get(2)) == _label(
                                'Dikurangi: Akumulasi penyusutan aset tetap dan inventaris'))
                if form == 'l2':
                    safe = _write_l2_number(sheet, row, column, value, subtract=subtract) and safe
                else:
                    safe = _write_amount(sheet, row, column, value, subtract=subtract,
                                         number_default=form == 'l10-c') and safe
                if form == 'l9' and block >= 2 and column == 8 and _present(value):
                    sheet.cell(row, column).number_format = ACCOUNTING_WHOLE
            elif (form, block) == ('l2', 1) and column in (9, 12):
                safe = _write_l2_number(sheet, row, column, value, monetary=False) and safe
            else:
                _write(sheet, row, column, value)
        if not safe:
            pending.append({**table, 'rows': [rows[index]], 'complete': False})


def _write_block_footer(sheet, form, block, foot, last, extra, percentages, averages):
    footer_safe = True
    for row_offset, column, value, numeric in foot:
        row = last + extra + 1 + row_offset
        if numeric:
            writer = (_write_percentage if column in percentages else
                      _write_l2_number if form == 'l2' else _write_amount)
            footer_safe = writer(sheet, row, column, value) and footer_safe
            if form == 'l9' and block >= 2 and column == 8 and _present(value):
                sheet.cell(row, column).number_format = ACCOUNTING_WHOLE
            if form == 'l11-b' and ((block, column) in ((0, 16), (1, 14))):
                averages[block] = sheet.cell(row, column).coordinate
            if form == 'l9' and block == 0 and row_offset == 0 and column == 8:
                font = copy(sheet.cell(row, column).font)
                font.bold = True
                sheet.cell(row, column).font = font
        else:
            _write(sheet, row, column, value)
    return footer_safe


def _format_l1d_amounts(sheet, first, last, extra):
    for cells in sheet.iter_rows(min_row=first + 1, max_row=last + extra + 1,
                                 min_col=3, max_col=5):
        for cell in cells:
            if cell.value not in (None, ''):
                cell.number_format = ACCOUNTING


def _render_form_block(sheet, form, block, header, first, last, items, pending, deleted,
                       der_row, averages):
    if len(items) != 1:
        pending.extend({**table, 'complete': False} for table, _, _ in items)
        deleted.update(range(first + 1, last + 1))
        return 0, der_row
    table, columns, rows = items[0]
    money, percentages = _block_footer_values(sheet, form, header, columns, block)
    footer_numbers = money | percentages
    foot = _footer_plan(sheet, form, block, table, last + 1, footer_numbers, columns)
    growth = (_l1d_growth(sheet, table, first, last, columns, rows)
              if (form, block) == ('l1-d', 0) else None)
    body, style_row = _body_plan(sheet, form, first, last, columns, rows, growth=growth)
    if foot is None or body is None:
        pending.append({**table, 'complete': False})
        deleted.update(range(first + 1, last + 1))
        return 0, der_row
    extra = max(0, len(rows) - (last - first + 1))
    _grow(sheet, growth if growth is not None else last + 1, extra, style_row)
    occupied = {first + index for index, values in enumerate(rows) if any(map(_present, values))}
    if not occupied:
        occupied.add(first)
    deleted.update(set(range(first, last + extra + 1)) - occupied)
    if form == 'l11-b' and last + 1 <= der_row:
        der_row += extra
    _write_block_body(sheet, form, block, table, rows, body, first, money, percentages, pending)
    if not _write_block_footer(sheet, form, block, foot, last, extra, percentages, averages):
        pending.append({**table, 'rows': table['footer'], 'complete': False})
    if form == 'l1-d' and block == 0:
        _format_l1d_amounts(sheet, first, last, extra)
    return extra, der_row


def _apply_l11b_controls(sheet, form, sections, fields):
    if form != 'l11-b':
        return fields, False
    return _l11b_control_extension(sheet, fields, sections)


def _shift_l11b_der(form, der_row, averages, l11b_controls_mapped, dom_header_mapped):
    if form == 'l11-b' and (l11b_controls_mapped or dom_header_mapped):
        # Shift actual captured footer coordinates BEFORE constructing
        # formulas; never rely on openpyxl translating existing formulas.
        der_row += 2
        averages = {index: re.sub(r'[0-9]+$', lambda match: str(int(match[0]) + 2), address)
                    for index, address in averages.items()}
    return der_row, averages


def _apply_form_extensions(sheet, form, sections, fields, derived, dom_header_mapped, pending):
    if form == 'l11-a':
        dom_section = _dom_attachment_section(form, sections, dom_header_mapped, pending)
        before = sum(field.get('group') == _L11A_RECAP_GROUP and field.get('field') == ''
                     for field in fields)
        fields = _l11a_recap_extension(sheet, fields, dom_section=dom_section)
        if dom_section is not None:
            after = sum(field.get('group') == _L11A_RECAP_GROUP and field.get('field') == ''
                        for field in fields)
            if before > after:
                derived['mapped_dom_recap_fields'] = before - after
    if form == 'l10-c':
        fields = _l10c_control_extension(sheet, fields, sections)
    if form in ('l10-c', 'l11-b'):
        dom_section = _dom_attachment_section(form, sections, dom_header_mapped, pending)
        fields, mapped_question = _dom_attachment_question(sheet, form, fields, dom_section)
        if mapped_question:
            derived['mapped_dom_question_fields'] = 1
    return fields, derived


def _apply_projection_reason(form, sections, derived, header_mapped):
    # A projected section that is still partial (for example a form whose detail
    # grids have no provable cell value) must never be reported as a complete
    # worksheet; keep the reason separate from the unresolved audit counts.
    reason = next((section.get('projection_reason') for section in sections
                   if section.get('projection_complete') is False), None)
    if reason is not None and not header_mapped:
        if form == 'l11-b':
            if 'der_formula_available' not in derived:
                derived['der_formula_available'] = derived.get('derived_complete') is True
            if derived.get('derived_reason'):
                derived['der_formula_reason'] = derived['derived_reason']
        derived = {**derived, 'derived_complete': False, 'derived_reason': reason}
    if header_mapped:
        derived = {**derived, 'mapped_native_header_fields': 2}
    return derived


def _apply_l10c_unprojected(form, sections, fields, derived):
    if form != 'l10-c' or not any(section.get('projection_complete') is False
                                  for section in sections):
        return fields, derived
    # The populated row candidate has no approved destination for header
    # controls or the unproved radio. Count identities without inventing
    # display values, and preserve PARTIAL even if its inventory is absent.
    derived = {'derived_complete': False, 'derived_reason': 'unprojected_l10c_controls'}
    identities = {(field.get('group'), field.get('field'), field.get('label'))
                  for field in fields}
    for section in sections:
        if section.get('projection_complete') is not False:
            continue
        for field in section.get('projection_unresolved_fields', []):
            identity = (field.get('group'), field.get('field'), field.get('label'))
            if identity not in identities:
                fields.append(dict(zip(('group', 'field', 'label'), identity)))
                identities.add(identity)
    return fields, derived


def _l11c_is_redundant_only(pending, source_tables, grouped, fields, report):
    return (not pending and len(source_tables) == 1 and len(grouped[0]) == 1
            and report.get('reviewed_redundant_fields', 0) == len(fields)
            and len({field.get('field') for field in fields}) == len(fields))


def _finish_template_form(sheet, form, sections, fields, pending, blocks, grouped, source_tables,
                          derived, der_receipt, l11b_controls_mapped, dom_header_mapped,
                          header_mapped):
    if form in ('l1-d', 'l2', 'l3', 'l4', 'l6', 'l7', 'l9', 'l10-a', 'l10-c', 'l11-a', 'l11-b'):
        # Approved display-only omission. Keep unresolved audit counts and the
        # unchanged checkpoint; never promote an unmapped form to COMPLETE.
        report = _clean_report(fields, pending, form=form, source_tables=source_tables, **derived)
        if form == 'l11-b' and der_receipt is not None:
            report['reviewed_mapping_complete'] = (
                len(sections) == 1 and sections[0].get('projection_complete') is True
                and l11b_controls_mapped and report.get('derived_complete') is True
                and report.get('der_disposition') in ('rendered', 'not_applicable', 'hidden')
                and report['unmapped_fields'] == 0
                and report.get('retained_evidence_tables') == 1
                and report.get('other_unmapped_tables') == report.get('other_unmapped_rows') == 0)
            report['reviewed_mapping_status'] = ('complete_with_retained_evidence'
                if report['reviewed_mapping_complete'] else 'unresolved')
        return report
    if form == 'l11-c':
        report = _clean_report(fields, pending, form=form, source_tables=source_tables, **derived)
        # Suppress duplicated DOM page text only when the sole leftovers are
        # the two known redundant HEADER controls. Unsupported controls or
        # source tables remain visible raw evidence; audit stays PARTIAL.
        if _l11c_is_redundant_only(pending, source_tables, grouped, fields, report):
            return report
        raw = _raw_evidence(sheet, sections, fields, pending,
                            blocks[0][1] + 2 * dom_header_mapped)
        return {**raw, **_reviewed_omissions(form, fields, source_tables), **derived}
    return _raw_evidence(sheet, sections, fields, pending, blocks[0][1] if blocks else 2)


def _write_der_header(sheet, der_row):
    _write(sheet, der_row, 1, 'PERHITUNGAN DER')
    _write(sheet, der_row, 2, 'Jumlah Saldo Rata-Rata Utang')
    _write(sheet, der_row + 1, 2, 'Jumlah Saldo Rata-Rata Modal')
    sheet.cell(der_row, 4).number_format = '0.00'


def render_template_form(sheet, form, sections, *, period=None):
    form = form.casefold()
    if form == 'induk':
        return _induk(sheet, sections)
    if form == 'l8':
        return _l8(sheet, sections)
    _accounting_format(sheet, form)
    if form == 'l7':
        _current_l7_header(sheet, sections, period)
    der_row, averages = 26, {}
    if form == 'l11-b':
        _write_der_header(sheet, der_row)
    blocks = BLOCKS[form]
    fields = [field for section in sections for field in section.get('fields', [])]
    fields = _scalar_fields(sheet, form, fields)
    if form == 'l6':
        _thin_grid(sheet, 2, 8, 2)
    pending, grouped, source_tables = _classify_tables(form, sheet, sections, blocks)
    offset, deleted, l3_boundary = 0, set(), 5
    for block, ((header, first, last), items) in enumerate(zip(blocks, grouped)):
        if (form, block) == ('l3', 1):
            l3_boundary += offset
        extra, der_row = _render_form_block(
            sheet, form, block, header + offset, first + offset, last + offset,
            items, pending, deleted, der_row, averages)
        offset += extra
    if form == 'l3':
        fields, deleted = _l3_overseas_controls(sheet, fields, l3_boundary, deleted)
    der_row, averages = _compact_layout(sheet, form, deleted, der_row, averages)
    fields, dom_header_mapped = _dom_header_extension(sheet, form, fields, sections)
    fields, l11b_controls_mapped = _apply_l11b_controls(sheet, form, sections, fields)
    der_row, averages = _shift_l11b_der(form, der_row, averages,
                                        l11b_controls_mapped, dom_header_mapped)
    der_receipt = sections[0].get('l11b_der_display') if len(sections) == 1 else None
    derived = _l11b_der(sheet, der_row, averages, receipt=der_receipt) if form == 'l11-b' else {}
    if dom_header_mapped:
        derived['mapped_dom_header_fields'] = 2
    if l11b_controls_mapped:
        derived.update(mapped_native_header_fields=2, mapped_native_question_fields=1)
    fields, header_mapped = _native_header_extension(sheet, form, fields, sections)
    fields, derived = _apply_form_extensions(
        sheet, form, sections, fields, derived, dom_header_mapped, pending)
    derived = _apply_projection_reason(form, sections, derived, header_mapped)
    fields, derived = _apply_l10c_unprojected(form, sections, fields, derived)
    return _finish_template_form(
        sheet, form, sections, fields, pending, blocks, grouped, source_tables,
        derived, der_receipt, l11b_controls_mapped, dom_header_mapped, header_mapped)
