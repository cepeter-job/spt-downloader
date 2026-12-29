import importlib
import json

import pytest
from support_isolated_browser import browser as browser, isolated_context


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


def test_refresh_binds_filtered_responses_to_owned_browser_pagination(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    seen = []
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid><p-paginator>
                      <button class="p-paginator-next" disabled>Next</button>
                    </p-paginator></csm-my-cases-list-grid>
                    <script>
                    const next = document.querySelector('button');
                    async function load(First) {
                        next.disabled = true;
                        const response = await fetch('/casemanagement/api/caselist/mycases', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json', 'X-Synthetic-Owner': 'owned'},
                            body: JSON.stringify({First, Rows: 10, SortField: '', SortOrder: 1,
                                                  Filters: [], LanguageId: 'id-ID'})
                        });
                        const {Payload} = await response.json();
                        next.disabled = First + 10 >= Payload.TotalRecords;
                    }
                    next.onclick = () => load(10);
                    load(0);
                    </script>
                """)
            elif request.url == cases._LIST_URL:
                body = request.post_data_json
                seen.append((body, request.headers.get("x-synthetic-owner")))
                rows = [_source_row(f"TEST-{i:03d}") for i in range(body["First"], min(11, body["First"] + 10))]
                route.fulfill(json={"IsSuccessful": True, "Payload": {"Data": rows, "TotalRecords": 11}})
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
    expected_filters = [
        {"PropertyName": "CaseTypeName", "Value": "Pemeriksaan Lengkap di KPP",
         "MatchMode": "equals", "CaseSensitive": True, "AsString": False},
        {"PropertyName": "CaseStatus", "Value": "In Progress",
         "MatchMode": "equals", "CaseSensitive": True, "AsString": False},
    ]
    assert seen == [({"First": first, "Rows": 10, "SortField": "", "SortOrder": 1,
                      "Filters": expected_filters, "LanguageId": "id-ID"}, "owned") for first in (0, 10)]
    assert result["partial"] is False
    assert [row[2] for row in result["rows"]] == [f"TEST-{i:03d}" for i in range(11)]


@pytest.mark.parametrize("status", ["COMPLETE", "CANCELLED", "PARTIAL"])
def test_private_result_is_consumed_once_and_requires_matching_terminal(tmp_path, status):
    from spt_desktop.interaction import consume_my_cases_result, write_my_cases_result

    job_id = "a" * 32
    folder = tmp_path / job_id
    result = {"partial": False, "rows": [["0000000000001234", "Synthetic", "TEST-001", "Step"]]}
    write_my_cases_result(folder, job_id, result)
    if status == "PARTIAL":
        with pytest.raises(ValueError, match="exit status"):
            consume_my_cases_result(folder, job_id, status)
    else:
        assert consume_my_cases_result(folder, job_id, status) == (result if status == "COMPLETE" else None)
    assert not folder.exists()


def test_case_worker_terminal_rejects_public_result_values():
    from spt_desktop.controller import parse_event

    terminal = {"job_id": "case-job", "type": "terminal", "stage": "finished",
                "status": "COMPLETE", "percent": 100}
    assert parse_event(json.dumps(terminal), "case-job", "my_cases") == terminal
    assert parse_event(json.dumps(terminal), "case-job", "export") is None
    assert parse_event(json.dumps({**terminal, "rows": [_source_row()]}), "case-job", "my_cases") is None
