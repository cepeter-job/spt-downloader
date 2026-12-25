"""Source-bound corporate presentation with separately proved form branches."""
from coretax_contract_literals import PPH_UNDER_OVERPAYMENT_SECTION, TAXPAYER_AGGREGATE_FIELD, TAX_YEAR_OR_PART_LABEL
from copy import deepcopy  # noqa: F401 - re-exported for moved form slices.
from datetime import datetime, timedelta, timezone  # noqa: F401
from decimal import Decimal, DecimalException, localcontext  # noqa: F401
from fractions import Fraction  # noqa: F401
from hashlib import sha256  # noqa: F401
from itertools import islice  # noqa: F401
import json
import math  # noqa: F401 - re-exported for moved form slices.
import re

from coretax_json import (ORIGIN, CORPORATE_COUNTRY_REFERENCE_URL, JsonSafetyError,  # noqa: F401
                          CORPORATE_L3_REFERENCE_URLS, CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL,
                          CORPORATE_L4_GRID_URL, CORPORATE_L4_FOOTER_URL,
                          CORPORATE_L11A_REFERENCE_URLS, CORPORATE_L11A_GRID_URLS,
                          CORPORATE_REFERENCE_REQUESTS, CORPORATE_L10_REFERENCE_URLS,
                          CORPORATE_L4_REFERENCE_URLS, L4_CATALOG_MAX_BYTES, CORPORATE_L2_REFERENCE_URLS,  # noqa: F401
                          L10A_CATALOG_MAX_BYTES,
                          CORPORATE_L9_REFERENCE_URLS, CORPORATE_INDUK_REFERENCE_URLS,  # noqa: F401
                          INDUK_RATE_CATALOG_MAX_BYTES,
                          CORPORATE_L10A_GRID_URL,
                          _CorporateNumber, _UnsupportedMetadata, _corporate_json,
                          _corporate_request_key, _corporate_integer,
                          _corporate_rows, _corporate_table,
                          _select_reference_version, _reference_consumer_order, _reference_locale)  # noqa: F401
from coretax_masa_bindings import _decimal, _number, _evidence  # noqa: F401
from coretax_build_pins import DECEMBER_7_CORPORATE_BUILDS, load_build_pins, resolve_role_url  # noqa: F401
from coretax_corporate_projection_base import _MAX_INTEGER  # noqa: F401 - re-exported for moved form slices.

# Resolved through the role so a rotation that renames a chunk is followed
# without a release; the reviewed default applies until the overlay records
# a new filename for that role.
CIT_SOURCE = resolve_role_url('cit', ORIGIN + '/returnsheets/id-ID/525.4e63a9d496f5561d.js')
MAIN_SOURCE = resolve_role_url('main', ORIGIN + '/returnsheets/id-ID/main.cc3b47ac53bd3440.js')
VENDOR_SOURCE = resolve_role_url('vendor', ORIGIN + '/returnsheets/id-ID/vendor.c32c4ee39d966e30.js')

def _presence_evidence(value, path, *, missing=False):
    """Preserve absence only at a caller's already reviewed optional leaf.

    This is evidence encoding, not a new source admission or default rule.
    The caller continues to validate source shape and render its nullish value.
    """
    if missing:
        if value is not None:
            raise ValueError('Missing corporate source leaf has a value')
        return {'path': path, 'type': 'missing', 'value': None}
    return _evidence(value, path)


def _corporate_pins(urls):
    # Imported inside the call so a test or a mid-run overlay that replaces
    # ``load_build_pins`` is followed; a module-level import would freeze the
    # reviewed snapshot and silently ignore the override.
    from coretax_build_pins import load_build_pins
    pins = load_build_pins()
    return {url: pins[url] for url in urls if url in pins}


def _current_urls():
    """Resolve the three corporate roles at call time.

    A rotation can move a chunk mid-run; the observer re-measures and records
    the new filename, so a consumer holding import-time URLs would compare the
    fresh proof against a retired URL and refuse.
    """
    from coretax_json import _current_corporate_reference_sources
    return _current_corporate_reference_sources()

BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE))
L7_NEGATIVE_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
L7_OWNER_CHAIN = ['rshshr-corporate-income-tax-return', 'rshshr-citr-l7-form',
                  'rsh-citr-l7-grid1', 'p-table', 'table']
L11C_BUILD_DIGESTS = {**BUILD_DIGESTS, **_corporate_pins((VENDOR_SOURCE,))}
L10C_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L1D_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L3_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L11A_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L8_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L11B_HYDRATED_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
L10B_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L10B_KIND = 'corporate-l10b-nondisplay-v1'
L10B_ROOT = 'L10bFormData'
L10B_KEYS = tuple('Question' + suffix for suffix in
    ('1a', '1b', '1c', '1d', '2a', '2b', '2c', '3a', '3b', '3c', '3d', '3e', '4a', '4b', '4c'))
INDUK_ROOT = 'MainFormData'
# The reviewed identity slots, spelled exactly as
# coretax_badan_template._INDUK_IDENTITY declares them. A caption is never a
# binding: every slot below also names the payload control it is read from.
INDUK_IDENTITY_FIELDS = (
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
)
INDUK_UNPROJECTED_REASON = 'unprojected_induk_captions'
L10A_ROOT = 'DeclarationTransactionRelatedParties'
L10A_GRID_ENDPOINT = CORPORATE_L10A_GRID_URL
L10A_GRID_NAME = 'L10-A/l10a-grid'
L10A_REACQUIRED_KIND = 'corporate-l10a-reacquired-v1'
# The pinned L10-A panel owns no scalar body control: it remembers the declared
# root but only re-reads PeriodYear/CollectorTin from outer baseFormData.
# All worksheet body data belongs to the independent l10a-grid response.
# Columns and captions are read from that owner's initColumn()/ngOnChanges.
L10A_COLUMNS = ('Name', 'TIN', 'Country', 'RelationshipCode', 'BusinessActivity',
                'TypeOfTransaction', 'TransactionValue', 'PricingMethod', 'ReasonPricingMethod')
# Row 2 of the approved L10-A sheet, in the reviewed grid order.
L10A_HEADERS = ['Nama', 'NPWP/TIN', 'Negara', 'BENTUK HUBUNGAN', 'Kegiatan Usaha',
                'Jenis Transaksi', 'NILAI TRANSAKSI (Rupiah)',
                'METODE PENENTUAN HARGA TRANSFER YANG DIGUNAKAN', 'ALASAN PENGGUNAAN METODE']


L6_ROOT = 'FiscalYearIncomeTax'
# Approved Angsuran PPh 25 captions in template order (rows 2..8, column B).
L6_FIELDS = (
    ('IncomeAsTheBasisOfInstallment',
     '1. PENGHASILAN YANG MENJADI DASAR PENGHITUNGAN ANGSURAN'),
    ('FiscalLossCompensation',
     '2. KOMPENSASI KERUGIAN FISKAL (Diisi dari Formulir Lampiran-07 Jumlah Kompensasi '
     'Kerugian Fiskal Tahun Pajak Berjalan)'),
    ('TaxableIncome', '3. PENGHASILAN KENA PAJAK'),
    ('IncomeTaxPayable', '4. PPh YANG TERUTANG'),
    ('TaxCreditWitheld',
     '5. KREDIT PAJAK TAHUN PAJAK YANG LALU ATAS PENGHASILAN YANG TERMASUK DALAM '
     'ANGKA 1 YANG DIPOTONG/DIPUNGUT PIHAK LAIN'),
    ('IncomeTaxSelfpaid', '6. PPh YANG HARUS DIBAYAR SENDIRI'),
    ('FollowingFiscalYear', '7. ANGSURAN PPh PASAL 25'),
)
# Non-display edit markers the pinned L6 owner always submits next to the values.
L6_EDIT_FLAGS = ('IncomeAsTheBasisOfInstallmentEdited', 'IncomeTaxPayableEdited',
                 'TaxCreditWitheldEdited')

L9_ROOT = 'RecapitulationFiscalDepreciationAmortization'
# Approved L9 recap totals: template sheet rows 226..228 and 259..261 hold these
# six captions in column A and the amount in column H. Each one is the payload
# control the pinned owner's `getFormData()` emits for that slot.
L9_FIELDS = (
    ('TotalFiscalDepreciationTangible', 'JUMLAH PENYUSUTAN FISKAL'),
    ('TotalCommercialDepreciationTangible', 'JUMLAH PENYUSUTAN KOMERSIAL'),
    ('DiferencesDepreciationTangible', 'SELISIH PENYUSUTAN'),
    ('TotalFiscalAmortization', 'JUMLAH AMORTISASI FISKAL'),
    ('TotalCommercialAmortization', 'JUMLAH AMORTISASI KOMERSIAL'),
    ('DiferencesAmortization', 'SELISIH AMORTISASI'),
)
# The pinned owner's twelve per-group grid totals, in `TotalTable1..12` order:
# tables 1..7 are the tangible groups, 8..12 the intangible ones.
L9_TABLE_TOTALS = tuple('TotalTable' + str(index) for index in range(1, 13))
L9_KEYS = frozenset([name for name, _ in L9_FIELDS] + list(L9_TABLE_TOTALS))
# Only the two differences may be negative; every other control is a sum.
L9_SIGNED = frozenset(('DiferencesDepreciationTangible', 'DiferencesAmortization'))
L9_UNPROJECTED_REASON = 'unprojected_l9_grid_rows'
# The twelve grid requests the observer declares, in the order it appends them.
L9_GRIDS = tuple(
    ('L9/' + suffix + '/' + group, ORIGIN + '/returnsheet/api/loadcit/' + suffix)
    for suffix, groups in (
        ('l9-table-1-grid', ('Group 1', 'Group 2', 'Group 3', 'Group 4', 'Other Group')),
        ('l9-table-2-grid', ('Permanent', 'Non-permanent')),
        ('l9-table-3-grid', ('Group 1', 'Group 2', 'Group 3', 'Group 4', 'Other Group')))
    for group in groups)
