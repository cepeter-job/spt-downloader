<a id="peta-kode-dan-alur-fungsi"></a>
# Code map and function flow

[Back to documentation](README.md) · [Architecture contracts](arsitektur.md) · [Development and tests](pengembangan.md)

Use this guide to find where to make changes and to follow the flow of a job.
The names below are symbols you can search directly with `rg`; functions
prefixed with `_` are internal details, not a new API for external callers.
Identity, access, status and publication rules remain owned by
[architecture](arsitektur.md).

<a id="1-mulai-dari-pintu-masuk-yang-benar"></a>
## 1. Start from the correct entry point

| Path | First function to read | Its task and limits |
| --- | --- | --- |
| CLI | [`coretax.main`, `_main`, `parser`](../coretax.py) | Chooses a new retrieval, `--resume`, or `--from-json`. The offline path reads existing captures then calls `save_output` without creating a browser. |
| Desktop workspace | [`spt_qt.main`, `_run_gui`](../spt_qt.py), [`QtWorkspaceApp`](../spt_desktop/qt_app.py), [`WorkspaceWindow`](../spt_desktop/qt_workspace.py) | Selects a verified Coretax case and one of its detected tax years in a single picker. The controller owns jobs and the offline worker checks result evidence for the selected scope. Merely opening the window does not start case retrieval or prepare the worker runtime. |
| Audit Program Generator | [App.show_audit_program](../spt_desktop/app.py), [AuditProgramWindow](../spt_desktop/audit_program_window.py), [audit_program_state](../spt_desktop/audit_program_state.py), [audit_program_api](../spt_desktop/audit_program_api.py), [audit_program_payload](../spt_desktop/audit_program_payload.py), [audit_program_browser](../spt_desktop/audit_program_browser.py), [audit_program_load](../spt_desktop/audit_program_load.py), [audit_program_catalog](../spt_desktop/audit_program_catalog.py) | Edits and saves local Audit Program drafts. Action buttons and the section navigator stay disabled until a live load commits; after a live-load mapping refusal only read-only **Sync Data Coretax** reopens while editing, submit and upload stay locked. **Muat Data Live Coretax** runs the `audit_program` worker with the browser/background settings, reads the form and routing through reviewed read paths, and fills the editor; the guarded load packet and affirmative save reply bind the active `catalog_digest`, checked by the editor, controller and worker before any dispatch. **Sync Data Coretax** uses `sync_catalog` mode to refresh the reference catalog (21 reference groups into eight sections, including 578 readable Pos SPT choices and 32 borrow-document choices) through the reviewed reference read path, stages it per job, publishes it only after verified completion, reconciles editor captions by stable code, and keeps an incompatible previous draft in a confirmed recovery state. Pos SPT rows and Program Uraian rows are linked one-to-one; the Pemahaman Proses Bisnis Wajib Pajak tab hosts editable Detail Tujuan rows with the Tambah Data dialog, and the payload builder overlays reviewed Detail Tujuan rows on the complete `Data`. The API module validates the complete Simpan payload and sends one write call; the payload builder overlays reviewed draft fields on the complete `Data`; the iframe binder checks the case page and form. **Posting KKP ke Coretax** starts `mode: "save"`, requests explicit confirmation with the verified taxpayer and draft scope, Detail Tujuan row count with added/removed/changed counts against the loaded baseline and an all-rows-deleted warning, through the private `audit_program_save` interaction, sends one `AuditProgramApi.save` call for the confirmed draft, and requires a matching reviewed read-back for `COMPLETE`. **Unggah Lampiran** opens one dialog with `Nomor/Nama Dokumen` and the captured live upload fields (`Tindakan *` through `Bulan Pajak` plus file picker), starts `mode: "upload"` after a verified live load with validated `upload_fields`, asks private `audit_program_upload` confirmation for the pinned local file, sends one captured multipart `POST /documentmanagement/api/upload/newupload` request inside the bound form iframe, then one complete Simpan appending the response-correlated `Lampirans` row, and requires a matching reviewed read-back for `COMPLETE`; explicit rejection is `BLOCKED`, and uncertain or post-acknowledgement failure is `PARTIAL` with do-not-reupload caution. |
| Job controller | [`JobController._start_worker`](../spt_desktop/controller.py) | Prepares the runtime on a separate thread, creates the application-owned worker, and sends `start` or `stop` authorization. |
| Resume picker | [`App.show_resume`, `_prompt_resume_partial`](../spt_desktop/app.py), [`JobController.start_resume`](../spt_desktop/controller.py), [`resumable_jobs`](../spt_desktop/job_maintenance.py), [`worker.main`](../spt_desktop/worker.py) `--resume-job` | Lists desktop job folders with `inventory.json`, `selection.json` and incomplete `run.json` through a bounded background scanner, binds each row to its folder/inventory/selection identity for worker custody revalidation, starts operation `export` with `--resume-job` to continue from saved checkpoints without a new selection dialog, and offers one operator-confirmed resume prompt after a `PARTIAL` export. |
| Desktop worker | [`worker.main`, `_authorized`, `run_job`](../spt_desktop/worker.py) | Waits for parent authorization, then performs login, inventory, user selection, details, export and publication. |
| KKP consolidation | [`QtWorkspaceApp`](../spt_desktop/qt_app.py), [`inspect_workspace`](../spt_desktop/workspace_inventory.py), [`scope_coverage`](../spt_desktop/scope_coverage.py), [`faktur_receipt`](../spt_desktop/faktur_receipt.py), [`hold_consolidation_sources`](../spt_desktop/sedotan_kkp.py) | Checks scoped task monitors first and verifies the v2 `scope-coverage-<NPWP>-<YEAR>.json` SPT/MPN/Faktur sections against reopened source bytes, including complete MPN and Faktur audit/workbook receipts. The worker rechecks the selected files before publishing into the KKP Gabungan template. |
| Merge Sedotan SPT | [`show_merge_sedotan`](../spt_desktop/app_sedotan_kkp.py), [`merge_sedotan`](../spt_desktop/sedotan_kkp.py), [`integrate_mpn`](../spt_desktop/sedotan_kkp_mpn.py) | Fills the bundled KKP Gabungan WP/Pemeriksa template from verified local SPT workbooks and optional MPN. Writes and checks a new workbook in the owned offline worker. |

