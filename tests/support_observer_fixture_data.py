"""Shared data definitions for observer fixtures (no test module imports)."""
import coretax_corporate
import support_json_corpus as corpus
import support_corporate_native as shared
from masa_json_fixtures import RECORD, packet
from support.pph21_projection_fixture import case as pph21_case
from coretax_pph21_json_bindings import (
    BRANCH_SUMMARY_COLUMNS, BRANCH_SUMMARY_ENDPOINT, BRANCH_SUMMARY_HEADERS,
    BRANCH_SUMMARY_NAME,
)


# Corporate asset/build identifiers shared by native observers.
ASSET = coretax_corporate.CIT_SOURCE_URL
BUILD = b'/* SYNTHETIC CORPORATE BUILD -- no portal code or taxpayer data */'
MAIN = corpus.ORIGIN + '/returnsheets/id-ID/main.cc3b47ac53bd3440.js'
MAIN_BUILD = b'/* SYNTHETIC MAIN BUILD -- no portal code or taxpayer data */'
VENDOR = corpus.ORIGIN + '/returnsheets/id-ID/vendor.c32c4ee39d966e30.js'
VENDOR_BUILD = b'/* SYNTHETIC VENDOR -- no portal code */'


def selected(model='Normal', record_id=None):
    record = corpus.selected_record()
    record['meta'].update({'Masa Pajak': 'Januari - Desember 2025', 'Model SPT': model})
    record['source_fields'].update(ReturnSheetStatusCode='SUBMITTED',
                                   ReturnSheetTypeCode='ICT_RCITR', ReturnSheetModel=model)
    if record_id is not None:
        record['record_id'] = record_id
        record['source_fields']['RecordId'] = record_id
        record['source_identity']['record_id'] = record_id
    return record


# L1-D projection constants and source.
L1D_TREE_FIELDS = ('Amount', 'NonTaxableObject', 'SubjectToFinalTax', 'NonFinal',
                   'PositiveFiscalCorrection', 'NegativeFiscalCorrection', 'FinalAmount')
L1D_ORDER = ['Pendapatan:', '4021', '4013', '5020', '4300', '4199', 'Beban Usaha',
    *[str(code) for code in range(5311, 5323)], '5399', '5400', '4500',
    'Pendapatan Non Usaha', '4501', '4503', '4511', '4599', '4600',
    'Beban Non Usaha', '5405', '5409', '5421', '5499', '5500', '4700']
L1D_CODES = [value for value in L1D_ORDER if value.isdecimal()]
L1D_ASSETS = ['1101', '1122', '1123', '1124', '1125', '1131', '1181', '1200', '1401',
    '1421', '1422', '1423', '1499', '1501', '1521', '1522', '1551', '1599',
    '1600', '1601', '1611', '1651', '1658', '1698']
L1D_ASSET_CALC = ['1101', '1122', '1123', '1124', '1125', '-1131', '1181', '1200', '1401',
    '1421', '1423', '1422', '1499', '1501', '1521', '-1522', '1551', '1599',
    '1600', '-1601', '1611', '1651', '-1658', '1698']
L1D_DEBTS = ['2102', '2103', '2111', '2186', '2187', '2191', '2192', '2195', '2201',
    '2202', '2203', '2228', '2301', '2303', '2304', '2312', '2321', '2322', '2998']
L1D_DEBT_CALC = L1D_DEBTS[:16] + ['2322', '2321', '2998']
L1D_EQUITY = ['3102', '3120', '3200', '3297', '3298']
L1D_HEADERS = [['KODE AKUN', 'NAMA AKUN', 'NILAI KOMERSIAL', 'TIDAK TERMASUK OBJEK PAJAK',
    'DIKENAKAN PPh BERSIFAT FINAL', 'OBJEK PAJAK TIDAK FINAL',
    'PENYESUAIAN FISKAL POSITIF', 'PENYESUAIAN FISKAL NEGATIF',
    'KODE PENYESUAIAN FISKAL', 'NILAI FISKAL'],
    ['KODE AKUN', 'NAMA AKUN', 'NILAI'], ['KODE AKUN', 'NAMA AKUN', 'NILAI']]
L1D_SPANS = [[[1] * 10], [[1, 1, 1]], [[1, 1, 1]]]


