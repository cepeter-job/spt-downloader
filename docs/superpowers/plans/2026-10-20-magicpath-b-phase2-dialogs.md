# MagicPath B — Phase 2 Dialogs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clarify SPT selection and file replacement in two existing dialogs, without changing identity, consent, capture, or business output.

**Architecture:** The App keeps its modal, job, request/reply, and teardown. Changes are limited to selection/overwrite methods, small native sizing helpers, the copy catalog, and tests. Selection is done first, then overwrite, then combined verification; no new dialog/event bus subsystem.

**Tech Stack:** CPython **3.14.8/GIL**, Tkinter/ttk stdlib, pytest from `locks/test.txt`, packaging from `locks/build.txt`. No new product dependencies. Product/test execution only on GitHub runners.

**Spec:** [B-TK-P2-D1](../specs/2026-10-20-magicpath-b-phase2-dialogs-design.md). The owner stated **“Approve B-TK-P2-D1”** on 20 October 2026, against commit `1766e01aa4c27e34794df7a17b406217be633e67`, blob `e7baa072082211239384a2a13baa2dbd254011b4`. The design snapshot was not edited; its draft status is history from before approval.

## Global Constraints

1. Product baseline `main@977b06846554ca1f2e5af512a69fb201f2cbe8d1`: one job, private request/reply, payload **16 MiB**, unique ID up to **512 characters**, deadline **600 seconds**, GUI polling **100 ms**, modal reflow **75 ms**. Does not change controller/worker/interaction/ui_state, capture/output, dependencies, allowlist, Python pins, LICENSE, or product CI.
2. Selection reply is exactly `{'selected_ids': [...]}` in the **original inventory order**. Starts empty; search clears the selection; sort preserves query/selection/focus. Overwrite is bool only; Escape/X on selection = Stop, Escape/X on overwrite = False, **Alt+S on both = Stop without reply**. False/stale replies create no progress or terminal state.
3. Overwrite folder must be a nonblank string, but is displayed literally; do not guess destinations, normalize paths, inspect the filesystem, or modify the snapshot. Normal/correction stays separate per SPT Model; source values, rollback, resume folder, and relative PDF links remain unchanged.
4. Target client area selection **920×600 DIP**, overwrite **800×520 DIP**; acceptance for both **640×560** and **540×390 DIP**, effective **100/150/200%** when area permits. Parent monitor work area and modal border must be measured; do not change root geometry or DPI awareness. Fonts are not shrunk; action bar stays outside the scroll body.
5. Synthetic data only; no real accounts/portal. Keep the five owner texts and bugreport, without `app.credit`; desktop defaults JSON-hybrid/saved DOM/CLI DOM unchanged. Dirty settings, batching, multijob, dark mode, GUI resume, and merge/deployment are out of scope. [AGENTS.md](../../../AGENTS.md) forbids pytest/product import/Tk/browser/self-test/build/EXE on vm148 or local containers.

## Review Focus

1. **Queued empty-selection event after filter:** the reset message is not lost; a query with the same normalization result still clears consent. T1: `test_filter_reset_survives_empty_tree_events`.
2. **Row focus changes without selection changing:** the ID field follows the visible `tree.focus()`, including keyboard navigation. T1: `test_focused_id_tracks_navigation_without_selecting`.
3. **Job changes while a private request is read:** an old request's invalid folder does not stop the new job. T2: `test_stale_malformed_folder_cannot_stop_new_job`.
4. **Close while reflow is pending:** the old modal leaves no timer/grab behind and does not steal terminal shell focus. T1/T2: `test_dialog_close_cancels_only_owned_callbacks`, `test_old_reflow_cannot_steal_terminal_focus`.
5. **Small work area and additional read-only Entries:** root is unchanged, ID/folder are not mistaken for search, all long texts can be inspected. T1/T2: `test_dialog_sizes_leave_parent_unchanged`, `test_long_readonly_values_remain_literal_and_reachable`.

---

<a id="1-status-dan-baseline-eksekusi"></a>
## 1. Status and execution baseline

**B-TK-P2-P1 plan revision — ready for review, not yet executed.** Design approval authorizes this plan, not code or merge. Add the plan to PR #52; PR #50 and other PRs are not merged. Recommended execution **inline T1→T2→T3** with one final independent review, after plan and execution-instruction review. The first-phase method is not considered automatic authorization for the second phase.

