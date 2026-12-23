<a id="magicpath-b--tahap-1-state-copy-dan-shell--implementation-plan"></a>
<a id="magicpath-b-tahap-1-state-copy-dan-shell-implementation-plan"></a>
# MagicPath B — Phase 1: State, Copy, and Shell — Implementation Plan

**Consolidation adjustment, 13 October 2026:** the PR #14 request removed the personal-name footer and the `app.credit` ID; the general subtitle and the other five locked texts remain. The active catalog contains 43 IDs. SPT files now contain only form worksheets; Ringkasan/Daftar SPT/Audit live in `resume.xlsx`. The resume may be replaced automatically after verification, while replacing SPT/PDF still requires approval.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended when delegation is available) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce the first runnable, testable slice of B-TK-1: a Tkinter/ttk main window with the approved language, forms, job summary, stage markers, and progress that does not mislead.

**Architecture:** `App` still coordinates the controller and lifecycle; four small presentation modules separate text, pure state, theme/layout, and widgets. Keep the existing SPT selection dialog, file replacement, Settings, login path, and Excel/PDF engines; do not rewrite the backend to match the prototype. All product and test execution happens on GitHub runners.

**Tech Stack:** CPython 3.14.8 with the baseline GIL; stdlib Tkinter/ttk, dataclasses, typing, unittest.mock, and pytest from the repository lock. No new product dependencies.

**Spec:** [B-TK-1](../specs/2026-10-13-magicpath-b-tkinter-design.md), especially sections 5–7, 11, and slice 1 in section 16.

## Global Constraints

1. Keep `App(root, workspace, controller=None)`, the controller API, the private consent channel, one active job, Stop, and COMPLETE verification. Do not change capture, PDF, Excel layout, origin allowlist, Credential Manager, CLI, `WORKER_FILES`, Python pin, dependencies, or workflows.
2. The five locked texts in the table below must be literal. NPWP stays a 16-digit ASCII string with no normalization; year is four digits 1900–2100. SPT selection stays explicit, not an automatic download of everything.
3. Shell targets: 1120 × 800 DIP; two columns from 960 DIP; single-column form below 560 DIP content width or when text does not fit. Compact markers 2 × 2; gap 24 DIP; summary about 244 DIP; spacing 4/8/12/16/24/32 DIP; controls 40–44 DIP. Do not shrink fonts or enlarge minimums beyond the work area.
4. Keep 100 ms polling. Reflow debounce 75 ms with one pending callback. No Tk on worker threads, no workbook/PDF parsing on the GUI, no guessed ETA, no raw events in logs, and no 100% progress before the controller's COMPLETE terminal. B-TK-1 latency/performance budgets remain unproven targets.
5. [AGENTS.md](../../../AGENTS.md): pytest, product import, Tk/browser fixtures, source/frozen self-tests, builds, and EXE **only on GitHub runners**. Locally, document/source/AST and hash checks are allowed; those are not runtime evidence. Merge, deployment, and real Coretax access require separate decisions.

## Review Focus

1. **Fixture events without job IDs:** old GUI/self-test tests send progress directly while the controller is idle. Fix the fixtures to mimic a valid job; do not make the reducer accept foreign events just to keep old tests passing. Owned by T2, T4, T5.
2. **Counters shifting meaning:** the inventory denominator must not become the selected SPT count; missing, boolean, or inconsistent counters must not turn into zero or a definite count. Owned by T2 and T4.
3. **Stop/consent adjacent to terminal:** building the shell must not reopen dialogs or stop a new job through old callbacks; `respond=False` is not success and not a reason to cancel another job. Owned by T2 and T4.
4. **Long humorous titles on small windows:** the real heading and Downloads hint must stay visible, not only be correct in the caption or pass because the window was enlarged off-screen. Owned by T3 and T5.
5. **Login check after export:** login testing must not erase the previous export output/counters or declare the download complete. Owned by T4; the full login status catalog remains phase 3.

---

<a id="1-persetujuan-baseline-dan-batas-tahap"></a>
## 1. Approval, baseline, and phase scope

**Plan revision:** B-TK-P1 · 13 October 2026. **Status:** ready for plan review; not yet executed.

The owner answered **“Approved”** after receiving the B-TK-1 specification. That approval is recorded against documentation commit `6f8deb049364e73611fe300dc898a3c77d571f63`, specification blob `94085b9b069de8b702ef27d84f213a4ca5d8c113`. The “for review” status in the specification snapshot was the status when it was written; this note records the approval afterward, without changing the content of the approved decision. This is not a GitHub review approval created on the owner's behalf.

A re-check found `main` still at `be67f5153a07ce100048d67191a02ca1d0fca1db`. PR #11 is still a draft, open, not merged. The visual source remains MagicPath B, component `460285747178659840`, revision `460301118992445440`. There are no prototype changes in this planning work.

