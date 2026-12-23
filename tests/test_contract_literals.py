"""Lock the wire-visible spelling of promoted domain literal constants."""
from coretax_contract_literals import (
    BALANCE_SHEET_SECTION,
    PPH_UNDER_OVERPAYMENT_SECTION,
    TABLE_CAPTURE_BUDGET_WARNING,
    TAXPAYER_AGGREGATE_FIELD,
    TAX_YEAR_OR_PART_LABEL,
)


def test_domain_literal_constants_keep_exact_wire_spelling():
    assert TAXPAYER_AGGREGATE_FIELD == 'TaxpayerAggregateIdentifier'
    assert TAX_YEAR_OR_PART_LABEL == 'Tahun Pajak/Bagian Tahun Pajak'
    assert PPH_UNDER_OVERPAYMENT_SECTION == 'F. PPh KURANG/LEBIH BAYAR'
    assert TABLE_CAPTURE_BUDGET_WARNING == 'Table capture elapsed budget exceeded'
    assert BALANCE_SHEET_SECTION == 'B. LAPORAN POSISI KEUANGAN'