**Defaults differ by entry point.** [`app.DEFAULTS` and `load_preferences`](../spt_desktop/app.py)
use `json-first` for new desktop settings and preserve saved DOM choices.
[`coretax.parser`](../coretax.py), [`JobController.start`](../spt_desktop/controller.py),
and [`worker.run_job`](../spt_desktop/worker.py) still use `dom` when the caller
provides no mode. The GUI forwards its preference explicitly. Do not infer
user behavior from one function's default alone.

<a id="batas-gui-dan-worker"></a>
### GUI and worker boundary

```mermaid
flowchart TD
    A["Qt GUI thread"] -->|"Download SPT atau Stop"| B["JobController"]
    B -->|"Persiapan di thread terpisah"| C["ensure_runtime"]
    C --> D["ProcessJob.spawn"]
    D --> E["Worker: proses terisolasi"]
    B -->|"Otorisasi start atau stop"| E
    E -->|"Event stdout"| F["Reader dan antrean"]
    F --> G["poll dan rekonsiliasi terminal"]
    G -->|"GUI-thread callback"| A
```

The diagram shows process and event ownership. SPT selection/result-replacement
payloads use private files in the job folder through
[`interaction.Requests`](../spt_desktop/interaction.py); stdout/stdin carries
signals with job/request identity. The worker does not modify Qt widgets and
the GUI does not import Playwright/openpyxl.

<a id="2-ikuti-satu-pekerjaan-ekspor"></a>
## 2. Follow one export job

