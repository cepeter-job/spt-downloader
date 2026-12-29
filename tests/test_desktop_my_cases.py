import importlib

import pytest


def _source_row(number="TEST-001", *, status="In Progress"):
    return {
        "CaseNumber": number,
        "MainTaxpayerTIN": "0000000000001234",
        "MainTaxpayerName": "Synthetic Taxpayer",
        "CaseTypeName": "Pemeriksaan Lengkap di KPP",
        "CaseStatus": status,
        "WorkflowStep": "Synthetic step",
    }


def test_refresh_projects_literal_columns_and_marks_short_final_page_partial():
    cases = importlib.import_module("spt_desktop.my_cases")

    def read_page(first):
        if first == 0:
            return 25, [_source_row(f"TEST-{i:03d}") for i in range(10)]
        if first == 10:
            return 25, [_source_row(f"TEST-{i:03d}") for i in range(10, 20)]
        if first == 20:
            return 25, [_source_row("TEST-020")]
        pytest.fail("Refresh advanced past the last portal page")

    result = cases.collect_my_cases(read_page, lambda: None)

    assert result["partial"] is True
    assert len(result["rows"]) == 21
    assert result["rows"][-1] == [
        "0000000000001234", "Synthetic Taxpayer", "TEST-020", "Synthetic step",
    ]


def test_refresh_refuses_a_row_outside_the_observed_status():
    cases = importlib.import_module("spt_desktop.my_cases")

    with pytest.raises(cases.MyCasesError):
        cases.collect_my_cases(lambda _: (1, [_source_row(status="Closed")]), lambda: None)


def test_refresh_accepts_verified_empty_result():
    cases = importlib.import_module("spt_desktop.my_cases")

    assert cases.collect_my_cases(lambda _: (0, []), lambda: None) == {
        "partial": False, "rows": [],
    }