**What phase 1 completes:** AC01–AC05; a safe layout framework for the main window; state/copy ready for use by later phases; integration that preserves baseline function. The results panel keeps the existing status and open-folder functions; this is not a claim that the full B08 results redesign is complete.

**What is not yet implemented:** the B04/B07 dialog redesign, mandatory-folder hardening on overwrite, large-list batching, dirty Settings confirmation, all new login/results copy and statuses, PDF details, full accessibility testing, 100-cycle benchmarks, and manual acceptance. All of these remain part of slices 2–5; they are not removed from B-TK-1.

| B-TK-1 slice | Work ownership | Status in this plan |
| --- | --- | --- |
| 1: state/copy/shell | T1–T5; AC01–AC05 | Planned until it can be reviewed as a product PR. |
| 2: selection/replacement | Next plan; AC06–AC14, AC18 | Baseline regressions preserved; new visuals and hardening deferred. |
| 3: results/login/Settings | Next plan; AC15–AC22 | Baseline function preserved; not a claim of full acceptance. |
| 4: reflow/a11y/performance | Next plan; AC23–AC26 | The shell must not add clipping; the full matrix is not yet done. |
| 5: regression/distribution | T5 gate for slice 1; full AC27–AC28 at consolidation | Still needs per-head build and readback; manual acceptance is separate. |

<a id="2-peta-file-dan-dependensi-tugas"></a>
## 2. File map and task dependencies

All files marked new below are **implementation targets**, not yet added by this documentation PR.

| Task | Product files | Test files | Independent result |
| --- | --- | --- | --- |
| T1 | New `spt_desktop/ui_copy.py` | New `tests/test_desktop_ui_copy.py` | Pure text catalog and template contracts. |
| T2 | New `spt_desktop/ui_state.py` | New `tests/test_desktop_ui_state.py` | State/progress mapping that does not access Tk or disk. |
| T3 | New `spt_desktop/ui_theme.py`, `spt_desktop/ui_views.py` | New `tests/test_desktop_ui_theme.py`, `tests/test_desktop_ui_views.py` | Real shell can be rendered with synthetic callbacks. |
| T4 | Modify `spt_desktop/app.py` and `spt_gui.py` (UI self-test) | New `tests/test_desktop_ui_integration.py`; update fixtures/expectations in GUI and text tests | Shell connected; self-test changes in the same integration commit. |
| T5 | No added product behavior; evidence documentation | Use all T1–T4 tests and existing build/branding | Source/frozen gates, readback, and honest slice status. |

Dependencies: T1 → T2 → T3 → T4 → T5. T1/T2 do not import `app`, `controller`, Tk, Playwright, openpyxl, exporter, or output. T3 imports T1/T2, not the reverse. App keeps controller authority. Do not create placeholder modules, a service locator, event bus, or translation framework.

The most useful independent check during execution is tracing fixtures/self-tests and reviewing the consent lifecycle. Delegate only if a subagent tool is available; do not call self-review an independent review. This plan was prepared through source inspection and self-review, with no claim of subagent results.

<a id="3-kontrak-lintas-tugas-yang-ditetapkan"></a>
## 3. Established cross-task contracts

<a id="31-teks-yang-tidak-boleh-berubah"></a>
### 3.1 Texts that must not change

| ID | Literal text |
| --- | --- |
| `app.title` | Coretax SPT downloader : kalau bisa ribet, kenapa dibikin gampang |
| `app.subtitle` | Coretax → Excel · for personal use only |
| `settings.background.label` | jalankan proses sedot di background |
| `results.location_hint` | Hasil Sedot berada di folder Downloads Windows |
| `selection.confirm` | Sedot SPT terpilih |

T1 provides the B-TK-1 section 11 catalog. T4 only uses the texts required by the main window: title, subtitle, form, the Start/Stop/Open buttons, and stages. The Settings captions `Cek Kredensial`/`Batalkan Cek` stay at baseline until phase 3 so this change does not drag in build validators and login tests. Those texts are not a permanent exception to the catalog; this is the migration order.

<a id="32-state-ekspor-murni"></a>
### 3.2 Pure export state

Define `Counters` and `ExportState` as frozen dataclasses. `Counters` has `processed`, `total`, `verified`, `scanned`, each `int | None`. `ExportState` has `job_id: str | None`, `view_state: str`, `stage: str | None`, `percent: int | None`, `npwp: str`, `year: str`, `inventory: Counters | None`, `details: Counters | None`, `selected_count: int | None`, `terminal_status: str | None`, `output: str | None`, and `consent: tuple[str, str] | None`. The default is idle, empty identity, no counters/output/consent, percent 0.

