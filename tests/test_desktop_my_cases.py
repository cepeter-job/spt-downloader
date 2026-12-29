import importlib
import json
from types import SimpleNamespace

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
        end = {0: 10, 10: 20, 20: 21}[first]
        return 25, [_source_row(f"TEST-{i:03d}") for i in range(first, end)]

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
                    sessionStorage.setItem('cats-angular-clientuser:synthetic',
                        JSON.stringify({token_type: 'Bearer', access_token: 'synthetic'}));
                    const next = document.querySelector('button');
                    async function load(First) {
                        next.disabled = true;
                        const response = await fetch('/casemanagement/api/caselist/mycases', {
                            method: 'POST',
                            headers: {'Content-Type': 'application/json', 'X-Correlation-Id': 'synthetic'},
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
                seen.append((body, request.headers.get("x-correlation-id"),
                             request.header_value("authorization") is not None,
                             request.headers.get("x-dgt-code") is not None))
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
                      "Filters": expected_filters, "LanguageId": "id-ID"},
                     "synthetic", True, True) for first in (0, 10)]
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
                cases._bounded_response(page, {}, "", check_cancel)
        elif mode == "stalled":
            with pytest.raises(cases.MyCasesError, match="timed out"):
                cases._bounded_response(page, {}, "", check_cancel)
        else:
            result = cases._bounded_response(page, {}, "", check_cancel)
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
        row = ["0000000000001234", "Synthetic", "TEST-001", "Step"]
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