A full live job adds `require_mpn` before capture, then `collect_mpn` after SPT
details and before the browser closes. [MPN projection and custody](../coretax_mpn.py)
holds negative-value/header-year rules; the [observer](../coretax_mpn_browser.py)
binds the original request and checkpoint; the [Accounting UI](../coretax_mpn_ui.py)
holds pinned sources, filters, dialogs and reviewed read-only paginators. The
[MPN workbook](../coretax_mpn_export.py) has its own proof/coverage and joins
publication without entering `workbook_groups`. The [resume layout](../coretax_resume_layout.py)
binds clean static templates and old/new scope readers. `test_mpn*` tests and
`test_resume_template.py` use synthetic data; browser and native recovery tests
run on Windows runners. Its design and limits are in the
[MPN spec](superpowers/specs/2026-10-26-mpn-job-design.md).

1. **Prepare session and scope.** The CLI uses [`authenticate`](../coretax.py);
   desktop uses [`authenticate_owned`](../spt_desktop/auth.py).
   [`validate_scope`](../coretax_exporter.py) checks NPWP/year without correcting
   wrong identities. Login readiness is determined by visible search controls.
2. **Build inventory.** [`collect_inventory` and `ListObserver`](../coretax_browser.py)
   connect UI rows with responses, scope and page position. Year filters are
   supported by [`plan_year_filters`](../coretax_inventory.py). The desktop then
   calls [`select_records`](../spt_desktop/interaction.py) to form a subset from
   selected IDs; the subset must prove its detail completeness again.
3. **Retrieve details.** [`collect_details`](../coretax_browser.py) tries a
   matching checkpoint through `read_detail_checkpoint`, or opens `View` via
   `open_return_readonly`. DOM uses `capture_detail`; JSON-hybrid mode uses
   `_hybrid_detail`, observers, adapters and projections matching the tax type.
   Wrong identity/authorization stops that path; DOM fallback handles formats,
   coverage or native captures that do not yet qualify.
4. **Write and read back private results.** [`save_output`](../coretax.py) runs
   [`export_split_workbooks`](../coretax_exporter.py), verifies the set through
   `verify_outputs`, streams bounded `run.json` into staging, then publishes the set from staging.
   [`pdf_custody`](../coretax_pdf.py) holds verified PDF streams during the process.
5. **Publish desktop results and finish the job.** The worker calls
   [`existing_outputs` and `publish_workbooks`](../spt_desktop/output.py), asks
   for consent if selected SPT/PDF files will be replaced, then sends a terminal
   event. [`JobController._finish`](../spt_desktop/controller.py) reconciles
   events, exit code, Stop, reader completion and result location before the GUI
   declares completion.

On the CLI, the folder from `--output` is the result destination. On desktop,
stage 4 stays in the private job folder and stage 5 copies verified results to
the Windows-designated Downloads. `save_output` and `publish_workbooks` guard
two different publication boundaries; both need reading when fixing
file-replacement issues.

<a id="3-pilih-fungsi-dan-tes-sesuai-perubahan"></a>
## 3. Choose functions and tests by change

The following test links are starting points for reading existing contracts,
not a complete list of tests allowed to run. The Windows suite and CI inventory
aggregation remain the full-coverage authority.

<a id="capture-sumber-data-dan-excelpdf"></a>
### Capture, data sources, and Excel/PDF