Do not add copies of records, overwrite list paths, passwords, or exceptions to the state. `stage` uses baseline event values; `consent` is only the `(kind, request_id)` pair. Login status is not put into export state. Existing safe messages are still handled by App, truncated to at most 500 characters, not parsed to determine state.

| Function in `ui_state.py` | Contract |
| --- | --- |
| `scope_errors(npwp: str, year: str) -> dict[str, str]` | Returns `npwp`/`year` keys with error copy IDs. Does not change input. App still calls `validate_job_scope` before start. |
| `begin_export(job_id: str, npwp: str, year: str) -> ExportState` | Called after a valid start; new snapshot, preparing state, percent None. Does not access the controller. |
| `reduce_export(state: ExportState, event: Mapping[str, object], *, controller_active: bool) -> ExportState` | IDs must match; terminal is applied only after the controller is idle. Ignore stale progress after terminal/stopping. Does not validate output via the filesystem. |
| `mark_stopping(state: ExportState) -> ExportState` | Stopping state, consent discarded; not a CANCELLED terminal. Idempotent; terminal state is unchanged. |
| `record_reply(state: ExportState, *, job_id: str, kind: str, request_id: str, selected_count: int \| None = None, overwrite: bool \| None = None) -> ExportState` | Called **only after** `controller.respond(...)` returns True. Must match the active consent; otherwise no-op. Selection stores only the count; overwrite false → cancellation_pending, true → publishing. |

`scope_errors` may repeat two small literal checks to place errors per field; do not extract a backend validator just for abstraction. Equivalence tests bind its result to the existing `validate_job_scope`.

State mapping follows section 7 of the spec. Inventory and details are stored separately. On progress events, missing counter fields become None for that stage group; do not take denominators from another stage. Only non-boolean, nonnegative integers, and a known-valid relationship `verified <= processed <= total`, may be shown as a detail group. When a group is inconsistent, hide that group's metrics; do not clamp to imply completeness. `scanned` is only an inventory label, not a count of unique IDs. Export/publish/terminal retain the last valid details for the same job. The selected-count display comes from a valid reply, not the length of the inventory list.

Percent is not recomputed. `setup` uses None; progress uses integers 0–99 from the controller; a valid COMPLETE uses 100, no other status may be 100. Events violating the status/percent pairing are ignored by the reducer as a presentation defense, not as a replacement for controller validation. Output is accepted only from a COMPLETE/PARTIAL terminal that the controller has released; progress with an output key does not enable the result button.

<a id="33-shell-dan-adapter-app"></a>
### 3.3 Shell and App adapter

`ui_theme.py` provides `LayoutPolicy` (frozen dataclass: `compact`, `form_stacked`, `stage_columns`, `summary_width_dip`, `gap_dip`), `layout_policy(client_width_dip: float, content_width_dip: float) -> LayoutPolicy`, `dip_to_px(value: float, scale: float) -> int`, `effective_scale(root: tk.Misc) -> float`, `client_work_area(root: tk.Tk) -> tuple[int, int]`, and `configure_theme(root: tk.Tk) -> None`.

`effective_scale` uses Tk's effective 1-inch size divided by 96; document the result as the toolkit's effective scale, not a claim that per-monitor handling is correct. Do not change process DPI awareness. `client_work_area` reads the Windows monitor work area for the window and subtracts measured non-client sizes; native helpers stay in `ui_theme.py`, using stdlib ctypes and official APIs that the implementer verifies before writing them. If measurement fails, keep the geometry already chosen by the window manager without applying new enlargement/minimums; record work-area testing as unverified, rather than guessing taskbar margins. Full multi-monitor support remains phase 4.

`ui_views.py` provides `MainView(ttk.Frame)` with constructor `MainView(master, *, year_default: str, on_start: Callable[[], object], on_stop: Callable[[], object], on_settings: Callable[[], object], on_open_result: Callable[[], object])`. The four callbacks are not called during construction.

Public handles passed through by App: `npwp`, `year`, `status`, `percent` (StringVar), `npwp_entry`, `year_entry`, `start_button`, `stop_button`, `settings_button`, `open_button`, `bar`, `results_label`. Additional test handles: `heading`, `stage_labels` (four Labels), `npwp_error`, `year_error`, `scope_npwp`, `scope_year`, `scope_selected` (StringVar).

Methods: `render(state: ExportState, *, active: bool) -> None`, `set_busy(active: bool, *, stopping: bool = False) -> None`, `show_errors(errors: Mapping[str, str]) -> None`, `request_reflow() -> None`, `dispose() -> None`. `render` does not perform start, consent, login, file reads, or `focus_set`. `show_errors` only displays errors; App chooses focus. `dispose` only cancels callbacks owned by the view, not all root timers.

