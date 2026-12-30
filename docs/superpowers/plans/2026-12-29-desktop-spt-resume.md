# Desktop SPT Export Resume Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the desktop app resume an interrupted SPT export job from its own verified checkpoints (inventory + selection), both from a manual picker and from a one-click prompt after a PARTIAL terminal.

**Architecture:** The worker gains a `--resume-job <source_job_id>` mode that loads `inventory.json` + `selection.json` from an existing job folder under `root/jobs/` via the existing `coretax_resume.load_resume_inventory`, skips inventory collection and the selection dialog, and continues detail capture in the same folder, then publishes exactly like a fresh export. The GUI (stdlib-only) scans job folders for resumable candidates, offers them in a modal picker, and after a PARTIAL export terminal shows a prompt that resumes the just-finished job. No silent auto-retry: Stop, BLOCKED, and CANCELLED terminals never restart.

**Tech Stack:** Python stdlib/Tk (GUI), existing Playwright worker process, existing `coretax_resume`/`coretax_run_json` checkpoint owners.

**Spec:** This plan is the spec; decisions were made with the operator on 2026-12-29:
resume accepts desktop job folders only; picker lists resumable jobs; PARTIAL triggers an operator prompt (no silent retry).

## Global Constraints

- GUI process stays stdlib/Tk-only: no Playwright/openpyxl imports in `app.py`, `ui_views.py`, `controller.py`, `job_maintenance.py` (contract `docs/contracts/desktop.md`).
- Stop precedence: never restart a stopped job; CANCELLED (exit 4) and BLOCKED (exit 3) terminals never trigger resume (contract `docs/contracts/inventory.md`).
- Resume never widens scope: saved `selection.json` is reused verbatim; no new selection dialog; desktop selections carry no `cli_detail_scope`.
- The saved `detail_source` from `selection.json` governs the resumed capture; the controller sends no `--detail-source` for resume.
- New functions stay under the 200-line unit ratchet and complexity ratchet ceiling 10 (`tests/test_length_ratchet.py`, `tests/test_complexity_ratchet.py`).
- UI copy lives in `resources/ui/id-ID.xml` only; no literal user-facing strings in Python (contract `docs/contracts/verification.md`, UI copy section).
- No new worker modules: scanner goes into `spt_desktop/job_maintenance.py` (already in `WORKER_FILES`); no `WORKER_FILES`/`_RUNTIME_RESOURCE_NAMES` changes.
- pytest runs on GitHub runners only (contract `docs/contracts/verification.md`); local runs are not execution evidence.
- Never log or emit taxpayer identifiers beyond what the existing desktop UI already shows (NPWP is already handled by the scope dialog).

## Review Focus

1. Legacy desktop job without `selection.json` (pre-manifest): must not appear in the picker; if resumed anyway, the worker refuses with the existing fixed message from `load_resume_inventory` ("Legacy desktop selection has no manifest; rebuild offline or start a new job"). Pinned by Task 2 scanner test and Task 1 worker test.
2. Completed job (`run.json` `complete: true`) or MPN-only/Faktur/KKP folder: never listed; worker refuses a resume of a folder without both checkpoint files. Pinned by Task 2 and Task 1 tests.
3. Stop during a resumed capture: identical CANCELLED handling as fresh export; checkpoint preserved; the PARTIAL prompt must not reappear for a job the operator stopped. Pinned by Task 4 test.
4. Source folder deleted or locked between picker display and start: controller's cheap existence check and the worker's guarded load both refuse; GUI shows an error dialog, no crash. Pinned by Task 3 and Task 4 tests.
5. `detail_source` mismatch: a resumed `json-first` job must keep `json-first` (saved source wins), including `_detail_source_options` behavior; a resumed `dom` job must not gain JSON acceleration. Pinned by Task 1 test.

---

### Task 1: Worker `--resume-job` mode

**Files:**
- Modify: `spt_desktop/worker.py` (parser ~line 616-652, `_run_operation` ~line 671-700, `run_job` ~line 106-299)
- Test: `tests/test_desktop_resume_worker.py` (new)

