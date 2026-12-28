# KKP in-app stall warning design

Date: 2026-12-28
Operation: Coretax KKP Generator (`kkp`)
Scope: observation-only worker/GUI diagnostics and presentation

## Intent

Recent owned KKP worker runs showed slow post-consent browser/portal waits while authenticated API calls still returned HTTP 200 and successful JSON. The existing `kkp_renderer_stall` diagnostic field already identifies a conservative residual-wait signal, but it is only visible in worker JSONL logs.

The operator chose an in-app warning so a slow browser/portal/renderer wait is visible without manually parsing logs. The warning must not change KKP consent, write, retry, inventory, EWS, Stop, publication, or terminal-status behavior.

## Goals

- Reuse the existing `kkp_renderer_stall` heuristic and KKP progress event protocol.
- Show one fixed, non-terminal Indonesian progress warning during a KKP worker job when a confirmed stall is observed.
- Keep route, duration, row identifiers, URLs, tokens, response bodies, and raw timing values out of the GUI event. Exact evidence remains in private diagnostic logs.
- Preserve all existing write-once, no-retry, consent, EWS/status, pre/post inventory, Stop, and fail-closed `PARTIAL` gates.
- Add synthetic tests and rely on GitHub-hosted CI for execution evidence.

## Non-goals

- No case/list request batching or `Promise.all` read RPC.
- No reuse of a post-write inventory as the next pre-write baseline.
- No poll backoff, browser launch flag, resource blocking, lean list payload, write concurrency, or bulk endpoint.
- No EWS deletion support or weakening of `EwsStatusFlag`, `WP_APPROVED_ON_EWS`, owner status, or working-paper status gates.
- No p50/p95/offline log summary script in this change.
- No default host/process sampler; `SPT_DIAG_KKP_RUNTIME=1` remains opt-in.
- No live portal write, login, MFA, CAPTCHA, or consent automation in tests.

## Current state

- `spt_desktop/kkp_runtime_probe.py` defines `stall_fields(timings)`. It returns `kkp_renderer_stall=true` only when resource timing is matched, the eval/resource residual is at least 2000 ms, and the residual is at least 75% of elapsed call time.
- `spt_desktop/kkp_api.py` calls `stall_fields(timings)` for every API result and records the result on the existing `kkp.api_call` diagnostic event.
- Host/process sampling in `spt_desktop/kkp_runtime_probe.py` remains gated by `SPT_DIAG_KKP_RUNTIME=1`.
- `spt_desktop/worker.py::run_kkp` emits KKP progress events through a local `send(...)` helper. Existing progress events use `type="progress"`, `stage="kkp"`, the current job percent, and fixed fallback messages.
- `spt_desktop/event_messages.py` classifies trusted worker events into fixed allowlisted codes. `resources/ui/id-ID.xml` owns GUI presentation copy; the GUI resolves catalog keys rather than arbitrary worker prose.
- `kkp_renderer_stall` and the required numeric/boolean timing fields are already in the diagnostics field allowlist. No new diagnostic event name or runtime worker resource file is required.

## Approaches considered

1. **Offline log summary only.** Add a read-only JSONL summarizer for p50/p95, load phases, stalls, visibility/focus, and terminal status. This is useful for matched A/B analysis but does not give an immediate in-app warning. It was not the selected scope.

2. **In-app stall warning (selected).** Add a best-effort stall callback from `KkpApi` to the KKP worker and emit one fixed progress warning per job. This reuses existing diagnostics and event/copy boundaries with no write-path decision.

3. **Full Phase 0 package.** Combine the offline summary, in-worker aggregation, consent/dispatch timing, and warning. This has the largest schema, test, documentation, and CI surface and is unnecessary before the warning itself is accepted.

## Approved design

### API-to-worker callback

- Add an optional `on_stall=None` callback parameter to `KkpApi.__init__`.
- In `KkpApi._call`, after `kkp.api_call` diagnostics are recorded, invoke the callback only when `timings.get("kkp_renderer_stall") is True` and a callback is supplied.
- The callback receives no route, payload, response, identifier, or timing dictionary. A zero-argument notifier is sufficient.
- Callback or emit failure is a presentation-side failure only. It must not change the API outcome, HTTP/JSON classification, write-once marker, retry behavior, exception, or terminal result. The transport boundary should isolate this best-effort side channel without catching `BaseException` or changing cancellation semantics.
- The default `None` callback preserves existing direct `KkpApi` use and tests.