App keeps all baseline public methods and handles. `self._ui_state` holds the ExportState. The controller still determines the active operation. Login check uses the existing branch before the reducer; the last export is not erased. The `_reply_interaction` hook may record count/decision after True; it does not change the payload, `_interaction_current`, or actions on False. Do not trigger new cancellations just because a stale response was rejected.

<a id="4-cara-menjalankan-tdd-tanpa-melanggar-kebijakan-runner"></a>
## 4. How to run TDD without breaking runner policy

The pytest commands in the following tasks are commands **for the workflow-provisioned GitHub runner**, not the local terminal. Do not run them in a ChatGPT container or on the user's computer.

Before the first task, re-read AGENTS and diff `main` against the baseline. Create an isolated branch/worktree per the execution skill. If PR #11 is not yet merged, the implementation branch may start from its documentation head and still target `main` so the existing PR workflow runs; explain the documentation commits carried along. Do not merge PR #11 or change the workflow base just as a shortcut. Planned branch name: `feat/ui-b-phase1`.

New tests are imported inside test functions when needed, not importing modules that do not exist at collection time. Tests that build Tk stay in runtime functions/fixtures, not at collection. All new test modules run in the full Windows suite; **no need to change** `PORTABLE_FILES` for this phase. Linux still collects the same inventory and runs the reviewed subset.

Runner cycle for each task:

1. Add the failing contract test; make a `test: ...` checkpoint commit and push to the product PR branch. Identify the expected failure before calling it RED.
2. Use the automatic PR run, or dispatch the existing `Build Windows app` workflow on the same ref; record run/attempt, head SHA, checkout/merge SHA, and failing node ID. Wait for RED evidence before writing solution code.
3. Implement the minimum decided by the task; commit a `feat:`/`refactor:` checkpoint and push. Do not squash/rebase while the proving run is still in progress.
4. Check the new full Windows run for the correct head; GREEN evidence must include the task tests and all required regressions. The existing dispatch does not support arbitrary pytest-filter inputs; the focused commands below are runner reproduction recipes, not new workflow parameters.
5. Record TDD evidence and review results in the phase report. If new commit notes exist, distinguish documentation commits from the tested product tree. Do not delete tests or weaken CI to make it appear green.

`workflow_dispatch` is available at baseline. Pushing a feature branch itself does not trigger the push-main workflow; use a PR to main or dispatch. A new run may cancel an old run due to existing concurrency, so do not lose RED evidence by pushing GREEN too quickly.

<a id="5-tugas-implementasi"></a>
## 5. Implementation tasks

<a id="t1--katalog-teks-yang-natural-dan-tetap-menjaga-teks-pemilik"></a>
<a id="t1-katalog-teks-yang-natural-dan-tetap-menjaga-teks-pemilik"></a>
### T1 — Natural text catalog that preserves owner texts

**Files:** Create `spt_desktop/ui_copy.py`, `tests/test_desktop_ui_copy.py`. Does not change widgets yet.

**Interfaces:** Consumes the B-TK-1 section 11 catalog. Produces `COPY: Mapping[str, str]`, `STAGE_LABELS: tuple[str, str, str, str]`, `copy_text(key: str, **values: str | int) -> str`.

- [ ] **Step 1 — Write the following contract tests, including parametrization of the five locked texts.**

```python
def test_main_copy_is_exact_and_selection_is_not_automatic():
    from spt_desktop.ui_copy import copy_text, STAGE_LABELS
    assert copy_text('action.start') == 'Mulai unduh'
    assert copy_text('form.help') == 'Setelah daftar muncul, pilih SPT yang ingin diunduh.'
    assert copy_text('selection.confirm') == 'Sedot SPT terpilih'
    assert STAGE_LABELS == ('Masuk ke Coretax', 'Daftar SPT',
                            'Mengambil rincian', 'Hasil unduhan')


def test_selection_summary_requires_named_integer_counts():
    import pytest
    from spt_desktop.ui_copy import copy_text
    assert copy_text('selection.summary', selected=2, visible=3, inventory=8) == (
        '2 SPT dipilih · 3 dari 8 SPT ditampilkan.')
    with pytest.raises(TypeError):
        copy_text('selection.summary', selected=True, visible=3, inventory=8)
    with pytest.raises(ValueError):
        copy_text('selection.summary', selected=2, visible=3)
    with pytest.raises(KeyError):
        copy_text('key.yang.tidak.ada')
```

Add `test_locked_owner_copy_is_literal` for the whole 3.1 table and `test_template_rejects_extra_or_negative_counts`: too many/few parameters → ValueError, negative counter → ValueError, wrong type including bool → TypeError. The five texts are compared against independent literals, not taking expected values from the COPY under test.

