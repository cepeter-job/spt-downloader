import importlib
import json
from types import SimpleNamespace

import pytest
from support_isolated_browser import browser as browser, isolated_context


def _case_aggregate_id(number):
    digits = "".join(char for char in number if char.isdigit())[-12:].rjust(12, "0")
    return f"11111111-2222-4333-8444-{digits}"


def _source_row(number="TEST-001", *, status="In Progress"):
    return {
        "AggregateIdentifier": _case_aggregate_id(number),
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
        end = {0: 10, 10: 20, 20: 21}[first]
        return 25, [_source_row(f"TEST-{i:03d}") for i in range(first, end)]

    result = cases.collect_my_cases(read_page, lambda: None)

    assert result["partial"] is True
    assert len(result["rows"]) == 21
    assert result["rows"][-1] == [
        "0000000000001234", "Synthetic Taxpayer", "", "TEST-020", "Synthetic step",
    ]


def test_refresh_refuses_a_row_outside_the_observed_status():
    cases = importlib.import_module("spt_desktop.my_cases")

    with pytest.raises(cases.MyCasesError):
        cases.collect_my_cases(lambda _: (1, [_source_row(status="Closed")]), lambda: None)


@pytest.mark.parametrize(("source", "due_column"), [
    ("2027-03-12T00:00:00+07:00", ["2027-03-12T00:00:00+07:00"]),
    ("2027-03-12T18:30:00", ["2027-03-12T18:30:00"]),
    ("0001-01-01T00:00:00", []),
    ("", []),
    (None, []),
])
def test_refresh_projects_only_the_populated_top_due_date(source, due_column):
    cases = importlib.import_module("spt_desktop.my_cases")
    row = dict(_source_row(), TopDueDate=source, EndDate="2029-12-01T00:00:00")

    result = cases.collect_my_cases(lambda _: (1, [row]), lambda: None)

    assert result == {"partial": False, "rows": [[
        "0000000000001234", "Synthetic Taxpayer", "", "TEST-001", "Synthetic step", *due_column]]}


@pytest.mark.parametrize("source", ["2027-02-29T00:00:00", 20270312, "2027-03-12\n"])
def test_refresh_rejects_malformed_top_due_date(source):
    cases = importlib.import_module("spt_desktop.my_cases")
    with pytest.raises(ValueError, match="Invalid case due date"):
        cases.collect_my_cases(lambda _: (1, [dict(_source_row(), TopDueDate=source)]), lambda: None)


def test_refresh_accepts_verified_empty_result():
    cases = importlib.import_module("spt_desktop.my_cases")

    assert cases.collect_my_cases(lambda _: (0, []), lambda: None) == {
        "partial": False, "rows": [],
    }


@pytest.mark.parametrize(("selection", "route", "numbers"), [
    ("audit_program", "case-routing", ["TEST-001"]),
    ("kkp", "case-pinned-components", ["TEST-001", "TEST-002", "TEST-003", "TEST-004"]),
])
def test_picker_projects_only_eligible_cases_to_the_requested_route(selection, route, numbers):
    cases = importlib.import_module("spt_desktop.my_cases")
    audit = dict(_source_row(), WorkflowStep="Create Audit Program",
                 AggregateIdentifier="AB111111-2222-4333-8444-000000000001")
    rows = [
        audit,
        dict(_source_row("TEST-002"), WorkflowStep="Create Audit Program Later"),
        dict(_source_row("TEST-003"), WorkflowStep="Create Audit Program "),
        dict(_source_row("TEST-004"), WorkflowStep="create audit program"),
    ]
    enriched = []

    def enrich(rows, _check_cancel):
        for row in rows:
            enriched.append(row["CaseNumber"])
            row["_case_tax_year"] = "2025"
        return True

    result = cases.collect_my_cases(
        lambda _: (len(rows), rows), lambda: None, enrich, selection=selection)
    assert result["partial"] is False
    assert enriched == numbers
    assert [item["case_number"] for item in result["rows"]] == numbers
    expected = {
        "url": f"https://coretax.intranet.pajak.go.id/case-management/id-ID/{route}/"
               "AB111111-2222-4333-8444-000000000001",
        "taxpayer_name": "Synthetic Taxpayer", "tax_year": "2025", "case_number": "TEST-001",
    }
    if selection == "audit_program":
        expected["npwp"] = audit["MainTaxpayerTIN"]
    assert result["rows"][0] == expected


def test_audit_picker_does_not_report_incomplete_scan_as_empty():
    cases = importlib.import_module("spt_desktop.my_cases")

    assert cases.collect_my_cases(
        lambda _: (2, [_source_row()]), lambda: None, selection="audit_program"
    ) == {"partial": True, "rows": []}


def test_audit_picker_scans_past_a_page_without_matches():
    cases = importlib.import_module("spt_desktop.my_cases")
    pages = {
        0: [_source_row(f"TEST-{i:03d}") for i in range(10)],
        10: [dict(_source_row("TEST-010"), WorkflowStep="Create Audit Program")],
    }

    result = cases.collect_my_cases(
        lambda first: (11, pages[first]), lambda: None, selection="audit_program")

    assert result["partial"] is False
    assert [row["case_number"] for row in result["rows"]] == ["TEST-010"]


def test_collect_admits_valid_pages_before_enrichment_and_blocks_bad_pages():
    cases = importlib.import_module("spt_desktop.my_cases")
    calls = []

    def enrich(rows, check_cancel):
        calls.append(rows)
        for row in rows:
            row["_case_tax_year"] = "2025"
        return True

    row = _source_row()
    result = cases.collect_my_cases(lambda _: (1, [row]), lambda: None, enrich)
    assert calls == [[row]]
    assert result == {"partial": False, "rows": [[
        "0000000000001234", "Synthetic Taxpayer", "2025", "TEST-001", "Synthetic step"]]}

    calls.clear()
    closed = _source_row(status="Closed")
    with pytest.raises(cases.MyCasesError):
        cases.collect_my_cases(lambda _: (1, [closed]), lambda: None, enrich)
    assert calls == []

    calls.clear()
    invalid_id = _source_row()
    invalid_id["AggregateIdentifier"] = "-" * 36
    with pytest.raises(cases.MyCasesError):
        cases.collect_my_cases(lambda _: (1, [invalid_id]), lambda: None, enrich)
    assert calls == []

    calls.clear()
    oversized = [_source_row(f"TEST-{i:03d}") for i in range(11)]
    with pytest.raises(cases.MyCasesError, match="Invalid case list page"):
        cases.collect_my_cases(lambda _: (11, oversized), lambda: None, enrich)
    assert calls == []

    calls.clear()
    duplicate = _source_row()
    result = cases.collect_my_cases(
        lambda _: (2, [duplicate, duplicate]), lambda: None, enrich)
    assert calls == []
    assert result == {"partial": True, "rows": []}


def _partial_records(monkeypatch):
    cases = importlib.import_module("spt_desktop.my_cases")
    records = []
    monkeypatch.setattr(
        cases.diagnostics, "record", lambda event, **fields: records.append((event, fields)))
    return cases, records


def test_short_page_records_bounded_partial_diagnostic(monkeypatch):
    cases, records = _partial_records(monkeypatch)

    result = cases.collect_my_cases(lambda _: (9, [_source_row()]), lambda: None)

    assert result == {"partial": True, "rows": [[
        "0000000000001234", "Synthetic Taxpayer", "", "TEST-001", "Synthetic step"]]}
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": "total_mismatch", "my_cases_total": 9,
        "my_cases_admitted": 1, "my_cases_rows": 1, "my_cases_pages": 1,
        "my_cases_years_incomplete": False})]