During execution, re-check `main`/AGENTS/source; reconcile if contracts changed. Use the isolated branch `feat/ui-b-phase2-dialogs`, not main/docs branch. If #52 is not yet merged, the product branch may start from the approved docs head and still target main so existing workflows run; explain the docs commits carried along. Do not merge #50/#52 as a shortcut.

<a id="2-peta-file-dan-antarmuka"></a>
## 2. File map and interfaces

| Owner | Files | Standalone deliverable |
| --- | --- | --- |
| T1 selection | `spt_desktop/app.py`, `spt_desktop/ui_theme.py`, `spt_desktop/ui_copy.py`; `tests/test_desktop_selection_gui.py`, `tests/test_desktop_selection_sorting.py`, `tests/test_desktop_ui_copy.py`, `tests/test_desktop_ui_theme.py`; new `tests/test_desktop_dialog_layout.py`; `tests/support_gui.py` observation/teardown only | New selection and modal ownership, while existing overwrite keeps working |
| T2 overwrite | `spt_desktop/app.py`, `spt_desktop/ui_copy.py`; `tests/test_desktop_selection_gui.py`, `tests/test_desktop_ui_copy.py`, `tests/test_desktop_dialog_layout.py` | Required folder, read-only paths, exact counts and decisions; explicit valid/malformed fixtures |
| T3 evidence | Existing full suite/source/frozen; only after evidence is available add `docs/superpowers/reports/2026-10-20-ui-b-phase2-evidence.md` and `docs/ui-ux/README.md` status | Acceptance matrix, screenshot/timing/DPI and exact artifact; no new product features |

No new product modules or large App split. `spt_gui.py`/`build_desktop.py` are retained; existing self-tests observe selection/sorting. If an actual selector must change, include evidence and change the narrow selector together with its tests in the related task, not schema/validators or capture machinery in the EXE.

<a id="interface-t1-untuk-t2"></a>
### T1 interfaces for T2

- `client_work_area(window: tk.Tk | tk.Toplevel, *, monitor_window: tk.Misc | None = None) -> tuple[int, int]` in `ui_theme.py`: existing calls stay the same; monitor may come from the parent, border/client from the modal itself. The tuple is size only, not proof of screen position or per-monitor awareness.
- `configure_dialog(dialog: tk.Toplevel, parent: tk.Tk, *, size_dip: tuple[int, int]) -> float`: use `effective_scale(parent)`, existing named fonts, styles **SPT.Dialog.Treeview** and **SPT.Dialog.Treeview.Heading**; rowheight = measured body linespace + 8 DIP. Initial target/minimum 540×390 is clamped to the parent monitor work area. If measurement fails → leave it to the window manager, not guessed size/minimum. Do not call `configure_theme(parent)` again; return the effective scale without changing global scaling. Use the parent monitor's native work rectangle to place the modal inside that area (center on parent if it fits, clamp edges including border); tuple size alone is not proof of correct placement.
- `App._new_interaction(self, key, title)` adds registry fields `layout_after: str | None = None`, `bindings: list[tuple[tk.Misc, str, str]] = []` to the existing dictionary; `traces` stays. Timers are scheduled/cancelled on the **dialog** owner; bindings store widget/sequence/id, not `unbind_all`.
- `App._close_interaction(self, interaction=None) -> None`: invalidate first, cancel timers, discard modal-owned traces/bindings, release grab/destroy then restore focus. Idempotent and does not cancel root/Settings/other view timers. `_reply_interaction`, `_interaction_current`, and `_interaction_error` remain the existing authority.
- Each dialog method has closures `request_reflow(event=None) -> None`, `reflow() -> None`: one 75 ms pending token, current-interaction guard, measured wrap/rowheight. Resize does not re-insert data or clear selection. No universal dialog base class.

Stable internal widget names: selection `search`, `records`, `focused_id`, `scope`, `summary`, `notice`, `confirm`, `stop`; overwrite `folder`, `files`, `file_count`, `confirm`, `decline`; both dialogs `body_viewport` and `actions`. Names do not come from raw IDs/paths. Add test helper `named_widget(dialog, name)` in `tests/support_gui.py`, which finds exactly one named widget among descendants. Migrate search selectors that previously relied on the first Entry to use the `search` name; behavior observations stay the same.