- [ ] **Step 2 — Prove RED on the runner:** `.venv\Scripts\python.exe -m pytest tests/test_desktop_ui_copy.py -q --basetemp "$env:RUNNER_TEMP/spt-b-t1"`. Expected: the new tests fail because the module does not exist yet; collection can still finish.
- [ ] **Step 3 — Implement the three T1 interfaces.** Simple dictionary, named templates, explicit parameter validation; no i18n framework. Enter the approved catalog, but do not change existing dialog captions in this task. No Tk or other product module imports.
- [ ] **Step 4 — Prove GREEN for the T1 command and the full Windows suite.** Add a pure-import AST check in the tests; do not call local AST checks test evidence.
- [ ] **Step 5 — Review and record the T1 checkpoint.** Check the diff of the five locked texts and the form.help content, record RED/GREEN SHA and node IDs. Do not continue if texts are missing or templates silently accept wrong parameters.

<a id="t2--state-dan-counter-terpisah-dari-widget"></a>
<a id="t2-state-dan-counter-terpisah-dari-widget"></a>
### T2 — State and counters separated from widgets

**Files:** Create `spt_desktop/ui_state.py`, `tests/test_desktop_ui_state.py`.

**Interfaces:** Consumes T1 copy IDs. Produces all dataclasses/functions in table 3.2. No access to the filesystem, controller, or Tk.

- [ ] **Step 1 — Add pure tests with identified synthetic events.**

```python
def test_inventory_counts_do_not_become_selected_detail_counts():
    from spt_desktop.ui_state import begin_export, reduce_export
    state = begin_export('job-a', '0000000000000001', '2025')
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress',
        'stage': 'inventory', 'percent': 20, 'processed': 4, 'total': 4,
        'scanned': 90}, controller_active=True)
    state = reduce_export(state, {'job_id': 'job-a', 'type': 'progress',
        'stage': 'details', 'percent': 43, 'processed': 1, 'total': 3},
        controller_active=True)
    assert state.details.total == 3
    assert state.details.verified is None
    assert state.selected_count is None
    assert state.percent == 43


def test_publish_is_not_complete_and_late_progress_does_not_clear_stop():
    from spt_desktop.ui_state import begin_export, reduce_export, mark_stopping
    state = begin_export('job-a', '0000000000000001', '2025')
    event = {'job_id': 'job-a', 'type': 'progress', 'stage': 'publish', 'percent': 99}
    state = reduce_export(state, event, controller_active=True)
    assert state.terminal_status is None and state.output is None
    state = mark_stopping(state)
    assert reduce_export(state, event, controller_active=True) == state
    assert state.view_state == 'stopping'
```

Add the following tests with precise assertions: `test_foreign_or_missing_job_id_is_ignored` (identical state); `test_new_job_clears_scope_counts_output_and_consent` (all old context discarded); `test_details_reject_bool_negative_and_inconsistent_counts` (metrics not shown); `test_complete_requires_idle_controller_and_matching_terminal` (100/progress/active terminal does not open output); `test_partial_cannot_use_100_percent`; `test_terminal_retains_last_valid_detail_counts`; `test_reply_requires_matching_job_kind_and_request` (stale no-op); `test_overwrite_decline_is_pending_not_terminal` (cancellation_pending); and parametrization `test_scope_errors_matches_controller_validation` for ASCII/Unicode, whitespace, separators, leading zeros, and years 1899/1900/2100/2101. The equivalence test may import the controller in the test, not in the state module.

- [ ] **Step 2 — Prove RED:** `.venv\Scripts\python.exe -m pytest tests/test_desktop_ui_state.py -q --basetemp "$env:RUNNER_TEMP/spt-b-t2"`. Failure is in the new contract, not syntax/collection.
- [ ] **Step 3 — Implement the 3.2 interface with explicit mapping.** Keep using event percents. Stop/terminal overrides new progress/consent. Input validation does not guess error types from exception sentences. Do not create a terminal or output file from a percent.
- [ ] **Step 4 — Prove GREEN T1/T2 and the full Windows suite.** Ensure tests check state/value, not internal helper call order. Add an import boundary test so Tk/exporter/output do not come in transitively.
- [ ] **Step 5 — Record the T2 checkpoint and review the state table against B-TK-1 section 7.** Check output contains no real NPWP/records/paths; all fixtures are synthetic.

<a id="t3--bangun-shell-ttk-yang-dapat-diuji-tanpa-worker"></a>
<a id="t3-bangun-shell-ttk-yang-dapat-diuji-tanpa-worker"></a>
### T3 — Build a testable ttk shell without the worker

**Files:** Create `spt_desktop/ui_theme.py`, `spt_desktop/ui_views.py`, `tests/test_desktop_ui_theme.py`, `tests/test_desktop_ui_views.py`.