def test_duplicate_row_records_fixed_reason_and_no_rows(monkeypatch):
    cases, records = _partial_records(monkeypatch)
    duplicate = _source_row()

    result = cases.collect_my_cases(lambda _: (2, [duplicate, duplicate]), lambda: None)

    assert result == {"partial": True, "rows": []}
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": "duplicate_row", "my_cases_total": 2,
        "my_cases_admitted": 1, "my_cases_rows": 0, "my_cases_pages": 1,
        "my_cases_years_incomplete": False})]


def test_audit_picker_partial_diagnostic_keeps_selection_enum(monkeypatch):
    cases, records = _partial_records(monkeypatch)

    result = cases.collect_my_cases(
        lambda _: (2, [_source_row()]), lambda: None, selection="audit_program")

    assert result == {"partial": True, "rows": []}
    assert records[0][1]["my_cases_selection"] == "audit_program"
    assert records[0][1]["my_cases_partial_reason"] == "total_mismatch"


def test_incomplete_years_record_years_incomplete_reason(monkeypatch):
    cases, records = _partial_records(monkeypatch)

    def enrich(rows, _cancel):
        for row in rows:
            row["_case_tax_year"] = "2025"
        return False

    result = cases.collect_my_cases(lambda _: (1, [_source_row()]), lambda: None, enrich)

    assert result["partial"] is True
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": "years_incomplete", "my_cases_total": 1,
        "my_cases_admitted": 1, "my_cases_rows": 1, "my_cases_pages": 1,
        "my_cases_years_incomplete": True})]


def test_complete_case_list_records_no_partial_diagnostic(monkeypatch):
    cases, records = _partial_records(monkeypatch)

    result = cases.collect_my_cases(lambda _: (1, [_source_row()]), lambda: None)

    assert result["partial"] is False
    assert records == []


def test_short_page_with_empty_continuation_reconciles_complete(monkeypatch):
    cases, records = _partial_records(monkeypatch)
    rows = [_source_row(f"TEST-{i:03d}") for i in range(8)]
    probed = []

    def probe_page(first):
        probed.append(first)
        return 10, []

    result = cases.collect_my_cases(
        lambda first: (10, rows) if first == 0 else pytest.fail("unexpected read"),
        lambda: None, probe_page=probe_page)

    assert result["partial"] is False
    assert [row[3] for row in result["rows"]] == [f"TEST-{i:03d}" for i in range(8)]
    assert probed == [8]
    assert records == []


@pytest.mark.parametrize(("probe_reply", "reason"), [
    ((10, [_source_row("TEST-099")]), "total_mismatch"),
    ((20, []), "total_changed"),
])
def test_unverified_continuation_keeps_partial_with_fixed_reason(
        monkeypatch, probe_reply, reason):
    cases, records = _partial_records(monkeypatch)
    rows = [_source_row(f"TEST-{i:03d}") for i in range(8)]

    result = cases.collect_my_cases(
        lambda first: (10, rows) if first == 0 else pytest.fail("unexpected read"),
        lambda: None, probe_page=lambda first: probe_reply)

    assert result["partial"] is True
    assert len(result["rows"]) == 8
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": reason, "my_cases_total": 10,
        "my_cases_admitted": 8, "my_cases_rows": 8, "my_cases_pages": 2,
        "my_cases_years_incomplete": False})]


def test_failed_continuation_probe_keeps_verified_rows_partial(monkeypatch):
    cases, records = _partial_records(monkeypatch)
    rows = [_source_row(f"TEST-{i:03d}") for i in range(8)]

    def probe_page(first):
        raise cases._ContinuationError("Case list continuation failed")

    result = cases.collect_my_cases(
        lambda first: (10, rows) if first == 0 else pytest.fail("unexpected read"),
        lambda: None, probe_page=probe_page)

    assert result["partial"] is True
    assert len(result["rows"]) == 8
    assert records[0][1]["my_cases_partial_reason"] == "total_mismatch"


def test_document_change_during_continuation_probe_is_not_swallowed():
    cases = importlib.import_module("spt_desktop.my_cases")
    rows = [_source_row(f"TEST-{i:03d}") for i in range(8)]

    def probe_page(first):
        raise cases.MyCasesError("Case list document or request changed")

    with pytest.raises(cases.MyCasesError, match="document"):
        cases.collect_my_cases(
            lambda first: (10, rows) if first == 0 else pytest.fail("unexpected read"),
            lambda: None, probe_page=probe_page)


def test_full_page_exactly_matching_the_total_records_no_partial_diagnostic(monkeypatch):
    cases, records = _partial_records(monkeypatch)

    result = cases.collect_my_cases(
        lambda _: (10, [_source_row(f"TEST-{i:03d}") for i in range(10)]), lambda: None)

    assert result["partial"] is False
    assert len(result["rows"]) == 10
    assert records == []