New fixture **`active_app`** in `tests/test_desktop_dialog_layout.py`: real App/visible Tk root, `ConsentController({})`, synthetic NPWP `0000000000000001`, year `2025`, synthetic start; yields `(root, app, controller)` **before the consent event**. Helper **`settle(root)`** waits for a 250 ms sentinel in tests. No product nested loops. Teardown runs `_close_interaction()` first, `_dispose()` next, then fixture timers. Timer/trace/grab assertions happen **before** the finalizer cleans the root so leaks are not hidden by cleanup. Default `window(tmp_path, payload, kind='selection')` still requires one modal; do not add folders automatically.

<a id="3-tdd-pada-runner"></a>
## 3. TDD on the runner

All pytest commands in this plan apply **only to a GitHub Windows runner prepared with the repository locks**, not the vm148 terminal. Existing full suite:

```powershell
.venv/Scripts/python.exe -m pytest tests -p scripts.ci_tests --ci-workload windows -q --basetemp "$env:RUNNER_TEMP/spt-pytest-windows" --ci-manifest "$env:RUNNER_TEMP/test-inventory.json" --durations=10
```

On T1/T2, commit/push the `test:` tests first; read the RED node and bind head/merge SHA/run before implementation. Then commit/push the solution and read full GREEN. Do not lose the RED run because concurrency cancels it. The focused recipe in each task is not an arbitrary filter parameter on workflow_dispatch. Collection failure from a wrong fixture is not behavioral RED: fix the fixture first; new helpers are imported inside test functions. Do not change CI rules or run the product locally when the runner is unavailable.

<a id="4-tugas-implementasi"></a>
## 4. Implementation tasks

<a id="t1--selection-konteks-keyboard-dan-layout-native"></a>
<a id="t1-selection-konteks-keyboard-dan-layout-native"></a>
### T1 — Selection: context, keyboard and native layout

**Files:** T1 files in the section 2 table. **Interfaces:** consumes `_read_interaction`, `_selection_detail_key`, `_ui_state`, `_reply_interaction`, and `copy_text`; produces `App.selection_dialog(self, event) -> None` with the same public contract and the section 2 native/ownership interfaces for T2. Overwrite behavior is unchanged so far.

- [ ] **Step 1 — Add the following failing contract tests.** Use `active_app` before the request for snapshot cases; use the `window` fixture for ordinary selection cases. Test names/assertions are the contract to be fulfilled, not current execution results.

| Test | Required assertion |
| --- | --- |
| `test_selection_context_uses_matching_job_snapshot` | Form StringVar changes after start → context stays the job snapshot NPWP/year. Missing/mismatched snapshot → `Konteks permintaan tidak tersedia`, no fallback. |
| `test_filter_reset_survives_empty_tree_events` | Select → edit query → empty selection, submit disabled, reset hint remains after queued empty event. A query equal under `.strip().casefold()` also resets. A new visible selection clears the hint. |
| `test_selection_empty_and_no_match_keep_exact_counts` | Inventory [] → 0/0/0 + empty message; three records/no match → 0/0/3 + no-match message. No reply/default-all. |
| `test_focused_id_tracks_navigation_without_selecting` | Mouse/arrow/Ctrl-navigation updates the readonly ID without changing selection. ID `::synthetic {return}; [literal] / Ω` and 512-character IDs stay literal; non-visible focus → empty; copy is not consent. |
| `test_alt_j_and_header_preserve_filtered_selection_and_reply_order` | Existing A–Z/Z–A stays, query/raw values/selection/focus preserved, focused row is visible; reply in inventory order. All existing chronology/leading-zero/unknown/source-ties oracles remain. |
| `test_only_focused_submit_activation_sends_selection_once` | Enter on search/tree and double-click tree → zero replies. Click/Enter/Space on active button → one reply; a second callback does not Stop or resend. |
| `test_dialog_sizes_leave_parent_unchanged` | Target 920×600/minimum clamped, parent monitor with modal border; root geometry/font/scale unchanged. A failed native probe does not force a new size. |
| `test_selection_layout_keeps_actions_visible_and_body_reachable` | Parameters 920×600, 640×560, 540×390: actions intact within client; labels not overlapped by buttons; Tab/Shift+Tab reaches search/tree/ID/buttons and body scroll reveals the focused control without changing selection. |
| `test_selection_reflow_preserves_data_and_owned_resources` | 20 resize requests → one timer; query/selection/ID unchanged. 25 open/close cycles with no net live modal/timer/trace/grab or Tcl error; root sentinel remains. |
| `test_old_reflow_cannot_steal_terminal_focus` | Pending reflow → terminal → result/Start focus → wait for timer; subsequent focus/job stays correct, Alt+J is not left on root. |