**Interfaces:** Consumes COPY/STAGE_LABELS and ExportState. Produces `LayoutPolicy`, theme helpers, and `MainView` per 3.3. The shell can be built with four no-op callbacks; it does not replace App yet.

- [ ] **Step 1 — Write layout policy and real widget tests.**

```python
def test_layout_thresholds_do_not_shrink_typography():
    from spt_desktop.ui_theme import layout_policy
    assert layout_policy(959, 600).compact is True
    assert layout_policy(960, 600).compact is False
    assert layout_policy(960, 559).form_stacked is True
    assert layout_policy(960, 560).form_stacked is False
    assert layout_policy(640, 540).stage_columns == 2
    assert layout_policy(1120, 700).stage_columns == 4


def test_dip_conversion_is_applied_once():
    from spt_desktop.ui_theme import dip_to_px
    assert dip_to_px(24, 1.0) == 24
    assert dip_to_px(24, 1.5) == 36
    assert dip_to_px(24, 2.0) == 48
```

`test_shell_has_one_real_heading_and_downloads_hint` builds `MainView` on a Tk root with spy callbacks, checking one Title.TLabel with the locked text, one results_label, four nonfocusable stages, real npwp/year Entry widgets, and callbacks not yet called. `test_compact_reorders_summary_without_hiding_it` checks the summary is above the main area and values are unchanged. `test_render_reuses_widgets_and_does_not_steal_focus` renders 100 synthetic progress events and compares widget identity/count and focus before/after. `test_reflow_has_one_pending_callback_and_dispose_cancels_only_its_own` checks unrelated timers remain. `test_window_geometry_never_exceeds_measured_client_work_area` uses synthetic and native-runner work areas; a native probe failure is not given a fake pass. `test_error_labels_wrap_without_overlapping_action_bar` uses both form errors and a long title.

- [ ] **Step 2 — Prove RED T3 on the runner:** `.venv\Scripts\python.exe -m pytest tests/test_desktop_ui_theme.py tests/test_desktop_ui_views.py -q --basetemp "$env:RUNNER_TEMP/spt-b-t3"`.
- [ ] **Step 3 — Implement the 3.3 interface.** Use available Windows themes, named fonts, inter-group grid, an action bar outside the content viewport, and wrapping header/footer. DIP-based sizing scale only once; point font sizes follow Tk. Build panels once and change visibility/properties, not rebuild on every event. Apply measured initial size when available; do not create a fixed minimum larger than the screen. Do not draw interactive controls in SVG/Canvas.
- [ ] **Step 4 — Prove GREEN T1–T3/full suite.** Capture synthetic regular and compact shell screenshots from the runner. State/focus/text checks are done alongside screenshots; not inferred from screenshots alone. High Contrast is not claimed to pass until tested on Windows.
- [ ] **Step 5 — Visual review and record the T3 checkpoint.** Ensure long titles are actually visible, the summary is not lost, and buttons remain reachable. Not a Figma/Penpot review; neither is required to run the product.

<a id="t4--sambungkan-shell-ke-app-tanpa-mengubah-consent-atau-backend"></a>
<a id="t4-sambungkan-shell-ke-app-tanpa-mengubah-consent-atau-backend"></a>
### T4 — Connect the shell to App without changing consent or the backend

**Files:** Modify `spt_desktop/app.py`: `__init__`, `_running`, `start`, `stop`, `on_event`, `_poll`, `request_close`, and the success hook `_reply_interaction`; `spt_gui.py:self_test`; `tests/test_desktop_gui.py`; `tests/test_desktop_requested_text.py`. Create `tests/test_desktop_ui_integration.py`. Migrate self-test stubs/labels in the same task so the full suite does not accidentally stay red until T5. Do not change consent expectations.

**Interfaces:** Consumes T1–T3. Produces App with the same existing API/handles. Dialog/persistence stay in App; `read_request` and `respond` are unchanged.

- [ ] **Step 1 — Add honest controller fixtures and App public tests.** The fake has `active`, `operation`, `job_id`; `start` records arguments, assigns a new ID, and returns an ID like the real controller. The fake does not open a worker or read credentials.

| New test | Required assertions |
| --- | --- |
| `test_invalid_fields_do_not_start_and_focus_first_error` | Full-width/spaces/separators NPWP or wrong year: no starts, values unchanged, per-field errors, NPWP focus if both are wrong. Does not depend on exception translation. |
| `test_click_enter_and_alt_m_share_one_start_guard` | All start entry paths are the same; after the first is active there is only one start, NPWP/year/settings disabled, Stop enabled. |
| `test_scope_snapshot_does_not_follow_later_stringvar_changes` | State uses the NPWP/year received; synthetic StringVar changes do not change the job summary. |
| `test_setup_login_required_and_counts_use_correct_presentation` | Indeterminate setup without ETA; manual login has browser instructions without a session-confirm button; detail metrics do not use the inventory denominator. |
| `test_99_percent_cannot_open_a_result` | publish progress 99 with/without a path does not enable open_button; controller active stays true. |