L9_GRID_HEADERS = ['KODE HARTA', 'KELOMPOK/JENIS HARTA', 'BULAN/TAHUN PEROLEHAN',
    'BIAYA PEROLEHAN (Rp)', 'NILAI SISA BUKU FISKAL PADA AWAL TAHUN (Rp)',
    'METODE PENYUSUTAN/AMORTISASI / KOMERSIAL', 'METODE PENYUSUTAN/AMORTISASI / FISKAL',
    'PENYUSUTAN/AMORTISASI FISKAL TAHUN INI (Rp)', 'KETERANGAN']
L9_GRID_SPANS = [[7, 1, 1]]
L9_GRID_COLUMNS = ('GroupAssetType', 'GroupAssetType', 'MonthYearAcquisition',
    'AcquisitionPrice', 'RemainingBeginningValue', 'MethodCommercial', 'MethodFiscal',
    'FiscalYearValue', 'Notes')
L9_ROW_METADATA = frozenset(('GroupType', 'CodeOfAsset', 'RecordId', 'Index', 'Action'))
L9_REFERENCE_KINDS = ('TANGIBLE_ASSET', 'COMMERCIAL_METHOD', 'FISCAL_METHOD',
                      'GROUP_OF_BUILDINGS', 'INTANGIBLE_ASSET')