Add the five selection keys exactly per spec §5 to the independent oracle `test_catalog_matches_approved_copy`; add `test_phase2_selection_copy_is_exact` containing the approved literal pairs. All 44 old key/values remain; target after T1 is **49 IDs**. Do not generate expected values by reading runtime COPY.

Core example of the new test (helper `named_widget` comes from section 2; Tk and fixtures are imported in the test module as in the baseline):

```python
def test_selection_context_uses_matching_job_snapshot(active_app):
    root, app, controller = active_app
    controller.payload = {'records': []}
    app.npwp.set('0000000000000002')
    app.year.set('2024')
    app.on_event(consent_event(controller))
    settle(root)
    dialog = app._interaction['dialog']
    scope = named_widget(dialog, 'scope').cget('text')
    assert '0000000000000001' in scope and '2025' in scope
    assert '0000000000000002' not in scope and '2024' not in scope
    assert controller.replies == []
```

Add None/different job ID snapshot cases with exact fallback assertions through the public builder `app.selection_dialog(event)` on an active controller. Do not weaken job/state mismatch rejection in `App.on_event` just to force the modal to appear. The context in the named Label `scope` uses two lines `NPWP permintaan: <literal>` and `Tahun pajak permintaan: <literal>`; do not put its data into the count template.

- [ ] **Step 2 — Prove RED on the runner.**

```powershell
.venv/Scripts/python.exe -m pytest tests/test_desktop_selection_gui.py tests/test_desktop_selection_sorting.py tests/test_desktop_ui_copy.py tests/test_desktop_ui_theme.py tests/test_desktop_dialog_layout.py -q --basetemp "$env:RUNNER_TEMP/spt-p2-t1"
```

Expected: helper/copy/control do not exist yet or new behavioral assertions fail; not a collection error or weakened baseline. Record node/run before the solution.

- [ ] **Step 3 — Implement selection and section 2 interfaces.** Body order: instructions/context → search → table → readonly ID → counts/notice; separate action bar. The five new keys are used on widgets, not only present in the catalog. Sorting helper and reply order stay.

Counts always use `selection.summary`; separate notice for no-match/empty/reset. Latch `reset_pending` before deleting rows; a queued empty selection does not clear it, only a valid visible selection does. `sync_focused_id(event=None) -> None` reads focus after class events via `<KeyRelease>`, `<ButtonRelease-1>`, `<FocusIn>`, and the selection callback. After sort, `tree.see(focus_iid)` if still visible, without taking keyboard focus to another control.

The Alt+J wrapper calls the existing `sort_type()` handler and returns `'break'`. Enter/Space on the submit button itself does one invoke then `'break'` so class bindings do not repeat it; no approve binding on root/dialog/tree. Body scroll reveals the focused control. Wheel over the table moves only the table, not the body as well. Cancel/close still goes to `_cancel_interaction`; no implicit selection.

- [ ] **Step 4 — Prove the T1 GREEN recipe and full Windows suite.** Existing selection/sorting/consent, locked copy, lifecycle, source/frozen self-tests still pass. A withdrawn root fixture is not screenshot evidence; visual testing is in T3. No worker/IPC changes.
- [ ] **Step 5 — Commit the solution and record the checkpoint.** Message `feat: refine selection dialog context and native keyboard layout`. Ledger contains RED/GREEN head/merge/run, nodes, fixture delta, and evidence not yet available. Do not start T2 while the suite is red.

<a id="t2--overwrite-folder-wajib-dan-keputusan-exact"></a>
<a id="t2-overwrite-folder-wajib-dan-keputusan-exact"></a>
### T2 — Overwrite: required folder and exact decisions