Add `test_duplicate_stop_and_late_progress_do_not_reenable_actions` (one stop per job, Start stays disabled); `test_old_dialog_callback_cannot_stop_new_job`; `test_respond_false_does_not_record_selection_or_cancel_new_job`; `test_login_check_preserves_export_snapshot_and_result`; and `test_closing_root_disposes_view_and_poll_callbacks`. Use the existing fixtures/contracts `test_desktop_selection_gui.py` and `test_desktop_consent_lifecycle.py`, not simulated versions that avoid the controller.

Add `test_self_test_reports_main_view_labels_from_real_widgets` (new labels read from widgets; exact `ui_text`/`personal_use_labels` stay), `test_self_test_uses_job_bound_synthetic_progress_without_runtime_setup` (ensure_runtime/spawn/read credentials fail if called; valid-ID progress42), and geometry 640×560/1120×800 without removing 540×390/900×700. Keep the mismatched-heading test and the wrong report that the build already rejects.

- [ ] **Step 2 — Prove RED for the T4 tests on the baseline App, before attaching the view.** Runner command: `.venv\Scripts\python.exe -m pytest tests/test_desktop_ui_integration.py -q --basetemp "$env:RUNNER_TEMP/spt-b-t4"`.
- [ ] **Step 3 — Integrate MainView and the reducer.** Alias existing handles to view handles. `start`: active/closing guard → inline error → existing validator → controller.start → begin_export → render. Do not turn on setup during construction. `stop`: once-per-job guard → invalidate dialog → mark_stopping → controller.stop → locked render. Login operations stay a separate branch; do not send login events to the export reducer.

`on_event` rejects foreign jobs; no new state is created from old progress events. All normal test events are given a job ID. For the `_poll` internal-error fallback, create an ERROR event with the current controller ID; if there is no active job, show an application error without marking it as a new job terminal. `_reply_interaction` only calls record_reply after True with a still-matching key. Existing False semantics stay: close stale dismissal, do not fabricate a success reply or a new stop.

`_running` remains available as a set_busy adapter so existing Settings keep working. Save export results before the login check and do not erase them on a login terminal. Do not rename `Cek Kredensial`/`Batalkan Cek`, change write preferences, tighten folder payloads, or move/rewrite the contents of `selection_dialog`/`overwrite_dialog` in this phase. Dialogs are still only invoked through valid controller paths. Handle view/poll disposal before root.destroy without cancelling timers owned by other components.

In `spt_gui.self_test`, use a private self-test-only controller stub, with only the required synthetic operations, via the App controller parameter. Check the empty form, then perform a synthetic start through App and send progress with the same job ID; do not call real start/setup. Read actual control captions, not hardcoded label arrays. Keep `credentials_accessed=False`, `live_scrape=False`, and retain resource/Tcl/Tk/Python/frozen/uv checks. The stub is not put into the production controller. Existing login captions and the fields required by `build_desktop.validate_report` are unchanged. Update tests that look for the Start label in the same integration commit; do not delete tests or loosen validators.

- [ ] **Step 4 — Prove GREEN T4 and the GUI/consent regressions, then the full Windows suite.** Focused runner regression: `.venv\Scripts\python.exe -m pytest tests/test_desktop_ui_integration.py tests/test_desktop_selection_gui.py tests/test_desktop_consent_lifecycle.py tests/test_desktop_requested_text.py -q --basetemp "$env:RUNNER_TEMP/spt-b-integration"`. Run without a real browser/account.
- [ ] **Step 5 — Review the T4 checkpoint against file boundaries.** The controller/interaction/worker/output/capture/runtime diff must be empty. If a real need requires backend changes, stop the slice and revise the plan; do not slip them in as UI cleanup.

<a id="t5--gerbang-runner-artifact-dan-serah-terima-irisan-pertama"></a>
<a id="t5-gerbang-runner-artifact-dan-serah-terima-irisan-pertama"></a>
### T5 — Runner gates, artifacts, and first-slice handoff

**Files:** No product code changes are planned. Update `docs/ui-ux/README.md` only for partial implementation status after evidence exists. Create `docs/superpowers/reports/2026-10-13-ui-b-phase1-evidence.md` when execution happens. Use the GUI/build/branding tests and all new T1–T4 tests.