def test_exhausted_page_limit_records_page_limit_reason(monkeypatch):
    cases, records = _partial_records(monkeypatch)
    monkeypatch.setattr(cases, "MY_CASE_PAGE_LIMIT", 2)

    def read_page(first):
        return 25, [_source_row(f"TEST-{i:03d}") for i in range(first, first + 10)]

    result = cases.collect_my_cases(read_page, lambda: None)

    assert result["partial"] is True
    assert len(result["rows"]) == 20
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": "page_limit", "my_cases_total": 25,
        "my_cases_admitted": 20, "my_cases_rows": 20, "my_cases_pages": 2,
        "my_cases_years_incomplete": False})]


def test_changed_total_records_total_changed_reason(monkeypatch):
    cases, records = _partial_records(monkeypatch)
    pages = {
        0: (25, [_source_row(f"TEST-{i:03d}") for i in range(10)]),
        10: (26, [_source_row(f"TEST-{i:03d}") for i in range(10, 20)]),
    }

    result = cases.collect_my_cases(lambda first: pages[first], lambda: None)

    assert result["partial"] is True
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": "total_changed", "my_cases_total": 25,
        "my_cases_admitted": 10, "my_cases_rows": 10, "my_cases_pages": 2,
        "my_cases_years_incomplete": False})]


def test_processing_period_code_projects_year_and_skips_absent_forms():
    cases = importlib.import_module("spt_desktop.my_cases")

    assert cases._tax_year_from_period_code("01122025") == "2025"
    assert cases._tax_year_from_period_code("02022024") == "2024"
    assert cases._tax_year_from_period_code("2025") is None
    assert cases._tax_year_from_period_code("01121899") is None

    detail_rows = [
        {"Data": json.dumps({"Items": [
            {"Value": json.dumps({"FormData": json.dumps({"TaxPeriodCode": "01122024"})})},
            {"Value": json.dumps({"FormData": json.dumps({"TaxPeriodCode": "01122025"})})},
        ]})},
        {"Data": None},
        {"Data": json.dumps({"Items": []})},
        {"Data": json.dumps({})},
    ]

    assert cases._extract_case_years(detail_rows) == ["2024", "2025"]

    audit_rows = [
        {"Data": json.dumps([
            {"Value": json.dumps({"StartTaxablePeriod": "01012025",
                                  "EndTaxablePeriod": "12122025"})},
            {"Value": json.dumps({"StartTaxablePeriod": "01012024",
                                  "EndTaxablePeriod": "31122024"})},
            {"Value": json.dumps({"StartTaxablePeriod": "2025"})},
        ])},
    ]
    assert cases._extract_case_years(audit_rows) == ["2024", "2025"]


def test_case_row_validation_allows_blank_year_but_rejects_bad_year():
    from spt_desktop.interaction import validate_my_case_row

    validate_my_case_row(["0000000000001234", "Synthetic", "", "TEST-001", "Step"])
    validate_my_case_row(["0000000000001234", "Synthetic", "2024, 2025", "TEST-001", "Step"])
    with pytest.raises(ValueError):
        validate_my_case_row(["0000000000001234", "Synthetic", "2024/2025", "TEST-001", "Step"])
    with pytest.raises(ValueError):
        validate_my_case_row(["0000000000001234", "Synthetic", "2024, 2024", "TEST-001", "Step"])
    with pytest.raises(ValueError):
        validate_my_case_row(["0000000000001234", "Synthetic", "2025", "", "Step"])


def _processing_payload(case_id, total, entries):
    rows = []
    for processing_id, year in entries:
        form_data = json.dumps({"TaxPeriodCode": f"0112{year}"})
        value = json.dumps({"FormData": form_data})
        data = json.dumps({"Items": [{"Key": processing_id, "Value": value}]})
        rows.append({"ProcessingRequestIdentifier": processing_id,
                     "CaseAggregateIdentifier": case_id, "Data": data})
    return {"status": 200, "raw": json.dumps(
        {"IsSuccessful": True, "Payload": {"TotalRecords": total, "Data": rows}})}


def test_processing_pagination_fetches_offsets_and_binds_identity(monkeypatch):
    cases = importlib.import_module("spt_desktop.my_cases")
    row = _source_row()
    case_id = row["AggregateIdentifier"]
    requests = []

    def fake_bounded(document, body, correlation, check_cancel, *, path, **kwargs):
        assert path == cases._PROCESSING_LIST_URL
        requests.append(body)
        if body["First"] == 0:
            return _processing_payload(case_id, 11, [(f"p{i:02d}", "2025") for i in range(10)])
        assert body["First"] == 10
        return _processing_payload(case_id, 11, [("p10", "2024")])

    monkeypatch.setattr(cases, "_bounded_response", fake_bounded)
    years, complete = cases._processing_years_for_case(object(), row, lambda: None)

    assert [body["First"] for body in requests] == [0, 10]
    assert years == ["2024", "2025"]
    assert complete is True


def test_processing_short_or_changed_total_marks_year_incomplete(monkeypatch):
    cases = importlib.import_module("spt_desktop.my_cases")
    row = _source_row()
    case_id = row["AggregateIdentifier"]
    requests = []

    def short_page(document, body, correlation, check_cancel, *, path, **kwargs):
        requests.append(body)
        return _processing_payload(case_id, 11, [("p0", "2025"), ("p1", "2025"), ("p2", "2025")])

    monkeypatch.setattr(cases, "_bounded_response", short_page)
    years, complete = cases._processing_years_for_case(object(), row, lambda: None)
    assert len(requests) == 1
    assert years == ["2025"]
    assert complete is False

    requests.clear()

    def changed_total(document, body, correlation, check_cancel, *, path, **kwargs):
        requests.append(body)
        if body["First"] == 0:
            return _processing_payload(case_id, 11, [(f"p{i:02d}", "2025") for i in range(10)])
        return _processing_payload(case_id, 12, [("p10", "2024")])

    monkeypatch.setattr(cases, "_bounded_response", changed_total)
    years, complete = cases._processing_years_for_case(object(), row, lambda: None)
    assert [body["First"] for body in requests] == [0, 10]
    assert years == ["2024", "2025"]
    assert complete is False