| Change | Functions/modules to read | Relevant initial tests |
| --- | --- | --- |
| Period/year filters and inventory deduplication | [`plan_year_filters`, `prove_period_equivalence`](../coretax_inventory.py); [`deduplicate_inventory`](../coretax_exporter.py) | [Year filters](../tests/test_inventory_year_filter.py), [metadata conflicts](../tests/test_period_metadata_conflict.py) |
| View navigation, next page, and detail recovery | [`collect_inventory`, `open_return_readonly`, `collect_details`, `read_detail_checkpoint`](../coretax_browser.py) | [List binding](../tests/test_inventory_list_binding.py), [catalog readiness/page size](../tests/test_inventory_fast_listing.py), [recovery](../tests/test_capture_recovery.py), [resume scope](../tests/test_resume_capture_scope.py) |
| JSON-hybrid eligibility and fallback | [`_hybrid_detail`](../coretax_browser.py), [`DetailJsonCapture`](../coretax_json_capture.py), [`adapt_corporate_detail`](../coretax_json.py), [`adapt_masa_detail`](../coretax_masa_json.py) | [Hybrid rejections](../tests/test_json_hybrid_rejections.py), [request identity](../tests/test_json_hybrid_request_identity.py), [Masa dispatch](../tests/test_masa_json_dispatch_safety.py) |
| Corporate L7 business projection | [`project_l7`](../coretax_corporate_projection_l7.py), re-exported by [`apply_projections`](../coretax_corporate_projection.py), which dispatches per-form slices through direct function-local imports at call time (L7 proof stays inline there as the fallthrough); per-form projections live in `coretax_corporate_projection_*.py` slices, and plain integer/decimal/ordered-sum/text checks bind each form's verbatim codes once via `bind_form_codes` in [`coretax_corporate_projection_base.py`](../coretax_corporate_projection_base.py) while exotic numeric checks stay slice-local; the [Corporate observer](../coretax_corporate.py) only reads structure | [L7 values and sources](../tests/test_corporate_l7_projection.py), [L7 package/native/workbook](../tests/test_corporate_l7_native.py); [limits and evidence](superpowers/reports/2026-10-23-corporate-l7-semantic.md) |
| Panel readiness and native JSON pagination | [`_native_panel`, `_turn_grid`](../coretax_corporate.py) uses [`_wait_tab_panel`, `NATIVE_PAGINATOR_INSPECT_JS`, `NATIVE_PAGINATOR_CLICK_JS`](../coretax_browser.py). Inspection and clicks happen on the same `p-table` owner; `_click_table_paginator` is still used by the separate DOM path. Form/component checks remain owned by each family's observer | [Native dynamic binding/Stop](../tests/test_native_panel_readiness.py), [native paginator controls](../tests/test_native_grid_pagination.py) |
| Dated catalog versions and capture clock | [`_capture_clock_interval`, `_select_reference_version`](../coretax_json.py), [`DetailJsonCapture`, `checkpoint_bodies`](../coretax_json_capture.py), PPh21/Unifikasi grid consumer | [Catalog order/cutoff](../tests/test_dated_reference_catalogs.py), [clock custody/Stop/late response](../tests/test_capture_clock_custody.py), [native through workbook](../tests/test_dated_reference_projection.py) |
| Workbook names, forms, literal values, and proof | [`workbook_groups`, `record_forms`, `workbook_proof`, `read_workbook_proof`, `validate_export_run`](../coretax_exporter.py) | [Workbooks per model](../tests/test_model_workbooks.py), [export safety](../tests/test_export_safety.py), [sheet names](../tests/test_simple_sheet_names.py) |
| Template layout and numbers | `render_template_form` on the [Badan](../coretax_badan_template.py), [PPh21](../coretax_pph21.py), and [Masa](../coretax_masa_templates.py) templates; [template cells](../coretax_template_cells.py) helper | [Badan layout](../tests/test_corporate_template_layout.py), [PPh21 numeric](../tests/test_pph21_numeric.py), [PPN numeric](../tests/test_ppn_numeric_layout.py), [Unifikasi rates](../tests/test_unifikasi_rate_layout.py) |
| Financial PDFs and file publication | [`download_financial_attachments`](../coretax_attachments.py), [POST adapter](../coretax_financial_post.py), [`pdf_custody`, `copy_held_pdfs`](../coretax_pdf.py), [`save_output`, `verify_outputs`](../coretax.py) | [PDF downloads](../tests/test_financial_attachments.py), [synthetic POST](../tests/test_financial_post.py), [PDF publication](../tests/test_financial_publication.py), [flat PDF layout](../tests/test_financial_flat_layout.py) |

