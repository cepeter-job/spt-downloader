from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
import pytest

from test_mpn_publication import mpn_run


TEMPLATE = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'


@pytest.fixture
def scope(tmp_path):
    year = tmp_path / '0000000000000001 - Synthetic' / '2025'
    year.mkdir(parents=True)
    return year


@pytest.mark.parametrize('ambiguous_period', [None, '01012025', '01032025'])
def test_merge_reads_verified_mpn_and_keeps_literal_cells(scope, tmp_path, ambiguous_period):
    from coretax_mpn_export import export_mpn_workbook
    from spt_desktop import MergeSedotanStatus
    from spt_desktop.sedotan_kkp import merge_sedotan

    run = mpn_run()
    payment = run['mpn']['rows'][0]
    if ambiguous_period:
        payment.update(revenue_code='411127', accounting_type='TaxReturn', accounting_detail='N')
        if ambiguous_period == '01032025':
            payment.update(period_code=ambiguous_period, period_label='Januari - Maret 2025')
    else:
        payment['revenue_code'] = '411212'
    source = scope / 'MPN_2025.xlsx'
    export_mpn_workbook(run, source)
    original = source.read_bytes()
    output = tmp_path / 'merged.xlsx'

    assert merge_sedotan(scope, TEMPLATE, output) == MergeSedotanStatus.WITH_MPN

    workbook = load_workbook(output, read_only=True)
    try:
        mpn = workbook['MPN']
        assert workbook['Induk']['E4'].value == scope.parent.name[:16]
        assert workbook['Sumber']['G4'].value is None
        assert mpn['C77'].value == '01012025'
        assert mpn['L121'].value == -1250.5
        assert (mpn['M121'].value, mpn['M121'].data_type) == ('=SYNTHETIC-REFERENCE', 's')
        assert mpn['C121'].value == (ambiguous_period or '01012025')
        assert mpn['Q121'].value == ('Tidak dialokasikan' if ambiguous_period else 'PPN LN')
        assert mpn['R121'].value == '=IF(ISNUMBER(L121),-L121,"")'
        assert mpn['T121'].value == (None if ambiguous_period else 'Periksa')
        if ambiguous_period == '01032025':
            for row in (*range(17, 29), *range(53, 65)):
                formula = mpn[f'F{row}'].value
                assert '$O$121:$O$628="411127"' in formula
                assert f'RIGHT($C$121:$C$628,4)=RIGHT(C{row},4)' in formula
                assert f'LEFT($C$121:$C$628,2)<=LEFT(C{row},2)' in formula
                assert f'MID($C$121:$C$628,3,2)>=LEFT(C{row},2)' in formula
        assert workbook['Badan']['D106'].value == '=IF(COUNT(D65,D24)=2,D21+MAX(0,D24),"")'
        assert workbook['PPh 21']['D69'].value.startswith('=IF(ISNUMBER(MPN!F17),')
        assert workbook['PPN']['D127'].value == '=IF(ISNUMBER(D69),D69,"")'
        assert workbook['PPN']['D129'].value.startswith('=IF(ISNUMBER(MPN!F77),')
    finally:
        workbook.close()
    assert source.read_bytes() == original


@pytest.mark.parametrize('defect', ['partial', 'wrong-account', 'changed-cell', 'numeric-as-bool', 'directory'])
def test_present_unusable_mpn_refuses_publication(scope, tmp_path, defect):
    from coretax_mpn_export import export_mpn_workbook
    from spt_desktop import MergeSedotanStatus
    from spt_desktop.sedotan_kkp import main

    source = scope / 'MPN_2025.xlsx'
    if defect == 'directory':
        source.mkdir()
    else:
        run = mpn_run(complete=defect != 'partial')
        if defect == 'wrong-account':
            run['mpn']['scope'][0] = run['npwp'] = '0000000000000002'
        export_mpn_workbook(run, source)
        if defect in ('changed-cell', 'numeric-as-bool'):
            workbook = load_workbook(source)
            if defect == 'changed-cell':
                workbook['MPN']['K5'] = -999
            else:
                workbook['MPN']['J5'] = True
            workbook.save(source)
            workbook.close()
    output = tmp_path / 'merged.xlsx'

    assert main([str(scope), str(TEMPLATE), str(output)]) == MergeSedotanStatus.INVALID_MPN
    assert not output.exists()


@pytest.mark.parametrize(('invoice_amounts', 'payment_count', 'matched'),
                         [([1250.5], 1, True), ([1250.5, 1250.5], 1, False),
                          ([1250.5], 2, False), ([1250], 1, False)])
def test_mpn_b1_match_requires_unique_period_reference_and_amount(
        invoice_amounts, payment_count, matched):
    from spt_desktop.sedotan_kkp_mpn import _b1_links

    sheet = Workbook().active
    for row, amount in enumerate(invoice_amounts, 6):
        for column, value in ((2, date(2025, 1, 1)), (3, 'B-1'), (4, 'ID-1'), (8, amount)):
            sheet.cell(row, column, value)
    sheet.cell(8, 2, date(2025, 2, 1))
    sheet.cell(8, 3, 'B-1')
    sheet.cell(8, 4, 'ID-1')
    sheet.cell(8, 8, 1250.5)
    payments = [{'period_code': '01012025', 'reference': 'ID-1', 'amount': '-1250.50'}] * payment_count

    assert _b1_links(sheet, 6, 8, enumerate(payments, 121), 2025) == ({121: 6} if matched else {})


# Structured synthetic Nomor Transaksi; the January masa and test sequence
# are fixtures and do not identify a real taxpayer transaction.
@pytest.mark.parametrize(('number', 'expected'), [
    ('4111271100101202580', 'PPh 26 Unifikasi'),
    ('4111271000101202580', 'PPh 26 SPT 21/26'),
])
def test_pph26_setoran_kjs_owner(number, expected):
    from spt_desktop.sedotan_kkp_mpn import _category

    row = {
        'revenue_code': '411127',
        'accounting_type': 'TaxReturn',
        'accounting_detail': 'N',
        'period_code': '01012025',
        'transaction_number': number,
    }
    assert _category(row, 2025) == expected


# Unstructured number, non-SPT KJS (300/521), embedded-KAP mismatch, unknown KJS.
@pytest.mark.parametrize('number', [
    '0000000000000007',
    '4111273000101202580',
    '4111275210101202580',
    '4111211100101202580',
    '4111279990101202580',
])
def test_pph26_unresolved_kjs_stays_unallocated(number):
    from spt_desktop.sedotan_kkp_mpn import _category

    row = {
        'revenue_code': '411127',
        'accounting_type': 'TaxReturn',
        'accounting_detail': 'N',
        'period_code': '01012025',
        'transaction_number': number,
    }
    assert _category(row, 2025) == 'Tidak dialokasikan'


def test_pph26_kjs_owner_still_requires_single_month_period():
    from spt_desktop.sedotan_kkp_mpn import _category

    # KJS 110 names the Unifikasi family, but a multi-month/range period code
    # is not one exact monthly code; the overlap guard keeps it unallocated.
    row = {
        'revenue_code': '411127',
        'accounting_type': 'TaxReturn',
        'accounting_detail': 'N',
        'period_code': '01032025',
        'transaction_number': '4111271100103202580',
    }
    assert _category(row, 2025) == 'Tidak dialokasikan'