def test_processing_duplicate_ids_and_identity_mismatch_are_refused(monkeypatch):
    cases = importlib.import_module("spt_desktop.my_cases")
    row = _source_row()
    case_id = row["AggregateIdentifier"]

    def duplicate_ids(document, body, correlation, check_cancel, *, path, **kwargs):
        return _processing_payload(case_id, 2, [("same", "2024"), ("same", "2025")])

    monkeypatch.setattr(cases, "_bounded_response", duplicate_ids)
    years, complete = cases._processing_years_for_case(object(), row, lambda: None)
    assert years == ["2024", "2025"]
    assert complete is False

    wrong_id = "11111111-2222-4333-8444-999999999999"
    monkeypatch.setattr(cases, "_bounded_response",
                        lambda *args, **kwargs: _processing_payload(wrong_id, 1, [("p0", "2025")]))
    with pytest.raises(cases.MyCasesError, match="another case"):
        cases._processing_years_for_case(object(), row, lambda: None)


def test_processing_empty_null_and_stop_are_handled(monkeypatch):
    cases = importlib.import_module("spt_desktop.my_cases")
    row = _source_row()
    case_id = row["AggregateIdentifier"]

    for response in (
        _processing_payload(case_id, 0, []),
        {"status": 200, "raw": json.dumps(
            {"IsSuccessful": True, "Payload": {"TotalRecords": 0, "Data": None}})},
    ):
        monkeypatch.setattr(cases, "_bounded_response", lambda *args, **kwargs: response)
        years, complete = cases._processing_years_for_case(object(), row, lambda: None)
        assert years == []
        assert complete is True

    calls = 0

    def check_cancel():
        nonlocal calls
        calls += 1
        if calls >= 2:
            raise cases.CaptureCancelled()

    monkeypatch.setattr(cases, "_bounded_response",
                        lambda *args, **kwargs: _processing_payload(case_id, 1, []))
    with pytest.raises(cases.CaptureCancelled):
        cases._processing_years_for_case(object(), row, check_cancel)


class _CaseRequestWithoutHeaders:
    def __init__(self, request):
        self._request = request

    def __getattr__(self, name):
        if name in ("headers", "all_headers", "headers_array", "header_value"):
            raise ValueError("Case refresh requested browser headers")
        return getattr(self._request, name)


@pytest.mark.parametrize("transport", ["fetch", "xhr"])
def test_refresh_binds_filtered_responses_to_owned_browser_pagination(browser, monkeypatch, transport):
    cases = importlib.import_module("spt_desktop.my_cases")
    original_intercept = cases._CaseGrid.intercept

    def deny_worker_header_access(grid, route):
        original_intercept(grid, SimpleNamespace(
            request=_CaseRequestWithoutHeaders(route.request), abort=route.abort,
            fallback=route.fallback, fulfill=route.fulfill,
        ))

    monkeypatch.setattr(cases._CaseGrid, "intercept", deny_worker_header_access)
    seen = []
    processing = []
    with isolated_context(browser) as context:
        context.add_cookies([{"url": cases.CORETAX_ORIGIN, "name": "synthetic_session",
                              "value": "owned", "httpOnly": True, "secure": True}])
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid><p-paginator>
                      <button class="p-paginator-next" disabled>Next</button>
                    </p-paginator></csm-my-cases-list-grid>
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    const next = document.querySelector('button');
                    const post = (url, headers, body) => {
                        if (TRANSPORT === 'fetch')
                            return fetch(url, {method: 'POST', headers, body}).then(r => r.json());
                        return new Promise(resolve => {
                            const xhr = new XMLHttpRequest();
                            xhr.open('POST', url);
                            for (const [name, value] of Object.entries(headers))
                                xhr.setRequestHeader(name, value);
                            xhr.onload = () => resolve(JSON.parse(xhr.responseText));
                            xhr.send(body);
                        });
                    };
                    async function load(First) {
                        next.disabled = true;
                        const {Payload} = await post('/casemanagement/api/caselist/mycases',
                            {'Content-Type': 'application/json', 'X-Correlation-Id': 'synthetic'},
                            JSON.stringify({First, Rows: 10, SortField: '', SortOrder: 1,
                                            Filters: [], LanguageId: 'id-ID'}));
                        next.disabled = First + 10 >= Payload.TotalRecords;
                    }
                    next.onclick = () => load(10);
                    load(0);
                    </script>
                """.replace("TRANSPORT", json.dumps(transport)))
            elif request.url == cases._PROCESSING_LIST_URL:
                body = request.post_data_json
                processing.append(body)
                case_id = body.get("CaseIdentifier")
                if not isinstance(case_id, str) or not case_id:
                    route.abort()
                    return
                form_data = json.dumps({"TaxType": "ICT_RCIT", "TaxPeriodCode": "01122025"})
                value = json.dumps({"FormData": form_data})
                data = json.dumps({"Items": [
                    {"Key": "synthetic", "Value": value, "IsMerge": False},
                ], "SubProcessIdentifier": None})
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "TotalRecords": 1,
                    "Data": [{"ProcessingRequestIdentifier": "synthetic-pr",
                              "CaseAggregateIdentifier": case_id, "Data": data}],
                    "Index": 0,
                }})
            elif request.url == cases._LIST_URL:
                body = request.post_data_json
                headers = request.all_headers()
                seen.append((request.post_data, headers.get("x-correlation-id"),
                             headers.get("authorization") == "Bearer synthetic",
                             headers.get("cookie") == "synthetic_session=owned",
                             headers.get("x-dgt-code") is not None,
                             not any(key.startswith("x-spt-case-") for key in headers)))
                rows = [_source_row(f"TEST-{i:03d}") for i in range(body["First"], min(11, body["First"] + 10))]
                route.fulfill(json={"IsSuccessful": True, "Payload": {"Data": rows, "TotalRecords": 11}})
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
        assert page.evaluate("""async () => {
            try {
                await fetch('/casemanagement/api/caselist/mycases', {method: 'POST', body: '{}'});
                return false;
            } catch {
                return true;
            }
        }""")
    expected_filters = [
        {"PropertyName": "CaseTypeName", "Value": "Pemeriksaan Lengkap di KPP",
         "MatchMode": "equals", "CaseSensitive": True, "AsString": False},
        {"PropertyName": "CaseStatus", "Value": "In Progress",
         "MatchMode": "equals", "CaseSensitive": True, "AsString": False},
    ]
    assert seen == [(json.dumps({"First": first, "Rows": 10, "SortField": "", "SortOrder": 1,
                                "Filters": expected_filters, "LanguageId": "id-ID"},
                               ensure_ascii=False, separators=(",", ":")),
                     "synthetic", True, True, True, True) for first in (0, 10)]
    expected_ids = {_source_row(f"TEST-{i:03d}")["AggregateIdentifier"] for i in range(11)}
    assert len(processing) == 11
    assert {body["CaseIdentifier"] for body in processing} == expected_ids
    assert all(body["First"] == 0 and body["Rows"] == 10 and body["SortField"] == ""
               and body["SortOrder"] == 1 and body["Filters"] == []
               and body["LanguageId"] == "id-ID" for body in processing)
    assert result["partial"] is False
    assert [row[3] for row in result["rows"]] == [f"TEST-{i:03d}" for i in range(11)]
    assert result["rows"] == [
        ["0000000000001234", "Synthetic Taxpayer", "2025", f"TEST-{i:03d}", "Synthetic step"]
        for i in range(11)
    ]


@pytest.mark.parametrize("transport", ["fetch", "xhr"])
def test_refresh_clicks_grid_refresh_and_keeps_same_url_navigation(browser, transport):
    cases = importlib.import_module("spt_desktop.my_cases")
    seen = []
    with isolated_context(browser) as context:
        context.add_cookies([{"url": cases.CORETAX_ORIGIN, "name": "synthetic_session",
                              "value": "owned", "httpOnly": True, "secure": True}])
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button"><span class="pi pi-refresh"></span></button>
                    </csm-my-cases-list-grid>
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    history.replaceState(null, '', location.href);
                    document.querySelector('button').onclick = () => {
                        const headers = {'Content-Type': 'application/json',
                                         'X-Correlation-Id': '59954048.wnma+0b/0=',
                                         'Authorization': 'Bearer synthetic'};
                        const body = JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                                     Filters: [], LanguageId: 'id-ID'});
                        if (TRANSPORT === 'fetch') {
                            fetch('/casemanagement/api/caselist/mycases',
                                  {method: 'POST', headers, body}).catch(() => {});
                            return;
                        }
                        const xhr = new XMLHttpRequest();
                        xhr.open('POST', '/casemanagement/api/caselist/mycases');
                        for (const [name, value] of Object.entries(headers))
                            xhr.setRequestHeader(name, value);
                        xhr.send(body);
                    };
                    </script>
                """.replace("TRANSPORT", json.dumps(transport)))
            elif request.url == cases._PROCESSING_LIST_URL:
                body = request.post_data_json
                form_data = json.dumps({"TaxType": "ICT_RCIT", "TaxPeriodCode": "01122025"})
                value = json.dumps({"FormData": form_data})
                data = json.dumps({"Items": [{"Key": "synthetic", "Value": value}]})
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "TotalRecords": 1,
                    "Data": [{"ProcessingRequestIdentifier": "synthetic-pr",
                              "CaseAggregateIdentifier": body["CaseIdentifier"], "Data": data}],
                }})
            elif request.url == cases._LIST_URL:
                seen.append((request.post_data_json, request.all_headers().get("x-correlation-id")))
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [_source_row("TEST-001")], "TotalRecords": 1}})
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
    assert result == {"partial": False, "rows": [[
        "0000000000001234", "Synthetic Taxpayer", "2025", "TEST-001", "Synthetic step"]]}
    assert seen == [(cases._filtered_body(0), "59954048.wnma+0b/0=")]