def l1d_source():
    rows = []
    for code in L1D_CODES:
        data = {'AccountCode': code, 'Description': 'SYNTHETIC ' + code,
                'CorrectionCode': ['0001', '0001'], 'BlockFields': {}}
        data.update({field: 0 for field in L1D_TREE_FIELDS})
        rows.append({'Data': data, 'Expanded': True, 'Children': []})
    assets = {'AC' + code: 0 for code in [*L1D_ASSETS, '1700']}
    debts = {'AC' + code: 0 for code in [*L1D_DEBTS, *L1D_EQUITY, '2999', '3299', '3300']}
    return {'L1dTreeData': rows, 'L1dAssets': assets, 'L1dLiabilitiesAndEquity': debts,
            'L1dTreeTotalRow': {field: 0 for field in L1D_TREE_FIELDS}}


# L1-D native envelope helpers.
L1D_ROOT = 'L1dFormData'


def l1d_envelope(model='Normal', migrated=False):
    form = corpus.current_form()
    form[L1D_ROOT] = l1d_source()
    row = next(n['Data'] for n in form[L1D_ROOT]['L1dTreeData'] if n['Data']['AccountCode'] == '5322')
    row['Amount'] = 77
    if migrated:
        form[L1D_ROOT]['L1dTreeTotalRow'] = {key: 13 for key in form[L1D_ROOT]['L1dTreeTotalRow']}
    return shared.envelope(form, model=model, extra={
        'IsMigrated': migrated, 'BusinessClassification': 'BC04'})


def current_classification_envelope(model='Normal', migrated=False):
    import json
    value = l1d_envelope(model, migrated)
    del value['Payload']['BusinessClassification']
    form = json.loads(value['Payload']['CurrentFormData'])
    form['MainFormData']['BusinessClassification'] = 'BC04'
    value['Payload']['CurrentFormData'] = corpus.wire(form)
    return value


# L7 projection constants and raw source.
L7_ROOT = 'CalculationOfFiscalLossCompensation'
L7_BODY = 'FiscalNetProfitAndLossCompensation'
L7_SUFFIXES = ('YearMinus4', 'YearMinus3', 'YearMinus2', 'YearMinus1', 'YearCurrent', 'YearNext')


def l7_raw_source():
    rows = [{'TaxYear': year, 'FiscalNetProfitIncome': corpus.Number(profit),
             **{'FiscalLossCompensation' + suffix: corpus.Number(str(100 * (index + 1)))
                for index, suffix in enumerate(L7_SUFFIXES)}}
            for year, profit in (('02023', '12345'), ('2025', '0'))]
    return {L7_BODY: rows,
        **{'TotalFiscalLossCompensation' + suffix: corpus.Number(str(200 * (index + 1)))
           for index, suffix in enumerate(L7_SUFFIXES)}}


def l7_envelope(model='Normal'):
    form = corpus.current_form()
    form['MainFormData']['NetIncomeBeforeTax'] = corpus.Number('1000')
    form[L7_ROOT] = l7_raw_source()
    return shared.envelope(form, model=model, error_code=0)


def l7_html():
    return ('<rshshr-citr-l7-form><rsh-citr-l7-grid1><p-table><table><thead>'
        '<tr><th rowspan="3">NO.</th><th colspan="2">LABA (RUGI) NETTO FISKAL</th>'
        '<th colspan="6">KOMPENSASI KERUGIAN FISKAL</th></tr>'
        '<tr><th rowspan="2">TAHUN/BAGIAN TAHUN PAJAK</th><th rowspan="2">NILAI (Rp)</th>'
        '<th>Y-4</th><th>Y-3</th><th>Y-2</th><th>Y-1</th><th>2025</th><th>Y+1</th></tr>'
        '<tr><th>NILAI (Rp)</th><th>NILAI (Rp)</th><th>NILAI (Rp)</th><th>NILAI (Rp)</th>'
        '<th>TAHUN PAJAK INI - NILAI (Rp)</th><th>TAHUN PAJAK BERJALAN - NILAI (Rp)</th></tr>'
        '</thead><tbody><tr>' + '<td>999999</td>' * 9 + '</tr></tbody>'
        '<tfoot><tr><td colspan="3">JUMLAH</td>' + '<td>999999</td>' * 6 +
        '</tr></tfoot></table></p-table></rsh-citr-l7-grid1></rshshr-citr-l7-form>')


def negative_envelope():
    value = l7_envelope()
    current = corpus.current_form()
    current['MainFormData'].update(NetIncomeBeforeTax=corpus.Number('-1234'),
        TaxYear=corpus.Number('2025'), IsIncomeUnder=corpus.Number('0'),
        IsIncomeSolely=None, IsCarriedForward=corpus.Number('1'))
    current[L7_ROOT] = l7_raw_source()
    current[L7_ROOT][L7_BODY][1]['FiscalNetProfitIncome'] = corpus.Number('-1234')
    value['Payload']['CurrentFormData'] = corpus.wire(current)
    return value