**Interfaces:**
- Consumes: `coretax_resume.load_resume_inventory(folder, *, detail_source=None) -> (run, detail_source)` (existing, `coretax_resume.py:120`); `coretax_resume.persist_selection` (already imported).
- Produces: worker CLI flag `--resume-job SOURCE_JOB_ID`; `run_job(npwp, year, root, job_id, browser, headless, emit, cancelled, *, requests=None, detail_source='dom', account=None, mpn_only=False, mpn_scoped_only=False, resume_job=None)`. When `resume_job` is set, `npwp`/`year`/`detail_source` arguments are ignored in favor of the checkpoint.

- [ ] **Step 1: Write the failing tests**

Cover, following the existing synthetic fixture style of `tests/test_desktop_worker.py` (no live browser; fake page/emit like existing cancel-before-capture tests):

```python
def test_resume_refuses_missing_source_folder():
    # run_job(..., resume_job='nonexistent') -> exit 1, terminal ERROR event, no folder created

def test_resume_refuses_folder_without_selection_manifest():
    # synthetic folder with inventory.json only -> exit 1, fixed legacy-manifest refusal surfaced

def test_resume_uses_saved_detail_source_and_skips_selection_request():
    # synthetic folder built with persist_selection(detail_source='json-first')
    # -> collect_details receives masa/direct options for json-first; no 'selection' request channel call

def test_resume_validates_checkpoint_scope():
    # inventory with invalid npwp -> exit 1 before browser start
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_desktop_resume_worker.py -v` (GitHub runner shard)
Expected: FAIL — `--resume-job` unknown / `resume_job` keyword missing.

- [ ] **Step 3: Implement in `spt_desktop/worker.py`**