def test_read_live_reconciles_short_filtered_page_with_empty_continuation(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    seen = []
    rows = [_source_row(f"TEST-{i:03d}") for i in range(8)]
    with isolated_context(browser) as context:
        context.add_cookies([{"url": cases.CORETAX_ORIGIN, "name": "synthetic_session",
                              "value": "owned", "httpOnly": True, "secure": True}])
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button"><span class="pi pi-refresh"></span></button>
                    </csm-my-cases-list-grid>
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    document.querySelector('button').onclick = () => {
                        fetch('/casemanagement/api/caselist/mycases', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json',
                                      'X-Correlation-Id': 'synthetic'},
                            body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                                  Filters: [], LanguageId: 'id-ID'}),
                        }).catch(() => {});
                    };
                    </script>
                """)
            elif request.url == cases._PROCESSING_LIST_URL:
                body = request.post_data_json
                data = json.dumps({"Items": [
                    {"Key": "synthetic",
                     "Value": json.dumps({"FormData": json.dumps(
                         {"TaxType": "ICT_RCIT", "TaxPeriodCode": "01122025"})})},
                ]})
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "TotalRecords": 1,
                    "Data": [{"ProcessingRequestIdentifier": "synthetic-pr",
                              "CaseAggregateIdentifier": body["CaseIdentifier"], "Data": data}],
                }})
            elif request.url == cases._LIST_URL:
                body = request.post_data_json
                seen.append(body["First"])
                payload_rows = rows if body["First"] == 0 else []
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": payload_rows, "TotalRecords": 10}})
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
    assert seen == [0, 8]
    assert result["partial"] is False
    assert [row[3] for row in result["rows"]] == [f"TEST-{i:03d}" for i in range(8)]


def test_read_live_keeps_verified_rows_when_continuation_json_is_truncated(
        browser, monkeypatch):
    cases, records = _partial_records(monkeypatch)
    seen = []
    rows = [_source_row(f"TEST-{i:03d}") for i in range(8)]
    with isolated_context(browser) as context:
        context.add_cookies([{"url": cases.CORETAX_ORIGIN, "name": "synthetic_session",
                              "value": "owned", "httpOnly": True, "secure": True}])
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button"><span class="pi pi-refresh"></span></button>
                    </csm-my-cases-list-grid>
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    document.querySelector('button').onclick = () => {
                        fetch('/casemanagement/api/caselist/mycases', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json',
                                      'X-Correlation-Id': 'synthetic'},
                            body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                                  Filters: [], LanguageId: 'id-ID'}),
                        }).catch(() => {});
                    };
                    </script>
                """)
            elif request.url == cases._PROCESSING_LIST_URL:
                body = request.post_data_json
                data = json.dumps({"Items": [
                    {"Key": "synthetic",
                     "Value": json.dumps({"FormData": json.dumps(
                         {"TaxType": "ICT_RCIT", "TaxPeriodCode": "01122025"})})},
                ]})
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "TotalRecords": 1,
                    "Data": [{"ProcessingRequestIdentifier": "synthetic-pr",
                              "CaseAggregateIdentifier": body["CaseIdentifier"], "Data": data}],
                }})
            elif request.url == cases._LIST_URL:
                body = request.post_data_json
                seen.append(body["First"])
                if body["First"] == 0:
                    route.fulfill(json={"IsSuccessful": True, "Payload": {
                        "Data": rows, "TotalRecords": 10}})
                else:
                    route.fulfill(status=200, content_type="application/json",
                                  body='{"IsSuccessful": true, "Payload": {"Data": [')
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
    assert seen == [0, 8]
    assert result["partial"] is True
    assert [row[3] for row in result["rows"]] == [f"TEST-{i:03d}" for i in range(8)]
    assert records == [("my_cases.list_partial", {
        "level": "WARNING", "operation": "my_cases", "my_cases_selection": "list",
        "my_cases_partial_reason": "total_mismatch", "my_cases_total": 10,
        "my_cases_admitted": 8, "my_cases_rows": 8, "my_cases_pages": 2,
        "my_cases_years_incomplete": False})]