Adapters turn observed responses into verifiable forms; observers collect
evidence of the connection to the UI, and projections map eligible evidence to
forms. The PPN and Unifikasi observer/projection modules are in `coretax_masa_*`;
PPh21 uses `coretax_pph21_*`, while Badan observation is in
[`coretax_corporate.py`](../coretax_corporate.py). The three must not be merged
into JSON alias guesses based on name similarity.

The shared JSON base policy is in [json_policy](../spt_desktop/json_policy.py):
the duplicate-key rejection loop does not change each consumer's rejection
type or message. The key list and common secret-text patterns have one source;
Accounting still uses a narrower key-rejection scope.
[Alignment tests](../tests/test_shared_audit_contracts.py) keep the separately
reviewed diagnostic list and cross-module display vocabulary.

<a id="desktop-diagnostik-dan-ci"></a>
### Desktop, diagnostics, and CI

| Change | Functions/modules to read | Relevant initial tests |
| --- | --- | --- |
| Dialogs, search, and selection order | [`App.selection_dialog`, `App.overwrite_dialog`, `_selection_detail_key`](../spt_desktop/app.py); [state](../spt_desktop/ui_state.py), [copy](../spt_desktop/ui_copy.py), [views](../spt_desktop/ui_views.py) | [Selection order](../tests/test_desktop_selection_sorting.py), [dialog readiness](../tests/test_desktop_dialog_readiness.py), [UI state](../tests/test_desktop_ui_state.py) |
| Late selection/replacement answers | [`Requests.request`, `read_message`, `select_records`](../spt_desktop/interaction.py), [`JobController.respond`](../spt_desktop/controller.py) | [Consent lifecycle](../tests/test_desktop_consent_lifecycle.py), [selection transport](../tests/test_desktop_selection_transport.py) |
| Stop and child processes | [`JobController.stop`, `poll`, `_finish`](../spt_desktop/controller.py), [`ProcessJob.spawn`](../spt_desktop/windows.py), [`worker._authorized`](../spt_desktop/worker.py) | [Lifecycle](../tests/test_desktop_lifecycle_audit.py), [Windows](../tests/test_desktop_windows.py), [orchestration](../tests/test_desktop_orchestration.py) |
| Runtime, packages, and worker resources | [`ensure_runtime`, `_resources`, `WORKER_FILES`](../spt_desktop/runtime.py), [`build_desktop.py`](../build_desktop.py) | [Runtime](../tests/test_desktop_runtime.py), [build](../tests/test_desktop_build.py), [lock](../tests/test_dependency_locks.py) |
| Download login and saved credentials | [`authenticate_owned`, `try_saved_login`](../spt_desktop/auth.py), [`credentials.py`](../spt_desktop/credentials.py), [`run_job`](../spt_desktop/worker.py) | [Login binding](../tests/test_desktop_login_binding.py), [download login](../tests/test_desktop_login_check.py), [synthetic redirect](../tests/test_desktop_login_redirect.py), [old-command rejection](../tests/test_desktop_login_check_transport.py) |
| Result replacement and rollback | [`publish_workbooks`, `_replace_selected`, `_rollback`](../spt_desktop/output.py), [`DirectoryGuard`, `locked_file`](../spt_desktop/output_windows.py) | [Overwrite safety](../tests/test_desktop_overwrite_safety.py), [model migration](../tests/test_model_workbook_migration_safety.py) |
| Resume interrupted export | [`App.show_resume`, `_prompt_resume_partial`](../spt_desktop/app.py), [`JobController.start_resume`](../spt_desktop/controller.py), [`resumable_jobs`](../spt_desktop/job_maintenance.py), [`worker.main`](../spt_desktop/worker.py) `--resume-job` | [Resume GUI](../tests/test_desktop_resume_gui.py), [controller](../tests/test_desktop_resume_controller.py), [scanner](../tests/test_desktop_resume_scan.py), [worker](../tests/test_desktop_resume_worker.py) |
| Logs and per-stage timing | [`record`, `measure`, `traced`](../spt_desktop/diagnostics.py), [`SegmentStore`](../spt_desktop/diagnostic_store.py) | [Diagnostics](../tests/test_diagnostics.py), [capture measurements](../tests/test_benchmark_diagnostics.py) |
| Routing, sharding, and artifacts | [`choose_mode`, `validate_needs`](../scripts/ci_route.py), [`shard_for`, `check_inventories`](../scripts/ci_tests.py), [`verify`](../scripts/ci_artifact.py) | [Routing](../tests/test_ci_routing.py), [sharding](../tests/test_ci_sharding.py), [artifacts](../tests/test_ci_artifacts.py) |

