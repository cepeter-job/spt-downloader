# KKP In-App Stall Warning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show one fixed, non-terminal KKP progress warning when the existing conservative renderer-stall heuristic fires, without changing KKP writes, consent, inventory, EWS, Stop, retry, or terminal behavior.

**Architecture:** `KkpApi` gains an optional zero-argument stall callback. The KKP worker supplies a once-per-job notifier that emits the existing `progress`/`kkp` event protocol. Event classification and Indonesian GUI copy use the reviewed `event_messages.py` plus `resources/ui/id-ID.xml` boundary.

**Tech Stack:** Python worker, Tk-independent event/copy contracts, existing diagnostics JSONL, pytest synthetic tests, GitHub-hosted Windows CI.

**Spec:** `docs/superpowers/specs/2026-12-28-kkp-stall-warning-design.md`

## Global Constraints

- Observation-only: no new portal RPC, write retry, dispatch decision, consent change, inventory/EWS gate change, Stop change, terminal-status change, concurrency, or bulk route.
- Reuse `kkp_renderer_stall`; do not make host/process sampling default. `SPT_DIAG_KKP_RUNTIME=1` remains opt-in.
- Worker/GUI text must be a fixed allowlisted code and exact catalog copy; no arbitrary worker prose, route, duration, URL, row ID, token, response body, or taxpayer value in the GUI event.
- `resources/ui/id-ID.xml` owns presentation copy; `spt_desktop/event_messages.py` owns trusted producer classification. Do not load editable XML into the frozen worker.
- Documentation prose is English; the Indonesian worker/UI string is payload and stays verbatim.
- GitHub-hosted CI is the only pytest/product/self-test/build execution evidence. Local source/AST inspection is not pass evidence; do not claim tests passed without exact-head CI output.
- Prepare local commits only if work is executed. Do not push, open a PR, or merge unless the operator explicitly asks; a merge uses `gh pr merge --merge` only after the user says `merge`.
- Keep changes small and update `docs/contracts/diagnostics.md` because the passive diagnostic presentation boundary changes.

## Review Focus

- Unmatched Resource Timing or a non-stall residual must not notify; covered by Task 2 callback tests.
- Presentation/emit failure must not change an authenticated API result or trigger write retry; covered by Task 2 raising-callback test.
- Repeated stalled calls may record diagnostics repeatedly, but the GUI warning is once per worker job; covered by Task 3 double-notify test.
- The warning code is valid only for the matching KKP progress context, not export/EWS/terminal events; covered by Task 1 and Task 3 operation checks.
- Existing KKP create/delete/inventory worker fakes and write counts must remain compatible with the optional callback; covered by Task 3 test-double updates and existing KKP suites in CI.

---

## Task 1: Fixed stall message and GUI catalog contract

**Files:**
- Modify: `spt_desktop/event_messages.py` after the `kkp.verifying` `MessageSpec` (around lines 435-437).
- Modify: `resources/ui/id-ID.xml` after `worker.kkp.verifying` (around line 629).
- Test: `tests/test_desktop_event_messages.py`.

**Interfaces:**
- Produces message code `kkp.stall_warning`.
- Produces presentation key `worker.kkp.stall_warning`.
- Produces `MessageSpec(kind="progress", stage="kkp", status=None, operation="kkp", output="none", local=False, fields=())`.

- [ ] **Step 1: Add the failing contract test**

Add to `tests/test_desktop_event_messages.py`:

```python
def test_kkp_stall_warning_message_contract():
    code = "kkp.stall_warning"
    spec = MESSAGES[code]
    event = {
        "job_id": "synthetic-copy",
        "type": spec.kind,
        "stage": spec.stage,
        "percent": 5,
        "message": spec.fallback,
    }

    coded = annotate_message(event, "kkp")

    assert coded["message_code"] == code
    assert _event_display_message(coded, "kkp") == copy_text(spec.key) == spec.fallback
    assert parse_event(json.dumps(coded), event["job_id"], operation="kkp") == coded
    assert parse_event(json.dumps(coded), event["job_id"], operation="export") is None
```