**Files:** T2 files in section 2. **Interfaces:** consumes T1 sizing/style/ownership, `_read_interaction`, and `_reply_interaction`; produces `App.overwrite_dialog(self, event) -> None` with validation before the modal, readonly folder, file count, and safe focus. Reply schema unchanged.

- [ ] **Step 1 — Write the following tests and five overwrite copy oracles.** Invalid cases use `active_app`, not a helper that already requires one modal.

```python
@pytest.mark.parametrize('folder', [None, '', ' \t\n', 7, False, [], {}])
def test_blank_or_nonstring_folder_never_opens_confirmation(active_app, folder):
    root, app, controller = active_app
    controller.payload = {'files': ['SPT_Badan_2025_Normal.xlsx'], 'folder': folder}
    app.on_event(consent_event(controller, 'overwrite'))
    settle(root)
    assert controller.stopped and controller.replies == []
    assert app._interaction is None
    assert not any(isinstance(child, tk.Toplevel) for child in root.winfo_children())
    assert app._ui_state.terminal_status is None
    assert 'Folder hasil sebelumnya belum tersedia.' in app.status.get()
```

| Additional test | Required assertion |
| --- | --- |
| `test_missing_folder_is_not_defaulted` | Folder key intentionally omitted → zero modal/reply, Stop only the current job; payload not mutated. |
| `test_stale_malformed_folder_cannot_stop_new_job` | Fake read_request changes controller.job_id before returning the invalid folder → zero Stop/reply/modal for the new job. A foreign event rejected at the start also does not read the payload. |
| `test_long_readonly_values_remain_literal_and_reachable` | Folder with nonblank leading/trailing spaces stays exact via Entry.get(); insert/delete does not change it. Long paths/Unicode/duplicates preserved, count=len(files); does not add/remove resume. |
| `test_overwrite_keyboard_decisions_preserve_protocol` | Escape/X → False, Alt+S → Stop without reply, approve → True; initial safe focus and Enter/Space decline → False; duplicate callback once. |
| `test_overwrite_response_false_and_exception_do_not_fabricate_results` | False does not change status/count/terminal or add Stop. I/O exception uses the existing error path for the current job only, not a successful terminal. |
| `test_overwrite_layout_keeps_actions_visible_and_paths_reachable` | Parameters 800×520, 640×560, 540×390: safe/approve stay intact, readonly folder can be selected/scrolled, both scrollbars reach all paths; keyboard does not trigger True from field/table. |
| `test_dialog_close_cancels_only_owned_callbacks` | Close/cancel/terminal while a timer is pending discards the modal's own callbacks, root sentinel still alive; 25 cycles with no net handles/trace/grab/Tcl error. |

The five overwrite keys exactly per spec §5 bring the total to **54 IDs**. `_COUNT_PARAMETERS['overwrite.files_count'] = frozenset({'count'})`. Test `test_overwrite_count_template_is_strict`: 0 → `0 file akan diganti.`, 2 → `2 file akan diganti.`; bool/string/float → TypeError; negative/missing/extra → ValueError. Change the literal oracle deliberately, do not copy runtime COPY; selection/detail formatter unchanged.

Migrate every overwrite fixture intended as valid in `tests/test_desktop_selection_gui.py` to use the explicit synthetic folder `C:\Users\SYNTHETIC_USER\Downloads\SYNTHETIC_EXPORT`. Missing-folder cases are created separately. Some fixtures have `resume.xlsx`: keep them as UI tests that do not edit the snapshot, even though the real worker excludes them. Transport/lifecycle tests that do not build a GUI are not given a folder without reason. `test_overwrite_displays_the_exact_prior_export_folder` reads the named readonly Entry `folder` and compares the whole `.get()` to the folder, not substring/exists. The positive one-modal assertion remains.

- [ ] **Step 2 — Prove RED.**

```powershell
.venv/Scripts/python.exe -m pytest tests/test_desktop_selection_gui.py tests/test_desktop_ui_copy.py tests/test_desktop_dialog_layout.py -q --basetemp "$env:RUNNER_TEMP/spt-p2-t2"
```

Expected: baseline accepts missing/whitespace folder or has no new widget/template. Failure must be due to those contracts, not a fixture fixing the input.