**Interfaces:** Consumes the T4 product head, the `spt_gui.self_test`/`build_desktop.validate_report` schema, test manifest, and existing workflow artifacts. Produces a traceable evidence report. T5 is verification, not a feature: do not create artificial RED failures for checks that already pass.

- [ ] **Step 1 — Freeze the candidate head for proving.** Record the head SHA, run/attempt, and correct checkout/merge SHA; check main base changes since T4. If the product tree changes, repeat the gates on the new tree. Do not use results from a run cancelled by concurrency as completion evidence.
- [ ] **Step 2 — Verify all runner tests.** The serial Windows full suite, portable subset, lock audit, and worker fresh/reuse still run. Ensure all T1–T4 nodes are in the Windows manifest; the Linux subset is not manipulated to skip tests. The full Windows command read from the workflow is the reference; `scripts/ci_tests.py` and workflows are not edited.
- [ ] **Step 3 — Re-read the correct source/frozen artifacts.** Record concrete artifact IDs, read the actual manifest/hash/self-test report, match Python/Tcl/Tk, the three special texts, `personal_use_labels`, GUI controls, resource allowlist, `credentials_accessed=False`, and `live_scrape=False`. Check source and frozen, not only document text or source results. Do not change validators to accept a wrong report.
- [ ] **Step 4 — Review slice results and their limitations.** Check synthetic regular/compact shell screenshots, AC01–AC05, and existing consent/output/PDF regressions. No claim that all a11y/DPI/performance or AC06–AC28 are done. If there are defects, return to the owning T1–T4, add a regression that genuinely fails on the runner, then rerun the gates with a new SHA.
- [ ] **Step 5 — Publish the report and stop before slice 2.** The report maps AC01–AC05 to test nodes/runs, and records visual evidence and gaps. The guide status is “slice 1”, not “B design complete”. The report commit is separate from the tested product tree and recorded as docs-only. The product PR is ready for review, not automatically merged/deployed; manual Coretax/Excel/UI acceptance still waits for consolidation and separate approval.

<a id="6-verifikasi-bukti-dan-kondisi-berhenti"></a>
## 6. Verification, evidence, and stop conditions

The execution report has the table `Task | RED head/run/node | GREEN head/run/node | Review | Remaining`. Do not fill IDs with guessed examples. If there is no runner or dispatch permission, stop at the written tests and report that no evidence exists yet; do not substitute local execution.

| Check | Passes if | Not sufficient |
| --- | --- | --- |
| AC01–05 contracts | New nodes pass on Windows for the recorded head/merge tree. | Screenshots, docs-green, or old baseline results. |
| Baseline integration | Selection, consent, overwrite, Stop, login, output/PDF still pass the full suite. | Only pure reducer tests. |
| Thin GUI | No transitive browser/exporter/output imports into the GUI and the worker allowlist is unchanged. | UI files look small without checking imports. |
| Distribution | Real source/frozen reports, exact artifact IDs, contents/hash rechecked. | Green run without reading the correct artifacts. |
| Scope | Slice 1 only; new dialog/results/login/performance behavior marked not done. | Claim “B design complete” based on the shell alone. |

This plan has been checked as a document: T1–T5 interfaces are consistent, the five Review Focus items have owning tests, and all ACs are mapped to clear slices. It is not implementation or product-test evidence. No pytest, product import, Tk, browser, build, or live access was run while writing this plan.

<a id="7-referensi-sumber-yang-diperiksa"></a>
## 7. Checked source references

| Source | Context used |
| --- | --- |
| [App baseline](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/app.py) | Constructor, view handles, start/stop, login branch, `_reply_interaction`, existing dialogs. |
| [GUI tests](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/tests/test_desktop_gui.py) and [owner texts](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/tests/test_desktop_requested_text.py) | Old synthetic events without job IDs, real widgets, geometry, independent expected text. |
| [Lifecycle consent](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/tests/test_desktop_consent_lifecycle.py) | Stop/terminal/worker exit and private consent signals. |
| [Self-test](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_gui.py) and [build](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/build_desktop.py) | Actual reports and frozen checks that must be retained. |
| [Test routing](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/scripts/ci_tests.py) and [workflow](https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/.github/workflows/windows-build.yml) | Windows full suite, portable allowlist, PR/main/dispatch triggers, concurrency. |

<a id="8-serah-terima-rencana"></a>
## 8. Plan handoff

Specification approval is recorded; this B-TK-P1 plan is a new artifact to review before execution. Execution recommendation: **inline/native**, order T1–T5, with per-task change review and GitHub runner tests. Tasks depend on each other through small interfaces; parallelizing implementation on the same App is not needed.

If a subagent tool is available in the execution session, use it for fixture investigation or independent review, not to share App edits concurrently. Method choice and approval to run the plan are not yet assumed. No merge or deployment is implicitly approved.