def test_refresh_refuses_same_url_reload_before_document_pin(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    posts = []
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            if route.request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    if (!sessionStorage.reloaded) {
                        sessionStorage.reloaded = '1';
                        location.reload();
                    } else {
                        window.natural = fetch('/casemanagement/api/caselist/mycases', {
                            method: 'POST', headers: {'Content-Type': 'application/json'},
                            body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                                  Filters: [], LanguageId: 'id-ID'}),
                        }).catch(() => {});
                    }
                    </script>
                """)
            elif route.request.url == cases._LIST_URL:
                posts.append(route.request.post_data_json)
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [_source_row("TEST-001")], "TotalRecords": 1}})
            else:
                route.abort()

        context.route("**/*", serve)
        with pytest.raises(cases.MyCasesError):
            cases._read_live(page, lambda: None)
        page.evaluate("async () => { await Promise.race([window.natural, "
                      "new Promise(resolve => setTimeout(resolve, 1000))]); }")
    assert posts == []


def test_refresh_waits_for_delayed_natural_request_without_clicking(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button" disabled onclick="window.clicked = true">
                        <span class="pi pi-refresh"></span>
                      </button>
                    </csm-my-cases-list-grid>
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    window.clicked = false;
                    setTimeout(() => fetch('/casemanagement/api/caselist/mycases', {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                              Filters: [], LanguageId: 'id-ID'}),
                    }).catch(() => {}), 2000);
                    setTimeout(() => { document.querySelector('button').disabled = false; }, 2500);
                    </script>
                """)
            elif request.url == cases._LIST_URL:
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [_source_row("TEST-001")], "TotalRecords": 1}})
            elif request.url == cases._PROCESSING_LIST_URL:
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [], "TotalRecords": 0}})
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
        clicked = page.evaluate("window.clicked")
    assert clicked is False
    assert result == {"partial": False, "rows": [[
        "0000000000001234", "Synthetic Taxpayer", "", "TEST-001", "Synthetic step"]]}


def test_refresh_polls_until_disabled_control_becomes_actionable(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button" disabled>
                        <span class="pi pi-refresh"></span>
                      </button>
                    </csm-my-cases-list-grid>
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    window.clicked = false;
                    const button = document.querySelector('button');
                    button.onclick = () => {
                        window.clicked = true;
                        fetch('/casemanagement/api/caselist/mycases', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json',
                                      'X-Correlation-Id': 'synthetic'},
                            body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                                  Filters: [], LanguageId: 'id-ID'}),
                        }).catch(() => {});
                    };
                    setTimeout(() => { button.disabled = false; }, 1800);
                    </script>
                """)
            elif request.url == cases._LIST_URL:
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [_source_row("TEST-001")], "TotalRecords": 1}})
            elif request.url == cases._PROCESSING_LIST_URL:
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [], "TotalRecords": 0}})
            else:
                route.abort()

        context.route("**/*", serve)
        result = cases._read_live(page, lambda: None)
        clicked = page.evaluate("window.clicked")
    assert clicked is True
    assert result == {"partial": False, "rows": [[
        "0000000000001234", "Synthetic Taxpayer", "", "TEST-001", "Synthetic step"]]}


def test_refresh_refuses_covered_control_without_clicking(browser, monkeypatch):
    cases = importlib.import_module("spt_desktop.my_cases")
    monkeypatch.setattr(cases, "_CLICK_TIMEOUT_MS", 300)
    posts = []
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button" onclick="window.clicked = true">
                        <span class="pi pi-refresh"></span>
                      </button>
                    </csm-my-cases-list-grid>
                    <div style="position: fixed; inset: 0; z-index: 10"></div>
                    <script>window.clicked = false;</script>
                """)
            elif request.url == cases._LIST_URL:
                posts.append(request.post_data_json)
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "Data": [_source_row("TEST-001")], "TotalRecords": 1}})
            else:
                route.abort()

        context.route("**/*", serve)
        with pytest.raises(cases.MyCasesError):
            cases._read_live(page, lambda: None)
        assert page.evaluate("window.clicked") is False
    assert posts == []