### Worker warning cadence and event

- `run_kkp` supplies a notifier closure to `KkpApi`.
- The closure emits at most one warning per KKP worker job. Repeated stalled calls remain in `kkp.api_call` JSONL diagnostics but do not create repeated GUI events.
- The warning is a normal non-terminal progress event:
  - `type`: `progress`
  - `stage`: `kkp`
  - `status`: absent/`None`
  - `output`: absent/`None`
  - `percent`: current unchanged job percent
  - no `processed`, `total`, route, duration, row, URL, token, or response fields
- The warning is not modal, does not request input, does not advance progress, and does not change consent or terminal status.

### Fixed message contract

Add message code `kkp.stall_warning` with presentation key `worker.kkp.stall_warning`:

- `kind`: `progress`
- `stage`: `kkp`
- `status`: `None`
- `operation`: `kkp`
- `output`: `none`
- `local`: `False`
- fields: `()`

Use this exact Indonesian fallback in `spt_desktop/event_messages.py` and the same XML value under `resources/ui/id-ID.xml`:

> Waktu tunggu browser atau portal Coretax teramati lambat. Biarkan jendela browser aplikasi terlihat dan jangan mengubah data portal selama batch; gunakan Stop jika perlu. Peringatan ini tidak melewati verifikasi atau izin apa pun.

The message says a slow browser/portal wait was observed. It does not claim server fault, host RAM/paging as proven cause, portal long task, or a failed write.

### Documentation

Update `docs/contracts/diagnostics.md` under “KKP runtime pressure” to state:

- The existing stall heuristic may drive one fixed, best-effort, non-terminal KKP progress warning per worker job.
- The warning is presentation only and adds no portal RPC, retry, sampler, dispatch decision, process termination, consent change, inventory change, EWS change, or terminal-status change.
- The renderer gap is not proof of server, browser, host, or portal causation.
- Host/process sampling remains opt-in through exact `SPT_DIAG_KKP_RUNTIME=1`; absence of a warning or sample is not proof of health.
- Exact route/duration evidence remains in private diagnostic JSONL, not GUI fields.

No KKP write, EWS, output, publication, or desktop consent contract needs to be widened.

## Files and test seam

Expected implementation surface:

- `spt_desktop/kkp_api.py`: optional callback and best-effort invocation.
- `spt_desktop/worker.py`: once-per-job notifier and `KkpApi` wiring.
- `spt_desktop/event_messages.py`: `kkp.stall_warning` / `worker.kkp.stall_warning` message spec and fallback.
- `resources/ui/id-ID.xml`: matching Indonesian catalog copy.
- `docs/contracts/diagnostics.md`: passive warning boundary.
- `tests/test_kkp_api.py`: callback and isolation tests.
- `tests/test_kkp_worker.py`: worker wiring, once-only event, annotation/presentation, and compatibility of KKP test doubles with the optional callback.
- Existing event/XML/copy tests should cover catalog-key completeness and message-code validation.

No new module or `spt_desktop/runtime.WORKER_FILES` entry is expected.

## Verification

Synthetic tests should prove:

1. A matched stall result calls `on_stall`; a non-stall or unmatched resource result does not.
2. A missing callback remains safe.
3. A raising presentation callback does not alter a successful API result or trigger write retry.
4. The KKP worker emits and annotates exactly one `kkp.stall_warning` progress event even if the notifier is invoked repeatedly.
5. `message_presentation` resolves `worker.kkp.stall_warning` with no values, and `valid_message_code` accepts it only for the matching KKP progress context.
6. Existing KKP create, delete, inventory, catalog, consent, Stop, `PARTIAL`, and terminal-status tests remain unchanged in behavior.
7. XML and worker fallback copy stay exact and parameter-free.

GitHub-hosted Windows CI remains the execution evidence for pytest, product imports, packaging, and frozen self-tests. Local source/AST checks are not execution evidence. Authorized manual live observation is separate and must not use real taxpayer data in automated tests.

## Residual risks

- The heuristic can miss stalls when Resource Timing state is unavailable; this is conservative and avoids false GUI warnings.
- The warning can be overwritten by the next normal progress update. The event remains in the worker event/diagnostic record; a modal or terminal warning would be more intrusive and is intentionally not proposed.
- The warning does not identify root cause. Renderer scheduling, CDP/eval residual, portal state, host paging, and server wait remain possible and require separate evidence.