Before implementation, `MESSAGES["kkp.stall_warning"]` is absent. This is the TDD expectation; local pytest output is not execution evidence.

- [ ] **Step 2: Add the fixed message spec**

In `spt_desktop/event_messages.py`, add:

```python
"kkp.stall_warning": MessageSpec(
    "worker.kkp.stall_warning", "progress", "kkp", None, "kkp", "none",
    "Waktu tunggu browser atau portal Coretax teramati lambat. Biarkan jendela browser aplikasi terlihat dan jangan mengubah data portal selama batch; gunakan Stop jika perlu. Peringatan ini tidak melewati verifikasi atau izin apa pun.",
    (), False),
```

- [ ] **Step 3: Add the exact XML catalog value**

In `resources/ui/id-ID.xml`, add the same Indonesian string with id `worker.kkp.stall_warning`:

```xml
<string id="worker.kkp.stall_warning">Waktu tunggu browser atau portal Coretax teramati lambat. Biarkan jendela browser aplikasi terlihat dan jangan mengubah data portal selama batch; gunakan Stop jika perlu. Peringatan ini tidak melewati verifikasi atau izin apa pun.</string>
```

- [ ] **Step 4: Verify through hosted CI and commit**

The existing parametrized `test_event_message_catalog_contract` covers every `MESSAGES` entry, and `test_event_catalog_ids_are_required_by_compiler` covers `MESSAGE_KEYS <= COPY.keys()`. Require the targeted event-message tests and full GitHub-hosted CI to pass on the exact head before merge.

Commit the message, XML, and test with a conventional message such as `feat(kkp): add stall warning message contract`.

---

## Task 2: Best-effort stall callback in `KkpApi`

**Files:**
- Modify: `spt_desktop/kkp_api.py:389-399` (`KkpApi.__init__`).
- Modify: `spt_desktop/kkp_api.py:485-497` (after `kkp.api_call` diagnostics and before decode/guard return).
- Test: `tests/test_kkp_api.py`.

**Interfaces:**
- Consumes the existing `kkp_renderer_stall` timing field produced by `stall_fields`.
- Produces constructor parameter `on_stall: Callable[[], None] | None = None`.
- Calls `self.on_stall()` with zero arguments only after the `kkp.api_call` diagnostic record when `timings["kkp_renderer_stall"] is True`.
- Callback exceptions are isolated from the API result; no write retry or dispatch-marker rollback is added.

- [ ] **Step 1: Add failing callback tests**

Add focused tests in `tests/test_kkp_api.py` using the existing `CASE_ID`, `KkpApi`, `kkp_api`, `SimpleNamespace`, and `pytest` imports:

```python
def _stall_callback_api(monkeypatch, on_stall):
    monkeypatch.setattr(kkp_api.diagnostics, "record", lambda *args, **kwargs: None)
    portal = SimpleNamespace(
        guard=lambda: None,
        frame=SimpleNamespace(evaluate=lambda script, request: {
            "status": 200,
            "json": {"IsSuccessful": True, "Payload": {}},
        }),
    )
    api = KkpApi(portal, lambda: None, CASE_ID, on_stall=on_stall)
    api._combined_reads = False
    api._combined_writes = False
    return api


def test_kkp_stall_callback_fires_for_matched_stall(monkeypatch):
    calls = []
    api = _stall_callback_api(monkeypatch, lambda: calls.append(1))
    monkeypatch.setattr(kkp_api, "stall_fields", lambda timings: {"kkp_renderer_stall": True})

    outcome, status, document = api._call("case", {})

    assert outcome == "ok" and status == 200 and document["IsSuccessful"] is True
    assert calls == [1]


def test_kkp_stall_callback_skipped_without_stall(monkeypatch):
    calls = []
    api = _stall_callback_api(monkeypatch, lambda: calls.append(1))
    monkeypatch.setattr(kkp_api, "stall_fields", lambda timings: {})

    api._call("case", {})

    assert calls == []


def test_kkp_stall_callback_failure_does_not_change_api_result(monkeypatch):
    def fail_callback():
        raise RuntimeError("presentation failure")

    api = _stall_callback_api(monkeypatch, fail_callback)
    monkeypatch.setattr(kkp_api, "stall_fields", lambda timings: {"kkp_renderer_stall": True})

    outcome, status, _ = api._call("case", {})

    assert outcome == "ok" and status == 200
```