<a id="indeks-kepemilikan-dan-katalog"></a>
### Ownership index, script catalog, and path-sensitive consumers

Use this index to pick the owning module and contract before searching by
symbol. Test patterns are starting points only; section 3 above names the
specific tests for each change, and CI inventory aggregation remains the
full-coverage authority.

| Domain | Primary modules | Test start pattern | Contract |
| --- | --- | --- | --- |
| Inventory and access | `coretax_browser.py`, `coretax_inventory.py` | `tests/test_inventory_*.py`, `tests/test_capture_*.py` | [Inventory](contracts/inventory.md) |
| Corporate Badan | `coretax_corporate*.py`, `coretax_corporate_projection_*.py` | `tests/test_corporate_*.py` | [Corporate native](contracts/native-corporate.md) |
| Masa: PPh21, PPN, Unifikasi | `coretax_pph21_*.py`, `coretax_masa_*.py` | `tests/test_pph21_*.py`, `tests/test_ppn_*.py`, `tests/test_unifikasi_*.py`, `tests/test_masa_*.py` | [Masa native](contracts/native-masa.md) |
| MPN accounting | `coretax_mpn*.py` | `tests/test_mpn*.py` | [MPN](contracts/mpn.md) |
| Export, workbook, PDF | `coretax_exporter.py`, `coretax_pdf.py`, `coretax_*template*.py` | `tests/test_model_*.py`, `tests/test_*template*.py`, `tests/test_financial_*.py` | [Mapping](contracts/mapping.md), [output](contracts/output.md) |
| Desktop GUI and worker | `spt_desktop/` (Tk-only UI, owned worker) | `tests/test_desktop_*.py`, `tests/test_diagnostics.py` | [Desktop](contracts/desktop.md) |
| KKP/EWS, Audit Program, Faktur | `spt_desktop/kkp_*.py`, `spt_desktop/audit_program_*.py`, `spt_desktop/faktur_*.py` | `tests/test_kkp_*.py`, `tests/test_audit_program_*.py`, `tests/test_faktur_*.py` | [KKP](contracts/kkp.md), [KKP EWS](contracts/kkp-ews.md), [Audit Program](contracts/audit-program.md), [Faktur](contracts/faktur.md) |
| CI, coverage, ratchets | `scripts/ci_*.py`, `scripts/coverage_ratchet.py`, `scripts/quality_inventory.py` | `tests/test_ci_*.py`, `tests/test_*ratchet*.py` | [Verification](contracts/verification.md), [CI and release](ci-dan-rilis.md) |

Script catalog (`scripts/*.py`; data files sit beside their owner):

| Group | Scripts |
| --- | --- |
| CI routing, runtime, artifacts | `ci_route.py`, `ci_tests.py` (+ `ci_experimental_weights.json`), `ci_runtime.py`, `ci_artifact.py`, `ci_attempts.py`, `ci_report.py`, `ci_sbom.py`, `ci_python_cache.py`, `ci_release.py` |
| Quality and coverage | `coverage_ratchet.py`, `quality_inventory.py`, `offline_source_contracts.py` |
| Benchmark and profiling | `benchmark_run_metadata.py`, `benchmark_run_json.py`, `benchmark_row_compaction.py`, `benchmark_resume_reader.py`, `benchmark_capture_metadata.py`, `profile_phases.py`, `ui_delivery_performance.py`, `ui_delivery_accessibility.py` |
| Build and locks | `compile_ui_copy.py`, `update_locks.py` |
| Maintenance and migration | `cleanup_branches.py`, `migrate_legacy_checkpoint.py`, `migrate_historical_output.py`, `sanitize_resume_template.py` |

