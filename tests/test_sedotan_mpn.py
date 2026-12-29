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


@pytest.mark.parametrize(('number', 'expected_q'), [
    ('4111271100101202580', 'PPh 26 Unifikasi'),
    ('4111271000101202580', 'PPh 26 SPT 21/26'),
    # Embedded masa 02022025 (Februari) contradicts the verified row period
    # 01012025 (Januari); the contradictory payment stays unallocated.
    ('4111271100202202580', 'Tidak dialokasikan'),
])
def test_merge_pph26_kjs_owner_writeback_and_d100_guard(
        scope, tmp_path, number, expected_q):
    from coretax_mpn_export import export_mpn_workbook
    from spt_desktop import MergeSedotanStatus
    from spt_desktop.sedotan_kkp import merge_sedotan

    run = mpn_run()
    payment = run['mpn']['rows'][0]
    payment.update(
        revenue_code='411127',
        accounting_type='TaxReturn',
        accounting_detail='N',
        period_code='01012025',
        transaction_number=number,
    )
    source = scope / 'MPN_2025.xlsx'
    export_mpn_workbook(run, source)
    original = source.read_bytes()
    output = tmp_path / 'merged.xlsx'

    assert merge_sedotan(scope, TEMPLATE, output) == MergeSedotanStatus.WITH_MPN

    workbook = load_workbook(output, read_only=True)
    try:
        mpn = workbook['MPN']
        assert mpn['C121'].value == '01012025'
        assert mpn['Q121'].value == expected_q
        assert mpn['R121'].value == '=IF(ISNUMBER(L121),-L121,"")'
        # The template COUNT guard survives the MPN overlay: a missing examiner
        # operand blanks D100 instead of raising #VALUE!. This scope is MPN-only
        # (no KKP annual source), so the projection's no-source blank gate
        # wraps Badan formulas in ISNUMBER(Sumber!$C$40); the inner COUNT /
        # D17-Akun!K39 guard is the ported fix (sedotan_kkp_badan annual=None).
        assert workbook['Badan']['D100'].value == (
            '=IF(ISNUMBER(Sumber!$C$40),'
            'IF(COUNT(D17,Akun!K39)=2,D17-Akun!K39,""),"")')
        # PPh 26 schedule labels are the exact SUMIFS keys and both guarded
        # monthly summary formulas are present in the copied MPN schedule.
        assert mpn['B17'].value == 'PPh 26 SPT 21/26'
        assert mpn['B53'].value == 'PPh 26 Unifikasi'
        for cell in ('F17', 'F53'):
            formula = mpn[cell].value
            assert '$O$121:$O$628="411127"' in formula
            assert 'SUMIFS' in formula
        if expected_q == 'PPh 26 Unifikasi':
            assert 'B53' in mpn['F53'].value
        elif expected_q == 'PPh 26 SPT 21/26':
            assert 'B17' in mpn['F17'].value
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


# Unstructured number, non-SPT KJS (300/521), embedded-KAP mismatch, unknown KJS,
# embedded/row period contradiction, impossible masa and non-ASCII digits.
@pytest.mark.parametrize('number', [
    '0000000000000007',
    '4111273000101202580',
    '4111275210101202580',
    '4111211100101202580',
    '4111279990101202580',
    # Embedded masa 02022024 (Februari 2024) contradicts the verified row
    # period 01012025 (Januari 2025); the embedded year is also pre-2025.
    '4111271100202202480',
    # Same-year month contradiction: embedded masa 02022025 (Februari) vs the
    # verified row period 01012025 (Januari); KJS/KAP/year are otherwise valid.
    '4111271100202202580',
    # Impossible embedded month (masa 99999999).
    '4111271109999999980',
    # Arabic-Indic digit in the nomor: ASCII fullmatch must reject it.
    '411127110010120258٠',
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


def test_pph26_kjs_split_scoped_to_2025_and_later():
    from spt_desktop.sedotan_kkp_mpn import _category

    # PER-10/PJ/2024 is effective 1 January 2025. A 2024 period stays under
    # PER-09/PJ/2020 as amended by PER-22/PJ/2021, where 411127/100 had a
    # different return meaning; the deterministic 100/110 split must not map
    # legacy years, so the row stays unallocated even with a valid KJS 110.
    legacy = {
        'revenue_code': '411127',
        'accounting_type': 'TaxReturn',
        'accounting_detail': 'N',
        'period_code': '01012024',
        'transaction_number': '4111271100101202480',
    }
    assert _category(legacy, 2024) == 'Tidak dialokasikan'

    # The same structured family is admitted for an in-scope 2025 period.
    current = {
        'revenue_code': '411127',
        'accounting_type': 'TaxReturn',
        'accounting_detail': 'N',
        'period_code': '01012025',
        'transaction_number': '4111271100101202580',
    }
    assert _category(current, 2025) == 'PPh 26 Unifikasi'