Before implementation, `KkpApi(..., on_stall=...)` is an unexpected keyword and the callback assertions fail.

- [ ] **Step 2: Implement the optional callback seam**

Extend the constructor signature and store the callback:

```python
def __init__(self, portal, check_cancel, case_id, on_stall=None):
    # existing assignments remain unchanged
    self.on_stall = on_stall
```

After the existing `diagnostics.record("kkp.api_call", ...)` call, add:

```python
if timings.get("kkp_renderer_stall") is True and self.on_stall is not None:
    try:
        self.on_stall()
    except Exception:
        # Presentation/emit failure must not alter the authenticated API result.
        pass
```

Do not catch `BaseException`, call the callback for non-stall results, pass diagnostic fields to the worker, or change `_write_once`, retry, guard, decode, or return behavior.

- [ ] **Step 3: Verify through hosted CI and commit**

Require `tests/test_kkp_api.py`, `tests/test_kkp_runtime_probe.py`, and the full GitHub-hosted KKP/Windows CI suite to pass on the exact head. Commit with a conventional message such as `feat(kkp): add stall notification callback`.

---

## Task 3: Once-per-job worker warning, test-double compatibility, and contract docs

**Files:**
- Modify: `spt_desktop/worker.py:418-506` (`run_kkp`, `send`, `creating`, API construction).
- Modify: `tests/test_kkp_worker.py` existing `worker.KkpApi` doubles and add the worker warning test.
- Modify: `docs/contracts/diagnostics.md:102-104` (“KKP runtime pressure”).

**Interfaces:**
- Consumes `KkpApi(..., on_stall=emit_stall)` from Task 2.
- Emits one raw `type="progress"`, `stage="kkp"` event with the exact Task 1 fallback and no `message_code`; trusted annotation classifies it.
- Repeated callback invocations in one `run_kkp` job emit one warning.

- [ ] **Step 1: Update existing worker test doubles for the optional keyword**

In `tests/test_kkp_worker.py`, update every `worker.KkpApi` double to accept the callback without changing returned fakes:

- named `bind_api(portal, check, case_id)` functions: add `**_kwargs`;
- `lambda *_: api` monkeypatches: use `lambda *args, **kwargs: api`.

Current doubles are around the main create/delete/inventory/catalog worker tests. This is mechanical compatibility for the new fourth constructor keyword.

- [ ] **Step 2: Add the once-only worker event test**

Add to `tests/test_kkp_worker.py`:

```python
def test_kkp_worker_emits_one_annotated_stall_warning(tmp_path, monkeypatch):
    from spt_desktop.event_messages import message_presentation, valid_message_code

    events = []
    folder = tmp_path / "job"
    folder.mkdir()
    packet = {"step": "delete", "rows": [{}]}
    reply = {"confirm": True, "delete_indices": [0], "digest": preview_digest(packet)}
    requests = SimpleNamespace(folder=folder, request=lambda *_: reply)
    api = SimpleNamespace(dispatch_attempted=False)
    captured = {}

    def bind_api(*args, **kwargs):
        captured["on_stall"] = kwargs["on_stall"]
        return api

    browser = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, "temporary_profile", lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, "playwright_factory", nullcontext)
    monkeypatch.setattr(worker, "authenticate_owned", lambda *_, **__: (browser, object()))
    monkeypatch.setattr(worker, "WorkingPaperPage", lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, "KkpApi", bind_api)

    def delete(_api, ask, check, *, on_verified):
        notify = captured["on_stall"]
        notify()
        notify()
        on_verified(1, 1)
        return 1

    monkeypatch.setattr(worker, "run_api_deletion", delete)
    job = {"input": {"url": _CASE, "delete_existing": True}, "account": ""}

    code = worker.run_kkp(job, tmp_path, "synthetic", "msedge", False,
                         events.append, lambda: None, requests)

    assert code == 0
    raw_warnings = [e for e in events
                    if e.get("type") == "progress" and "lambat" in e.get("message", "")]
    assert len(raw_warnings) == 1
    raw = raw_warnings[0]
    assert set(raw) == {"job_id", "type", "stage", "percent", "message"}
    assert raw["stage"] == "kkp" and raw["percent"] == 5

    coded = worker.annotate_message(raw, "kkp")
    assert coded["message_code"] == "kkp.stall_warning"
    assert message_presentation(coded, "kkp") == ("worker.kkp.stall_warning", {})
    assert valid_message_code(coded, "kkp") is True
    assert valid_message_code({**coded, "message_code": "kkp.stall_warning"}, "export") is False
    assert events[-1]["type"] == "terminal" and events[-1]["status"] == "COMPLETE"
```

The double callback invocation proves GUI deduplication; JSONL stall diagnostics remain owned by `KkpApi` and are not removed.

- [ ] **Step 3: Wire the worker notifier**

In `run_kkp`, near the existing progress closures and before the `try` block, add a once-per-job notifier using the exact Task 1 message:

```python
stall_warning_sent = False

def emit_stall():
    nonlocal stall_warning_sent
    if stall_warning_sent:
        return
    stall_warning_sent = True
    send("progress", "Waktu tunggu browser atau portal Coretax teramati lambat. Biarkan jendela browser aplikasi terlihat dan jangan mengubah data portal selama batch; gunakan Stop jika perlu. Peringatan ini tidak melewati verifikasi atau izin apa pun.")
```

At the `KkpApi` construction, pass the callback:

```python
api = KkpApi(portal, check_cancel, case_id_from_url(job.url), on_stall=emit_stall)
```

Do not add route, duration, processed/total, owner, URL, or token fields to the warning event. Do not change `finish`, consent, deletion, creation, inventory, EWS, Stop, or exception handling.

- [ ] **Step 4: Update the diagnostics contract**

Append to the “KKP runtime pressure” section in `docs/contracts/diagnostics.md`:

> Passive `kkp_renderer_stall` may also drive one fixed, non-terminal KKP progress warning per worker job. The warning is presentation only: it adds no portal RPC, retry, sampler, dispatch decision, process termination, consent change, inventory change, EWS change, or terminal-status change. The renderer gap is not proof of server, browser, host, or portal causation. Exact route and duration remain in private diagnostic JSONL, not GUI fields. Host/process sampling remains opt-in through exact `SPT_DIAG_KKP_RUNTIME=1`; no warning or sample is not proof of health.

- [ ] **Step 5: Verify through hosted CI and commit**

Require `tests/test_kkp_worker.py`, `tests/test_kkp_api.py`, `tests/test_desktop_event_messages.py`, and the full GitHub-hosted Windows CI suite to pass on the exact head. Confirm existing create/delete/inventory/catalog worker tests retain their terminal status, processed counts, write counts, and private-folder cleanup behavior.

Commit with a conventional message such as `feat(kkp): warn once on renderer stall`.

---

## Final handoff

The plan is complete and saved to `docs/superpowers/plans/2026-12-28-kkp-stall-warning.md`. Execution requires the operator’s chosen implementation method and review of the plan. No push, PR, merge, live portal write, or real-account test is part of this plan.