Path-sensitive consumers must be checked before any file move. A rename that
skips one silently bypasses a gate or breaks the frozen package:

| Consumer | Owner | Move risk |
| --- | --- | --- |
| `spt_desktop.runtime.WORKER_FILES` | `spt_desktop/runtime.py` (mirrored by `spt_desktop/diagnostics.py` `_RUNTIME_RESOURCE_NAMES`) | Update allowlist and mirror together; consumed by `build_desktop.BUILD_DATA`, `spt_gui.py` self-test fingerprints, and `scripts/ci_runtime.py`. Equality is locked by `tests/test_shared_audit_contracts.py`. |
| Portable membership and timing weights | `scripts/ci_tests.py` `PORTABLE_FILES`, `scripts/ci_experimental_weights.json` | Renamed test path changes its node digest and portable membership; weights fall back to the unknown-node value until re-measured. |
| Coverage floors | `coverage-policy.json` | Module floors are keyed by module path; a move must remap the key one-to-one. |
| Length/complexity ratchets | `tests/length_ratchet_baseline.json`, `tests/complexity_ratchet_baseline.json`, `.gitignore` negations | Keys are `file::kind::qualified-name` / `file::qualified-name`; unmatched keys drop out of the ratchet. Baselines regenerate only from committed bytes with reviewed approval. |
| Workflow shard conditions | `.github/workflows/windows-build.yml` | Job conditions match `windows_mode` strings (`twelve-shards` default); renaming a mode breaks every condition. |
| Offline source selectors | `scripts/offline_source_contracts.py` | Fixed synthetic selectors reference test paths; moves break selector parity until remapped. |