def test_refresh_poll_honors_stop_before_clicking(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <csm-my-cases-list-grid>
                      <button type="button" disabled>
                        <span class="pi pi-refresh"></span>
                      </button>
                    </csm-my-cases-list-grid>
                    <script>
                    window.clicked = false;
                    setTimeout(() => { window.stopReady = true; }, 100);
                    </script>
                """)
            else:
                route.abort()

        context.route("**/*", serve)

        def check_cancel():
            try:
                ready = page.evaluate("window.stopReady === true")
            except Exception:
                ready = False
            if ready:
                raise cases.CaptureCancelled()

        with pytest.raises(cases.CaptureCancelled):
            cases._read_live(page, check_cancel)
        assert page.evaluate("window.clicked") is False


def test_refresh_refuses_processing_response_for_another_case(browser):
    cases = importlib.import_module("spt_desktop.my_cases")
    processing = []
    with isolated_context(browser) as context:
        context.add_cookies([{"url": cases.CORETAX_ORIGIN, "name": "synthetic_session",
                              "value": "owned", "httpOnly": True, "secure": True}])
        page = context.new_page()

        def serve(route):
            request = route.request
            if request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    fetch('/casemanagement/api/caselist/mycases', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json', 'X-Correlation-Id': 'synthetic'},
                        body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                              Filters: [], LanguageId: 'id-ID'})
                    }).catch(() => {});
                    </script>
                """)
            elif request.url == cases._PROCESSING_LIST_URL:
                body = request.post_data_json
                processing.append(body)
                wrong_id = "11111111-2222-4333-8444-999999999999"
                form_data = json.dumps({"TaxPeriodCode": "01122025"})
                value = json.dumps({"FormData": form_data})
                data = json.dumps({"Items": [{"Key": "wrong", "Value": value}]})
                route.fulfill(json={"IsSuccessful": True, "Payload": {
                    "TotalRecords": 1,
                    "Data": [{"ProcessingRequestIdentifier": "wrong-pr",
                              "CaseAggregateIdentifier": wrong_id, "Data": data}],
                }})
            elif request.url == cases._LIST_URL:
                row = _source_row("TEST-001")
                route.fulfill(json={"IsSuccessful": True, "Payload": {"Data": [row], "TotalRecords": 1}})
            else:
                route.abort()

        context.route("**/*", serve)
        with pytest.raises(cases.MyCasesError, match="another case"):
            cases._read_live(page, lambda: None)

    assert len(processing) == 1
    assert processing[0]["CaseIdentifier"] == _source_row("TEST-001")["AggregateIdentifier"]


@pytest.mark.parametrize("interruption", ["reload", "duplicate-natural", "competing-filtered"])
def test_refresh_refuses_interrupted_grid_request(browser, monkeypatch, interruption):
    from spt_desktop import my_cases as cases

    sent = []
    with isolated_context(browser) as context:
        page = context.new_page()

        def serve(route):
            if route.request.url == cases._PAGE_URL:
                route.fulfill(content_type="text/html", body="""
                    <script>
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    window.loadCases = filters => fetch('/casemanagement/api/caselist/mycases', {
                        method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({First: 0, Rows: 10, SortField: '', SortOrder: 1,
                                              Filters: filters, LanguageId: 'id-ID'})
                    }).catch(() => {});
                    window.natural = window.loadCases([]);
                    </script>
                """)
            else:
                sent.append(route.request.post_data_json)
                route.fulfill(json={"IsSuccessful": True, "Payload": {"Data": [], "TotalRecords": 0}})

        read = cases._bounded_response

        def interrupt_before_dispatch(*args, **kwargs):
            if interruption == "reload":
                page.reload(wait_until="domcontentloaded")
            else:
                raced = page.evaluate_handle("filters => ({request: window.loadCases(filters)})",
                                             [] if interruption == "duplicate-natural"
                                             else cases._filtered_body(0)["Filters"])
                try:
                    raced.evaluate("async state => { await state.request; }")
                finally:
                    raced.dispose()
            return read(*args, **kwargs)

        context.route("**/*", serve)
        monkeypatch.setattr(cases, "_bounded_response", interrupt_before_dispatch)
        with pytest.raises(cases.MyCasesError):
            cases._read_live(page, lambda: None)
        assert page.evaluate("""() => Promise.race([
            window.natural.then(() => true),
            new Promise(resolve => setTimeout(() => resolve(false), 2000)),
        ])""")
    assert sent == []


def test_abort_failure_still_disposes_handle_and_preserves_stop():
    from spt_desktop import my_cases as cases

    disposed = []
    stopped = cases.CaptureCancelled()

    def fail_abort(_):
        raise RuntimeError("synthetic evaluation failure")

    state = SimpleNamespace(evaluate=fail_abort, dispose=lambda: disposed.append(True))
    started = []

    def start(*_):
        started.append(True)
        return state

    def check_cancel():
        if started:
            raise stopped

    document = SimpleNamespace(evaluate_handle=start)
    with pytest.raises(cases.CaptureCancelled) as caught:
        cases._bounded_response(document, {}, "", check_cancel)
    assert caught.value is stopped
    assert disposed == [True]


@pytest.mark.parametrize("status", ["COMPLETE", "CANCELLED", "PARTIAL"])
def test_private_result_is_consumed_once_and_requires_matching_terminal(tmp_path, status):
    from spt_desktop.interaction import consume_my_cases_result, write_my_cases_result

    job_id = "a" * 32
    folder = tmp_path / job_id
    result = {"partial": False, "rows": [["0000000000001234", "Synthetic", "2025", "TEST-001", "Step"]]}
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
    bound = {**terminal, "case_account_bound": True}
    assert parse_event(json.dumps(bound), "case-job", "my_cases") == bound
    assert parse_event(json.dumps({**bound, "case_account_bound": "operator"}), "case-job", "my_cases") is None
    assert parse_event(json.dumps({**bound, "status": "BLOCKED", "percent": 0}), "case-job", "my_cases") is None


