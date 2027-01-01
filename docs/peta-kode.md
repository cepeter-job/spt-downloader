<a id="peta-kode-dan-alur-fungsi"></a>
# Code map and function flow

[Back to documentation](README.md) · [Architecture contracts](arsitektur.md) · [Development and tests](pengembangan.md)

<a id="3-pilih-fungsi-dan-tes-sesuai-perubahan"></a>
<a id="3-choose-functions-and-tests-by-change"></a>
## Task index

Match the symptom, then read the named definition, behavior test and linked
heading. Use the [contract index](contracts/README.md) to select any additional
gates the change crosses. The last column gives common reasons to widen the
search. These tests are starting points; the Windows suite and CI inventory
aggregation still govern coverage.

| Symptom or search term | Start at `file:symbol` | Behavior test `file:test` | Controlling heading | Widen when… |
| --- | --- | --- | --- | --- |
| Inventory: missing SPT Dilaporkan row, wrong year, duplicate | [`coretax_browser.py:collect_inventory`](../coretax_browser.py) | [`tests/test_inventory_list_binding.py:test_collection_reconciles_visible_grid_despite_auxiliary_submitted_reads`](../tests/test_inventory_list_binding.py) | [Submitted inventory metadata](contracts/inventory.md#submitted-inventory-metadata) | Year planning is wrong: `coretax_inventory.py:plan_year_filters`; use the inventory contract for direct pagination or list restoration. |
| DOM detail: View, missing tab or partial table | [`coretax_browser.py:capture_detail`](../coretax_browser.py) | [`tests/test_capture_recovery.py:test_failed_middle_panel_preserves_later_tab_and_partial`](../tests/test_capture_recovery.py) | [Tab and panel readiness](contracts/inventory.md#tab-and-panel-readiness) | Failure occurs before the tab: `coretax_browser.py:open_return_readonly`; stalled paging: [DOM cursor and pagination](contracts/diagnostics.md#corporate-dom-cursor-and-pagination). |
| JSON detail: fallback, foreign scope, stale native binding | [`coretax_browser.py:_hybrid_detail`](../coretax_browser.py) | [`tests/test_json_hybrid_rejections.py:test_html_authorization_rejection_cannot_become_dom_fallback`](../tests/test_json_hybrid_rejections.py) | [Native JSON boundaries](contracts/native-corporate.md#native-json-boundaries) | Request or component proof failed: `coretax_json_capture.py:DetailJsonCapture`; for a Masa form, use the next row. |
| Masa JSON: PPh21, PPN or Unifikasi direct-grid request refused | [`coretax_json_capture.py:_MasaGridMixin.acquire_masa_grid`](../coretax_json_capture.py) | [`tests/test_masa_direct_grid.py:test_acquire_masa_grid_protocol_refusals_and_original_byte_gate`](../tests/test_masa_direct_grid.py) | [Masa and PPh21 direct grid page acquisition](contracts/native-masa.md#masa-and-pph21-direct-grid-page-acquisition) | Capture passed but adaptation failed: `coretax_masa_json.py:adapt_masa_detail`; for dated labels, use the catalog row. |
| Native catalog: wrong dated label or cutoff | [`coretax_json.py:_select_reference_version`](../coretax_json.py) | [`tests/test_dated_reference_catalogs.py:test_selection_must_be_stable_at_every_cutoff_inside_interval`](../tests/test_dated_reference_catalogs.py) | [Component lifetimes, L1-D and catalog ordering](contracts/native-corporate.md#component-lifetimes-l1-d-and-catalog-ordering) | The clock or packet lifetime is unproven: `coretax_json_capture.py:DetailJsonCapture` and [Masa clock rules](contracts/native-masa.md#owned-clock-and-catalog-stability). |
| Projection: eligible Corporate packet maps wrong values or totals | [`coretax_corporate_projection.py:apply_projections`](../coretax_corporate_projection.py) | [`tests/test_corporate_l7_projection.py:test_l7_preserves_rows_literals_reported_totals_and_all_contributing_paths`](../tests/test_corporate_l7_projection.py) | [Final lifetime sealing and Induk/L7 profiles](contracts/native-corporate.md#final-lifetime-sealing-and-indukl7-profiles) | Follow the selected form slice, e.g. `coretax_corporate_projection_l7.py:project_l7`; if forms are already correct, use Excel mapping. |
| Excel mapping: correct values, wrong slots or footer | [`coretax_badan_template.py:render_template_form`](../coretax_badan_template.py) | [`tests/test_corporate_template_layout.py:test_footer_label_after_blank_prefix_binds_merged_total`](../tests/test_corporate_template_layout.py) | [Corporate approved templates, controls and footer bindings](contracts/mapping.md#corporate-approved-templates-controls-and-footer-bindings) | The issue is another family or workbook grouping: follow `coretax_exporter.py:record_forms` and the relevant mapping section. |
| Workbook grouping: Normal and Amendment mixed | [`coretax_exporter.py:workbook_groups`](../coretax_exporter.py) | [`tests/test_model_workbooks.py:test_grouping_never_combines_normal_or_distinct_amendment_numbers`](../tests/test_model_workbooks.py) | [Desktop output policy and workbook grouping](contracts/output.md#desktop-output-policy-and-workbook-grouping) | Grouping is correct but the receipt disagrees: `coretax_exporter.py:workbook_proof`, then the publication row. |
| Financial PDF: missing, unverified or wrong attachment | [`coretax_attachments.py:download_financial_attachments`](../coretax_attachments.py) | [`tests/test_financial_attachments.py:test_html_and_incomplete_pdf_responses_remain_partial`](../tests/test_financial_attachments.py) | [Financial PDF source and action bindings](contracts/output.md#financial-pdf-source-and-action-bindings) | The declared PDF was acquired: check `coretax_pdf.py:pdf_custody`, then the publication row. |
| CLI or private export: failed read-back or rollback | [`coretax.py:save_output`](../coretax.py) | [`tests/test_output_safety.py:test_verification_failure_preserves_previous_output`](../tests/test_output_safety.py) | [Output contract](contracts/output.md#output-contract) | Private output passed but final desktop publication failed: use the next row. |
| Desktop publication: replacement refused or destination changed | [`spt_desktop/output.py:publish_workbooks`](../spt_desktop/output.py) | [`tests/test_desktop_overwrite_safety.py:test_workbook_changed_while_consent_is_open_is_not_replaced`](../tests/test_desktop_overwrite_safety.py) | [Canonical taxpayer-year publication](contracts/output.md#canonical-taxpayer-year-publication) | For destination drift or rollback, check [output folder setting](contracts/desktop.md#output-folder-setting) and [publication recovery](pemulihan-publikasi.md). |
| CLI: `--from-json` unexpectedly uses a browser | [`coretax.py:_main`](../coretax.py) | [`tests/test_json_output_folder.py:test_offline_reexport_keeps_declared_json_without_opening_browser`](../tests/test_json_output_folder.py) | [Output contract](contracts/output.md#output-contract) | A different mode was parsed: check `coretax.py:parser`; if the saved result fails read-back, use the publication row. |
| Qt GUI: Kasus Saya picker, scope or dialog | [`spt_desktop/qt_workspace.py:WorkspaceWindow.set_cases`](../spt_desktop/qt_workspace.py) | [`tests/test_qt_desktop.py:test_case_picker_lists_only_detected_years_as_selectable_scopes`](../tests/test_qt_desktop.py) | [Coretax workspace](contracts/desktop.md#coretax-workspace) | The displayed choice is correct but scope drifts: `spt_desktop/qt_app.py:_WorkspaceScope._change_scope`; for replies, see [selection and consent](contracts/desktop.md#selection-and-consent). |
| Worker: startup, Stop, exit or late terminal event | [`spt_desktop/controller.py:_JobLaunchMixin._start_worker`](../spt_desktop/controller.py); [`spt_desktop/worker.py:_authorized`](../spt_desktop/worker.py) | [`tests/test_desktop_lifecycle_audit.py:test_exit_waits_for_delayed_terminal_reader_without_blocking_poll`](../tests/test_desktop_lifecycle_audit.py) | [GUI and worker isolation](contracts/desktop.md#gui-and-worker-isolation) | Preparation fails: `spt_desktop/runtime.py:ensure_runtime`; authorize/Stop succeeds but status drifts: `spt_desktop/controller.py:_JobLifecycleMixin._finish`. |
| Desktop login: saved credentials refused or page changed | [`spt_desktop/auth.py:try_saved_login`](../spt_desktop/auth.py) | [`tests/test_desktop_login_binding.py:test_credential_read_cannot_rebind_the_inspected_document`](../tests/test_desktop_login_binding.py) | [GUI and worker isolation](contracts/desktop.md#gui-and-worker-isolation) | Browser ownership or manual readiness failed: `spt_desktop/auth.py:authenticate_owned` and [access rules](contracts/inventory.md#data-and-access-safety). |
| Resume SPT: missing candidate | [`spt_desktop/job_maintenance.py:resumable_jobs`](../spt_desktop/job_maintenance.py) | [`tests/test_desktop_resume_scan.py:test_lists_partial_job_with_inventory_and_selection`](../tests/test_desktop_resume_scan.py) | [Selection and consent](contracts/desktop.md#selection-and-consent) | Candidate selected but refused: `spt_desktop/worker.py:run_job` and [`tests/test_desktop_resume_worker.py:test_resume_validates_checkpoint_scope`](../tests/test_desktop_resume_worker.py). |
| MPN: scoped-only bootstrap, pagination or incomplete receipt | [`coretax_mpn_browser.py:collect_mpn`](../coretax_mpn_browser.py) | [`tests/test_mpn_scoped_only.py:test_scoped_only_browser_and_held_publication`](../tests/test_mpn_scoped_only.py) | [Scope, catalog acquisition and output verification](contracts/mpn.md#scope-catalog-acquisition-and-output-verification) | Acquisition failed: [Accounting response custody](contracts/mpn.md#owned-accounting-preparation-and-response-custody); if evidence passed, inspect `coretax_mpn_export.py`. |
| Faktur: incomplete CSV pair or automatic continuation | [`spt_desktop/faktur.py:capture_faktur`](../spt_desktop/faktur.py) | [`tests/test_faktur_worker.py:test_faktur_resume_reuses_only_complete_verified_pairs`](../tests/test_faktur_worker.py) | [Automatic continuation](contracts/faktur.md#automatic-continuation) | No reusable pair: follow [owned capture](contracts/faktur.md#owned-login-csv-capture-and-workbook-publication); local capture passes but output fails: `spt_desktop/worker.py:run_faktur` and [offline receipt](contracts/faktur.md#offline-coverage-receipt). |
| KKP Generator: catalog, batch consent, creation or draft deletion | [`spt_desktop/worker.py:run_kkp`](../spt_desktop/worker.py) | [`tests/test_kkp_worker.py:test_kkp_worker_uses_private_consent_and_finishes_with_a_verified_terminal`](../tests/test_kkp_worker.py) | [Authorized KKP workflows](contracts/kkp.md#authorized-kkp-workflows) | The wrong case or batch appears before dispatch: `spt_desktop/qt_app.py:_GeneratorDialogs._show_kkp` and the reviewed catalog/plan. |
| KKP EWS: My Task case, download or partial continuation | [`spt_desktop/kkp_ews.py:run_kkp_ews`](../spt_desktop/kkp_ews.py) | [`tests/test_kkp_ews.py:test_browser_uses_the_bound_case_and_original_download_api`](../tests/test_kkp_ews.py) | [Download KKP EWS](contracts/kkp-ews.md#download-kkp-ews) | Existing SPT scope or destination fails check: [canonical publication](contracts/output.md#canonical-taxpayer-year-publication); use the upload row for writes. |
| KKP EWS upload: wrong folder, consent or uncertain result | [`spt_desktop/kkp_ews.py:run_kkp_ews_upload`](../spt_desktop/kkp_ews.py) | [`tests/test_kkp_ews.py:test_run_kkp_ews_upload_confirms_then_uploads_verified_bytes`](../tests/test_kkp_ews.py) | [Upload KKP EWS](contracts/kkp-ews.md#upload-kkp-ews) | The worker acknowledgement and displayed result disagree: follow controller terminal reconciliation. |
| Audit Program: local draft or changed catalog code | [`spt_desktop/audit_program.py:load_draft`](../spt_desktop/audit_program.py) | [`tests/test_audit_program.py:test_v2_catalog_digest_mismatch_still_loads_by_code`](../tests/test_audit_program.py) | [Reference catalog sync](contracts/audit-program.md#reference-catalog-sync) | The live load or receipt never committed: [live form load](contracts/audit-program.md#live-form-load) and `spt_desktop/qt_app.py:_GeneratorDialogs._audit_program_event`. |
| Audit Program: Posting KKP or Lampiran upload | [`spt_desktop/audit_program_load.py:run_audit_program_load`](../spt_desktop/audit_program_load.py) | [`tests/test_audit_program_load.py:test_worker_post_saves_confirms_and_reads_back`](../tests/test_audit_program_load.py); [`tests/test_audit_program_load.py:test_worker_upload_confirms_uploads_saves_and_reads_back`](../tests/test_audit_program_load.py) | [Authorized Simpan and Lampiran upload workflow](contracts/audit-program.md#authorized-simpan-and-lampiran-upload-workflow) | Consent UI fails: [`tests/test_qt_desktop.py:test_qt_audit_load_requires_receipt_and_post_requires_explicit_consent`](../tests/test_qt_desktop.py); for removal, see [staged deletion](contracts/audit-program.md#lampiran-staged-deletion-boundary). |
| KKP consolidation: source or receipt missing | [`spt_desktop/workspace_inventory.py:inspect_workspace`](../spt_desktop/workspace_inventory.py) | [`tests/test_workspace_inventory.py:test_consolidation_requires_fresh_full_inventory_and_its_latest_returns`](../tests/test_workspace_inventory.py) | [Merge Sedotan SPT](contracts/mapping.md#merge-sedotan-spt) | Sources passed but the template or overwrite failed: `spt_desktop/sedotan_kkp.py:merge_sedotan` and [`tests/test_sedotan_kkp.py:test_bundled_merge_fills_wp_inputs_and_preserves_examiner_calculations`](../tests/test_sedotan_kkp.py). |
| Diagnostics: missing reason, timing or unsafe fields | [`spt_desktop/diagnostics.py:record`](../spt_desktop/diagnostics.py) | [`tests/test_diagnostics.py:test_audit_program_diagnostics_keep_reviewed_values_only`](../tests/test_diagnostics.py) | [Privacy-safe failure categories](contracts/diagnostics.md#privacy-safe-failure-categories) | Emission is correct but persistence differs: `spt_desktop/diagnostic_store.py:SegmentStore`; for job storage, use the maintenance contract. |
| Private maintenance: job preview stale or deletion refused | [`spt_desktop/job_maintenance.py:delete_incomplete_jobs`](../spt_desktop/job_maintenance.py) | [`tests/test_job_maintenance.py:test_snapshot_change_or_recovery_prevents_manual_deletion`](../tests/test_job_maintenance.py) | [Manual private-job pruning safety](contracts/maintenance.md#manual-private-job-pruning-safety) | Preview counts are wrong: `spt_desktop/job_maintenance.py:inspect_job_storage` and [storage dashboard](contracts/maintenance.md#storage-dashboard). |
| CI: wrong route, missing shard or artifact | [`scripts/ci_route.py:choose_mode`](../scripts/ci_route.py) | [`tests/test_ci_routing.py:test_only_known_documentation_changes_may_skip_execution`](../tests/test_ci_routing.py) | [Quality gates and coverage](contracts/verification.md#quality-gates-and-coverage) | Routing is correct: `scripts/ci_tests.py:check_inventories` for missing shards or `scripts/ci_artifact.py:verify` for artifact read-back. |

[Focused lookup and follow-ups](#focused-lookup-and-follow-ups) shows how to
find the definition and test, and when to refresh earlier findings.

[Entry points](#1-start-from-the-correct-entry-point) ·
[Export flow](#2-follow-one-export-job) ·
[Script catalog, path-sensitive consumers and relocation history](#ownership-index-script-catalog-and-path-sensitive-consumers) ·
[Evidence formats](#4-recognize-the-evidence-being-read) ·
[File placement and relocation criteria](pengembangan.md#repository-structure-and-file-placement)

<a id="1-mulai-dari-pintu-masuk-yang-benar"></a>
## 1. Start from the correct entry point

[`coretax.py:main`](../coretax.py) starts the CLI.
[`spt_qt.py:main`](../spt_qt.py) starts the desktop through
[`QtWorkspaceApp`](../spt_desktop/qt_app.py) and
[`WorkspaceWindow`](../spt_desktop/qt_workspace.py).
[`spt_desktop/worker.py:main`](../spt_desktop/worker.py) dispatches authorized jobs.
See [Coretax workspace](contracts/desktop.md#coretax-workspace) for the Qt entry
point and the role of the legacy Tk source.

**Defaults differ by entry point.** [`desktop_preferences.DEFAULTS` and `load_preferences`](../spt_desktop/desktop_preferences.py)
use `json-first` for new desktop settings and preserve saved DOM choices.
[`coretax.parser`](../coretax.py), [`JobController.start`](../spt_desktop/controller.py),
and [`worker.run_job`](../spt_desktop/worker.py) still use `dom` when the caller
provides no mode. The GUI forwards its preference explicitly. Do not infer
user behavior from one function's default alone.

<a id="batas-gui-dan-worker"></a>
### GUI and worker boundary

```mermaid
flowchart TD
    A["Qt GUI thread"] -->|"Download SPT or Stop"| B["JobController"]
    B -->|"Prepare on a separate thread"| C["ensure_runtime"]
    C --> D["ProcessJob.spawn"]
    D --> E["Worker: isolated process"]
    B -->|"Authorize start or stop"| E
    E -->|"Stdout event"| F["Reader and queue"]
    F --> G["Poll and reconcile terminal status"]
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
binds clean static templates and old/new scope readers. See the MPN route
above and [`test_resume_template.py`](../tests/test_resume_template.py) for
synthetic verification. Its design and limits are in the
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
the authorized results folder, which defaults to Windows Downloads.
`save_output` and `publish_workbooks` guard
two different publication boundaries; both need reading when fixing
file-replacement issues.

<a id="capture-sumber-data-dan-excelpdf"></a>
### Capture, data sources, and Excel/PDF

Adapters turn observed responses into verifiable forms; observers collect
evidence of the connection to the UI, and projections map eligible evidence to
forms. Follow [`adapt_corporate_detail`](../coretax_json.py) for Badan,
[`adapt_masa_detail`](../coretax_masa_json.py) for PPh21, PPN or Unifikasi.
Similar field names do not establish equivalent source bindings. For Corporate
L7, see the [historical projection limits and evidence](superpowers/reports/2026-10-23-corporate-l7-semantic.md).

The shared JSON base policy is in [json_policy](../spt_desktop/json_policy.py):
the duplicate-key rejection loop does not change each consumer's rejection
type or message. The key list and common secret-text patterns have one source;
Accounting still uses a narrower key-rejection scope.
[Alignment tests](../tests/test_shared_audit_contracts.py) keep the separately
reviewed diagnostic list and cross-module display vocabulary.

<a id="desktop-diagnostik-dan-ci"></a>
### Desktop, diagnostics, and CI

Use [CI and release](ci-dan-rilis.md) for hosted execution and artifact
read-back. See the [path-sensitive consumers](#ownership-index-script-catalog-and-path-sensitive-consumers)
before changing worker or test paths.

<a id="indeks-kepemilikan-dan-katalog"></a>
### Ownership index, script catalog, and path-sensitive consumers

The [task index](#task-index) above replaces the former ownership table.

Script catalog (`scripts/*.py`; data files sit beside their owner):

| Group | Scripts |
| --- | --- |
| CI routing, runtime, artifacts | `ci_route.py`, `ci_tests.py` (+ `ci_experimental_weights.json`), `ci_runtime.py`, `ci_artifact.py`, `ci_attempts.py`, `ci_report.py`, `ci_sbom.py`, `ci_python_cache.py`, `ci_release.py` |
| Quality and coverage | `coverage_ratchet.py`, `quality_inventory.py`, `offline_source_contracts.py` |
| Benchmark and profiling | `benchmark_run_metadata.py`, `benchmark_run_json.py`, `benchmark_row_compaction.py`, `benchmark_resume_reader.py`, `benchmark_capture_metadata.py`, `profile_phases.py`, `ui_delivery_performance.py`, `ui_delivery_accessibility.py` |
| Build and locks | `compile_ui_copy.py`, `update_locks.py` |
| Maintenance and migration | `cleanup_branches.py`, `migrate_historical_output.py`, `sanitize_resume_template.py` |

Path-sensitive consumers must be checked before any file move. A rename that
skips one silently bypasses a gate or breaks the frozen package:

| Consumer | Owner | Move risk |
| --- | --- | --- |
| `spt_desktop.runtime.WORKER_FILES` | `spt_desktop/runtime.py` (mirrored by `spt_desktop/diagnostics.py` `_RUNTIME_RESOURCE_NAMES`) | Update allowlist and mirror together; consumed by `build_desktop.BUILD_DATA`, desktop self-test fingerprints, and `scripts/ci_runtime.py`. Equality is locked by `tests/test_shared_audit_contracts.py`. |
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
[Post-Slice-F reassessment (#605)](https://github.com/cepeter-job/spt-downloader/issues/605)
then measured every remaining candidate on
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
rg -n 'WORKER_FILES|PYTHON_PROFILES' spt_desktop/runtime.py
rg -n '^DEFAULTS|^def (load_preferences|save_preferences)' spt_desktop/desktop_preferences.py
rg -n 'check_inventories|shard_for|choose_mode' scripts/ci_tests.py scripts/ci_route.py tests/test_ci_routing.py
```

When changing behavior, read the linked tests then add a case at the nearest
layer that proves the contract. If only changing comments, compare the AST and
non-comment tokens to ensure the logic stays the same. `.py` changes still go
through full CI because routing uses paths; the execution guide is in
[development](pengembangan.md). Comment updates on worker resources also change
the source fingerprint, so runtime readiness needs rechecking.

## Focused lookup and follow-ups

1. Pick a [task route](#task-index) from the symptom. Use the contract index
   to check which other gates apply, then read the route's controlling heading.
2. Find the definition and behavior test in their named files. For
   `Class.method`, find both definitions in that file. Read the surrounding
   branch and the test's setup and assertions before deciding where to edit.
3. Widen when ownership is ambiguous, evidence conflicts, or a test is missing.
   Follow callers and re-exports for interface or entry-point changes; inspect
   fixtures if they determine the result. Read other contracts for safety,
   cross-module changes or shared state, and history when rationale or a
   regression matters. Search named paths first. Read as far as the evidence
   requires.

For example, for a wrong CI route, use the CI row and read
[Quality gates and coverage](contracts/verification.md#quality-gates-and-coverage).
From the repository root, locate the definition and the nearest behavior test:

```powershell
rg -n '^def choose_mode\b' scripts/ci_route.py
rg -n '^def test_only_known_documentation_changes_may_skip_execution\b' tests/test_ci_routing.py
```

Without `rg`, use `Select-String -Path scripts/ci_route.py -Pattern '^def choose_mode\b'`
and the same form for the test. Read the `is_documentation` predicate alongside
`choose_mode` and the parameter cases above the test. If the route is correct
but a shard or artifact is missing, follow the named CI test inventory or artifact owner.

For a follow-up, keep a short note in the current conversation: revision and
relevant local changes; verified `file:symbol`, test and controlling headings;
remaining uncertainty. Check `git rev-parse HEAD`, `git status --short` and the
requested scope. Status alone cannot tell whether an already-modified file
changed again. Check its staged and unstaged diffs or reread the affected block
before reusing findings. Refresh definitions, tests or contracts affected by
changes and discard stale conclusions. On a scope switch, select a new route
and carry forward only findings that still apply. Keep notes in the current
session; never save them, session logs, generated summaries or private data in
the repo.

