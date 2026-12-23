<a id="magicpath-b--tahap-2-dialog-pilihan-spt-dan-penggantian-hasil"></a>
<a id="magicpath-b-tahap-2-dialog-pilihan-spt-dan-penggantian-hasil"></a>
# MagicPath B — Phase 2: SPT selection and result-replacement dialogs

**Revision:** B-TK-P2-D1 · 20 October 2026. **Status:** design proposal for owner review; implementation approval not yet granted.

**Product baseline:** `main@977b06846554ca1f2e5af512a69fb201f2cbe8d1`. The [reviewed UI/UX baseline](https://github.com/cepeter-job/spt-downloader/blob/7a36b2e6c1c5d0490652be0db15ae94d50f12f42/docs/ui-ux/baseline-2026-10-20.md) is in PR #50, which was still open at the time of writing. This specification stands alone on top of the `main` source; it does not merge PR #50 or any other product PR.

**User goal:** select SPT confidently and understand which files will be replaced, without hunting for buttons scrolled off the screen or losing the selection's identity. It remains **MagicPath B**, **Tkinter/ttk**, one active job, natural Indonesian wording, and all existing business functions. The final “Done” closes the baseline review; it is not approval of the code, a merge, or this new design.

<a id="1-keputusan-inti-dan-batas-tahap"></a>
## 1. Core decisions and phase scope

Recommendation: **clean up the two existing dialogs and require folder context before overwrite approval**. Do not rebuild the B shell, selection, sorting, JSON-hybrid, login, or tax output. The decisions that still need review are the deltas in the following table.

| Proposed delta | Reason | What stays unchanged |
| --- | --- | --- |
| Dialog layout follows the B theme, work area, and measured text sizes | Dialogs still use fixed minimums and wraplength; widget existence is not proof that its content is visible | Native Toplevel/Treeview, four selection columns, modal behavior and one active request |
| Job context, selection counts, and highlighted row ID are easy to inspect | Visual selection must be clear before fetching details | Literal record ID/source values; not a new NPWP or portal-account verification |
| Overwrite folder must be present and shown in full | The GUI still accepts a missing `folder` key; the production worker already sends it | Does not guess Downloads/latest folder or change backend snapshot/publication |
| Keyboard and action messages aligned | Escape/Alt+S have different meanings between the two dialogs; approval must not be triggered accidentally | Search clears the selection; sort preserves it; rejection still waits for the worker terminal |
| Render measurement before optimization | The existing filter re-inserts rows synchronously; there is no latency evidence on the target dataset yet | Does not immediately add batching, threads, pagination, or new record-count limits |

**Outside this phase:** dirty Settings confirmation, Settings/login caption changes, detail/default source changes, toolkit migration, multijob, queues, checkpoint resume through the GUI, dark mode, backend/Excel/PDF, adding tax lists, release/deployment, and full-application benchmarks. The workbook separation by Masa/year **and the literal Model SPT**, the verified folder resume index, bugreport contact, and removal of personal-name footers remain in force.

<a id="pilihan-pendekatan"></a>
### Approach options

| Approach | Trade-off | Decision |
| --- | --- | --- |
| Layout and validation delta on the existing dialogs | Small change; preserves the App lifecycle and public tests, but App methods are not yet broken up extensively | **Recommended for the first slice of Phase 2** |
| Move all dialogs/state to a new subsystem at once | May tidy large files, but adds callback/ownership migration before the need is proven | Deferred; not a visual requirement |
| Add batching/virtualization and new selection controls all at once | Can help large datasets, but risks changing identity, order, and approval timing | Only through a separate delta after measurement |

<a id="2-kontrak-baseline-yang-harus-dipertahankan"></a>
## 2. Baseline contracts that must be preserved

The dialogs originate from `App.selection_dialog` and `App.overwrite_dialog`. The App reads data through `controller.read_request(event)`, not stdout event metadata. Events carry job/request identity; private data uses job-bound request/reply files. The existing **16 MiB** transport limit remains owned by `interaction.py`; record IDs are unique, non-empty, at most **512 characters**. Tcl IDs remain local ordinals such as `record-0`, not record IDs from the source.

| Existing contract | Remains after Phase 2 |
| --- | --- |
| Selection reply | Exactly `{'selected_ids': [...]}`; at least one unique ID from the inventory; reply order follows the original inventory, not the sorted display |
| Overwrite reply | Exactly `{'overwrite': True}` or `{'overwrite': False}`; real boolean values, not 0/1/string; the decision applies to the whole snapshot list, not per file |
| Initial selection | Zero selection, the **Sedot SPT terpilih** button is disabled; no automatic select-all |
| Search | Casefolded substring of display values/IDs; the search query may be trimmed for matching, source values are not changed; every search change clears the selection, including when the normalized query is unchanged |
| Sorting | Initial order Badan → Pasal 21/26 → Unifikasi → PPN → others; clicking Jenis pajak toggles type-only A–Z/Z–A; chronology/model and stable source ties remain per baseline |
| Stale/repeated consent | A foreign or already-used job/request does not open a new dialog, does not resend the reply, and does not stop the next job |
| `respond=False` result | Close/dismiss per the lifecycle; do not create 0/N, progress, terminal, or call an extra stop from the view because the response was assumed successful |
| Overwrite rejection | `cancellation_pending` is not terminal; the worker decides publication and sends the final status; old files including the resume are not rewritten because of the rejection |
| Stop and timeout | Stop still wins; the existing 600-second request deadline and 100 ms GUI polling are unchanged; the UI does not create a new countdown/deadline from when the dialog opened |

GUI validation is a presentation layer, not a replacement for controller checks, private files, or destination snapshots on the backend. The words “verified scope/identity” must not be added merely because the NPWP/year were displayed successfully.

<a id="3-dialog-pemilihan-spt"></a>
## 3. SPT selection dialog

<a id="susunan-tampilan"></a>
### Display layout

Area order: **instructions and job context → search → table → ID SPT yang disorot → selection count/message → actions**. The Treeview is the area that takes the most space; the action bar stays outside the scrollable viewport. The native titlebar uses `selection.title`; it does not repeat the application's humorous title as a large heading inside the modal.

The context shows the NPWP and year from the active job snapshot `App._ui_state` whose identity matches the request. It does not come from form StringVars that may have changed, from folder names, or from added-on request metadata. Its labels are **NPWP permintaan** / **Tahun pajak permintaan** to distinguish the request from the result's identity evidence. If the snapshot is unavailable, show **Konteks permintaan tidak tersedia**; do not guess. Record/consent validity is still decided by the existing layer.

The four columns remain **Jenis pajak**, **Masa pajak**, **Normal / pembetulan**, **ID SPT**. Do not replace the source `Model SPT` text with a new name for grouping, drop leading zeros, summarize several records into one, or insert unobserved types. Columns are resizable and scroll horizontally/vertically; no row count is truncated just to appear fast.

Below the table, one read-only **ID SPT yang disorot** field shows the literal record ID from the still-visible `tree.focus()`. This is not a selected-ID list and not a new selection control. The user may select/copy the field through read-only Entry behavior; it does not copy automatically or write the ID to a log. If focus is not on a valid visible row, the field is empty. Multi-selection remains Ctrl/Shift as in the baseline; highlighting a row or copying an ID does not approve it automatically.

<a id="pencarian-urutan-dan-konfirmasi"></a>
### Search, order, and confirmation

Use the existing `selection.summary` counts: **N selected**, **V visible**, **I inventory**. Zero search results are distinguished from an empty inventory. After a search clears a previous selection, use `selection.filter_reset`; the message is cleared when the user makes a new selection, not as the result of an internal row-clearing event. No hidden selection is sent.

`Jenis pajak ▲/▼` remains the sort indicator. Add **Alt+J** in the dialog to call the same `sort_type` handler; do not add sorting to other columns. Show the hint **Urutkan jenis: Alt+J**. Sorting does not clear the query, selection, or focused row; if the focused row is moved out of the viewport, ensure that row can be made visible without moving the user's focus to another control. Within a type, the year/month/model order, unknown-last ordering, and source ties are unchanged.

The **Sedot SPT terpilih** button is enabled only when there is a non-empty still-visible selection and an active request. A click or keyboard activation **on that button** uses the same confirmation path. Enter in the search field or Treeview does not approve the download; double-clicking a row is also not approval. When the controller accepts the reply, close the dialog and keep the immediate 0/N progress already available. When the reply is rejected, do not create progress as if details had started being fetched.

| State | Main information | Available actions |
| --- | --- | --- |
| No selection yet | 0/V/I counts, prompt to select one/several | Search, sort, highlight/select, Hentikan; submit disabled |
| Valid selection | N/V/I and focused row ID can be inspected | Submit or Hentikan |
| Search with no results | Tidak ada SPT yang cocok; the selection stays empty | Edit/clear query, Hentikan; submit disabled |
| Empty inventory | Daftar ini tidak memuat SPT yang bisa dipilih | Hentikan; do not claim success or select all |
| Invalid / unreadable payload | Problem message on the shell and the existing shutdown process | No approvable selection modal is created |
| Stale / Stop / worker finished | Modal removed without a new reply | The controller determines the final status and shell actions |

<a id="4-dialog-penggantian-hasil"></a>
## 4. Result-replacement dialog

<a id="informasi-sebelum-keputusan"></a>
### Information before the decision

Area order: **impact explanation → exact folder → file list with counts → rejection explanation → actions**. The folder is shown in a read-only Entry that allows selecting and scrolling the full text; the user cannot edit the destination from the dialog. The list remains a read-only Treeview with two scrollbars, not a file checklist. Column/scroll widths must let long paths be inspected in full, not only the basename or an ellipsis with no access to the complete value.

The list is the `files` snapshot provided by the private request. **The production worker currently excludes `resume.xlsx` from the approval list**, because the index is updated after separate validation. The UI does not add the resume to the list, does not recompute a new list from the folder, and does not remove existing payload entries. The count is the number of list entries, not the number of SPT or workbooks in the folder.

The text must say that files in the list are **replaced entirely**, not that Excel rows are merged. Other files are retained according to backend checks. The folder resume index may contain both old and new valid results; that is not a claim that all data in the folder is from the current job's download.

<a id="delta-fail-closed-untuk-folder"></a>
### Fail-closed delta for the folder

Before creating the interactive dialog, `folder` **must be present**, be a string type, and have at least one non-whitespace character. The `strip()` check is only to detect emptiness; the original text is not trimmed or normalized. `files` keeps the existing validation: a non-empty list of non-empty strings. Do not extend this boundary into moving filesystem/snapshot validation into the GUI.

A missing folder, `None`, `''`, whitespace-only, or non-string produces an error through `_interaction_error` **only if the job that requested it is still active**. There is no approval button, no artificial `overwrite=True` or `overwrite=False`, and no replacement-folder choice. Use the message **Folder hasil sebelumnya belum tersedia. Keputusan penggantian belum dikirim.** The existing path then requests Stop and waits for the terminal; do not say cleanup is finished. Old request errors must not stop a new job.

A valid folder does not mean the path has been endorsed by the UI. Controller/worker/output still check the snapshot and filesystem when needed; do not add `.resolve()`, folder enumeration, workbook hashing, or open-location links from payload values to Tk callbacks.

<a id="makna-tombol-dan-pembatalan"></a>
### Button meanings and cancellation

**Jangan ganti** keeps initial focus. Only **Ganti file tersebut** sends `True`; its choice covers the whole list. Enter is not globally bound as approve. There is no “remember choice” checkbox, no auto-overwrite, no choose-folder button, and no additional approval that replaces the snapshot.

| Action | Selection | Overwrite |
| --- | --- | --- |
| Escape or titlebar X | Stop the active job, without selected_ids | Send `overwrite=False` if the request is still active |
| Alt+S | Stop the active job without a reply | Stop the active job without a reply; not the same as `False` |
| Safe button | Hentikan unduhan | Jangan ganti |
| Primary button via keyboard/click | Send valid selected_ids once | Send True once after the context is valid |
| Old callback / request already finished | Dismiss only; do not stop a new job | Dismiss only; do not provide a new answer |

Do not add a second question when the user rejects/stops. Do not show “files kept successfully” before the relevant final status; the view acknowledges the decision, it does not certify publication.

<a id="5-copy-yang-diusulkan"></a>
## 5. Proposed copy

Owner button captions are not changed. The existing IDs below must have their values used exactly; new IDs are added only in the approved implementation, not by this document. Internal controller/worker messages are not changed to obtain a new display.

| ID | Status | Text/provision |
| --- | --- | --- |
| `selection.title` | Existing | Pilih SPT yang akan diunduh |
| `selection.confirm` | Existing, locked | Sedot SPT terpilih |
| `action.stop` | Existing | Hentikan unduhan |
| `selection.summary` | Existing | `{selected} SPT dipilih · {visible} dari {inventory} SPT ditampilkan.` |
| `selection.no_match` | Existing | Tidak ada SPT yang cocok dengan pencarian. |
| `selection.filter_reset` | Existing | Pencarian berubah. Pilih lagi SPT yang akan diunduh. |
| `selection.help` | New proposal | Pilih SPT yang ingin diunduh. Rincian hanya diambil setelah Anda mengonfirmasi pilihan. |
| `selection.search.label` | New proposal | Cari jenis pajak, masa, pembetulan, atau ID SPT |
| `selection.empty` | New proposal | Daftar ini tidak memuat SPT yang bisa dipilih. |
| `selection.focused_id` | New proposal | ID SPT yang disorot |
| `selection.keyboard_hint` | New proposal | Pilih beberapa SPT dengan Ctrl atau Shift. Urutkan jenis: Alt+J. |
| `overwrite.title` | Existing | Ganti hasil sebelumnya? |
| `overwrite.decline` | Existing | Jangan ganti |
| `overwrite.confirm` | Existing | Ganti file tersebut |
| `overwrite.folder.label` | New proposal | Folder hasil sebelumnya |
| `overwrite.help` | New proposal | File dalam daftar ini akan diganti seluruhnya. Isi file lama tidak digabung dengan hasil baru. |
| `overwrite.files_count` | New proposal | `{count} file akan diganti.` |
| `overwrite.keep_hint` | New proposal | Pilih Jangan ganti untuk menghentikan publikasi dan mempertahankan hasil sebelumnya. |
| `overwrite.context_missing` | New proposal | Folder hasil sebelumnya belum tersedia. Keputusan penggantian belum dikirim. |

`copy_text` currently accepts only non-boolean integer count parameters. One new count template, `overwrite.files_count`, may be explicitly extended in `_COUNT_PARAMETERS`; do not put NPWP/year/path into that count formatter. Context data and focused ID remain raw StringVar/read-only fields, separate from copy. Tests for `overwrite.files_count` must check the exact parameter `{count}`, zero and positive counts, and rejection of bool, string, negative values, and missing or extra parameters. Deliberately update the independent catalog oracle for new IDs; do not generate expected values from the dictionary under test. All test examples use the synthetic NPWP `0000000000000001`, year `2025`, artificial IDs, and the path `C:\Users\SYNTHETIC_USER\Downloads\SYNTHETIC_EXPORT`; do not use real user data.

<a id="6-layout-aksesibilitas-dan-ownership"></a>
## 6. Layout, accessibility, and ownership

Dialog client targets: selection **920×600 DIP**, overwrite **800×520 DIP** when the work area is sufficient. Acceptance variations: **640×560** and **540×390 DIP** for both. These numbers are design targets, not claims of measured results. Initial and minimum sizes must not exceed the parent monitor's work area; native borders are measured. Do not use `minsize(620,360)` or `wraplength=620/540` as global constants without adaptation.

Use the named fonts/system colors already created by the root via `ui_theme`. Do not call shell configuration that resizes the root to 1120×800 just to lay out the modal. Scale DIP to pixels once through the existing helper; font points are not doubled. The table uses a row height based on the measured font, and labels wrap to the client width. Columns/paths have scrollbars; if space is too short, the body can scroll while the safe/primary buttons stay visible. In compact mode it is not required that all instructions and rows appear at once; the user must be able to reach all data via keyboard without closing the dialog.

Initial focus: search on selection, **Jangan ganti** on overwrite. Tab/Shift+Tab reaches search, table, read-only ID/folder fields, and buttons; the order follows the task, not widget creation order. Focus on a read-only field does not approve anything. Alt+J is active only in the selection modal; Alt+S remains bound to the active interaction. After close/terminal, restore valid focus per App rules; the result/Start buttons on the shell terminal must not be overridden by a late modal reflow callback.

Use a **75 ms** debounced reflow, at most one pending timer per dialog and one `<Configure>` handler per required source. Every callback checks `_interaction_current` before touching widgets or sending a decision. Register only the modal's own timers/bindings/traces on the interaction and release them on close. Invalidate the interaction first, then cancel timers, remove traces/bindings, release the grab, destroy, and restore focus. Do not cancel all root timers or create a nested mainloop to wait for layout. Resize does not clear search, selection, focused ID, or reply state.

There is no universal dialog base class, event bus, global cache, or new generic abstraction for these two cases. Keep App public methods and consent ownership. If a small layout helper is needed, use only specific functions in `ui_theme` without taking job authority or storing global requests.

<a id="7-performa-ukur-sebelum-batching"></a>
## 7. Performance: measure before batching

Synchronous filter/sort is retained in the first slice; measurement is a deliverable, not a reason to assume large lists are already smooth. On the same GitHub Windows runner, compare baseline and candidate with synthetic inventories of **1, 100, and 1,000 records** and long overwrite paths. Record payload size, Python/Tcl/Tk, window size, median/p95 and maximum duration for dialog open, filter, sort, and the cancellation-timer service delay. Run 10 repetitions after a separate warm-up; do not call 10 repetitions a full statistical benchmark.

The initial UX target is action/cancellation feedback ≤100 ms, not a portal job ETA. The numbers are evaluation targets, not hard wall-clock assertions on shared CI. If a >100 ms delay repeats in at least two measured repetitions, report the gap and propose a separate batching delta before claiming the performance target is met. This is not automatic permission to change controller/I/O. Do not reduce row counts, weaken the 16 MiB payload validation, or hide paths to make the target appear to pass. Performance notes that have not met the target must not be labeled “already optimized”.

<a id="8-peta-perubahan-dan-tes-bukan-rencana-eksekusi"></a>
## 8. Change and test map (not an execution plan)

| File that may change during implementation | Responsibility boundary |
| --- | --- |
| `spt_desktop/app.py` | Layout of the two dialogs, folder validation before the modal, copy usage, keyboard, modal callback cleanup; public consent methods remain |
| `spt_desktop/ui_copy.py` | Only proposed IDs and one count formatter; owner/login default text is not changed |
| `spt_desktop/ui_theme.py` | Only scale/style/dialog helpers that are truly needed; shell configuration/process awareness is not changed |
| `tests/test_desktop_selection_gui.py`, `tests/test_desktop_selection_sorting.py` | App public regressions, keyboard, exact folder and malformed request; valid fixtures must be given an explicit synthetic folder |
| `tests/test_desktop_ui_copy.py`, new `tests/test_desktop_dialog_layout.py` | Copy contract and layout/focus/cleanup of both modals at target sizes |
| `tests/support_gui.py` | Only fixture observation support if needed; do not insert default folders that mask invalid requests |
| `spt_gui.py` | Only self-test adjustments if actual controls change; do not add screenshot/export machinery to the executable |

Controller, worker, `interaction.py`, `ui_state.py`, source capture, output, workbook/PDF formats, filesystem approval, dependencies, runtime allowlist, and CI are not targets of this refactor. Transport/lifecycle/output tests still run as existing regressions. If real implementation needs require changing their contracts, revise the design first; do not slip them in as UI cleanup.

**Important fixture migration:** many valid overwrite tests currently send only `{'files': [...]}`. When folder is required, add a synthetic folder explicitly to every valid fixture and add a separate invalid fixture that deliberately omits it. `support_gui.window` currently expects exactly one modal; fail-closed cases need an App setup that observes **zero modals**, not deletion of the old positive assertions. Do not make helpers silently repair payloads before they enter the App. The existing test `test_overwrite_displays_the_exact_prior_export_folder` currently looks for the widget `text` property; if the folder becomes a read-only Entry, change its observer to read the Entry value and compare it with the literal folder string in full. Removing assertions because the widget changed is not a valid test migration.

<a id="kriteria-penerimaan"></a>
### Acceptance criteria

All rows below are tests/checks that must be created or maintained **after the design and plan are approved**, not passing results of this documentation work.

| ID | Contract that must be proven | Minimum evidence |
| --- | --- | --- |
| P2-01 | Scope comes from the matching job snapshot, raw NPWP/year unchanged; missing context is not a fake identity | App tests, including StringVar changes after start |
| P2-02 | Initial 0 selection, empty inventory/no-match differ, submit disabled | Existing selection regressions + new caption/state |
| P2-03 | Search clears hidden selection and gives the correct reset information | Repeated search, empty query, same effective-query, no automatic reply |
| P2-04 | Sort header/Alt+J uses the existing order, preserves raw strings, selection, focus, query and original reply order | All sorting/chronology/alias tests still pass + shortcut |
| P2-05 | Full focused ID can be inspected without changing selection; raw ID is not a Tcl iid | IDs with spaces/brackets/semicolon/Unicode and length 512; read-only field |
| P2-06 | Click/Enter/Space only on the submit button approves once; search/tree double-click is not approval | Keyboard/click and duplicate callback App tests |
| P2-07 | Missing/None/empty/whitespace/non-string folder refuses to open the dialog and requests Stop only for the correct job | Zero modals, zero replies, stale malformed event does not stop a new job |
| P2-08 | Valid folder and every relative path shown literally; the list is not reconstructed or augmented with the resume | Long folder/path, literal leading spaces, file count matches payload |
| P2-09 | Safe focus and the Escape/X vs Alt+S difference remain per the action table | Tests for both dialog types, including False/cancellation_pending |
| P2-10 | `respond=False`/exception does not create new progress/terminal; Stop/worker exit closes the modal | Existing lifecycle/transport + response-failure tests |
| P2-11 | Stale/foreign/repeated request does not reopen or authorize a new job | Existing consent tests remain; callbacks after close/reflow are rejected |
| P2-12 | Dialog-owned trace/binding/timer/grab are released, other root timers keep working | 25 synthetic open/close cycles, no Tcl callback error and no net live handles; not a 100-job RAM benchmark claim |
| P2-13 | Data/safe button accessible at 920×600/800×520, 640×560, 540×390 and small work areas | Real Windows geometry + native screenshot, pixel/DIP/scale values recorded |
| P2-14 | Effective DPI 100/150/200% on a sufficient screen area does not clip labels/actions or double the scale | Windows runs that actually change scaling; without evidence, mark as not verified |
| P2-15 | Keyboard/focus survives filter/sort/resize; modal callbacks do not scroll or take shell focus after terminal | App-level tests that wait for all timers to finish + focus inspection |
| P2-16 | Baseline/candidate performance reported for three inventory sizes, without claiming batching already exists | Synthetic timing result artifacts and the decision on whether a performance delta exists |
| P2-17 | Source/frozen and all Windows tests still pass; overwrite rejection preserves old output | Existing full suite/output contracts + exact head/merge/run/artifact/checksum readback |
| P2-18 | The five owner texts and bugreport remain; JSON-hybrid/saved DOM/CLI defaults, origin Satu, masa/model grouping unchanged | Scope diff and existing regressions; do not restore personal footers |

The most decisive existing tests: `test_closing_selection_cancels_without_implicitly_selecting_every_record`, `test_closing_overwrite_preserves_existing_files`, `test_rejected_consent_dismisses_without_cancelling_terminal_cleanup`, `test_chronology_preserves_filtered_selection_focus_and_inventory_order_reply`, `test_ready_reply_arriving_after_the_deadline_cannot_authorize_overwrite`, `test_workbook_changed_while_consent_is_open_is_not_replaced`, and `test_captured_consent_never_switches_to_a_newer_export_folder`. Their expected values must not be loosened to make the new view pass.

<a id="9-usulan-pembagian-implementasi-setelah-persetujuan"></a>
## 9. Proposed implementation split after approval

Order the work as **selection dialog → overwrite/fail-closed dialog → combined verification**, each using RED→GREEN contract tests on the runner. This is a design split, not yet a per-commit checklist or execution command. The selection/sorting and workbook feature scope is fixed, so the next plan must describe deltas on the correct files, not re-implement the old list from scratch.

Approval of this document allows writing an implementation plan, not directly changing the product. Execution method, merge, release/deployment, and account access remain separate decisions. No Phase 2 completion time/percentage or performance cost has been measured at the time of writing the specification.

<a id="10-sumber-dan-status-bukti"></a>
## 10. Sources and evidence status

All source/tests are pinned to the baseline; findings are static inspection, not a visual reproduction of the October 20 application.

| Source | Referenced contract |
| --- | --- |
| [App](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/spt_desktop/app.py) | Dialogs, filter/sort, optional folder validation, reply/dismiss/Stop/focus |
| [Controller](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/spt_desktop/controller.py) and [interaction](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/spt_desktop/interaction.py) | Private request/reply, boolean response, lifecycle/deadline and payload limits |
| [Worker](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/spt_desktop/worker.py) | Selected scope, overwrite snapshot/folder, resume excluded from the consent list |
| [Theme](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/spt_desktop/ui_theme.py) and [copy](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/spt_desktop/ui_copy.py) | Native fonts/metrics; catalogue and counter-only template |
| [GUI selection](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/test_desktop_selection_gui.py), [sorting](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/test_desktop_selection_sorting.py), [support](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/support_gui.py) | Observable App behavior and valid/malformed fixtures |
| [Transport](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/test_desktop_selection_transport.py), [deadline selection](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/test_desktop_selection.py), [consent lifecycle](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/test_desktop_consent_lifecycle.py), [overwrite safety](https://github.com/cepeter-job/spt-downloader/blob/977b06846554ca1f2e5af512a69fb201f2cbe8d1/tests/test_desktop_overwrite_safety.py) | No auto-consent, stale/Stop/deadline, snapshot/race/rollback |

B-TK-1 and T5 October 13 remain archived. The MagicPath B prototype set the visual direction, not an IPC schema or a guarantee that old mockups contain the latest dialogs. **This document does not update the MagicPath components**, does not create new Windows screenshots, and does not run pytest/product import/Tk/browser/build/EXE/benchmark/live portal. New evidence must be created during implementation using the GitHub-runner-only policy in [AGENTS.md](../../../AGENTS.md). Historical docs, PR #50, codebase, test suite, dependency, and CI are not changed by this proposal.