@pytest.mark.parametrize("headless", [True, False])
def test_case_worker_attests_only_headless_saved_sign_in(tmp_path, monkeypatch, headless):
    from contextlib import nullcontext

    from spt_desktop import auth, my_cases
    from spt_desktop.controller import parse_event

    job_id = "a" * 32
    account = "synthetic-operator"
    events, submissions = [], []
    context = SimpleNamespace(close=lambda: None)
    page = SimpleNamespace(url=auth.LOGIN_ORIGIN)
    engine = object()

    def launch(playwright, profile, browser, check_cancel, hidden):
        assert hidden is headless
        return context, page, check_cancel

    def submit(current, check_cancel, *, account):
        submissions.append(account)
        return True

    monkeypatch.setattr(auth, "_launch_owned_browser", launch)
    monkeypatch.setattr(auth, "authenticated", lambda _: False)
    monkeypatch.setattr(auth, "try_saved_login", submit)
    monkeypatch.setattr(auth, "_wait_ready", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(my_cases, "system_ca_manager", nullcontext)
    monkeypatch.setattr(my_cases, "temporary_profile", lambda *_: nullcontext(tmp_path / "profile"))
    monkeypatch.setattr(my_cases, "_read_live", lambda *_args, **_kwargs: {"partial": False, "rows": []})

    assert my_cases.run_my_cases({"account": account}, tmp_path, job_id, "msedge", headless,
                                 events.append, lambda: None, lambda: engine) == 0
    assert submissions == [account]
    terminal, = events  # Readiness succeeded without a manual login prompt.
    assert parse_event(json.dumps(terminal), job_id, "my_cases") == terminal
    assert terminal.get("case_account_bound") is (True if headless else None)


def test_private_picker_result_cannot_be_used_by_the_other_generator(tmp_path):
    from spt_desktop.interaction import consume_my_cases_result, write_my_cases_result

    job_id = "a" * 32
    folder = tmp_path / job_id
    result = {"partial": False, "rows": [{
        "url": ("https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/"
                "11111111-2222-4333-8444-000000000001"),
        "taxpayer_name": "Synthetic", "tax_year": "", "case_number": "TEST-001", "npwp": "0000000000000001",
    }]}
    write_my_cases_result(folder, job_id, result, selection="audit_program")
    with pytest.raises(ValueError, match="Invalid case picker row"):
        consume_my_cases_result(folder, job_id, "COMPLETE", selection="kkp")
    assert not folder.exists()


@pytest.mark.parametrize(("mode", "error"), [
    ("bounded", None), ("oversized", "too_large"), ("stalled", "timeout"), ("stopped", None),
])
def test_owned_case_body_stream_is_bounded_even_without_content_length(browser, monkeypatch, mode, error):
    from spt_desktop import my_cases as cases

    monkeypatch.setattr(cases, "_MAX_PAGE_BYTES", 128)
    monkeypatch.setattr(cases, "_TIMEOUT_MS", 250 if mode == "stalled" else 2000)
    with isolated_context(browser) as context:
        context.route("**/*", lambda route: route.fulfill(status=200, body="<html></html>"))
        page = context.new_page()
        page.goto(cases._PAGE_URL)
        document = page.evaluate_handle("() => document")
        page.evaluate("""mode => {
            sessionStorage.setItem('cats-angular-clientuser:synthetic',
                JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
            window.fetch = async (_, {signal}) => {
                window.dispatched = true;
                const response = new Response(new ReadableStream({
                    start(stream) {
                        if (mode === 'bounded') {
                            stream.enqueue(new TextEncoder().encode('{"IsSuccessful":true}'));
                            stream.close();
                        } else if (mode === 'oversized') {
                            stream.enqueue(new Uint8Array(129));
                        } else {
                            signal.addEventListener('abort', () => stream.error(new Error('aborted')));
                        }
                    }
                }), {headers: {'content-type': 'application/json'}});
                Object.defineProperty(response, 'url', {value: new URL(
                    '/casemanagement/api/caselist/mycases', location.origin).href});
                return response;
            };
        }""", mode)

        def check_cancel():
            if mode == "stopped" and page.evaluate("() => window.dispatched === true"):
                raise cases.CaptureCancelled()

        if mode == "stopped":
            with pytest.raises(cases.CaptureCancelled):
                cases._bounded_response(document, {}, "", check_cancel)
        elif mode == "stalled":
            with pytest.raises(cases.MyCasesError, match="timed out"):
                cases._bounded_response(document, {}, "", check_cancel)
        else:
            result = cases._bounded_response(document, {}, "", check_cancel)
            assert result.get("error") == error
            if error is None:
                assert result["raw"] == '{"IsSuccessful":true}'


@pytest.mark.parametrize("raw", [
    '{"IsSuccessful":false,"IsSuccessful":true,"Payload":{"TotalRecords":0,"Data":[]}}',
    '{"IsSuccessful":true,"Payload":{"TotalRecords":0,"Data":[],"Other":NaN}}',
])
def test_case_json_refuses_duplicate_keys_and_non_json_numbers(raw):
    from spt_desktop.my_cases import MyCasesError, _response_page

    with pytest.raises(MyCasesError):
        _response_page({"status": 200, "raw": raw})


@pytest.mark.parametrize("status", [401, 403])
def test_case_json_refuses_access_errors(status):
    from spt_desktop.my_cases import AuthBlocked, _response_page

    with pytest.raises(AuthBlocked):
        _response_page({"status": status})


@pytest.mark.parametrize("defect", ["missing", "structure", "tin", "control", "duplicate"])
def test_controller_retires_case_worker_with_unverified_result(tmp_path, defect):
    from spt_desktop.controller import JobController

    events = []
    controller = JobController(tmp_path, events.append)
    controller.active = True
    controller.job_id = "b" * 32
    controller.operation = "my_cases"
    controller._percent = 100
    controller.process = SimpleNamespace(poll=lambda: 0, returncode=0,
                                         stdin=None, stdout=None, stderr=None)
    job_id = controller.job_id
    folder = tmp_path / "jobs" / job_id
    packet = folder / f".interaction-{job_id}.request.json"
    if defect != "missing":
        row = ["0000000000001234", "Synthetic", "2025", "TEST-001", "Step"]
        if defect == "tin":
            row[0] = "1234"
        if defect == "control":
            row[1] = "Synthetic\x1f"
        rows = [row, row.copy()] if defect == "duplicate" else [row]
        payload = [[]] if defect == "structure" else {"partial": False, "rows": rows}
        folder.mkdir(parents=True)
        packet.write_text(json.dumps({"job_id": job_id, "request_id": job_id, "payload": payload}), encoding="utf-8")
    controller._enqueue({"job_id": job_id, "type": "terminal", "stage": "finished",
                         "status": "COMPLETE", "percent": 100})
    assert not controller.poll()
    assert controller.process is None and controller.take_my_cases_result() is None
    assert not packet.exists()
    assert [(event["status"], event["percent"], event["message_code"]) for event in events] == [
        ("ERROR", 99, "controller.my_cases_result_invalid"),
    ]