# L8 projection constants and envelope.
L8_HEADERS = ['NO.', 'DESKRIPSI', 'AMOUNT (Rupiah)']
L8_GROUP = ('PERHITUNGAN FASILITAS PENGURANGAN TARIF PPh BAGI WAJIB PAJAK BADAN DALAM NEGERI '
            'BERDASARKAN PASAL 31E AYAT (1) UNDANG-UNDANG PPh')


def l8_inputs(*, turnover=100000, taxable=12345, year=2025):
    KEYS = [
        'GrossTurnOver',
        'TaxableIncomeShareOfGrossCirculationGrantedFacility',
        'TaxableIncomeShareOfGrossCirculationNotGrantedFacility',
        'IncomeTaxPayableFromTaxableIncomeShareOfGrossCirculationGrantedFacility',
        'IncomeTaxPayableFromTaxableIncomeShareOfGrossCirculationNotGrantedFacility',
        'TotalIncomeTax',
    ]
    masked = taxable - taxable % 1000
    tax = (masked // 100) * 11
    return (dict(zip(KEYS, [turnover, masked, 0, tax, 0, tax])),
            {'TaxYear': year, 'TaxableIncome': taxable, 'TotalGrossIncomeResearch': 0})


L8_ROOT = 'CalculationFacilitiesIncomeTaxRateReduction'


FLAGS = ('IsCarriedForward', 'IsNetIncomeReduction', 'IsInvestmentOtherIncome',
         'IsGrossIncomeVocational', 'IsGrossIncomeResearch')
ZEROS = ('TotalNetIncomeReduction', 'TotalGrossIncomeVocational',
         'TotalCarriedForward', 'TotalGrossIncomeResearch')


def l8_envelope(model='Normal', *, net=12345, turnover=100000):
    form = corpus.current_form()
    amounts, parent = l8_inputs(turnover=turnover, taxable=net - net % 1000)
    form[L8_ROOT] = amounts
    form['MainFormData'].update(parent, TaxRate='TX03', NetIncomeBeforeTax=net,
        FiscalNetIncomeAfterTax=net, AccountingPeriodStart=1, AccountingPeriodEnd=12,
        **dict.fromkeys(FLAGS, 0), **dict.fromkeys(ZEROS, 0))
    return shared.envelope(form, model=model, extra={
        'PeriodMonthStart': 1, 'PeriodMonthEnd': 12})


# PPh21 branch summary case.
def branch_case(count=2):
    record, bodies, forms = pph21_case()
    data = []
    for index in range(count):
        row = {'No': str(index + 1), 'NITKU': f'{index + 1:022d}'}
        for key, _ in BRANCH_SUMMARY_COLUMNS[2:]:
            row[key] = '2' if key.startswith('Count') else 123456
        data.append(row)
    request = {'ReturnSheetRecordId': RECORD}
    sequence = len(bodies) + 1
    item = packet('PPh Pasal 21/26', {'Data': data, 'TotalRecords': count, 'Index': None},
                  request=request, sequence=sequence)
    item['context']['url'] = BRANCH_SUMMARY_ENDPOINT
    bodies.append(item)
    fields = [{'field': field, 'label': field, 'group': 'HEADER', 'tag': 'INPUT', 'column_label': ''}
              for field in ('Tin', 'TaxPeriod')]
    forms.append({'name': BRANCH_SUMMARY_NAME, 'fields': fields,
                  'builds': dict(forms[0]['builds']), 'locale': 'id-ID', 'timezone': 'Asia/Jakarta',
                  'tables': [{'name': 'branchid-summary', 'group': 'HEADER',
                              'headers': list(BRANCH_SUMMARY_HEADERS), 'footer_spans': [],
                              'endpoint': BRANCH_SUMMARY_ENDPOINT, 'source_total': count,
                              'requests': [{'request_json': request, 'sequences': [sequence]}]}]})
    return record, bodies, forms


# Masa period HTML.
PERIOD = """<div class="p-accordion-header"><span class="p-accordion-header-text">A. IDENTITAS PEMOTONG</span></div>
<div class="p-accordion-content"><div class="form-group row">
<label ariaLabel="Tax Period" class="col-sm-2 col-form-label">Masa Pajak</label>
<div class="col-sm-2"><ui-dropdown><p-dropdown><div class="p-dropdown">
<div class="p-hidden-accessible"><input role="combobox" id="generated-period" value="DOM-PERIOD-TRAP"></div>
<span class="p-dropdown-label">DOM-LABEL-TRAP</span><div class="p-dropdown-trigger">Open</div>
</div></p-dropdown></ui-dropdown></div></div></div>"""