Pilot relocation (#592, stage 3): the Unifikasi synthetic support group
(`support_unifikasi_identity.py`, `support_unifikasi_references.py`,
`unifikasi_projection_fixture.py`, `unifikasi_observer_fixture.py`) now lives
in `tests/support/` as a namespace package (no `__init__.py`, matching
`scripts/`), imported as `support.<module>`. No `test_*.py` file moved, so
collected node IDs, portable membership, timing weights, coverage floors and
ratchet keys are unchanged; the group had no ratchet-baseline entries. The
observer-fixture boundary test and offline source contracts were remapped to
the new paths deliberately. Stage-4 reassessment (#593) measured the pilot
operationally neutral (inventory parity, unchanged fan-in) and decided to
expand one group per PR. Slice D (#596) relocates the PPh21
projection+observer fixture pair (`pph21_projection_fixture.py`,
`pph21_observer_fixture.py`) into the same `tests/support/` namespace
package; its 3 complexity-ratchet keys and 7 offline-contract fixture paths
were remapped one-to-one with values unchanged. Slice E (#599) relocates
the financial synthetic support group (`support_financial_publication.py`,
`support_financial_post.py`, `support_financial_modern.py`,
`support_financial_evidence.py`, `support_financial_browser.py`) into the
same namespace package with filenames preserved, imported as
`support.support_financial_<module>`; fresh measurement found no
length/complexity ratchet keys, offline-contract paths, coverage-policy
keys, portable-membership entries, or observer-boundary closure entries
for this group, so no path-sensitive baseline remap was required. Dedicated
reassessment after Slice E (#602) measured the remaining candidates and
selected Slice F (#603): the remaining PPh21 synthetic support modules
(`support_pph21_dom.py`, `support_pph21_grids.py`,
`support_pph21_numeric.py`, `support_pph21_primary.py`,
`support_pph21_template.py`) into the same namespace package with filenames
preserved, imported as `support.support_pph21_<module>`; measurement found
no ratchet, offline-contract, coverage, portable, or observer-boundary
entries for this group and no outgoing test-module imports, so no
path-sensitive baseline remap was required (the template `REFERENCE`
`__file__` anchor was re-pointed to `tests/fixtures/` on the fix commit).
Post-Slice-F reassessment (#605) then measured every remaining candidate on
merged Slice F and decided to **stop relocation pilots and leave the
remaining modules flat**: corporate-native support imports `test_corporate_*`
modules; L observer fixtures need ratchet/boundary remaps; the Masa cluster,
JSON support, and login/browser helpers have 62–118 importer files. Revisit
only on new evidence (test-import decoupling, a settled ratchet baseline, or
a newly measured low-fan-in coherent cluster scanned for `__file__`
anchors); no Slice G is authorized by the pilot evidence.

<a id="4-kenali-bukti-yang-sedang-dibaca"></a>
## 4. Recognize the evidence being read

| Data form | Primary owner | Meaning and limits |
| --- | --- | --- |
| `run`: `npwp`, `year`, `year_basis`, `records`, completeness flags, `errors` | [`coretax_browser.py`](../coretax_browser.py), [`validate_export_run`](../coretax_exporter.py) | Represents the retrieval scope. `complete` must match inventory/detail evidence, not a value that may be enabled just to pass export. |
| Record: `record_id`, `meta`, `sections`, `capture_complete`, provenance | [`collect_details`](../coretax_browser.py) | Preserves identity and source values; `meta` contains the literal type, period and SPT Model. DOM/native paths may have different additional evidence. |
| Checkpoints and response bodies | [`read_detail_checkpoint`](../coretax_browser.py), [`checkpoint_bodies`](../coretax_json_capture.py) | Aids recovery and audit. Path/hash/body/record/scope are checked before reuse; file existence alone does not prove validity. |
| Workbook proof and PDF declarations | [`workbook_proof`](../coretax_exporter.py), [`verified_declarations`, `pdf_custody`](../coretax_pdf.py) | Proves consistency of the reviewed set. Metadata is not a digital signature; PDF bytes are still checked separately. |
| Progress/terminal events and CI inventory | [`events.Progress`](../spt_desktop/events.py), [`parse_event`](../spt_desktop/controller.py), [`ci_tests.py`](../scripts/ci_tests.py) | GUI events and test reports have different purposes. Both are bound to their respective operation/revision identity; progress or test counts alone do not prove final success. |

`coverage.complete`, `capture_complete`, `inventory_complete`, and `run.complete`
have different levels of proof. A complete JSON projection does not finish a
PDF that remains PARTIAL. The global index may contain old verified workbooks;
that does not state those workbooks were re-retrieved by the current job.

This is a data-form map for reading code, not a new schema or a support promise
for incomplete captures. Validation stays in the owning functions.

<a id="5-baca-alasan-sebelum-mengubah-mekanismenya"></a>
## 5. Read the reasons before changing the mechanism

Indonesian-language comments are placed at easily misunderstood decisions:
fallbacks that still require valid identity, literal period/model separation,
process authorization before start, Stop priority, held PDF streams, rollback,
and shard inventory reconciliation. Comments explain the reason or invariant;
function and test names explain the expected result.

Example source searches that do not run the application, from the repository root:

```sh
rg -n 'def (collect_details|save_output|publish_workbooks)' coretax_browser.py coretax.py spt_desktop/output.py
rg -n 'class JobController|def (_start_worker|_finish|stop)' spt_desktop/controller.py
rg -n 'WORKER_FILES|PYTHON_PROFILES|DEFAULTS' spt_desktop/runtime.py spt_desktop/app.py
rg -n 'check_inventories|shard_for|choose_mode' scripts tests
```

When changing behavior, read the linked tests then add a case at the nearest
layer that proves the contract. If only changing comments, compare the AST and
non-comment tokens to ensure the logic stays the same. `.py` changes still go
through full CI because routing uses paths; the execution guide is in
[development](pengembangan.md). Comment updates on worker resources also change
the source fingerprint, so runtime readiness needs rechecking.