L9_DETAIL_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
INDUK_SUBMITTED_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
# Caption-only template slots bind the actual amount input, NOT the radio
# control whose question shares its label. See the pinned submitted proof.
INDUK_SUBMITTED_FIELDS = (
    ('D. PENGHITUNGAN PPh', 'NetIncomeBeforeTax', '4. Penghasilan Neto Fiskal sebelum Fasilitas Pajak'),
    ('D. PENGHITUNGAN PPh', 'IncomeTaxInAYear', '12. PPh Terutang'),
    ('E. PENGURANG PPh TERUTANG', 'TotalIncomeTaxOverseas', '13. Apakah terdapat kredit pajak yang dibayarkan di luar negeri dan/atau dipotong/pungut oleh pihak lain? / Tidak / Ya'),
    ('E. PENGURANG PPh TERUTANG', 'InstallmentOfIncome', '14. Angsuran PPh Pasal 25'),
    ('E. PENGURANG PPh TERUTANG', 'NoticeOfCollection', '15. Surat Tagihan Pajak PPh Pasal 25 (hanya pokok pajak)'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'UnderpaymentIncomeTax', '17.a. PPh yang Kurang/Lebih Bayar'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'TotalApprovalInstallment', '17.b. Apakah terdapat Surat Keputusan Persetujuan Pengangsuran atau Penundaan Pembayaran Pajak? / Tidak / Ya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'IncomeTaxMustPaid', '17.c. PPh yang masih harus dibayar atau lebih dibayar'),
)
# Original fixed-point no-activity submitted profile. These three inputs
# are predicates, never aliases for the blank-name amount caption controls.
INDUK_INACTIVE_SELECTORS = ('IsIncomeSubject', 'IsIncomeExcluded', 'IsIncomeTaxDeduction')
INDUK_INACTIVE_FIELDS = (
    ('C. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN YANG TIDAK TERMASUK OBJEK PAJAK',
     'TotalIncomeSubject',
     '2. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang dikenakan PPh yang bersifat final? * / Tidak / Ya'),
    ('C. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN YANG TIDAK TERMASUK OBJEK PAJAK',
     'TotalIncomeExcluded',
     '3. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang tidak termasuk objek pajak? * / Tidak / Ya'),
    ('E. PENGURANG PPh TERUTANG', 'TotalIncomeTaxDeduction',
     '16. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan? * / Tidak / Ya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'UnderpaymentIncomeDueAmended',
     '18.b. PPh yang kurang atau lebih bayar karena pembetulan'),
)




L11C_ROOT, L11C_BODY = 'L11CFormData', 'ForeignPrivateDebtReports'
L11C_AMOUNTS = ('DebtPrincipalBeginningOfYear', 'AdditionOfDebtPrincipal',
    'SubstractionOfDebtPrincipal', 'DebtPrincipalEndOfYear', 'AmountOfInterest',
    'BorrowingCostOtherThanInterest')
L11C_TOTALS = ('TotalDebtPrincipalBeginningOfYear', 'TotalAdditionOfDebtPrincipal',
    'TotalSubstractionOfDebtPrincipal', 'TotalDebtPrincipalEndOfYear', 'TotalInterest',
    'TotalBorrowingCostOtherThanInterest')
L11C_COLUMNS = ('NameOfCreditor', 'AddressOfCreditor', 'CountryOfCreditor', 'Currency',
    'EndOfYearRate', *L11C_AMOUNTS[:4], 'LoanStartDate', 'LoanDueDate', 'InterestRate',
    *L11C_AMOUNTS[4:], 'LoanAllocation')
L11C_HEADERS = ['NO.', 'PEMBERI PINJAMAN / NAMA', 'PEMBERI PINJAMAN / ALAMAT',
    'PEMBERI PINJAMAN / NEGARA/YURISDIKSI', 'MATA UANG / KODE', 'MATA UANG / KURS AKHIR TAHUN',
    'POKOK UTANG (Rp) / AWAL TAHUN', 'POKOK UTANG (Rp) / MUTASI / PENAMBAHAN',
    'POKOK UTANG (Rp) / MUTASI / PENGURANGAN', 'POKOK UTANG (Rp) / AKHIR TAHUN',
    'JANGKA WAKTU PINJAMAN / Tanggal Mulai', 'JANGKA WAKTU PINJAMAN / Tanggal Jatuh Tempo',
    'BUNGA / TINGKAT (%)', 'BUNGA / JUMLAH (Rp)',
    'BIAYA TERKAIT PEROLEHAN PINJAMAN SELAIN BUNGA (Rp)', 'PERUNTUKAN PINJAMAN']
L11C_SPANS = [[1, 5, *([1] * 10)]]
L11B_ROOT = 'L11BFormData'
# Only the first four literal controls have a stable submitted/manual branch.
# EBITDA, its quarter and conditional Part II remain explicit omissions.
L11B_FIELDS = (
    ('CommercialNettIncome', '1. PENGHASILAN NETO KOMERSIAL'),
    ('DepreciationAndAmortizationExpenses', '2. BEBAN PENYUSUTAN DAN AMORTISASI'),
    ('IncomeTaxExpense', '3. BEBAN PAJAK PENGHASILAN'),
    ('BorrowingCostExpense', '4. BEBAN BIAYA PINJAMAN'),
)
L11B_COST_ROW = ('Name', 'AverageDebtBalances', 'BorrowingCostAmount',
                 'BorrowingCostThatCanBeDeducted', 'BorrowingCostThatAreNotDeductible')
L11B_COST_HEADERS = ['PEMBERI PINJAMAN', 'Saldo Rata-Rata Utang', 'Biaya Pinjaman (Bunga)',
    'Biaya Pinjaman Yang Dapat Diperhitungkan', 'Biaya Pinjaman Yang Tidak Dapat Diperhitungkan']
L11B_PART_II_GROUP = 'II. PERBANDINGAN ANTARA UTANG DAN MODAL (DEBT TO EQUITY RATIO)'
L11B_GROUPS = ('A. PENGHITUNGAN RATA-RATA SALDO UTANG',
              'B. PENGHITUNGAN SALDO RATA-RATA MODAL', 'III. PENGHITUNGAN BIAYA PINJAMAN')
L11B_MONTH_HEADERS = (
    ['PEMBERI PINJAMAN / ' + label for label in ('Nomor Identitas', 'Nama', 'Hubungan')]
    + ['SALDO UTANG TIAP AKHIR BULAN (Rp) / ' + label for label in
       [*[f'Bulan - {month}' for month in range(1, 13)], 'RATA-RATA']],
    ['RINCIAN MODAL'] + ['SALDO MODAL TIAP AKHIR BULAN (Rp) / ' + label for label in
       [*[f'Bulan - {month}' for month in range(1, 13)], 'RATA-RATA']],
)


def l11b_tables(part_ii):
    indices = (0, 1, 2) if part_ii else (2,)
    return [{'component': f'rsh-citr-l11b-form-grid{index + 1}',
             'headers': list((*L11B_MONTH_HEADERS, L11B_COST_HEADERS)[index]),
             'source_structure': {'form': 'L11-B', 'component': f'rsh-citr-l11b-form-grid{index + 1}',
                                  'groups': ([L11B_PART_II_GROUP] if index < 2 else []) + [L11B_GROUPS[index]]},
             'footer_spans': [[3, *([1] * 13)]] if index == 0 else [[1] * (14 if index == 1 else 5)]}
            for index in indices]
# getFormData reads n.TotalBorrowingCosts, which is not a FormGroup control:
# undefined is omitted by JSON. A present alias (even null) is unreviewed.
L11B_KEYS = frozenset({
    *(name for name, _ in L11B_FIELDS), 'Ebitda', 'Ebitda25',
    'DebtBalanceAverage', 'TotalDebtBalanceAverage', 'EquityBalanceAverage',
    'TotalEquityBalanceAverage', 'DebtToEquityRatio', 'BorrowingCosts',
    'TotalBorrowingCosts', 'IsDocumentListForm', 'IsEbitdaManuallyEdited'})
L7_ROOT = 'CalculationOfFiscalLossCompensation'
L7_BODY = 'FiscalNetProfitAndLossCompensation'
L7_SUFFIXES = ('YearMinus4', 'YearMinus3', 'YearMinus2', 'YearMinus1', 'YearCurrent', 'YearNext')
L2_ROOT, L2_AFFILIATES = 'ListOfOwnership', 'InvestmentList'
L2_SHAREHOLDERS = 'ListOfShareholders'
L2_TOTALS = ('TotalPaidInCapital', 'TotalPaidInCapitalPercentage', 'TotalDividend',
             'TotalDebt', 'TotalReceivable')
L2_UNPROJECTED_REASON = 'unprojected_l2_owner_rendering'
L2_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
L2_SHAREHOLDER_HEADERS = ['NO.', 'NAMA', 'ALAMAT', 'NEGARA', 'NPWP/NIK', 'Jabatan',
    'Modal Disetor / NILAI (Rp)', 'Modal Disetor / %', 'DIVIDEN/PEMBAGIAN LABA(Rp)']
L2_SHAREHOLDER_SPANS = [[1, 5, 1, 1, 1]]
L2_COMPONENTS = ('rsh-citr-l2-form-grid1', 'rsh-citr-l2-form-grid2')
L2_GROUPS = (
    'A. DAFTAR PEMEGANG SAHAM/PEMILIK MODAL DAN JUMLAH DIVIDEN/PEMBAGIAN LABA YANG DIBAGIKAN SERTA DAFTAR SUSUNAN PENGURUS DAN KOMISARIS',
    'B. DAFTAR PENYERTAAN MODAL, UTANG, DAN/ATAU PIUTANG PADA PERUSAHAAN AFILIASI')
# Block B's approved Rupiah template headers.
L2_AFFILIATE_HEADERS = ['NO.', 'NAMA', 'NEGARA', 'NPWP/NIK',
    'PENYERTAAN MODAL / NILAI (Rp)', 'PENYERTAAN MODAL / %',
    'UTANG / NILAI (Rp)', 'UTANG / TAHUN', 'UTANG / BUNGA UTANG/TAHUN',
    'PIUTANG / NILAI (Rp)', 'PIUTANG / TAHUN', 'PIUTANG / BUNGA UTANG/TAHUN']
L2_AFFILIATE_SPANS = [[1, 5, 1, 2, 1, 2]]
# L9 recap amounts are stored verbatim by the owner while the twelve reduction
# operands are whole-rupiah `Math.round` results, so a recap total may carry at
# most cents and may differ from its operand sum by a strictly sub-rupiah
# fractional remainder. See `project_l9`.
L9_CENTS = Decimal('0.01')
L9_SUB_UNIT = Decimal(1)


def _integer(value):
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l7_numeric_type')
    try:
        number = _decimal(value)
        if abs(number) > _MAX_INTEGER or number != number.to_integral_value():
            raise _UnsupportedMetadata('unsupported_corporate_l7_numeric_precision')
        return int(number)
    except DecimalException:
        raise _UnsupportedMetadata('unsupported_corporate_l7_numeric_precision') from None


def _year(value):
    if (type(value) not in (str, _CorporateNumber) or len(value) > 32
            or not re.fullmatch(r'[0-9]+', value) or not 1900 <= int(value) <= 2100):
        raise _UnsupportedMetadata('unsupported_corporate_l7_year')
    return int(value)






L8_ROOT = 'CalculationFacilitiesIncomeTaxRateReduction'
L8_HEADERS = ['NO.', 'DESKRIPSI', 'AMOUNT (Rupiah)']
_L8_GROUP = ('PERHITUNGAN FASILITAS PENGURANGAN TARIF PPh BAGI WAJIB PAJAK BADAN DALAM NEGERI '
             'BERDASARKAN PASAL 31E AYAT (1) UNDANG-UNDANG PPh')
_L8_KEYS = (
    'GrossTurnOver',
    'TaxableIncomeShareOfGrossCirculationGrantedFacility',
    'TaxableIncomeShareOfGrossCirculationNotGrantedFacility',
    'IncomeTaxPayableFromTaxableIncomeShareOfGrossCirculationGrantedFacility',
    'IncomeTaxPayableFromTaxableIncomeShareOfGrossCirculationNotGrantedFacility',
    'TotalIncomeTax',
)
_L8_CAPTIONS = (
    'Jumlah Peredaran Bruto',
    'Penghasilan Kena Pajak',
    'Penghasilan Kena Pajak dari bagian peredaran bruto yang memperoleh fasilitas',
    'Penghasilan Kena Pajak dari bagian peredaran bruto yang tidak memperoleh fasilitas',
    'Pajak Terutang',
    'PPh Terutang atas Penghasilan Kena Pajak dari bagian peredararan bruto yang memperoleh fasilitas',
    'PPh Terutang atas Penghasilan Kena Pajak dari bagian peredararan bruto yang tidak memperoleh fasilitas',
)
_L8_SPANS = ((1, 2), (1, 1, 1), (1, 2), (1, 1, 1), (1, 1, 1), (1, 2), (1, 1, 1), (1, 1, 1))


def _l8_integer(value):
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l8_numeric_type')
    try:
        number = _decimal(value)
    except DecimalException:
        raise _UnsupportedMetadata('unsupported_corporate_l8_numeric_precision') from None
    # Exact integral tokens only: no fractional truncation, no signed zero,
    # no overflow. Negative integers are legitimate (loss-making returns).
    if (abs(number) > _MAX_INTEGER or number != number.to_integral_value()
            or number.is_zero() and number.is_signed()):
        raise _UnsupportedMetadata('unsupported_corporate_l8_numeric_precision')
    return int(number)




L10C_ROOT = 'L10cFormData'
L10C_BODY = 'ListTaxHavenCountry'
L10C_HEADERS = ['NO.', 'NAMA MITRA TRANSAKSI', 'Jenis Transaksi', 'NEGARA',
                'NILAI TRANSAKSI (RUPIAH)']
_L10C_COLUMNS = ('NameOfTransactionPartner', 'TypeOfTransaction', 'CountryCode', 'TransactionValue')
L10C_UNPROJECTED_REASON = 'unprojected_l10c_controls'
_L10C_QUESTION = ('II. PENENTUAN HARGA TRANSAKSI DI ATAS, DITENTUKAN DENGAN MENGGUNAKAN '
                  'PRINSIP KEWAJARAN DAN KELAZIMAN USAHA')


# Exact decoded public provider bytes reviewed on 2026-12-07. A rotated
# custody pin alone does not authorize this additional renderer.
L10C_CONTROL_KIND = 'corporate-l10c-controls-v2'
L10C_CONTROL_BUILDS = dict(DECEMBER_7_CORPORATE_BUILDS)














# Closed primary-source form contracts. Expected rows and evidence are
# enumerated from admitted original operands, not from projector results.
def _closed_form_expectation(kind, event, *, tables, fields, values, section_facts=None, report_facts=None):
    table_contracts = []
    for table in tables:
        table_contracts.append({
            'name': table['name'], 'rows': len(table['rows']),
            'metadata_digest': _corporate_contract_digest({k: v for k, v in table.items() if k != 'rows'}),
            'rows_digest': _l3_stream_digest(table['rows'])})
    return {'version': 1, 'kind': kind, 'primary_sequence': event['sequence'],
            'tables': table_contracts, 'fields_count': len(fields),
            'fields_digest': _corporate_contract_digest(fields),
            'ledger_count': len(values), 'ledger_digest': _l3_stream_digest(values),
            'section_facts': section_facts or {}, 'report_facts': report_facts or {}}


def _closed_form_complete(section, report, contract, coverage, events, binding, *, primary_sequence, kinds):
    if (not isinstance(section, dict) or not isinstance(report, dict)
            or section.get('name') != report.get('form') or report.get('kind') not in kinds
            or not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1
            or contract.get('kind') != report['kind'] or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence
            or not isinstance(coverage, dict) or coverage.get('complete') is not True
            or not isinstance(events, list) or not isinstance(binding, dict)):
        return False
    try:
        proof = (binding['raw_negative_projection'] if report['kind'] == 'corporate-l7-stable-negative-v1'
                 else binding['projection'])
        if any(report.get(k) != proof.get(k) for k in ('kind', 'builds', 'route')):
            return False
        event_map = {}
        for item in events:
            if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
                return False
            event_map[item['sequence']] = item
        if primary_sequence not in event_map:
            return False
        tables, expected, fields, values = section['tables'], contract['tables'], section['fields'], report['values']
        if (not isinstance(tables, list) or not isinstance(expected, list) or len(tables) != len(expected)
                or not isinstance(fields, list) or not isinstance(values, list)
                or type(contract.get('fields_count')) is not int or contract['fields_count'] != len(fields)
                or type(contract.get('ledger_count')) is not int or contract['ledger_count'] != len(values)
                or _corporate_contract_digest(fields) != contract.get('fields_digest')):
            return False
        for table, spec in zip(tables, expected, strict=True):
            if (not isinstance(table, dict) or not isinstance(spec, dict)
                    or table.get('name') != spec.get('name') or not isinstance(table.get('rows'), list)
                    or type(spec.get('rows')) is not int or len(table['rows']) != spec['rows']
                    or _corporate_contract_digest({k: v for k, v in table.items() if k != 'rows'}) != spec.get('metadata_digest')
                    or _l3_stream_digest(table['rows']) != spec.get('rows_digest')):
                return False
        # Optional profile facts are exact, not merely truthy. Unknown or
        # newly introduced facts cannot silently change the reviewed report.
        report_facts = {k: v for k, v in report.items() if k not in ('form', 'kind', 'builds', 'route', 'values')}
        section_facts = {k: section[k] for k in ('projection_complete', 'projection_reason',
                          'projection_unresolved_fields', 'l11b_der_display') if k in section}
        if (_corporate_contract_digest(report_facts) != _corporate_contract_digest(contract['report_facts'])
                or _corporate_contract_digest(section_facts) != _corporate_contract_digest(contract['section_facts'])):
            return False
        for entry in values:
            seq = entry['response_sequence']
            if type(seq) is not int or seq not in event_map:
                return False
            if entry.get('container') == ['Payload', 'CurrentFormData'] and seq != primary_sequence:
                return False
        return _l3_stream_digest(values) == contract.get('ledger_digest')
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        return False












L4_ROOT = 'ListOfIncomeSubjectToFinalTaxAndNonTaxableObject'
L4_GRID_NAME = 'L4/l4-table-a-grid'
L4_FINAL_TABLE = 'L4/final-income'
L4_EXCLUDED_TABLE = 'L4/non-taxable-object'
# Approved block headers, spelled exactly as the template header rows 2 and 8.
L4_A_HEADERS = ['NPWP PEMOTONG/PEMUNGUT', 'NAMA PEMOTONG/PEMUNGUT', 'KODE OBJEK PAJAK',
    'OBJEK PAJAK', 'DASAR PENGENAAN PAJAK (Rupiah)', 'TINGKAT (%)',
    'PPH FINAL TERUTANG (Rupiah)']
L4_B_HEADERS = ['NO.', 'KODE', 'JENIS PENGHASILAN', 'SUMBER PENGHASILAN',
    'PENGHASILAN BRUTO(Rp)']
# Physical source footer cells, not template-expanded seven/five-cell rows.
# The pinned ui-grid has spacing disabled; the offline B row has a blank No.
# cell followed by the three-column JUMLAH label and its amount.
L4_A_SPANS = [[4, 1, 1, 1]]
L4_B_SPANS = [[1, 3, 1]]
L4_ROOT_FIELDS = frozenset(('TotalTaxBase', 'TotalFinalIncomeTaxPayable',
    'TotalFinalIncomeTaxPayableUsd', 'TotalGrossIncome', 'ListOfIncomeExcludedFromIncomeTax'))
L4_FOOTER_FIELDS = frozenset(('TaxBase', 'IncomeTax', 'TaxBaseUsd', 'IncomeTaxUsd'))








L4_CATALOG_KINDS = ('TAX_OBJECT_CODE', 'INCOME_EXCLUDED_FROM_TAX_FOR_CIT')
L4_REACQUIRED_KIND = 'corporate-l4-reacquired-v1'
L4_POPULATED_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
_L4_A_COLUMNS = ('TIN', 'Name', 'TaxObjectCode', 'TaxBase', 'TaxRate', 'IncomeTax')
_L4_A_METADATA = frozenset(('TaxObject', 'TaxBaseUsd', 'IncomeTaxUsd', 'Index',
                            'RecordId', 'IsManually', 'TableSource', 'Action'))
# Withholding-slip-sourced L4 A rows carry these extra read-only fields. They are
# not projected into any destination; they are evidenced as unused row metadata
# only, so their presence must not force a whole-record fallback.
_L4_A_EXTRA_METADATA = frozenset(('WithholdingDate', 'WithholdingSlipsAggregateIdentifier'))
_L4_B_COLUMNS = ('TaxObjectCode', 'TypeOfIncome', 'IncomeSource', 'GrossIncome')






# Non-displayed USD metadata (row TaxBaseUsd/IncomeTaxUsd, root
# TotalFinalIncomeTaxPayableUsd/TotalTaxBaseUsd, footer TaxBaseUsd/IncomeTaxUsd)
# carries finite, nonnegative exchange-rate precision up to eight decimal places.
# It is validated but never rendered or summed; the original lexeme is preserved.
_L4_USD_DECIMALS = 8














INDUK_RATE_KIND = 'corporate-induk-submitted-rate-v4'
INDUK_DEPENDENT_KIND = 'corporate-induk-submitted-dependent-v5'
INDUK_FISCAL_KIND = 'corporate-induk-submitted-fiscal-v6'
INDUK_AMENDMENT_KIND = 'corporate-induk-submitted-amendment-v7'
INDUK_INDEPENDENT_KIND = 'corporate-induk-submitted-capabilities-v8'
INDUK_LIVE_KIND = 'corporate-induk-submitted-controls-v9'
_INDUK_INDEPENDENT_KINDS = (INDUK_INDEPENDENT_KIND, INDUK_LIVE_KIND)
_INDUK_FISCAL_KINDS = (INDUK_FISCAL_KIND, INDUK_AMENDMENT_KIND)
_INDUK_DEPENDENT_KINDS = (INDUK_DEPENDENT_KIND, *_INDUK_FISCAL_KINDS)
INDUK_AMENDMENT_FIELDS = (
    (PPH_UNDER_OVERPAYMENT_SECTION, 'ReplacementPrevious', 'Ganti SPT sebelumnya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'UnderpaymentIncomeInAmended',
     '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan / Ganti SPT sebelumnya'),
    INDUK_INACTIVE_FIELDS[-1],
)
INDUK_AMENDMENT_CONTROLS = ('UnderpaymentIncomeInAmended', 'UnderpaymentIncomeDueAmended',
                            'ReplacementPrevious:absent')
_INDUK_RATE_KINDS = (INDUK_RATE_KIND, *_INDUK_DEPENDENT_KINDS)
_INDUK_REVIEWED_KINDS = (*_INDUK_RATE_KINDS, *_INDUK_INDEPENDENT_KINDS)
INDUK_FISCAL_FIELDS = (
    ('D. PENGHITUNGAN PPh', 'FiscalNetIncomeAfterTax', '7. Penghasilan Neto Fiskal Setelah Fasilitas Pajak'),
    ('D. PENGHITUNGAN PPh', 'TaxableIncome', '9. Penghasilan Kena Pajak'),
)
INDUK_RATE_BUILDS = dict(L10C_CONTROL_BUILDS)
# The CIT consumer is byte-identical to the original v9 review. The new
# MAIN/VENDOR tuple is reviewed only for Induk's existing v9 controls.
_INDUK_ROTATED_BUILDS = {
    ORIGIN + '/returnsheets/id-ID/525.98aaab04bf61e25a.js':
        'cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239',
    ORIGIN + '/returnsheets/id-ID/main.56a6958fa8bb8c88.js':
        '7aff60dd70bb9fdd3c743ad5ea461bd2df6a2b9e85625a168714d374c0bb8055',
    ORIGIN + '/returnsheets/id-ID/vendor.090ea4e2199d5b65.js':
        'dc8528623b2fc4b6ce3503734f1f2c45a2ac0015985f034101c6157e923cae50',
}
_INDUK_RATE_FIELD = ('D. PENGHITUNGAN PPh', 'TaxRate', '11. Tarif Pajak *')
_INDUK_RATE_CODES = frozenset(('TX01', 'TX02', 'TX03', 'TX04'))
















_INDUK_L13C_ROOT = 'L13CListOfTaxFacilityOfCorporateIncomeTaxReduction'












_INDUK_CONTRACT_KINDS = ('corporate-induk-v1', 'corporate-induk-submitted-v2',
                         'corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS)
_INDUK_BASE_IDENTITY = ('PeriodYear', 'PeriodMonthStart', 'PeriodMonthEnd', 'ReturnSheetModel',
                        'TIN', 'Name', 'Email', 'PhoneNumber')

















L10A_LABELS = {'Country': 'COUNTRY_CODE',
               'TypeOfTransaction': 'TRANSACTION_TYPE', 'PricingMethod': 'PRICING_METHOD'}
# The relationship code is not exposed as a live reference request; the portal
# resolves it from its own reviewed enum. Pinned from the portal's
# RELATIONSHIP_TYPE catalog (Pasal 18 ayat (4) huruf a-c, Pasal 9 ayat (1)).
L10A_RELATIONSHIP_LABELS = {
    'CIT_RT_01': 'Hubungan istimewa karena kepemilikan saham/ penyertaan sebagaimana '
                 'diatur oleh Pasal 18 ayat (4) huruf a UU Pajak Penghasilan',
    'CIT_RT_02': 'Hubungan istimewa karena penguasaan sebagaimana diatur oleh '
                 'Pasal 18 ayat (4) huruf b UU Pajak Penghasilan',
    'CIT_RT_03': 'Hubungan istimewa karena hubungan keluarga sebagaimana diatur oleh '
                 'Pasal 18 ayat (4) huruf c UU Pajak Penghasilan',
    'CIT_RT_04': 'Hubungan istimewa karena pengendalian sebagaimana diatur oleh '
                 'Pasal 9 ayat (1) Perjanjian Penghindaran Pajak Berganda (tax treaty) '
                 'antara Indonesia dengan negara domisili pihak yang mempunyai '
                 'hubungan istimewa dengan wajib pajak',
}
L10A_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)






_REVIEWED_UNFILTERED_GRID_SIZES = (10, 50)


def _reviewed_unfiltered_grid_query(query, record_id, offset, *, size=None, reason):
    """Admit the exact observed unfiltered read and one stable page size."""
    if (not isinstance(query, dict) or type(offset) is not int or offset < 0
            or type(query.get('Rows')) is not int or query['Rows'] not in _REVIEWED_UNFILTERED_GRID_SIZES
            or size is not None and query['Rows'] != size
            or offset % query['Rows']):
        raise _UnsupportedMetadata(reason)
    expected = {'ReturnSheetRecordId': record_id, 'First': offset, 'Rows': query['Rows'],
                'SortField': '', 'SortOrder': 1, 'Filters': [], 'LanguageId': 'id-ID'}
    if _corporate_request_key(query) != _corporate_request_key(expected):
        raise _UnsupportedMetadata(reason)
    return expected




_L4_REVIEWED_GRID_SIZES = (10, 25, 50, 100, 250, 500)








def _corporate_contract_digest(value):
    # Only already-validated JSON DTOs. Type-sensitive canonical bytes also
    # distinguish bool from int and preserve the order of duplicate rows.
    return sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()






























































def apply_projections(sections, observed_forms, *, root, payload, record, event, country_packets=None,
                      reference_packets=None, auxiliary_packets=None, grid_packets=None, contracts=None):
    """Replace only explicitly declared semantic sections after packet safety."""
    projected = []
    for binding, section in zip(observed_forms, sections):
        if 'projection' not in binding:
            continue  # Preserve old evidence-leaf captures and caller contracts.
        # An Induk binding that also declares extra evidence roots is left as
        # plain evidence: only the reviewed single-root form is projected.
        if binding['name'] == 'Induk':
            if binding.get('paths') == [[INDUK_ROOT]]:
                projected.append(_apply_induk(binding, section, observed_forms, root=root,
                    payload=payload, record=record, event=event, reference_packets=reference_packets or {},
                    auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L10-A':
            projected.append(_apply_l10a(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event, grid_packets=grid_packets or {},
                reference_packets=reference_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L6':
            projected.append(_apply_l6(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event))
            continue
        if binding['name'] == 'L2':
            projected.append(_apply_l2(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event, reference_packets=reference_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L10-B':
            projected.append(_apply_l10b(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event))
            continue
        if binding['name'] == 'L11-A':
            projected.append(_apply_l11a(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {},
                auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L3':
            projected.append(_apply_l3(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {},
                auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L1-A':
            projected.append(_apply_l1a(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L1-D':
            projected.append(_apply_l1d(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L8':
            projected.append(_apply_l8(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L4':
            projected.append(_apply_l4(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, auxiliary_packets=auxiliary_packets or {},
                reference_packets=reference_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L9':
            projected.append(_apply_l9(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {},
                auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L11-C':
            projected.append(_apply_l11c(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, country_packets=country_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L11-B':
            projected.append(_apply_l11b(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L10-C':
            projected.append(_apply_l10c(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {}, contracts=contracts))
            continue
        proof = binding['projection']
        if (binding['name'] != 'L7' or not isinstance(proof, dict)
                or set(proof) != {'kind', 'builds', 'route', 'locale', 'tables'}
                or proof['kind'] != 'corporate-l7-v1'
                or proof['builds'] != _corporate_pins(_current_urls()[:2])
                or proof['route'] != event['frame_url'] or proof['locale'] != 'id-ID'
                or not isinstance(proof['tables'], list) or len(proof['tables']) != 1
                or binding.get('paths') != [[L7_ROOT]] or binding.get('grids', [])
                or binding.get('responses', []) or binding.get('dependencies', [])):
            raise _UnsupportedMetadata('unsupported_corporate_semantic_binding')
        fields = record.get('source_fields', {})
        route = (ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
            str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                    fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))))
        literal_model = record.get('meta', {}).get('Model SPT')
        model = ('NORMAL' if literal_model == 'Normal' else 'AMENDMENT'
                 if isinstance(literal_model, str) and re.fullmatch(r'Amendment [0-9]{3}', literal_model) else None)
        if (proof['route'] not in (route, route + '?view=true') or record.get('source_status') != 'SPT Dilaporkan'
                or payload.get('ReturnSheetStatusCode') != 'SUBMITTED'
                or model is None or payload.get('ReturnSheetModel') != model
                or fields.get('ReturnSheetModel') != literal_model
                or 'Induk' not in [form['name'] for form in observed_forms[:observed_forms.index(binding)]]):
            raise _UnsupportedMetadata('unverified_corporate_l7_submitted_lifecycle')
        if 'PreviousFormData' not in payload:
            raise _UnsupportedMetadata('missing_corporate_l7_previous_encoding')
        previous = payload['PreviousFormData']
        if previous is not None:
            if type(previous) is not str:
                raise _UnsupportedMetadata('unsupported_corporate_l7_previous_encoding')
            try:
                previous = _corporate_json(previous)
            except JsonSafetyError:
                raise _UnsupportedMetadata('unsupported_corporate_l7_previous_encoding') from None
            if previous is not None and not isinstance(previous, dict):
                raise _UnsupportedMetadata('unsupported_corporate_l7_previous_shape')
        table = proof['tables'][0]
        if (not isinstance(table, dict) or set(table) != {'component', 'headers', 'footer_spans'}
                or table['component'] != 'rsh-citr-l7-grid1'):
            raise _UnsupportedMetadata('unverified_corporate_l7_grid_owner')
        main = root.get('MainFormData')
        if not isinstance(main, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l7_source_shape')
        negative = _integer(main.get('NetIncomeBeforeTax')) < 0
        if negative:
            proof = _l7_negative_profile(binding, root=root, payload=payload, record=record,
                                         event=event, route=route, table=table)
        result = project_l7(root.get(L7_ROOT), main_form=root.get('MainFormData'),
            period_year=payload.get('PeriodYear'), headers=table['headers'], footer_spans=table['footer_spans'],
            tax_type=fields.get('TaxTypeCode'), locale=proof['locale'])
        section['tables'] = [result['table']]
        if negative:
            # Typed originals retain their actual source owner. Absence is not
            # a null leaf and therefore belongs only in the presence report.
            for values, prefix, owner, keys in (
                    (main, ['MainFormData'], 'current',
                     ('TaxYear', 'IsIncomeUnder', 'IsIncomeSolely', 'IsCarriedForward')),
                    (root, [], 'current', ('TaxType',)),
                    (payload, [], 'primary', ('PeriodYear', 'ReturnSheetStatusCode',
                     'ReturnSheetModel', 'PreviousFormData', 'LastSubmittedFormData'))):
                for key in keys:
                    entry = _evidence(values[key], prefix + [key])
                    entry.update(source=owner, rule='retained-original-raw-negative-predicate',
                                 destination={'table': 'L7', 'control': 'stable-raw-negative'})
                    result['provenance'].append(entry)
        for entry in result['provenance']:
            entry.update(response_sequence=event['sequence'], container=(['Payload']
                if entry.get('source') == 'primary' else ['Payload', 'CurrentFormData']))
        if contracts is not None:
            contracts['L7'] = _l7_source_contract(root, payload, event, proof['kind'])
        projected.append({'form': 'L7', 'kind': proof['kind'], 'builds': dict(proof['builds']),
                          'route': proof['route'], 'values': result['provenance'],
                          **({'presence_facts': [{'response_sequence': event['sequence'],
                              'container': ['Payload'], 'path': ['IsCarriedForward'], 'present': False,
                              'rule': 'outer-carry-absent/current-induk-enable'}]} if negative else {})})
    return projected


# Static captions/control ownership from the pinned L1-D source; no source defaults.
_L1D_BALANCE_ROWS = [[('group', 'body', None, 'Aset Lancar', None),
  ('amount', 'body', '1101', 'Kas dan Setara Kas', 'AC1101'),
  ('amount', 'body', '1122', 'Piutang Usaha - Pihak Ketiga', 'AC1122'),
  ('amount', 'body', '1123', 'Piutang Usaha - Pihak yang Mempunyai Hubungan Istimewa', 'AC1123'),
  ('amount', 'body', '1124', 'Piutang Lainnya - Pihak Ketiga', 'AC1124'),
  ('amount', 'body', '1125', 'Piutang Lainnya - Pihak yang Mempunyai Hubungan Istimewa', 'AC1125'),
  ('amount', 'body', '1131', 'Cadangan Kerugian Penurunan Nilai - Aset Lancar', 'AC1131'),
  ('amount', 'body', '1181', 'Aset Kontrak', 'AC1181'),
  ('amount', 'body', '1200', 'Investasi', 'AC1200'),
  ('amount', 'body', '1401', 'Persediaan', 'AC1401'),
  ('amount', 'body', '1421', 'Beban Dibayar di Muka', 'AC1421'),
  ('amount', 'body', '1422', 'Uang Muka', 'AC1422'),
  ('amount', 'body', '1423', 'Pajak Dibayar di Muka', 'AC1423'),
  ('amount', 'body', '1499', 'Aset lancar lainnya', 'AC1499'),
  ('group', 'body', None, 'Aset Tidak Lancar', None),
  ('amount', 'body', '1501', 'Piutang Jangka Panjang', 'AC1501'),
  ('amount', 'body', '1521', 'Aset tetap dan inventaris', 'AC1521'),
  ('amount', 'body', '1522', 'Dikurangi: Akumulasi penyusutan aset tetap dan inventaris', 'AC1522'),
  ('amount',
   'body',
   '1551',
   'Investasi pada Perusahaan Asosiasi, Ventura Bersama dan Anak Perusahaan',
   'AC1551'),
  ('amount', 'body', '1599', 'Investasi Jangka Panjang Lainnya', 'AC1599'),
  ('amount', 'body', '1600', 'Aset Tak Berwujud', 'AC1600'),
  ('amount', 'body', '1601', 'Dikurangi : Akumulasi Amortisasi-Aset Tak Berwujud', 'AC1601'),
  ('amount', 'body', '1611', 'Aktiva Pajak Tangguhan', 'AC1611'),
  ('amount', 'body', '1651', 'Klaim atas pengembalian pajak', 'AC1651'),
  ('amount', 'body', '1658', 'Cadangan Kerugian Penurunan Nilai - Aset Tidak Lancar', 'AC1658'),
  ('amount', 'body', '1698', 'Aset Tidak Lancar Lainnya', 'AC1698'),
  ('footer_total', 'footer', '1700', 'Jumlah Aset', 'AC1700')],
 [('group', 'body', None, 'Liabilitas Jangka Pendek', None),
  ('amount', 'body', '2102', 'Utang Usaha - Pihak Ketiga', 'AC2102'),
  ('amount', 'body', '2103', 'Utang Usaha - Pihak yang Mempunyai Hubungan Istimewa', 'AC2103'),
  ('amount', 'body', '2111', 'Utang Bunga', 'AC2111'),
  ('amount', 'body', '2186', 'Liabilitas Kontrak', 'AC2186'),
  ('amount', 'body', '2187', 'Liabilitas Sewa Jangka Pendek', 'AC2187'),
  ('amount', 'body', '2191', 'Utang Pajak', 'AC2191'),
  ('amount', 'body', '2192', 'Utang Dividen', 'AC2192'),
  ('amount', 'body', '2195', 'Beban yang Masih Harus Dibayar', 'AC2195'),
  ('amount', 'body', '2201', 'Utang Bank Jangka Pendek', 'AC2201'),
  ('amount', 'body', '2202', 'Utang Jangka Panjang yang Jatuh Tempo dalam Satu Tahun', 'AC2202'),
  ('amount', 'body', '2203', 'Pendapatan Diterima di Muka', 'AC2203'),
  ('amount', 'body', '2228', 'Liabilitas Jangka Pendek Lainnya', 'AC2228'),
  ('group', 'body', None, 'Liabilitas Jangka Panjang', None),
  ('amount', 'body', '2301', 'Utang Bank Jangka Panjang', 'AC2301'),
  ('amount', 'body', '2303', 'Utang Jangka Panjang-Pihak Ketiga', 'AC2303'),
  ('amount',
   'body',
   '2304',
   'Utang Jangka Panjang - Pihak yang Mempunyai Hubungan Istimewa',
   'AC2304'),
  ('amount', 'body', '2312', 'Liabilitas Sewa Jangka Panjang', 'AC2312'),
  ('amount', 'body', '2321', 'Liabilitas Pajak Tangguhan', 'AC2321'),
  ('amount', 'body', '2322', 'Liabilitas Imbalan Kerja', 'AC2322'),
  ('amount', 'body', '2998', 'Liabilitas Jangka Panjang Lainnya', 'AC2998'),
  ('body_total', 'body', '2999', 'Jumlah Liabilitas', 'AC2999'),
  ('group', 'body', None, 'Ekuitas', None),
  ('amount', 'body', '3102', 'Modal Saham', 'AC3102'),
  ('amount', 'body', '3120', 'Tambahan Modal Disetor', 'AC3120'),
  ('amount', 'body', '3200', 'Laba Ditahan', 'AC3200'),
  ('amount', 'body', '3297', 'Pendapatan Komprehensif Lainnya', 'AC3297'),
  ('amount', 'body', '3298', 'Ekuitas Lainnya', 'AC3298'),
  ('body_total', 'body', '3299', 'Jumlah Ekuitas', 'AC3299'),
  ('footer_total', 'footer', '3300', 'Jumlah Liabilitas dan Ekuitas', 'AC3300')]]

_L1D_FIELDS = ('Amount', 'NonTaxableObject', 'SubjectToFinalTax', 'NonFinal',
               'PositiveFiscalCorrection', 'NegativeFiscalCorrection', 'FinalAmount')
L1D_OMISSION_LAYOUT = 'absent-5322-34x10-v1'
_L1D_ORDER = ['Pendapatan:', '4021', '4013', '5020', '4300', '4199', 'Beban Usaha',
    *[str(code) for code in range(5311, 5323)], '5399', '5400', '4500',
    'Pendapatan Non Usaha', '4501', '4503', '4511', '4599', '4600',
    'Beban Non Usaha', '5405', '5409', '5421', '5499', '5500', '4700']
_L1D_HEADERS = [['KODE AKUN', 'NAMA AKUN', 'NILAI KOMERSIAL', 'TIDAK TERMASUK OBJEK PAJAK',
    'DIKENAKAN PPh BERSIFAT FINAL', 'OBJEK PAJAK TIDAK FINAL', 'PENYESUAIAN FISKAL POSITIF',
    'PENYESUAIAN FISKAL NEGATIF', 'KODE PENYESUAIAN FISKAL', 'NILAI FISKAL'],
    ['KODE AKUN', 'NAMA AKUN', 'NILAI'], ['KODE AKUN', 'NAMA AKUN', 'NILAI']]
_L1D_ASSET_CALC = ['1101', '1122', '1123', '1124', '1125', '-1131', '1181', '1200', '1401',
    '1421', '1423', '1422', '1499', '1501', '1521', '-1522', '1551', '1599',
    '1600', '-1601', '1611', '1651', '-1658', '1698']
_L1D_DEBT_CALC = ['2102', '2103', '2111', '2186', '2187', '2191', '2192', '2195',
    '2201', '2202', '2203', '2228', '2301', '2303', '2304', '2312', '2322', '2321', '2998']
_L1D_EQUITY_CALC = ['3102', '3120', '3200', '3297', '3298']
_L1D_UNCHANGED = {'4021', '4199', '4501', '4503', '4511', '4599'}
_L1D_SUBTOTALS = {'4300', '5400', '4500', '4600', '5500', '4700'}
_L1D_MASKS = {'NonTaxableObject', 'SubjectToFinalTax',
              'PositiveFiscalCorrection', 'NegativeFiscalCorrection'}









# Submitted BC01 L1-A layout, independently observed on the owned Coretax panel.
L1A_KIND = 'corporate-l1a-submitted-v1'
L1A_ROOT = 'L1aFormData'
L1A_WIDTHS = (10, 3, 3)
L1A_COUNTS = (47, 33, 29)
_L1A_ORDER = ('Penjualan', 4002, 4003, 4004, 'Dikurangi :', 4011, 4012, 4013, 4020,
    'Harga Pokok Penjualan (HPP)', 5001, 5003, 5007, 5008, 5009, 5020, 4300, 4199,
    'Beban Usaha', *range(5311, 5323), 5399, 5400, 4500, 'Pendapatan Non Usaha',
    4501, 4503, 4511, 4599, 4600, 'Beban Non Usaha', 5405, 5409, 5421, 5499, 5500, 4700)
_L1A_SUBTOTALS = {4004, 4020, 5020, 4300, 5400, 4500, 4600, 5500, 4700}
_L1A_BALANCES = (
    (('Aset Lancar', (1101, 1122, 1123, 1124, 1125, 1131, 1181, 1200, 1401, 1421, 1423, 1405, 1422, 1499)),
     ('Aset Tidak Lancar', (1501, 1520, 1523, 1524, 1529, 1530, 1531, 1533, 1534, 1551, 1599,
                           1600, 1601, 1611, 1651, 1658, 1698))),
    (('Liabilitas Jangka Pendek', (2102, 2103, 2111, 2186, 2187, 2191, 2192, 2195, 2201, 2202, 2203, 2228)),
     ('Liabilitas Jangka Panjang', (2301, 2303, 2304, 2312, 2322, 2321, 2998, 2999)),
     ('Ekuitas', (3102, 3120, 3200, 3297, 3298, 3299))),
)
_L1A_BALANCE_CAPTIONS = {
    1131: 'Cadangan Kerugian Penurunan Nilai - Aset Tidak Lancar',
    1421: 'Biaya Dibayar di Muka',
    1405: 'Aset yang Dimiliki Untuk Dijual',
    1422: 'Pendapatan Diterima di Muka',
    1520: 'Properti Investasi',
    1523: 'Tanah dan Bangunan',
    1524: 'Dikurangi : Akumulasi Penyusutan-Tanah dan Bangunan',
    1529: 'Aset Tetap Lainnya',
    1530: 'Dikurangi : Akumulasi Penyusutan-Aset Tetap Lainnya',
    1531: 'Aset Biologis',
    1533: 'Aset Hak Guna',
    1534: 'Dikurangi: Akumulasi Penyusutan - Aset Hak Guna',
    2312: 'Liabilitas Sewa Jangka Pendek',
}
_L1A_SIGN_REVERSED_ASSETS = {1131, 1524, 1530, 1534, 1601, 1658}
_L1A_TREE_FIELDS = (*_L1D_FIELDS[:6], 'CorrectionCode', _L1D_FIELDS[-1])












_L3_ROOT = 'ListIncomeTaxWithheldByOtherParties'
_L3_OWNERS = ('rsh-citr-l3-grid1', 'rshshr-citr-l3-grid2')
_L3_GROUPS = ('A. PENGHASILAN DARI LUAR NEGERI', 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN')
_L3_HEADERS = [['NO.', 'PEMOTONG PAJAK / NAMA', 'PEMOTONG PAJAK / NEGARA',
    'TANGGAL TRANSAKSI/PEMBAYARAN PPh', 'JENIS PENGHASILAN', 'PENGHASILAN NETO (RUPIAH)',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / NILAI (Rp)',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / MATA UANG',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / NILAI DALAM MATA UANG ASING',
    'JUMLAH KREDIT PAJAK YANG DAPAT DIPERHITUNGKAN (Rp)'],
    ['NO.', 'NAMA PEMOTONG/PEMUNGUT', 'NPWPW PEMOTONG/PEMUNGUT', 'Jenis Pajak',
     'DASAR PENGENAAN PAJAK (Rupiah)', 'PPH YANG DIPOTONG/DIPUNGUT (Rupiah)',
     'BUKTI POTONG/SSP/SSPCP - NOMOR', 'BUKTI POTONG/SSP/SSPCP - TANGGAL']]
_L3_FOOTER_SPANS = [[[1, 4, 1, 1, 2, 1]], [[4, 1, 1, 2] for _ in range(3)]]
_L3_SCALARS = ('OverseasTotalNetIncome', 'OverseasTotalTaxPayable', 'OverseasTotalTaxCredit',
    'OverseasRefundPreviousYear', 'OverseasTotalCalculatedCurrentYear', 'OtherPartiesTotalTaxBase',
    'OtherPartiesIncomeTaxWithheld', 'OtherPartiesIncomeTaxWithheldUsd',
    'OtherPartiesOverseasIncomeTax', 'OtherPartiesTotalCredit', 'OtherPartiesTotalCreditUsd')
_L3_A_FIELDS = ('Name', 'CountryCode', 'DateOfTransaction', 'IncomeCode', 'NetIncome',
    'PayableRupiah', 'PayableCurrency', 'AmountForeignCurrency', 'CreditCalculated')
_L3_B_FIELDS = ('Name', 'TIN', 'TaxType', 'TaxBase', 'IncomeTax',
    'WithholdingSlipsNumber', 'WithholdingSlipsDate')
_L3_B_METADATA = ('IncomeTaxUsd', 'IsManually', 'TableSource', 'Index', 'Action')
# The pinned L3-B grid emits rows from these two source grids (plus manual rows
# with a null TableSource). Any other TableSource is unproved and refuses.
_L3_B_TABLE_SOURCES = frozenset((None, 'EBUPOTBPU_GRID', 'TAXPAYER_ACCOUNTING'))
# The two pinned source grids a non-manual (grid-sourced) row may name.
_L3_B_GRID_SOURCES = frozenset(('EBUPOTBPU_GRID', 'TAXPAYER_ACCOUNTING'))
_L3_B_ROW_FIELDS = frozenset(('RecordId', *_L3_B_FIELDS))
_L3_B_EXTENDED_FIELDS = _L3_B_ROW_FIELDS | frozenset(_L3_B_METADATA)
_L3_LABELS = ('COUNTRY_CODE', 'CURRENCY', 'FOREIGN_INCOME_TYPE_CIT', 'TAX_TYPE_BY_OTHER_PARTIES')
# The pinned L3-B grid emits these two bare aliases as well as catalog codes.
# The resolved code must still bind through the observed catalog.
_L3_B_TAX_TYPE_BARE_LABELS = {'Pasal 22': 'ARTICLE22', 'Pasal 23': 'ARTICLE23'}
_L3_CAPTIONS = (
    'PENGEMBALIAN/PENGURANGAN PAJAK PENGHASILAN LUAR NEGERI (PASAL 24) YANG TELAH DIKREDITKAN UNTUK TAHUN SEBELUMNYA',
    'JUMLAH PAJAK PENGHASILAN YANG DIBAYAR DI LUAR NEGERI YANG DAPAT DIPERHITUNGKAN DALAM TAHUN BERJALAN')
# The portal renamed these two header-only controls to English in the reviewed
# redeploy. The worksheet labels stay the approved Indonesian template text; only
# the structural layout proof accepts either exact source pair.
_L3_LAYOUT_CAPTIONS = (
    _L3_CAPTIONS,
    ('REFUND/DEDUCTION OF CREDITED OVERSEAS INCOME TAXES(ARTICLE 24) THAT HAS BEEN CREDITED FOR PREVIOUS YEAR',
     'TOTAL INCOME TAX PAID IN OVERSEAS THAT CAN BE CALCULATED IN CURRENT YEAR'))
















def _current_induk_visibility(payload, main, flag, proof):
    """Pinned callback plus an owned enabled form may bind an absent outer flag."""
    current = main.get(flag) if isinstance(main, dict) else None
    if type(current) is not _CorporateNumber or _decimal(current) != 1:
        return False
    if flag not in payload:
        return proof.get('visibility_binding') == 'current-induk-enabled-v1'
    outer = payload[flag]
    return type(outer) is _CorporateNumber and _decimal(outer) == 1


def _active_grid_payload(source):
    """The pinned Data/TotalRecords consumer ignores only this null envelope slot."""
    return (isinstance(source, dict) and set(source) in (
        {'Data', 'TotalRecords'}, {'Data', 'TotalRecords', 'Index'})
        and source.get('Index') is None)


def _unused_grid_index(source, event, form):
    if 'Index' not in source:
        return []
    return [{**_evidence(None, ['Index']), 'response_sequence': event['sequence'],
             'container': ['Payload'], 'rule': 'unused-null-envelope-index',
             'destination': {'table': form, 'metadata': 'Index'}}]


def _l3_digest_add(digest, item):
    """Hash one canonical JSON item; newline cannot occur unescaped in JSON."""
    digest.update(json.dumps(item, ensure_ascii=True, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode('ascii'))
    digest.update(b'\n')


def _l3_stream_digest(items):
    digest = sha256()
    for item in items:
        _l3_digest_add(digest, item)
    return digest.hexdigest()












# Active L11-A consumers in the pinned corporate build; no taxpayer defaults.
_L11A_ROOT = 'L11AFormData'
_L11A_ENTERTAINMENT_ONLY = 'corporate-l11a-entertainment-only-v1'
_L11A_COSTS = ('ResidencyCost', 'HealthServiceCost', 'EducationCost', 'WorshipCost',
               'TransportationCost', 'SportsCost')
_L11A_RECAP = ('LocationAddress', 'NumberOfDecreeOfSpecificAreasDetermination',
    'DateOfDecreeOfSpecificAreasDetermination', 'NumberOfDecreeOfExtensificationOfSpecificAreasDetermination',
    'DateOfDecreeOfExtensificationOfSpecificAreasDetermination', *_L11A_COSTS, 'TotalAmountofCosts')
_L11A_CAPTIONS = ('Alamat Lokasi', 'Nomor Surat Keputusan Penetapan Daerah Tertentu',
    'Tanggal Surat Keputusan Penetapan Daerah Tertentu',
    'Nomor Surat Keputusan Perpanjangan Penetapan Daerah Tertentu',
    'Tanggal Surat Keputusan Perpanjangan Penetapan Daerah Tertentu',
    'Biaya yang dikeluarkan untuk tempat tinggal, termasuk perumahan untuk pegawai dan keluarganya',
    'Biaya yang dikeluarkan untuk pelayanan kesehatan',
    'Biaya yang dikeluarkan untuk pendidikan bagi pegawai dan keluarganya',
    'Biaya yang dikeluarkan untuk peribadatan',
    'Biaya yang dikeluarkan untuk pengangkutan bagi pegawai dan keluarganya',
    'Biaya yang dikeluarkan untuk olahraga bagi pegawai dan keluarganya, tidak termasuk golf, '
    'power boating, pacuan kuda, dan terbang layang', 'Jumlah Biaya yang dikeluarkan')
_L11A_GROUP = ('IV.B RINCIAN PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN '
               'YANG DIBERIKAN BERKENAAN DENGAN PELAKSANAAN PEKERJAAN DI DAERAH TERTENTU')
_L11A_FIELDS = [
    ('Index', 'RecipientIdentityNumber', 'RecipientName', 'RecipientAddress', 'RecipientDate',
     'RecipientFormAndTypeOfPromotionCost', 'RecipientAmountOfPromotionCost', 'RecipientDescription',
     'IncomeTax', 'WithholdingSlipNumber'),
    ('EntertainmentDate', 'EntertainmentPlace', 'EntertainmentAddress', 'EntertainmentType',
     'EntertainmentAmount', 'PartnerName', 'PartnerPosition', 'PartnerCompanyName', 'PartnerTypeOfBusiness', 'Description'),
    ('Index', 'IdentityNumber', 'Name', 'Address', 'DebtCeiling', 'UncollectibleDebt', 'DeductionMethod', 'TypeOfFulfillment'),
    ('TypeOfTangibleAssets', 'YearOfAcquisition', 'AcquisitionValue', 'UpToPreviousYear', 'CurrentYear', 'UpToCurrentYear'),
    ('Index', 'IdentityNumber', 'Name', 'Address', 'AmountBeginning', 'AmountEnd', 'AmountInterestCurrentYear', 'Category')]
_L11A_HEADERS = [
    ['No.', 'NOMOR IDENTITAS PENERIMA', 'NAMA PENERIMA', 'ALAMAT PENERIMA', 'TANGGAL', 'JENIS BIAYA',
     'NILAI (Rp.)', 'KETERANGAN', 'PPh YANG DIPOTONG/DIPUNGUT (Rp.)Rp.)', 'NOMOR BUKTI POTONG'],
    ['TANGGAL PEMBERIAN ENTERTAINMENT', 'TEMPAT PEMBERIAN ENTERTAINMENT', 'ALAMAT PEMBERIAN ENTERTAINMENT',
     'JENIS PEMBERIAN ENTERTAINMENT', 'NILAI PEMBERIAN ENTERTAINMENTRp.)', 'NAMA RELASI USAHA',
     'JABATAN RELASI USAHA', 'NAMA PERUSAHAAN RELASI USAHA', 'JENIS USAHA RELASI USAHA', 'DESKRIPSI'],
    ['No.', 'NOMOR IDENTITAS', 'NAMA DEBITUR', 'ALAMAT', 'PLAFON PIUTANG',
     'PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH', 'METODE PEMBEBANAN',
     'JENIS DOKUMEN PEMBUKTIAN PEMENUHAN PERSYARATAN'],
    ['NO.', 'JENIS HARTA BERWUJUD', 'TAHUN PEROLEHAN', 'NILAI PEROLEHAN', 'PENYUSUTAN / S.D. TAHUN LALU',
     'PENYUSUTAN / PENYUSUTAN TAHUN INI', 'PENYUSUTAN / S.D. TAHUN INI'],
    ['No.', 'NOMOR IDENTITAS', 'NAMA DEBITUR', 'ALAMAT', 'NILAI KREDIT KURANG LANCAR AWAL TAHUN BUKU',
     'NILAI KREDIT KURANG LANCAR AKHIR TAHUN BUKU', 'JUMLAH BUNGA PADA TAHUN BUKU (AKRUAL)', 'KATEGORI']]
_L11A_LABELS = {'RecipientFormAndTypeOfPromotionCost': 'TYPE_OF_PROMOTION_COST',
    'TypeOfTangibleAssets': 'TANGIBLE_ASSET_INCLUDING_BUILDINGS', 'Category': 'NON_PERFORMING_LOAN_CATEGORY',
    'DeductionMethod': 'DEDUCTION_METHOD', 'TypeOfFulfillment': 'TYPE_OF_FULFILLMENT'}
_L11A_MONEY = {'RecipientAmountOfPromotionCost', 'IncomeTax', 'EntertainmentAmount', 'DebtCeiling',
    'UncollectibleDebt', 'AcquisitionValue', 'UpToPreviousYear', 'CurrentYear', 'UpToCurrentYear',
    'AmountBeginning', 'AmountEnd', 'AmountInterestCurrentYear'}
_L11A_ENDPOINTS = {index: f'l11a-table-{index + 1}-grid' for index in (0, 1, 2, 4)}
_L11A_OWNERS = ('rshshr-citr-l11a-grid1', 'rshshr-citr-l11a-grid2', 'rshshr-citr-l11a-grid3',
                'rsh-citr-l11a-grid4', 'rshshr-citr-l11a-grid5')
_L11A_GROUPS = [
    ['I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN'],
    ['II. DAFTAR NOMINATIF BIAYA ENTERTAINMENT'],
    ['III. DAFTAR PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH'],
    ['IV. RINCIAN BAGI WAJIB PAJAK PEMBERI NATURA DAN/ATAU KENIKMATAN',
     'IV.A DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA'],
    ['V. DAFTAR DEBITUR NON-PERFORMING LOAN']]











# Form slices moved verbatim; keep the original module as the compatibility
# re-export and dispatcher owner. Slices import shared base helpers from this
# module, so these re-exports resolve lazily. That keeps a clean process able to
# import any slice first without entering a partially initialized module.
_L11C_EXPORTS = {
    '_l11c_integer', '_l11c_date', 'project_countries', '_project_corporate_catalog',
    'bind_corporate_reference_catalogs', 'project_l11c', '_l11c_source_contract',
    'l11c_projection_complete', '_apply_l11c',
}
_L10C_EXPORTS = {
    'l10c_controls_reviewed', '_l10c_control_fields', '_l10c_number', 'project_l10c',
    '_l10c_source_contract', 'l10c_projection_complete', '_apply_l10c',
}
_L11B_EXPORTS = {
    'L11B_CONTROL_KIND', 'L11B_DER_KIND', '_L11B_CONTROL_KINDS', 'L11B_CONTROL_BUILDS',
    'L11B_CONTROL_QUESTION', '_l11b_amount', 'project_l11b', '_l11b_exact', '_l11b_quarter',
    '_l11b_average', '_l11b_add', 'project_l11b_hydrated', 'l11b_controls_reviewed',
    '_l11b_der_receipt', '_l11b_control_fields', '_l11b_source_contract',
    'l11b_projection_complete', '_apply_l11b',
}
_SLICE_EXPORTS = {
    'coretax_corporate_projection_induk': {
        '_apply_induk', '_induk_amendment_operands', '_induk_capabilities',
        '_induk_dependent_amount', '_induk_dependent_operands', '_induk_expected_controls',
        '_induk_fiscal_operands', '_induk_inactive_profile', '_induk_missing_solely_allowed',
        '_induk_rate_catalog', '_induk_rate_source_valid', '_induk_replacement_mode',
        '_induk_solely_evidence', '_induk_source_contract', '_induk_submitted',
        'induk_projection_complete', 'induk_rate_reviewed', 'project_induk'
    },
    'coretax_corporate_projection_l10a': {
        '_apply_l10a', '_apply_l10a_populated', '_l10a_grid_binding', '_l10a_number',
        '_l10a_page_source', '_l10a_reviewed_query', '_l10a_source_contract', '_l10a_source_page',
        'l10a_projection_complete', 'project_l10a', 'project_l10a_populated'
    },
    'coretax_corporate_projection_l10b': {
        '_apply_l10b', '_l10b_pins', 'l10b_nondisplay_covered'
    },
    'coretax_corporate_projection_l11a': {
        '_apply_l11a', '_l11a_integer', '_l11a_source_contract', 'l11a_projection_complete',
        'project_l11a'
    },
    'coretax_corporate_projection_l1a': {
        '_apply_l1a', '_l1a_money', 'l1a_projection_complete', 'l1a_source_structure', 'project_l1a'
    },
    'coretax_corporate_projection_l1d': {
        '_apply_l1d', '_l1d_integer', '_l1d_source_contract', '_l1d_sum',
        'l1d_projection_complete', 'project_l1d'
    },
    'coretax_corporate_projection_l2': {
        '_apply_l2', '_apply_l2_owner', '_l2_exact', '_l2_format', '_l2_owner_source_contract',
        '_l2_reduce', 'l2_projection_complete', 'project_l2', 'project_l2_owner'
    },
    'coretax_corporate_projection_l3': {
        '_apply_l3', '_l3_date', '_l3_initialization_partition', '_l3_initialization_receipts',
        '_l3_integer', '_l3_source_contract', '_l3_sum', '_l3_usd', '_l3_usd_exact',
        'l3_projection_complete', 'project_l3', 'project_l3_domestic_row'
    },
    'coretax_corporate_projection_l4': {
        '_apply_l4', '_l4_label', '_l4_metadata', '_l4_numeric', '_l4_reviewed_query',
        '_l4_source_contract', '_l4_text', '_l4_usd', '_l4_zero', '_project_l4_populated',
        'l4_projection_complete', 'l4_tables', 'project_l4'
    },
    'coretax_corporate_projection_l6': {
        '_apply_l6', 'l6_projection_complete', 'project_l6'
    },
    'coretax_corporate_projection_l7': {
        '_l7_negative_profile', '_l7_source_contract', 'l7_headers', 'l7_projection_complete',
        'project_l7'
    },
    'coretax_corporate_projection_l8': {
        '_apply_l8', '_l8_source_contract', 'l8_projection_complete', 'project_l8'
    },
    'coretax_corporate_projection_l9': {
        '_apply_l9', '_apply_l9_details', '_l9_amount', '_l9_fraction', '_l9_grid_number',
        '_l9_month', '_l9_source_contract', 'l9_grid_structure', 'l9_projection_complete',
        'project_l9', 'project_l9_grid'
    },
}


def _slice(name):
    import importlib
    return importlib.import_module(name)


def bind_corporate_reference_catalogs(references, reference_packets, *, kinds, event, builds):
    return _slice('coretax_corporate_projection_l11c').bind_corporate_reference_catalogs(
        references, reference_packets, kinds=kinds, event=event, builds=builds)


def _project_corporate_catalog(payload, *, kind, clock_interval=None, requested_types=None):
    return _slice('coretax_corporate_projection_l11c')._project_corporate_catalog(
        payload, kind=kind, clock_interval=clock_interval, requested_types=requested_types)


def _apply_l11c(binding, section, observed_forms, *, root, payload, record, event,
                country_packets, contracts=None):
    return _slice('coretax_corporate_projection_l11c')._apply_l11c(
        binding, section, observed_forms, root=root, payload=payload, record=record,
        event=event, country_packets=country_packets, contracts=contracts)


def _apply_l10c(binding, section, observed_forms, *, root, payload, record, event,
                reference_packets, contracts=None):
    return _slice('coretax_corporate_projection_l10c')._apply_l10c(
        binding, section, observed_forms, root=root, payload=payload, record=record,
        event=event, reference_packets=reference_packets, contracts=contracts)


def _apply_l11b(binding, section, observed_forms, *, root, payload, record, event,
                contracts=None):
    return _slice('coretax_corporate_projection_l11b')._apply_l11b(
        binding, section, observed_forms, root=root, payload=payload, record=record,
        event=event, contracts=contracts)


def _apply_induk(*args, **kwargs):
    return _slice('coretax_corporate_projection_induk')._apply_induk(*args, **kwargs)


def _apply_l10a(*args, **kwargs):
    return _slice('coretax_corporate_projection_l10a')._apply_l10a(*args, **kwargs)


def _apply_l10b(*args, **kwargs):
    return _slice('coretax_corporate_projection_l10b')._apply_l10b(*args, **kwargs)


def _apply_l1a(*args, **kwargs):
    return _slice('coretax_corporate_projection_l1a')._apply_l1a(*args, **kwargs)


def _apply_l1d(*args, **kwargs):
    return _slice('coretax_corporate_projection_l1d')._apply_l1d(*args, **kwargs)


def _apply_l2(*args, **kwargs):
    return _slice('coretax_corporate_projection_l2')._apply_l2(*args, **kwargs)


def _apply_l3(*args, **kwargs):
    return _slice('coretax_corporate_projection_l3')._apply_l3(*args, **kwargs)


def _apply_l4(*args, **kwargs):
    return _slice('coretax_corporate_projection_l4')._apply_l4(*args, **kwargs)


def _apply_l6(*args, **kwargs):
    return _slice('coretax_corporate_projection_l6')._apply_l6(*args, **kwargs)


def _apply_l8(*args, **kwargs):
    return _slice('coretax_corporate_projection_l8')._apply_l8(*args, **kwargs)


def _apply_l9(*args, **kwargs):
    return _slice('coretax_corporate_projection_l9')._apply_l9(*args, **kwargs)


def _apply_l11a(*args, **kwargs):
    return _slice('coretax_corporate_projection_l11a')._apply_l11a(*args, **kwargs)


def _l7_negative_profile(*args, **kwargs):
    return _slice('coretax_corporate_projection_l7')._l7_negative_profile(*args, **kwargs)


def project_l7(*args, **kwargs):
    return _slice('coretax_corporate_projection_l7').project_l7(*args, **kwargs)


def _l7_source_contract(*args, **kwargs):
    return _slice('coretax_corporate_projection_l7')._l7_source_contract(*args, **kwargs)


def __getattr__(name):
    if name in _L11C_EXPORTS:
        module = _slice('coretax_corporate_projection_l11c')
    elif name in _L10C_EXPORTS:
        module = _slice('coretax_corporate_projection_l10c')
    elif name in _L11B_EXPORTS:
        module = _slice('coretax_corporate_projection_l11b')
    else:
        for slice_module, names in _SLICE_EXPORTS.items():
            if name in names:
                module = _slice(slice_module)
                break
        else:
            raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    value = getattr(module, name)
    globals()[name] = value
    return value