- [ ] **Step 3 — Implement the minimum.** After the private read, validate files exactly as baseline; folder must be `isinstance(folder, str) and bool(folder.strip())`, without mutating the raw value. Invalid uses `overwrite.context_missing` to `_interaction_error(key[0], ...)` before the modal; no artificial False. Valid uses size 800×520 via T1; readonly folder, nonselectable list, file count, whole-file explanation. Measure the longest file string width so horizontal scroll reaches the suffix. No filesystem calls/choose-folder/per-file checkbox.

Escape/X/decline → `_reply_interaction(..., {'overwrite': False})`; explicit approve True; Alt+S → `_cancel_interaction`. All callbacks use the current-interaction guard. Do not change close-before-response or move authority to the view. The existing reducer/worker determines progress/terminal/output.

- [ ] **Step 4 — Prove full Windows GREEN and safety regression.** Additional diagnosis recipe on the runner:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_desktop_selection.py tests/test_desktop_selection_transport.py tests/test_desktop_consent_lifecycle.py tests/test_desktop_overwrite.py tests/test_desktop_overwrite_safety.py tests/test_model_workbook_publication.py -q --basetemp "$env:RUNNER_TEMP/spt-p2-safety"
```

Expected: snapshot-changed/newer-folder/deadline/Stop/rollback tests still pass, no real account data.
- [ ] **Step 5 — Commit the solution and record the checkpoint.** Message `feat: require exact folder context for overwrite confirmation`. Bind head/merge/run; backend/output/CI diff must be empty. Do not declare Phase 2 complete before T3.

<a id="t3--verifikasi-gabungan-bukan-penambahan-fitur"></a>
<a id="t3-verifikasi-gabungan-bukan-penambahan-fitur"></a>
### T3 — Combined verification, not feature addition

**Files:** report/status in the section 2 table. **Interfaces:** consumes T2 product head, baseline `977b068`, identical synthetic payload, and existing pipeline artifacts; produces the P2-01–P2-18 matrix with per-SHA evidence. No artificial RED for gates that already pass; new defects go back to T1/T2 for regression first.

- [ ] **Step 1 — Freeze the candidate and verify the existing pipeline.** Record head, checkout merge tree, run/attempt; full Windows, portable inventory, audit, source/frozen self-tests must pass. All new test nodes must be in the Windows inventory. Results of the later docs-only commit are distinguished from the tested product tree.
- [ ] **Step 2 — Verify visual, keyboard and scale on the authorized runner.** Selection 920×600, overwrite 800×520, both 640×560/540×390; selection states initial/multi-select/search-reset/no-match/long-ID and overwrite long-folder/long-path/decline. At minimum native screenshots of both modals at normal/compact/minimum; record actual client/work-area so a clamped 920×600 request is not claimed as full size. Check action bar, all text via scroll, focus traversal, Alt+J, Escape/X, resize, and terminal focus after timers.

The existing pipeline does **not** provide dedicated screenshot/DPI/dialog-timing. Do not put PNGs into the EXE/five-file payload/test-inventory schema or change user-owned CI to obtain them. If an authorized runner diagnostic path is not yet available, request permission for **one separate, unmerged diagnostic branch/draft PR** before creating it. Only on that branch: `scripts/_p2_dialog_evidence.py` and `.github/workflows/p2-dialog-evidence.yml`, exact baseline/candidate checkout, same production pin/lock/action SHA, no secrets/portal; upload synthetic JSON/PNG only. Close the diagnostic PR without merge after evidence is stored; branch cleanup follows authorization. If that path is unavailable, P2-13/14/16 stay NOT VERIFIED, not run locally. Plan approval is not permission to insert new workflows into the product PR.

For P2-14, change actual scaling before creating the App process and report native `GetDpiForWindow`, `tk scaling`, `effective_scale`, pixel/DIP/client/work area; repeat at 100/150/200% on a sufficiently large display. Enlarged screenshots or monkeypatched scale are not evidence. Tk-only results are labeled toolkit-scaling, not considered per-monitor Windows DPI. When OS-scaling cannot be tested, mark that evidence open, do not treat geometry tests as a substitute. Full High Contrast/screen reader coverage stays outside this scope.

- [ ] **Step 3 — Measure before batching.** Baseline and candidate run on the same Windows job in separate subprocesses/checkouts, identical payload: 1/100/1,000 records and overwrite with long paths. One warm-up is excluded, **10 repetitions** per size/action; `perf_counter_ns` measures handler and layout until stable. Record open/filter/sort and cancellation timer service delay; do not count fixture fixed sleep as render time. If the harness waits for settle, stop recording when the related geometry/work events stabilize, not after the maximum wait.

Store ms samples, median, p95 nearest-rank (for 10 samples equal to maximum), maximum, payload bytes, Python/Tcl/Tk, scale/window, and revision. The ≤100 ms feedback target is an evaluation, not a flaky wall-clock assertion. Over 100 ms on ≥2 repetitions → report the gap and propose a separate batching delta; do not shrink the dataset/list or add threads quietly. No optimization claim without evidence.

JSON schema per action: `revision`, `python`, `tcl`, `tk`, `effective_scale`, `native_dpi`, `client_px`, `inventory_size`, `payload_bytes`, `operation`, `samples_ms`, `median_ms`, `p95_ms`, `max_ms`, `cancel_service_ms`, `synthetic=true`, `portal_accessed=false`. The screenshot manifest stores state, relative filename, client dimensions, and SHA-256. Use synthetic data only and do not include account logs/captures.

- [ ] **Step 4 — Final review and exact artifact readback.** One fresh-context review of the entire product range, using spec/plan/Review Focus as reference. Critical/Important → add RED regression, fix in the owning task, full GREEN, refresh affected evidence; Minor noted. Download exact-ID package/inventories; match API ZIP digest, five files, all SHA256SUMS, Python/GIL/resource allowlist, frozen report, and `credentials_accessed=false`/`live_scrape=false`. Source self-test is proved through runner steps/assertions, not claimed from a downloaded source report if the pipeline does not export it. A changed head needs the related gates re-run.
- [ ] **Step 5 — Publish the report, do not auto-merge.** Save `docs/superpowers/reports/2026-10-20-ui-b-phase2-evidence.md`, linked from the active guide, with PASS/FAIL/NOT VERIFIED per acceptance. Do not mark the phase complete if P2-14/16 or other required gates are not yet proved. Save hashed snapshot/timing to an authorized destination before artifact retention expires. Keep the P1 archive and approved spec. Stop before merge/deployment/dirty Settings or other phases.

<a id="5-peta-acceptance-dan-self-review-rencana"></a>
## 5. Acceptance map and plan self-review

| Acceptance | Owner | Minimum evidence |
| --- | --- | --- |
| P2-01–P2-06 | T1 | Snapshot, empty/reset/search, sort/original IDs, focused ID and keyboard approval |
| P2-07–P2-09 | T2 | Folder missing/type/raw, literal list/count, safe decision/Stop/X |
| P2-10–P2-12 | T1 + T2 | False/exception, stale/deadline and callback/grab/trace lifetime, 25 cycles |
| P2-13–P2-16 | T1/T2 implementation; T3 evidence | Geometry, native screenshot, actual scaling/focus and paired timing; missing evidence explicit |
| P2-17–P2-18 | T3 | Source/frozen/output regression, exact artifacts, locked copy/defaults and scope diff |

Author self-review: every spec section has an owning task; the five Review Focus items have tests. Shared names/signatures are defined before T2 uses them; helpers do not take controller authority. Setup/copy/fixture live in the task that uses them, not a separate scaffolding task. There is no product implementation or runtime evidence while writing this document. Source/fixture investigation used independent read-only agents; **plan consistency review was done by the author**, not claimed as an independent review.

## 6. Handoff

The **B-TK-P2-P1** plan revision is ready for review; the **B-TK-P2-D1** design is already approved, do not request its approval again. There is no pytest, product import, Tk/browser, build/EXE, DPI experiment, benchmark, screenshot, or new MagicPath revision yet. Current changes are only the plan document addition and approval record; the approved spec and other PRs are unchanged.

Review especially sections 1–3 and the T3 evidence path, then choose/confirm execution. Recommendation **inline T1→T2→T3**, because both dialogs share the App lifecycle; do not edit App in parallel. The ledger must store run/node/head per task and all decisions that change the plan. Merge, release/deployment, and account access decisions stay separate from execution approval.