- Parser: `parser.add_argument('--resume-job')` (not in the mutually exclusive tool group; resume is an export variant).
- `main()` validation: when `args.resume_job` is set, exempt `--npwp`/`--year` from the `validate_scope` requirement; require `re.fullmatch(r'[A-Za-z0-9_-]{1,64}', args.resume_job)`; reject `--mpn-only`/`--mpn-scoped-only` together with `--resume-job`.
- `_run_operation`: pass `resume_job=args.resume_job` into `run_job`.
- `run_job` resume branch (before `folder.mkdir`): resolve `source = root/'jobs'/resume_job`; require it is an existing directory; `run, saved_detail_source = load_resume_inventory(source)`; `npwp, year = validate_scope(run['npwp'], run['year'])`; set `folder = source`, `detail_source = saved_detail_source`; skip `collect_inventory`, the selection request channel, and `_inventory_options`; continue at the existing detail-capture block (`collect_details` with `_detail_source_options`).
- Skip `seal_completed_job` on resume (its job-id/folder pairing assumes a fresh job folder; the seal is optional by contract).
- Publication, overwrite consent, progress events, and all exception handlers stay unchanged (operation name remains `'export'`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_desktop_resume_worker.py tests/test_desktop_worker.py -v`
Expected: PASS, including all pre-existing worker tests.

- [ ] **Step 5: Commit**

```bash
git add spt_desktop/worker.py tests/test_desktop_resume_worker.py
git commit -m "feat: worker --resume-job continues an interrupted desktop export from checkpoints"
```

---

### Task 2: Resumable-job scanner (GUI-side, stdlib-only)

**Files:**
- Modify: `spt_desktop/job_maintenance.py` (append after `recent_catalog_facts`)
- Test: `tests/test_desktop_resume_scan.py` (new)

**Interfaces:**
- Consumes: `_job_directories(root)` (existing, newest-first), `coretax_run_json.read_json_checkpoint` (stdlib-only: imports only hashlib/json/pathlib), `DirectoryGuard`/`locked_file` (existing imports in this module).
- Produces: `resumable_jobs(root: Path, *, limit: int = 20) -> list[dict]` where each dict is `{'job_id': str, 'npwp': str, 'year': str, 'detail_source': str, 'selected_count': int, 'checkpoint_time': float}` ordered newest-first by `_job_directories` order.

- [ ] **Step 1: Write the failing tests**

```python
def test_lists_partial_job_with_inventory_and_selection(tmp_path): ...
def test_skips_completed_job(tmp_path): ...          # run.json complete:true
def test_skips_legacy_job_without_selection(tmp_path): ...
def test_skips_folder_without_inventory(tmp_path): ...  # mpn-only/faktur/kkp folders
def test_skips_unreadable_run_json(tmp_path): ...    # fail closed, not listed
def test_orders_newest_first_and_respects_limit(tmp_path): ...
```

Synthetic folders: write `inventory.json`, `selection.json` (schema 1 shape with `detail_source`, `selected_ids`), `run.json` (`complete` false/true) as compact JSON; no taxpayer-real values.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_desktop_resume_scan.py -v`
Expected: FAIL — `resumable_jobs` not defined.

- [ ] **Step 3: Implement `resumable_jobs` in `spt_desktop/job_maintenance.py`**

For each candidate folder from `_job_directories(root)` up to `limit` inclusions: require `inventory.json` and `selection.json` exist; read each with `locked_file` + `read_json_checkpoint` (128 MiB bound) inside `DirectoryGuard` over `_checked_ancestors(folder)` (same pattern as `recent_direct_inventory`); require `run.json` readable with `complete` not `True`; extract `npwp`, `year` from `inventory.json` scope keys, `detail_source` and `len(selected_ids)` from `selection.json`, folder mtime as `checkpoint_time`. Any `OSError`/`ValueError`/missing key skips the candidate. Never follow symlinks (DirectoryGuard already rejects reparse points).

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_desktop_resume_scan.py tests/test_desktop_output.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add spt_desktop/job_maintenance.py tests/test_desktop_resume_scan.py
git commit -m "feat: stdlib-only scanner lists resumable desktop export jobs"
```

---

### Task 3: Controller `start_resume`

**Files:**
- Modify: `spt_desktop/controller.py` (`_JobLaunchMixin`, after `start` ~line 745)
- Test: `tests/test_desktop_resume_controller.py` (new)

**Interfaces:**
- Consumes: Task 1 worker flag; `validate_job_scope` not needed (no npwp/year input).
- Produces: `JobController.start_resume(source_job_id: str, browser: str = 'msedge', headless: bool = True, *, account: str = '') -> str` (returns job id). Worker arguments: `['--resume-job', source_job_id]` plus `['--account', account]` when account non-empty. Operation name: `'export'`.

- [ ] **Step 1: Write the failing tests**

```python
def test_start_resume_launches_worker_with_resume_flag(): ...
def test_start_resume_rejects_bad_job_id(): ...        # regex violation
def test_start_resume_rejects_missing_checkpoint_folder(): ...  # folder absent or inventory/selection missing
def test_start_resume_rejects_while_active(): ...
```

Follow the existing controller test patterns in `tests/test_desktop_orchestration.py` (fake `_start_worker` capture).

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_desktop_resume_controller.py -v`
Expected: FAIL — `start_resume` not defined.

- [ ] **Step 3: Implement `start_resume`**

Validate: `self.active` guard; `browser in ('msedge','chrome')`; account rules identical to `start`; `re.fullmatch(r'[A-Za-z0-9_-]{1,64}', source_job_id)`; `source_job_id` must not equal the reserved names (`.`/`..` impossible via regex); `(self.root/'jobs'/source_job_id)` is a directory containing `inventory.json` and `selection.json` (cheap existence checks only; full validation stays in the worker). Then `return self._start_worker(arguments, browser, headless, 'export')`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_desktop_resume_controller.py tests/test_desktop_orchestration.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add spt_desktop/controller.py tests/test_desktop_resume_controller.py
git commit -m "feat: controller start_resume launches resume worker for a saved job"
```

---

### Task 4: GUI — picker dialog, PARTIAL prompt, copy

**Files:**
- Modify: `resources/ui/id-ID.xml` (new `tools.resume.*` and `resume.prompt.*` ids)
- Modify: `spt_desktop/ui_views.py` (actions panel, after `kkp_ews_upload` button ~line 369)
- Modify: `spt_desktop/app.py` (new `show_resume` near `show_kkp` ~line 1079; PARTIAL prompt in the terminal-event handling)
- Test: `tests/test_desktop_resume_gui.py` (new; Tk fixtures per `tests/support_gui.py`)

**Interfaces:**
- Consumes: Task 2 `resumable_jobs(root)`; Task 3 `controller.start_resume`; `configure_dialog`, `copy_text`, `format_text` (existing app.py imports).
- Produces: `MainView` callback `on_resume`; `App.show_resume()`; copy ids `tools.resume`, `tools.resume.title`, `tools.resume.empty`, `tools.resume.column_npwp`, `tools.resume.column_year`, `tools.resume.column_source`, `tools.resume.column_count`, `tools.resume.start`, `tools.resume.close`, `resume.prompt_title`, `resume.prompt_body`, `resume.error`.

- [ ] **Step 1: Add copy ids to `resources/ui/id-ID.xml`**

Indonesian copy, same style as existing `tools.*` entries. `resume.prompt_body` uses a `{job}` placeholder rendered through `format_text` with the DISPLAY_PARAMETERS-reviewed parameter (add the parameter to `spt_desktop/ui_text_schema.py` `DISPLAY_PARAMETERS` if a new one is needed; otherwise reuse an existing reviewed one).

- [ ] **Step 2: Write the failing tests**

```python
def test_main_view_has_resume_button_wired_to_callback(): ...
def test_show_resume_lists_scanner_results_and_starts_selected_job(): ...  # fake controller + fake scanner
def test_show_resume_empty_list_shows_empty_copy_only(): ...
def test_partial_terminal_prompts_and_resume_starts_same_job(): ...
def test_cancelled_terminal_never_prompts(): ...
def test_blocked_terminal_never_prompts(): ...
def test_prompt_declined_starts_nothing(): ...
def test_start_failure_after_pick_shows_error_copy(): ...  # source folder vanished
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_desktop_resume_gui.py -v`
Expected: FAIL.

- [ ] **Step 4: Implement**

- `ui_views.py`: add `self.resume_button` in the actions panel with `command=on_resume`, copy `tools.resume`, same style as the neighboring tool buttons.
- `app.py` `show_resume()`: modal `Toplevel` via `configure_dialog`; `Treeview` columns NPWP/Tahun/Sumber/Jumlah from `resumable_jobs(self.root)`; **Lanjutkan** (default, disabled until a row is selected) calls `self.controller.start_resume(job_id, ...)` with the same browser and saved-account values the other tool launchers (`_start_kkp_ews`, `show_kkp`) read from settings — reuse their exact accessors, do not invent new ones — inside try/except → `resume.error` messagebox on failure; **Tutup** closes. Empty list shows `tools.resume.empty` and disables Lanjutkan.
- PARTIAL prompt: in the export terminal handling, when the finished operation is `'export'`, terminal status is PARTIAL, and `resumable_jobs` includes the just-finished `self.controller.job_id`, show `messagebox.askyesno(resume.prompt_title, format_text(resume.prompt_body, ...))`. Yes → `start_resume(that job_id)`. No/absent checkpoint → nothing. Never for CANCELLED/BLOCKED/ERROR terminals, never for non-export operations, never twice for the same job id (track the prompted job id).
- No new worker event codes; the prompt is GUI-local.

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_desktop_resume_gui.py tests/test_desktop_ui_views.py tests/test_desktop_ui_copy.py tests/test_desktop_gui.py -v`
Expected: PASS, including existing copy-catalog gates (packaging rejects missing literal ids).

- [ ] **Step 6: Commit**

```bash
git add resources/ui/id-ID.xml spt_desktop/ui_views.py spt_desktop/app.py spt_desktop/ui_text_schema.py tests/test_desktop_resume_gui.py
git commit -m "feat: desktop resume picker and PARTIAL continuation prompt"
```

---

### Task 5: Contract docs and full gates

**Files:**
- Modify: `docs/contracts/desktop.md` (Selection and consent section: one paragraph on resume)
- Modify: `docs/peta-kode.md` (desktop entry points: resume picker)

- [ ] **Step 1: Update `docs/contracts/desktop.md`**

Document: resume reuses the saved hash-bound selection without a new selection dialog; only desktop job folders with `inventory.json` + `selection.json` and an incomplete `run.json` qualify; the PARTIAL prompt is operator-confirmed, never automatic; Stop/BLOCKED/CANCELLED never resume; overwrite consent at publication is unchanged.

- [ ] **Step 2: Update `docs/peta-kode.md`**

One or two lines: `show_resume` / `start_resume` / `--resume-job` ownership and the scanner location.

- [ ] **Step 3: Full Windows CI inventory**

Run the full 12-shard Windows inventory on the PR (pytest, coverage floors, packaging, frozen GUI self-test, exact artifact readback) per `docs/contracts/verification.md`. Local source checks are not evidence.

- [ ] **Step 4: Commit**

```bash
git add docs/contracts/desktop.md docs/peta-kode.md
git commit -m "docs: desktop SPT resume contract and code map entries"
```
