"""Explicit, best-effort diagnostics. No raw messages, payloads or console sink.

Exception-handling policy for this module:
- Diagnostic instrumentation must never replace the product outcome.
  Broad `except Exception` is intentional here for shutdown, queue, and
  fallback-path operations, but every occurrence must be justified in a comment.
- Diagnostic records must never contain credentials, tokens, tax IDs, or
  response payloads.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time
import uuid

from .diagnostic_store import SegmentStore

SCHEMA = 1
LEVELS = {'DEBUG': 10, 'INFO': 20, 'WARNING': 30, 'ERROR': 40, 'OFF': 100}
EVENTS = frozenset({
    'session.started', 'session.closed', 'operation.started', 'operation.finished', 'detail.source',
    'operation.failed', 'operation.cancelled', 'portal.access_blocked', 'phase.started', 'phase.completed',
    'phase.failed', 'phase.cancelled', 'cli.post_signin_redirect', 'progress', 'runtime.reused', 'runtime.install',
    'runtime.command', 'runtime.resource_access', 'runtime.cache_ownership', 'worker.spawned', 'worker.authorized', 'worker.protocol_rejected',
    'worker.stderr_discarded', 'worker.finished', 'jobs.pruned',
    'jobs.prune_preview', 'jobs.manual_pruned', 'jobs.incomplete_cleanup',
    'jobs.incomplete_rejected', 'jobs.prune_attempt', 'jobs.seal_failed',
    'jobs.run_metadata_refused',
    'worker.forced_stop', 'worker.stop', 'worker.stop_received', 'worker.stop_observed',
    'consent.requested', 'consent.replied', 'consent.timeout', 'consent.dialog_presented', 'capture.partial', 'pdf.partial', 'pdf.discovery',
    'pdf.source_rejected', 'pdf.request_rejected', 'pdf.request_captured', 'mpn.source_rejected',
    'native.paginator_timing', 'mpn.capture_failed', 'mpn.detail_readiness_failed', 'mpn.filter_actionability', 'mpn.parent_binding_mismatch', 'mpn.unfiltered_refused',
    'mpn.paginator_refused', 'mpn.observer_refused', 'mpn.preparation_short_page', 'mpn.experimental_search_anchor', 'mpn.stale_preparation', 'mpn.pagination_reset_verified', 'mpn.direct_page_size_verified', 'mpn.guarded_year_scope_verified', 'mpn.scoped_only_verified', 'mpn.inventory_page_cardinality', 'mpn.terminal_probe_verified', 'mpn.terminal_probe_refused', 'mpn.grid_wait_timeout',
    'mpn.catalog_readiness', 'mpn.catalog_preparation', 'mpn.reference_guard_failed', 'corporate.observe_unavailable', 'corporate.observe_timing', 'table.elapsed_budget',
    'corporate.l7_negative_gate', 'corporate.l7_capture_gate', 'corporate.l7_history_arm',
    'corporate.l9_detail_gate', 'corporate.l9_group_pagination', 'corporate.l10c_detail_gate', 'corporate.induk_control_gate',
    'corporate.l3b_native_acquisition', 'corporate.l3b_api_progress', 'corporate.l10a_direct_acquisition', 'corporate.l11a_direct_acquisition', 'corporate.l4_direct_acquisition', 'corporate.direct_grid_cleanup_failed', 'corporate.l9_dom_reconcile', 'corporate.l3b_native_pagination', 'corporate.l3b_native_cleanup_failed',
    'corporate.l4_catalog_acquisition', 'corporate.l10a_catalog_acquisition', 'corporate.induk_rate_acquisition',
    'pph21.observer_gate', 'build.unfamiliar_build', 'build.auto_admitted',
    'build.contract_drift', 'build.partial_refreshed',
    'build.refresh_refused', 'build.required_role_refused', 'corporate.informational_failure', 'masa.observer_gate', 'ppn.calendar_gate',
    'masa.ppn_direct_acquisition', 'masa.unifikasi_direct_acquisition', 'pph21.direct_acquisition',
    'masa.direct_acquisition_refused', 'masa.direct_grid_cleanup_failed', 'masa.seed_reacquired',
    'json.request_failed',
    'table.dom_read_failed', 'table.state_read_failed', 'table.identity_refused', 'table.page_timing',
    'table.initial_loading', 'table.reset_timing', 'table.first_page_timing',
    'table.browser_rpc_probe', 'table.existing_rpc_started', 'table.existing_rpc_timing',
    'publish.rollback', 'gui.callback_failed', 'gui.poll_failed', 'gui.failed', 'update.check',
    'settings.failed', 'checkpoint.reused', 'auth.state', 'auth.result', 'auth.request_blocked',
    'faktur.csv_header_rejected', 'faktur.csv_encoding_rejected', 'faktur.result_shape', 'faktur.result_cell_shape',
    'faktur.header_shape', 'faktur.header_cell_shape', 'faktur.checkpoint_retire_failed',
    'catalog.checkpoint', 'catalog.read', 'catalog.validation', 'capture.panel_timeout', 'search.result',
    'kkp.dropdown', 'kkp.verifier_route', 'kkp.inventory_difference',
    'kkp.grid_readiness', 'kkp.result_read_refresh', 'kkp.grid_timing', 'kkp.row_timing',
    'kkp.pagination_recovery', 'kkp.load_timing', 'kkp.api_call', 'kkp.api_result',
    'kkp.delete_candidates', 'kkp.profile', 'kkp.catalog_read_failed',
    'kkp.runtime_sample', 'kkp.runtime_cleanup', 'kkp.runtime_probe_unavailable',
    'kkp_ews.file_failed', 'kkp_ews.download_retry', 'kkp_ews.inventory', 'kkp_ews.boundary', 'kkp_ews.metadata',
    'kkp_ews_upload.file_failed', 'kkp_ews_upload.inventory', 'kkp_ews_upload.boundary',
    'audit_program.load_timing', 'audit_program.api_call', 'audit_program.view_call',
    'audit_program.routing_call', 'audit_program.reference_call',
    'audit_program.catalog_read_failed', 'audit_program.catalog_entry_skipped',
    'audit_program.catalog_section_failed', 'audit_program.data_shape_drift',
    'audit_program.draft_catalog_mismatch', 'audit_program.local_draft_cleanup_failed',
    'audit_program.local_draft_marked_obsolete', 'my_cases.list_partial',
})
# Reviewed generic dropdown captions only. Never accept a saved caption or a
# DOM string as evidence that it is safe to record.
_KKP_WORKSHEET_LABELS = frozenset({
    'Kertas Kerja Pajak Penghasilan Badan Bidang Manufaktur',
    'Kertas Kerja Pajak Penghasilan Badan Bidang Surat Berharga dan Pembiayaan',
    'Kertas Kerja Pajak Penghasilan Badan Properti dan Infrastruktur',
    'Kertas Kerja Pajak Penjualan atas Barang Mewah',
    'Kertas Kerja Pajak Pertambahan Nilai',
    'Kertas Kerja Pemotongan Pajak',
    'Kertas Kerja PPh Badan Sektor Bank Konvensional',
    'Kertas Kerja PPh Badan Sektor Bank Syariah',
    'Kertas Kerja PPh Badan Sektor Dana Pensiun dan Asuransi',
    'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
    'Pilih Jenis Kertas Kerja', 'Pilih',
})
_KKP_DROPDOWN_LABELS = {
    'TaxReturnType': frozenset({
        'SPT PPh Badan Rupiah', 'SPT Pajak Penghasilan Badan Dolar', 'SPT Masa PPh Pasal 21/26',
        'SPT Masa  PPh Pasal 21/26', 'SPT Masa PPh Unifikasi', 'SPT Masa PPN',
        'Pilih Jenis Surat Pemberitahuan Pajak', 'Pilih',
    }),
    'WorkingPaperType': _KKP_WORKSHEET_LABELS,
    'TaxObjectType': frozenset({
        'Pajak Penghasilan Badan Bank Konvensional', 'Pajak Penghasilan Badan Bank Syariah',
        'Pajak Penghasilan Badan Dana Pensiun dan Asuransi',
        'Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa', 'Pajak Penghasilan Badan Manufaktur',
        'Pajak Penghasilan Badan Sekuritas dan Keuangan',
        'Pajak Penghasilan Badan Properti dan Infrastruktur', 'Pajak Pasal 19 Final',
        'Pajak Penghasilan Pasal 15', 'Pajak Penghasilan Pasal 15 Final', 'Pajak Penghasilan Pasal 21',
        'Pajak Penghasilan Pasal 22', 'Pajak Penghasilan Pasal 22 Final', 'Pajak Penghasilan Pasal 23',
        'Pajak Penghasilan Pasal 26', 'Pajak Penghasilan Pasal 4 Ayat (2) Final', 'Pilih',
    }),
    'WorkingPaperOwner': frozenset({'Audit', 'Pilih Pemilik Kertas Kerja', 'Pilih'}),
}
# Fixed corporate sheet names; the only tokens a missing-forms diagnostic may carry.
_CORPORATE_FORM_NAMES = frozenset({
    'Induk', 'L1-A', 'L1-B', 'L1-D', 'L2', 'L3', 'L4', 'L6', 'L7', 'L8', 'L9',
    'L10-A', 'L10-B', 'L10-C', 'L10-D', 'L11-A', 'L11-B', 'L11-C'})
# Only bundled, explicitly reviewed resource names; never serialize a filesystem path.
_RUNTIME_RESOURCE_NAMES = frozenset((
    'coretax.py', 'coretax_browser.py', 'coretax_capture_budget.py', 'coretax_exporter.py', 'coretax_json.py', 'coretax_contract_literals.py', 'coretax_inventory.py',
    'coretax_portal_request.py', 'coretax_observer_gate.py', 'coretax_l3b_native.py', 'coretax_l9_pagination.py',
    'coretax_resume.py',
    'coretax_resume_layout.py', 'resources/resume_format.xlsx',
    'coretax_run_json.py',
    'coretax_mpn.py', 'coretax_mpn_browser.py',
    'coretax_mpn_export.py', 'coretax_mpn_ui.py', 'coretax_mpn_period_probe.py',
    'coretax_json_capture.py', 'coretax_corporate.py', 'coretax_pph21.py', 'resources/pph21_format.xlsx',
    'coretax_corporate_projection.py', 'coretax_corporate_projection_base.py',
    'coretax_corporate_projection_induk.py',
    'coretax_corporate_projection_l10a.py', 'coretax_corporate_projection_l10b.py',
    'coretax_corporate_projection_l10c.py', 'coretax_corporate_projection_l11a.py',
    'coretax_corporate_projection_l11b.py', 'coretax_corporate_projection_l11c.py',
    'coretax_corporate_projection_l1a.py', 'coretax_corporate_projection_l1d.py',
    'coretax_corporate_projection_l2.py', 'coretax_corporate_projection_l3.py',
    'coretax_corporate_projection_l4.py', 'coretax_corporate_projection_l6.py',
    'coretax_corporate_projection_l7.py', 'coretax_corporate_projection_l8.py',
    'coretax_corporate_projection_l9.py',
    'coretax_corporate_l10d.py',
    'coretax_pph21_json_bindings.py', 'coretax_pph21_observer.py', 'coretax_pph21_projection.py',
    'coretax_template_cells.py', 'coretax_masa_templates.py',
    'coretax_badan_template.py', 'resources/corporate_format.xlsx',
    'coretax_masa_json.py', 'coretax_masa_bindings.py',
    'coretax_masa_observer.py', 'coretax_masa_projection.py', 'coretax_unifikasi_json.py',
    'resources/ppn_format.xlsx', 'resources/unifikasi_format.xlsx',
    'coretax_attachments.py', 'coretax_financial_post.py', 'coretax_pdf.py', 'requirements.txt',
    'coretax_build_pins.py', 'resources/build-pins.json',
    'locks/runtime.txt',
    'spt_desktop/__init__.py', 'spt_desktop/paths.py', 'spt_desktop/json_policy.py',
    'spt_desktop/credentials.py', 'spt_desktop/windows.py',
    'spt_desktop/events.py', 'spt_desktop/ui_state.py', 'spt_desktop/auth.py', 'spt_desktop/output.py',
    'spt_desktop/inventory_ranking.py',
    'spt_desktop/worker.py', 'spt_desktop/interaction.py', 'spt_desktop/output_windows.py',
    'spt_desktop/faktur.py', 'spt_desktop/faktur_checkpoint.py', 'spt_desktop/faktur_excel.py',
    'spt_desktop/faktur_receipt.py', 'spt_desktop/scope_coverage.py',
    'spt_desktop/kkp_plan.py', 'spt_desktop/kkp_browser.py', 'spt_desktop/kkp_catalog.py',
    'spt_desktop/kkp_api.py', 'spt_desktop/kkp_runtime_probe.py', 'spt_desktop/kkp_ews.py',
    'spt_desktop/kkp_monitor.py',
    'resources/kkp-catalog-default.json',
    'spt_desktop/diagnostics.py', 'spt_desktop/diagnostic_store.py',
    'spt_desktop/build_info.py', 'spt_desktop/publication_recovery.py',
    'spt_desktop/profile_lifecycle.py', 'spt_desktop/job_pruning.py', 'spt_desktop/job_maintenance.py',
    'spt_desktop/run_metadata.py',
    'coretax_detail_source.py',
    'spt_desktop/owned_process_cpu.py',
    'coretax_transport.py',
    'spt_desktop/event_messages.py',
    'spt_desktop/audit_program_api.py', 'spt_desktop/audit_program_browser.py',
    'spt_desktop/audit_program_payload.py', 'spt_desktop/audit_program.py',
    'spt_desktop/audit_program_load.py', 'spt_desktop/audit_program_catalog.py',
    'spt_desktop/my_cases.py',
    'spt_desktop/sedotan_kkp.py', 'spt_desktop/sedotan_kkp_projection.py', 'spt_desktop/sedotan_kkp_badan.py',
    'spt_desktop/sedotan_kkp_package.py', 'spt_desktop/sedotan_kkp_mpn.py', 'spt_desktop/workspace_inventory.py',
    'spt_desktop/workspace_evidence.py',
    'resources/sedotan_spt.xlsx', 'resources/sedotan_spt_mpn.xlsx',
    'resources/audit-program-catalog-default.json',
    'build-info.json', 'tools/uv.exe', 'runtime-ready.txt',
))
ENUMS = {
    'kkp_ews_failure': frozenset({'response', 'download', 'workbook', 'session', 'unknown',
        'case_link', 'input', 'account', 'case_binding', 'case_inventory', 'original_filename',
        'filename_collision', 'period', 'taxpayer', 'transport', 'size', 'metadata', 'catalog',
        'unblock', 'transient_response', 'scope_locked', 'scope_changed', 'existing_output', 'existing_unverified',
        'upload_state', 'upload_role', 'upload_inventory', 'upload_folder', 'upload_missing',
        'upload_workbook', 'upload_rejected', 'upload_empty', 'upload_pending', 'upload_file',
        'upload_response', 'upload_scope', 'upload_ambiguous', 'upload_changed', 'upload_uncertain',
        'my_task', 'my_task_empty', 'selection', 'selection_response'}),
    'kkp_ews_boundary': frozenset({'input', 'browser', 'my_task', 'selection', 'case_open',
                                   'inventory', 'metadata', 'publication', 'upload_preflight', 'upload'}),
    'kkp_ews_outcome': frozenset({'verified', 'blocked', 'error'}),
    'kkp_ews_metadata_shape': frozenset({'labels', 'form_controls', 'invalid_reply', 'metadata_limit', 'case_binding'}),
    'kkp_ews_npwp_state': frozenset({'missing', 'empty', 'malformed', 'invalid_format',
        'legacy_15_digits', 'formatted_16_digits', 'ambiguous', 'verified', 'unavailable'}),
    'kkp_ews_name_state': frozenset({'missing', 'empty', 'malformed', 'invalid_format',
        'ambiguous', 'verified', 'unavailable'}),
    'kkp_ews_period_state': frozenset({'missing', 'empty', 'malformed', 'invalid_format',
        'ambiguous', 'verified', 'unavailable'}),
    'runtime_resource': _RUNTIME_RESOURCE_NAMES,
    'runtime_resource_stage': frozenset({'source_check', 'source_read', 'destination_mkdir',
        'destination_check', 'destination_read', 'destination_write', 'destination_remove',
        'temporary_cleanup'}),
    'runtime_resource_outcome': frozenset({'retry', 'failed'}),
    'panel_failure_stage': frozenset({'tab_eligibility', 'tab_caption', 'tab_click', 'idle_wait',
                                      'panel_binding', 'panel_capture'}),
    'l3b_native_gate': frozenset({'session', 'initial_lifetime', 'scope', 'table_owner', 'initial_marker', 'initial_request',
        'initial_state', 'initial_state_verified', 'size_control', 'size_option', 'size_response',
        'first_control', 'first_response', 'reset_state', 'reset_timeout', 'seed_state_verified',
        'seed_guard', 'seed_structure', 'footer_request', 'page_plan', 'seed_packet', 'footer_packet',
        'catalog_packet', 'clock', 'catalog_projection', 'seed_projection', 'seed_mismatch',
        'footer_mismatch', 'page_budget', 'page_size_probe', 'probe_packet', 'probe_projection',
        'page_guard', 'page_transport', 'page_packet', 'page_projection',
        'eta_exceeded', 'final_snapshot', 'final_lifetime', 'verified'}),
    'job_metadata_context': frozenset({'storage_inventory', 'seal_verification', 'prune_eligibility'}),
    'portal_block_reason': frozenset({'automation_blocked'}),
    'portal_block_point': frozenset({'table_failure', 'panel_failure', 'detail_failure',
                                     'before_dom_fallback', 'inventory_failure', 'route_loss'}),
    'table_first_page_step': frozenset({
        'pilot_label_lookup', 'pilot_label_text', 'first_overlay_wait', 'first_settle_wait'}),
    'table_first_page_outcome': frozenset({'returned', 'raised'}),
    'table_first_lookup_source': frozenset({'pilot_absence', 'owner_query'}),
    'table_cursor_turn_outcome': frozenset({'ready', 'late_state', 'pending_overlay',
        'pending_settle', 'refused', 'budget', 'idle_timeout', 'not_advanced',
        'unavailable'}),
    'table_cursor_snapshot_outcome': frozenset({'ready', 'pending_overlay',
        'pending_settle', 'refused', 'budget', 'idle_timeout', 'unavailable'}),
    'table_existing_rpc_stage': frozenset({
        'pilot_label_lookup', 'previous_lookup', 'previous_limit_lookup',
        'initial_snapshot', 'cursor_init', 'cursor_advance',
        'cursor_poll', 'cursor_snapshot', 'cursor_turn'}),
    'table_existing_rpc_outcome': frozenset({'returned', 'raised'}),
    'table_host_cpu_state': frozenset({'paired', 'unavailable'}),
    'table_rpc_stage': frozenset({'before_previous_lookup',
                                  'before_previous_limit_lookup'}),
    'table_rpc_state': frozenset({'present', 'absent', 'detached',
                                  'unavailable', 'error'}),
    'table_reset_step': frozenset({'size_action', 'pilot_guard', 'first_lookup',
        'first_click', 'first_idle', 'first_navigation',
        'previous_rewind', 'previous_stop_check', 'previous_lookup',
        'previous_state', 'previous_click', 'previous_idle',
        'previous_verify', 'previous_limit_lookup', 'total_pre_read'}),
    'update_check_result': frozenset({'started', 'already_pending', 'deferred_active',
        'invalid_build', 'up_to_date', 'update_available', 'unavailable',
        'notice_deferred'}),
    'update_check_trigger': frozenset({'manual', 'automatic'}),
    'mpn_ownership_reason': frozenset({'navigation', 'frame', 'method',
        'page_route', 'request_url', 'resource_kind'}),
    'mpn_parent_field': frozenset({'accounting_type', 'accounting_detail',
        'currency', 'revenue_code', 'payment_code', 'tax_period', 'transaction_number'}),
    'mpn_parent_secondary_field': frozenset({'none', 'accounting_type',
        'accounting_detail', 'currency', 'revenue_code', 'payment_code',
        'tax_period', 'transaction_number'}),
    'mpn_parent_tertiary_field': frozenset({'none', 'accounting_type',
        'accounting_detail', 'currency', 'revenue_code', 'payment_code',
        'tax_period', 'transaction_number'}),
    'mpn_catalog_route_shape': frozenset({'alternate_reference_get', 'not_observed'}),
    'mpn_catalog_preparation': frozenset({'request_seen', 'not_observed'}),
    'mpn_accounting_type_projection': frozenset({'catalog_label', 'raw_code_fallback',
        'catalog_missing', 'code_not_in_catalog', 'source_code_missing'}),
    'mpn_filter_reason': frozenset({'request_shape', 'date_filter_present',
        'additional_filter', 'cancelled_filter_missing', 'cancelled_filter_modified'}),
    'mpn_clear_state': frozenset({'ambiguous', 'absent', 'present', 'hidden'}),
    'mpn_period_widget_state': frozenset({'ambiguous', 'absent', 'present'}),
    'mpn_mismatch_reference_state': frozenset({'all_reference_missing',
        'some_reference_missing', 'references_observed', 'no_reference_mismatch'}),
    'corporate_l3_table_shape': frozenset({'zero', 'one', 'more_than_two'}),
    'native_paginator_step': frozenset({'reset_probe', 'reset_click', 'reset_marker_wait',
        'reset_overlay_wait', 'advance_probe', 'advance_click', 'advance_marker_wait',
        'advance_overlay_wait', 'other', 'total'}),
    'mpn_catalog_variant_kind': frozenset({'not_observed', 'query_variant', 'path_variant'}),
    'mpn_catalog_period_present': frozenset({'yes', 'no'}),
    'table_page_stage': frozenset({'initial', 'advanced'}),
    'table_initial_stage': frozenset({'size_idle_timeout', 'first_idle_timeout',
        'first_idle_complete', 'size_complete'}),
    'table_loading_scope': frozenset({'target_datatable', 'other_datatable',
        'blockui', 'mixed', 'none', 'unavailable'}),
    'table_loading_first_match': frozenset({'target_datatable', 'other_datatable',
        'blockui', 'none', 'unavailable'}),
    'table_owner_state': frozenset({'held', 'detached', 'unavailable'}),
    'table_request_scope': frozenset({'other_unbound', 'unavailable'}),
    'table_elapsed_stage': frozenset({'before_initial_snapshot', 'before_next_click', 'state_poll', 'before_dom_read', 'finalization'}),
    'table_dom_stage': frozenset({'post_pagination'}),
    'table_state_stage': frozenset({'poll', 'verify'}),
    'table_locator_state': frozenset({'attached', 'not_attached', 'unavailable'}),
    'table_identity_reason': frozenset({'owner_changed', 'table_missing', 'table_ambiguous', 'metadata_changed', 'repeated_state'}),
    'mpn_catalog_state': frozenset({'accepted', 'observed_unbound', 'not_observed'}),
    'mpn_guard_error': frozenset({'timeout', 'other'}),
    'mpn_readiness_state': frozenset({'unobserved', 'missing', 'hidden', 'visible', 'ambiguous'}),
    'mpn_readiness_reason': frozenset({'deadline', 'ambiguous'}),
    'mpn_filter_control': frozenset({'zero_value', 'cancelled', 'debit_credit'}),
    'mpn_filter_step': frozenset({'selection', 'trigger', 'option', 'close'}),
    'mpn_filter_action_state': frozenset({'already_selected', 'selected', 'ready', 'disabled',
        'loading_overlay', 'intercepted', 'outside_viewport', 'hidden', 'probe_timeout',
        'renderer_delay_suspected', 'trial_timeout', 'refused'}),
    'corporate_l3_extra_layout': frozenset({'reviewed_pair_hidden_extra',
        'reviewed_pair_visible_extra', 'reviewed_pair_unproved'}),
    'corporate_l3_extra_owner': frozenset({'reviewed_pair_unproved',
        'no_visible_extra', 'nested_in_reviewed_table', 'reviewed_grid_extra',
        'other_form_owner', 'mixed_owners'}),
    'corporate_observer_stage': frozenset({'build', 'tabs', 'tab', 'panel', 'form',
        'l3', 'l11a', 'l1a', 'l1d', 'l8', 'l7', 'l11c', 'grid', 'induk'}),
    # Bounded, value-free refusal reasons so every corporate observer gate
    # names itself instead of collapsing into one silent fallback. Mirrors the
    # reviewed L3/L11-A reason contracts; never carries tab text or source bytes.
    'corporate_refusal_reason': frozenset({
        'build_unfamiliar', 'tabs_missing', 'tab_unrecognized', 'tab_duplicate',
        'panel_unavailable', 'form_unavailable', 'grid_unavailable',
        'induk_order', 'lifetime_unavailable', 'binding_unavailable',
        'projection_unavailable', 'grid_structure', 'grid_pagination',
        'incomplete_coverage', 'observation_error',
        'l8_digest', 'l8_providers', 'l8_structure', 'l8_grid_structure',
        'l8_metadata', 'l8_component_lifetime', 'l8_history_missing',
        'l8_state_shape', 'l8_not_clear', 'l8_no_root', 'l8_dependent'}),
    'corporate_l7_negative_gate': frozenset({'protocol', 'pins', 'enabled', 'structure_start',
        'environment', 'builds', 'table', 'route', 'enabled_end', 'structure_end', 'lifetime'}),
    'corporate_l7_capture_gate': frozenset({'component', 'component_end', 'history', 'flagged',
        'handle_form', 'handle_grid', 'handle_table', 'handle_tab', 'handle_panel',
        'state_malformed', 'incomplete', 'js_budget', 'js_chain', 'js_enabled', 'js_roles',
        'js_shape', 'js_document', 'js_removed', 'js_depth', 'js_unknown', 'js_visibility',
        'js_identity', 'js_boundary', 'js_initial', 'js_detached', 'js_no_method'} | {
        'js_chain_' + kind + '_' + str(index)
        for kind in ('owner', 'form', 'foreign') for index in range(1, 5)} | {
        'js_chain_prefix_' + family + '_' + str(index)
        for family in ('ui', 'p', 'rsh', 'rshshr', 'other') for index in range(1, 5)}),
    'corporate_l7_history_arm': frozenset({'clear', 'occupied', 'document', 'unsupported'}),
    'corporate_induk_control_gate': frozenset({'base_pins', 'base_structure', 'base_lifetime',
        'base_loaded_providers', 'base_provider_digests', 'base_environment', 'inactive_structure',
        'inactive_lifetime', 'reviewed_tuple', 'dependent_admitted', 'rate_wrapper_count',
        'rate_wrapper_owner', 'rate_wrapper_name', 'rate_wrapper_visibility', 'rate_dropdown_count',
        'rate_dropdown_owner', 'rate_structure_unknown', 'rate_lifetime', 'rate_provider_receipt',
        'rate_admitted', 'fiscal_structure', 'fiscal_lifetime', 'fiscal_admitted',
        'amendment_structure', 'amendment_lifetime', 'amendment_admitted', 'final_lifetime',
        'rate_option_binding', 'amendment_amount_count', 'amendment_amount_owner',
        'amendment_amount_disabled', 'amendment_replacement_absent',
        'amendment_replacement_visible', 'amendment_replacement_unknown',
        'accounting_method_wrapper_count', 'accounting_method_wrapper_owner',
        'accounting_method_wrapper_name', 'accounting_method_wrapper_visibility',
        'accounting_method_option_binding', 'accounting_method_structure_unknown',
        'accounting_method_lifetime', 'accounting_method_admitted'}),
    'l9_pagination_gate': frozenset({'session', 'owner', 'initial_query', 'initial_packet',
        'initial_verified', 'page_plan', 'reset_packet', 'page_packet', 'final_owner',
        'request_inventory', 'cleanup_failed', 'verified'}),
    'corporate_l9_detail_gate': frozenset({'reference_kinds_not_admitted', 'build_pins',
        'duplicate_reference_kind', 'reference_kinds_incomplete', 'component_lifetime',
        'providers', 'provider_digests', 'environment', 'tables'}),
    'corporate_l10c_detail_gate': frozenset({'history_capture_api', 'history_source_controls',
        'history_grid_structure', 'history_lifetime',
        'reference_catalogs', 'build_pins', 'build_digests', 'environment', 'table_metadata',
        'references_or_lifetime'} | {
        'history_bind_' + phase + '_' + reason
        for phase in ('start', 'end')
        for reason in ('lifetime_or_history', 'handle_form', 'handle_grid', 'handle_table',
                       'handle_tab', 'handle_panel', 'unknown')} | {
        'history_bind_' + phase + '_state_' + phase + '_' + reason
        for phase in ('start', 'end')
        for reason in ('eval', 'malformed', 'unavailable', 'incomplete')} | {
        'history_bind_' + phase + '_state_' + phase + '_unavailable_' + why
        for phase in ('start', 'end')
        # Keep in sync with the value-free stop() codes emitted by _L10C_HISTORY
        # in coretax_json_capture.py; the allowlist is hand-enumerated.
        for why in ('budget', 'ancestors', 'target_disconnected', 'owner_chain',
                    # Bare 'controls' is retained only so logs produced before the
                    # per-predicate split stay readable; the JS no longer emits it.
                    'controls', 'controls_years', 'controls_tins', 'controls_radios',
                    'controls_business', 'radio_inputs', 'current_controls', 'enabled')} | {
        # JS clamps the observed count to 20; the ceiling is part of the contract.
        'history_bind_' + phase + '_state_' + phase + '_unavailable_controls_business_' + str(count)
        for phase in ('start', 'end') for count in range(0, 21)}),
    'corporate_l11a_reason': frozenset({'induk_order', 'cit_digest', 'lifetime_start',
        'script_providers', 'main_digest', 'vendor_digest', 'table_count', 'grid_ownership',
        'table_structure', 'paginator', 'stable_table_metadata', 'request_shape', 'grid_offset',
        'grid_request_missing', 'reference_request_missing', 'lifetime_end',
        'visibility_changed', 'observation_error'}),
    'corporate_l3_reason': frozenset({
        'induk_order', 'cit_digest', 'lifetime_start', 'script_providers',
        'main_digest', 'vendor_digest', 'table_count', 'form_shape', 'grid_shape',
        'grid_ownership', 'table_structure', 'paginator', 'stable_table_metadata',
        'request_shape', 'footer_request', 'grid_offset', 'grid_or_footer_missing',
        'reference_request', 'lifetime_end', 'visibility_changed', 'api_first_unverified'}),
    'mpn_capture_stage': frozenset({'session', 'open', 'parent_inventory',
        'parent_detail', 'year_scope', 'final_drain'}),
    'mpn_paginator_kind': frozenset({'list', 'detail'}),
    'mpn_rejected_retention': frozenset({'saved', 'already_saved', 'not_configured', 'identity_unproved', 'storage_failed'}),
    'mpn_inventory_total_mode': frozenset({'fixed-v1', 'frontier-v1'}),
    'mpn_response_action': frozenset({'direct', 'preparation', 'passive'}),
    'mpn_response_index_shape': frozenset({'missing', 'null', 'present'}),
    'mpn_observer_reason': frozenset({
        'request_shape', 'request_handler', 'request_transport', 'response_request',
        'response_status', 'response_content_type', 'response_body',
        'response_shape', 'response_count', 'response_total_invalid',
        'response_offset_exceeds_total', 'response_row_count_mismatch',
        'response_row_shape_invalid', 'response_identity', 'other'}),
    'mpn_grid_wait_state': frozenset({'no_pending_response', 'pending_response'}),
    'mpn_paginator_reason': frozenset({'first_mismatch', 'binding_changed',
        'filter_changed'}),
    'mpn_paginator_field': frozenset({'taxpayer', 'record_id', 'rows',
        'sort_field', 'sort_order', 'language', 'filters', 'other'}),
    'mpn_filter_order': frozenset({'acd', 'adc', 'cad', 'cda', 'dac', 'dca'}),
    'mpn_paginator_filter_shape': frozenset({'none', 'case_sensitive_added',
        'case_sensitive_removed', 'as_string_added', 'as_string_removed',
        'both_added', 'both_removed', 'mixed'}),
    'mpn_ui_stage': frozenset({'navigation', 'owner', 'environment', 'source',
        'dropdowns', 'search', 'scoped_bootstrap', 'period_clear', 'pagination_reset',
        'page_size', 'ready', 'detail_dialog', 'detail_title', 'detail_grid'}),
    'mpn_source_stage': frozenset({'provider', 'pending_budget', 'request_failed',
        'ownership', 'response', 'body', 'body_budget', 'script_digest',
        'catalog_snapshot', 'catalog_late', 'catalog_decode'}),
    'pdf_guard': frozenset({'context', 'route', 'count', 'body', 'authentication', 'replay'}),
    'authorization_budget': frozenset({'within_8k', 'above_8k'}),
    'search_result': frozenset({'matched', 'timeout', 'error', 'cancelled'}),
    'search_observation': frozenset({'complete', 'limited', 'unavailable'}),
    'search_table': frozenset({'missing', 'hidden', 'empty', 'rows_present', 'unavailable'}),
    'panel_state': frozenset({'missing', 'hidden', 'outside_view', 'visible', 'ambiguous', 'unavailable'}),
    'tab_state': frozenset({'selected', 'unselected', 'unknown'}),
    'probe_failure': frozenset({'evaluation_error'}),
    'control_kind': frozenset({'anchor', 'button', 'input', 'other', 'none'}),
    'pdf_source_reason': frozenset({'document_changed', 'script_unobserved', 'script_ambiguous',
                                    'probe_unavailable', 'pins_unavailable', 'digest_mismatch'}),
    'pdf_discovery_source': frozenset({'financial_statement', 'dom'}),
    'binding_state': frozenset({'bound', 'unbound', 'ambiguous', 'no_control'}),
    'catalog_stage': frozenset({'planning', 'readiness', 'recheck', 'reconciliation', 'restoration', 'after_inventory'}),
    'catalog_reason': frozenset({'available', 'catalog_missing', 'catalog_type',
        'catalog_language', 'catalog_checksum', 'catalog_details', 'catalog_expiry_invalid',
        'catalog_expired_or_unbound', 'catalog_serialization', 'catalog_row', 'catalog_code',
        'catalog_label', 'catalog_duplicate', 'cached_facts', 'scope_unsupported', 'origin_blocked',
        'enumeration_unavailable', 'enumeration_error', 'database_missing', 'store_missing',
        'record_missing', 'record_identity', 'open_blocked', 'open_error', 'upgrade_refused',
        'version_changed', 'read_error', 'projection_error', 'read_timeout', 'evaluation_error'}),
    'source_requested': frozenset({'dom', 'json-first', 'json-only'}),
    'source_used': frozenset({'dom', 'json', 'none'}),
    'source_reason': frozenset({'dom_requested', 'native_verified', 'capture_incomplete',
        'adapter_ineligible', 'coverage_incomplete', 'projection_incomplete',
        'forms_unavailable', 'unsupported_tax', 'checkpoint_reuse'}),
    'pph21_observer_gate': frozenset({'unsupported_tax', 'build_digest', 'tab_set', 'environment',
        'tab_disabled', 'tab_caption', 'panel', 'form_root', 'fields', 'grid_structure',
        'table_shape', 'total', 'reference', 'reference_bindings', 'evaluation_error',
        'budget', 'locale', 'timezone', 'stale_document'}),
    'pph21_form': frozenset({'induk', 'l1a', 'l1b', 'l2', 'l3', 'branch_summary', 'unknown'}),
    'pph21_field_refusal': frozenset({'status_owner', 'status_label_ambiguous', 'status_caption',
                                     'status_duplicate', 'unnamed_control', 'branch_navigation', 'branch_filter', 'unknown'}),
    'pph21_field_location': frozenset({'panel', 'table', 'paginator'}),
    'pph21_control_kind': frozenset({'input', 'textarea', 'select', 'dropdown', 'checkbox', 'radio', 'calendar', 'other'}),
    'pph21_eval_stage': frozenset({'initial', 'build', 'reference_order', 'tabs', 'environment', 'tab', 'panel',
        'branch_table', 'fields', 'branch_request', 'form_root', 'induk_tables', 'primary_request',
        'grid_structure', 'grid_navigation', 'grid_metadata', 'grid_requests', 'reference_bindings'}),
    'pph21_eval_kind': frozenset({'timeout', 'browser', 'other'}),
    'ppn_calendar_gate': frozenset({'clock_or_year_missing', 'clock_out_of_range',
        'threshold_crossed', 'facility_null_write', 'stored_choice_other', 'build_unreviewed'}),
    'masa_observer_gate': frozenset({'unsupported_tax', 'build_digest', 'tab_set', 'tab_disabled',
        'panel', 'form_root', 'fields', 'grid_structure', 'table_shape', 'total', 'reference',
        'catalog', 'request_binding', 'evaluation_error',
        'budget', 'locale', 'timezone', 'stale_document'}),
    'masa_direct_gate': frozenset({'session', 'endpoint_role', 'family_opt_in', 'record_identity',
        'binding', 'document', 'route_policy', 'owner', 'guard', 'locale', 'timezone',
        'initial_request', 'initial_query', 'initial_packet', 'initial_payload', 'marker_total',
        'page_plan', 'page_size_probe', 'page_guard', 'page_transport', 'page_auth',
        'page_packet', 'page_payload',
        'final_guard', 'request_inventory', 'recovery_ownership',
        'budget', 'stale_document', 'driver_error', 'verified'}),
    'masa_direct_role': frozenset({'ppn', 'unifikasi', 'pph21', 'unresolved'}),
    'masa_direct_quarantine_reason': frozenset({'seed_failed'}),
    'masa_seed_reacquire': frozenset({'reacquired', 'no_fresh_seed', 'already_attempted', 'invalid'}),
    'failed_endpoint_role': frozenset({'unifikasi_primary', 'unifikasi_list_i_bpu',
        'unifikasi_list_i_bpnr', 'unifikasi_list_ii_sp', 'unifikasi_list_ii_cy',
        'unifikasi_attachment_i', 'masa_reference', 'other', 'ppn_primary',
        'ppn_la1', 'ppn_la2', 'ppn_lb1', 'ppn_lb2', 'ppn_lb3', 'ppn_lc', 'ppn_lc_footer'}),
    'build_source': frozenset({'main', 'article', 'ppn_chunk', 'unifikasi_chunk',
                               'corporate', 'vendor', 'pdf_guard', 'overlay'}),
    'refresh_asset': frozenset({'cit', 'main', 'vendor', 'l1', 'l2', 'l3', 'other', 'overlay'}),
    'refresh_asset_state': frozenset({'alive', 'missing', 'fallback_html', 'too_large',
        'measurement_unavailable', 'loaded_probe_error', 'loaded_mismatch', 'loaded_unavailable',
        'overlay_write_failed', 'overlay_verify_failed'}),
    'informational_endpoint': frozenset({'getinfotin', 'other'}),
    'informational_status': frozenset({'http_400'}),
    'tax_kind': frozenset({'ppn', 'pph21', 'unifikasi', 'corporate', 'other'}),
    'kkp_refusal_reason': frozenset({
        'account', 'input', 'period', 'route', 'taxes', 'case_binding', 'frame', 'frame_changed',
        'open_button_ambiguous', 'open_button_grid_missing', 'open_button_missing',
        'open_button_signature', 'open_button_unavailable', 'open_button_click_timeout',
        'route_changed', 'taxpayer', 'cancel', 'catalog', 'period_option', 'dropdown_close', 'selected_label',
        'dropdown_option_missing', 'dropdown_option_ambiguous', 'dropdown_option_click_timeout',
        'dropdown_option_click_failed', 'dropdown_option_detached', 'choices', 'catalog_stale',
        'grid', 'grid_incomplete', 'grid_changed', 'grid_next_unsettled', 'inventory_changed', 'form_changed', 'result',
        'selection', 'consent', 'grid_period', 'grid_process', 'duplicate', 'grid_limit',
        'api_unavailable', 'api_token', 'api_rejected', 'api_shape', 'create_rejected',
        'case_process', 'case_taxpayer', 'retry_unverified', 'delete_scope', 'delete_empty', 'delete_rejected',
        'delete_case_closed', 'delete_ews_approved', 'delete_context_missing', 'delete_unacknowledged',
        'delete_grid_unavailable'}),
    'audit_program_refusal_reason': frozenset({
        'envelope', 'identifier', 'form', 'action', 'flags', 'data', 'profile',
        'collection', 'row', 'case', 'case_binding', 'binding', 'view', 'view_shape',
        'routing', 'routing_shape', 'route_changed', 'frame', 'frame_changed',
        'frame_binding', 'view_binding', 'sub_process_binding', 'step_binding',
        'component_binding', 'already_dispatched', 'period', 'papers', 'position',
        'mapping', 'text', 'input', 'receipt', 'reference', 'catalog', 'consent',
        'stale', 'catalog_drift', 'overlay', 'duplicate', 'lampiran',
        'upload_file', 'upload_type',
        'upload_size', 'upload_changed', 'upload_request', 'upload_duplicate'}),
    'audit_program_catalog_source': frozenset({'bundled', 'local'}),
    'audit_program_catalog_section': frozenset({
        'working_papers', 'return_sheet_types', 'methods', 'techniques',
        'document_versions', 'audit_purposes',
    }),
    'audit_program_catalog_read_reason': frozenset({
        'oversized', 'schema', 'missing', 'unreadable', 'invalid_json', 'invalid_entries',
    }),
    'audit_program_api_outcome': frozenset({'ok', 'rejected', 'http_error', 'malformed',
                                             'token', 'token_expired', 'origin', 'timeout',
                                             'transport', 'too_large', 'response', 'uncertain'}),
    'audit_program_upload_malformed_reason': frozenset({
        'result', 'response', 'is_successful', 'error_code', 'error_type',
        'payload', 'document_type', 'document_type_configuration',
        'business_process', 'document_status', 'document_classification',
        'document_originality', 'language', 'version', 'case_binding',
        'aggregate_identifier', 'document_number', 'file_name',
    }),
    'audit_program_load_step': frozenset({'navigation', 'frame', 'view', 'routing', 'save', 'readback'}),
    'kkp_api_route': frozenset({'case', 'context', 'list', 'create', 'delete', 'reference', 'period'}),
    'kkp_api_outcome': frozenset({'ok', 'rejected', 'http_error', 'malformed', 'token', 'token_expired',
                                  'origin', 'timeout', 'transport', 'too_large'}),
    'kkp_api_owner_id': frozenset({'preserved', 'replaced'}),
    'kkp_profile_step': frozenset({'guard_before', 'guard_after', 'json_decode', 'list_parse', 'fingerprint'}),
    'kkp_rpc_mode': frozenset({'legacy', 'combined_read', 'combined_write'}),
    'kkp_action': frozenset({'update', 'read', 'write', 'delete'}),
    'kkp_tree_state': frozenset({'observed', 'unavailable'}),
    'kkp_cleanup_state': frozenset({'remaining', 'unavailable', 'clear_observed'}),
    'kkp_visibility_start': frozenset({'visible', 'hidden'}),
    'kkp_visibility_end': frozenset({'visible', 'hidden'}),
    'kkp_resource_state': frozenset({'matched', 'missing', 'ambiguous', 'incomplete', 'unavailable'}),
    'kkp_catalog_source': frozenset({'bundled', 'local'}),
    'kkp_catalog_read_reason': frozenset({
        'oversized', 'schema', 'missing', 'unreadable', 'invalid_json', 'invalid_entries',
    }),
    'kkp_route_kind': frozenset({'case', 'home', 'search', 'coretax_other', 'satu', 'other'}),
    'kkp_inventory_stage': frozenset({'before_preview', 'preview_verification', 'preview_refresh',
                                      'verification_retry', 'verification', 'verification_refresh',
                                      'before_create', 'result_verification', 'result_transient', 'delete_verification'}),
    'kkp_grid_state': frozenset({'loading', 'read_timeout', 'page_position', 'page_bounds',
                                 'body_count', 'body_shape', 'unsettled', 'table_hidden'}),
    'kkp_grid_scan_path': frozenset({'single_page', 'forward_twice', 'forward_reverse'}),
    'kkp_pagination_recovery': frozenset({'already_advanced', 'retry_next', 'verifier_reload',
                                          'primary_reload'}),
    'kkp_load_step': frozenset({'navigation', 'frame', 'open_button', 'delete_grid', 'network_idle'}),
    'kkp_row_timing_step': frozenset({'audit_to_click', 'click_to_verified'}),
    'faktur_step': frozenset({'search', 'summary', 'detail'}),
    'faktur_search_phase': frozenset({'filters', 'request', 'response'}),
    'faktur_header_reason': frozenset({'accepted', 'caption', 'tag', 'hidden', 'span', 'markup'}),
    'faktur_action_markup': frozenset({'plain', 'placeholder', 'hidden', 'link_count',
                                       'link_attributes', 'link_target', 'markup', 'link_caption'}),
    'faktur_result_role': frozenset({'seller', 'buyer', 'unknown'}),
    'faktur_result_caption': frozenset({'identity', 'blank', 'empty_exact', 'empty_variant', 'other_periods',
        'data_not_found', 'not_found', 'no_data', 'no_invoice', 'empty_word',
        'seller', 'buyer', 'detail', 'other'}),
    'faktur_csv_first_separator': frozenset({'none', 'multiple', 'comma', 'semicolon', 'tab', 'pipe'}),
    'faktur_csv_second_separator': frozenset({'none', 'multiple', 'comma', 'semicolon', 'tab', 'pipe'}),
    'faktur_boundary': frozenset({'browser_launch', 'login_page', 'login_wait', 'portal_menu', 'module_menu',
        'module_ready', 'session_read', 'session_restore', 'session_check', 'capture', 'browser_close', 'publish',
        'workbook', 'pub_copy', 'pub_finalize', 'pub_replace', 'pub_cleanup'}),
    'cli_browser_mode': frozenset({'owned', 'reused'}),
    'cli_auth_mode': frozenset({'existing_session', 'manual'}),
    'cli_navigation_attempt': frozenset({'initial', 'after_signin'}),
    'cli_post_signin_action': frozenset({'already_search', 'navigate', 'redirect_collision'}),
    'cli_search_route': frozenset({'expected_search', 'other_search_locale', 'other_coretax_route', 'other_origin'}),
    'phase': frozenset({'cli_driver_startup', 'cli_browser_startup', 'cli_page_startup',
                       'cli_navigation', 'cli_search_probe', 'cli_authentication', 'cli_search_readiness',
                       'startup', 'runtime', 'authentication', 'inventory', 'details', 'mpn', 'faktur',
                       'detail', 'table', 'pdf', 'export', 'verify', 'publish', 'rollback', 'cli',
                       'return_detail', 'list_restore', 'list_restore_navigation', 'list_restore_response',
                       'list_restore_history_navigation', 'list_restore_history_response',
                       'list_restore_page_size', 'list_restore_pagination', 'open_detail', 'json_observe', 'json_project',
                       'panel_ready', 'accordion_expand', 'panel_extract', 'kkp_confirmation',
                       'kkp_existing_inventory', 'kkp_pre_row_inventory',
                       'kkp_pre_dispatch_inventory', 'kkp_post_dispatch_inventory',
                       'kkp_verifier_navigation', 'kkp_verifier_snapshot'}),
    'stage': frozenset({'setup', 'authentication', 'inventory', 'details', 'mpn', 'faktur', 'kkp_ews',
                       'kkp_ews_upload', 'export',
                       'publish', 'finished', 'login_check', 'selection', 'overwrite', 'upload', 'kkp',
                       'audit_program'}),
    'operation': frozenset({'export', 'faktur', 'login_check', 'offline', 'resume', 'kkp',
                             'kkp_ews', 'kkp_ews_upload', 'audit_program', 'my_cases'}),
    'my_cases_selection': frozenset({'audit_program', 'kkp', 'list'}),
    'my_cases_partial_reason': frozenset({'duplicate_row', 'total_changed',
                                          'total_mismatch', 'page_limit',
                                          'years_incomplete'}),
    'status': frozenset({'COMPLETE', 'PARTIAL', 'CANCELLED', 'BLOCKED', 'ERROR',
                        'LOGIN_OK', 'LOGIN_UNVERIFIED', 'LOGIN_MANUAL', 'LOGIN_BLOCKED', 'LOGIN_ERROR'}),
    'kind': frozenset({'selection', 'overwrite', 'upload', 'start', 'stop', 'kkp',
                       'audit_program', 'audit_program_save', 'audit_program_upload'}),
    'browser': frozenset({'msedge', 'chrome'}),
    'expected_origin': frozenset({'coretax', 'satu', 'other'}),
    'observed_origin': frozenset({'coretax', 'satu', 'other'}),
    'target_origin': frozenset({'coretax', 'satu', 'other'}),
    'method': frozenset({'GET', 'HEAD', 'POST', 'OTHER'}),
    'resource_type': frozenset({'document', 'xhr', 'fetch', 'other'}),
    'request_kind': frozenset({'code_exchange', 'other'}),
    'exchange_failure': frozenset({'fetch_exception', 'http_rejected', 'redirect_rejected',
        'response_url_changed', 'callback_changed', 'fulfill_exception'}),
    'transport_failure': frozenset({'timeout', 'tls', 'dns', 'proxy', 'connection', 'context_closed',
                                    'navigation_aborted', 'navigation_interrupted', 'unknown'}),
    'reason': frozenset({'waiting_redirect', 'waiting_form', 'login_form_ready',
        'existing_session', 'existing_home', 'origin_blocked', 'origin_mismatch',
        'challenge', 'unsafe_form', 'form_changed', 'readiness_timeout',
        'credential_missing', 'account_mismatch', 'verified', 'verification_timeout',
        'check_error', 'cancelled', 'cross_origin_write', 'origin_not_allowed',
        'code_exchange_allowed', 'code_exchange_failed', 'home_detected', 'search_opened',
        'active', 'unknown', 'global_recovery', 'deadline', 'seal_or_recovery',
        'no_terminal', 'wrong_status', 'recovery', 'changed', 'error',
         'headless_relaunch_failed', 'coretax_authorize_http_500',
        'disabled', 'removed', 'no_candidates',
        'no_eligible_candidates', 'verification_failed', 'ineligible',
        'run_not_object', 'run_mismatch', 'recovery_present',
        'downloads_mismatch', 'no_published_files', 'target_escape',
        'missing_resume', 'run_metadata_too_large', 'run_metadata_malformed',
        'run_metadata_budget', 'run_json_too_large',
        'active_resume', 'resume_custody_release', 'resume_scan_refused',
        'storage_folder_unavailable', 'consolidation_inventory_failed',
        'mpn_coverage_failed', 'faktur_coverage_failed'}),
}
COUNTERS = frozenset({
    'mpn_catalog_type_count', 'mpn_catalog_known_count', 'mpn_catalog_unknown_count',
    'ownership_repaired_count',
    'l3b_native_offset', 'l9_pagination_offset',
    'masa_direct_attempted_endpoints', 'masa_direct_completed_endpoints', 'masa_direct_pages',
    'masa_direct_quarantined_endpoints', 'masa_direct_reacquire_attempted_endpoints',
    'masa_direct_reacquired_endpoints', 'masa_direct_total',
    'kkp_grid_expected_first', 'kkp_grid_first', 'kkp_grid_last', 'kkp_grid_total', 'kkp_grid_rows',
    'kkp_grid_pages', 'kkp_grid_read_timeouts', 'kkp_api_status',
    'audit_program_api_status', 'audit_program_catalog_skipped',
    'my_cases_total', 'my_cases_admitted', 'my_cases_rows', 'my_cases_pages',
    'faktur_header_rows', 'faktur_header_count', 'faktur_header_index', 'faktur_header_colspan',
    'faktur_header_rowspan', 'faktur_header_descendants', 'faktur_header_attributes',
    'faktur_result_month', 'faktur_result_cells', 'faktur_result_cell', 'faktur_result_colspan',
    'faktur_result_rowspan', 'faktur_result_summary_self', 'faktur_result_detail_self',
    'faktur_result_summary_nested', 'faktur_result_detail_nested', 'faktur_result_token_controls',
    'faktur_result_title_controls', 'faktur_result_links', 'faktur_result_buttons',
    'count', 'selected', 'removed', 'rejected', 'eligible', 'pending', 'unsupported', 'period_unparsed', 'output_gone', 'no_seal',
    'processed', 'total', 'verified', 'scanned', 'percent', 'blocked_requests', 'ordinal', 'form_ordinal', 'table_ordinal', 'body_rows', 'pages', 'page_rows', 'page_size_cap', 'grids', 'forms', 'panel_matches', 'document_panel_matches', 'tab_views', 'attachment_tables', 'candidate_controls', 'table_request_observed',
    'table_request_finished', 'table_request_failed', 'table_request_pending',
    'table_first_page_finished_requests',
    'search_requests', 'search_responses', 'search_failed', 'search_http_1xx', 'search_http_2xx',
    'search_http_3xx', 'search_http_4xx', 'search_http_5xx', 'search_http_401', 'search_http_403', 'search_http_429'})
ERROR_TYPES = frozenset({'ValueError', 'TypeError', 'RuntimeError', 'OSError', 'PermissionError',
    'FileNotFoundError', 'FileExistsError', 'CacheDirectoryOwnerError', 'CacheSharingError', 'TimeoutError', 'TaxpayerSearchTimeout', 'CoretaxLanguageMismatch', 'TimeoutExpired', 'CalledProcessError',
    'KeyError', 'IndexError', 'AssertionError', 'UnicodeError', 'UnicodeDecodeError',
    'JSONDecodeError', 'AuthBlocked', 'SetupCancelled', 'CaptureCancelled', 'PortalAccessBlocked',
    'KeyboardInterrupt', 'SystemExit', 'JsonSafetyError', 'MpnSafetyError', 'MpnUnsupported',
    '_RecoveryRequired', 'ConsentTimeout', 'FakturBrowserFailure', 'FakturRefused', 'FakturIncomplete',
    'FakturTransferInterrupted', 'KkpRefused', 'EwsRefused', 'RunJsonTooLarge',
    'AuditProgramRefused', 'AuditProgramWriteNotSent', 'AuditCatalogError',
    'ScopeCoverageError', 'FakturReceiptError', 'ConsolidationGateError'})
MODULES = frozenset({'coretax', 'coretax_browser', 'coretax_mpn', 'coretax_mpn_browser', 'coretax_mpn_export', 'coretax_mpn_ui', 'coretax_mpn_period_probe', 'coretax_attachments', 'coretax_financial_post', 'coretax_pdf',
    'coretax_exporter', 'coretax_json', 'coretax_json_capture', 'coretax_corporate',
    'spt_qt', *('spt_desktop.' + name for name in (
        'qt_app', 'qt_workspace', 'qt_interactions', 'qt_kkp', 'qt_audit_program',
        'qt_settings', 'qt_merge_sedotan', 'controller', 'worker', 'auth', 'runtime',
        'runtime_ownership', 'events', 'interaction', 'output', 'output_windows', 'paths',
        'credentials', 'ui_state', 'faktur',
        'kkp_browser', 'kkp_plan', 'kkp_catalog', 'kkp_api', 'kkp_ews', 'kkp_monitor',
        'audit_program_api', 'audit_program_browser', 'audit_program_payload', 'audit_program',
        'audit_program_load', 'audit_program_catalog'))})
FUNCTIONS = frozenset({'main', '_main', 'run_job', 'run_login_check', 'prepare', '_run',
    'start', '_start_worker', 'poll', '_poll', '_finish', '_drain', '_enqueue',
    'read_events', 'drain_errors', 'respond', 'read_request', 'check', 'save', 'remove',
    'ensure_runtime', '_probe_python', '_resources', '_uv', 'worker_source',
    '_resource_access', '_resource_is_file', '_sync_resource', '_atomic_resource_write',
    'normalize_process_owner', 'normalize_default_owner', 'normalize_cache_ownership',
    'normalize_entry', 'open_cache', 'owner_kind', 'token_info',
    'authenticate_owned', 'try_saved_login', 'check_saved_credentials', '_bind_login_fields',
    'run_kkp', 'parse_input',
    'run_api_batch', 'execute_api_batch', 'create_and_verify', 'run_api_deletion', '_verify_deletion',
    'read_api_catalog', 'plan_rows',
    'build_catalog', 'parse_reference', 'parse_case', 'parse_rows', 'resolve_period_codes', '_cross_year_period_labels', 'preview_rows',
    'open_faktur', 'authenticate_faktur', 'capture_faktur', 'faktur_browser_step', '_search', '_result', '_download',
    '_transfer', '_bind_filename',
    'collect_inventory', 'collect_details', 'capture_detail', 'capture_panel', 'capture_table',
    '_wait_tab_panel', '_record_panel_timeout', '_find_taxpayer_row',
    '_source_request', '_source_request_failed', '_source_finished', '_catalog',
    'download_financial_attachments', '_read_pdf', '_verify_page', '_financial_url',
    '__enter__', '_route', '_capture',
    'save_output', 'verify_outputs', '_publish_output', '_check_output_scope',
    'validate_export_run', 'export_workbook', 'export_split_workbooks',
    'publish_workbooks', '_replace_selected', '_rollback', '_fingerprint', '_inspect',
    'pdf_custody', '_verify_stream', 'locked_file', 'move_no_replace', 'remove_zone_identifier',
    'run_kkp_ews', 'collect_ews', '_retry_transient_lock', 'open_ews_case', 'inventory', 'case_scope',
    'plan_ews_downloads', 'plan_ews_uploads', 'run_kkp_ews_upload', 'upload',
    '_verify_macro_workbook', '_verify_macro_workbook_bytes', '_write_monitor', 'write_monitor',
    'read_monitor', 'kkp_ews_output', 'kkp_ews_scope',
    'view', 'routing_binding', 'read_reference', 'build_save_payload', 'validate_loaded_profile',
    'evaluate_read', 'evaluate_write', 'run_audit_program_load', 'draft_from_view_payload',
    'catalog_entries', 'parse_reference', 'load_catalog', 'save_catalog', 'load_bundled_catalog',
    'stage_catalog', 'commit_staged_catalog', 'discard_staged_catalog', '_staged_path',
    '_discard_path', '_read_complete_catalog', '_write_atomic', '_publish_audit_catalog',
    'reconcile_draft_catalog', '_read_catalog', '_validate', '_live', '_caption',
    '_valid_label', '_read_live_catalog', '_read_live_draft', '_messages',
    'include', 'self_test'})
_RUN_PROBE_LABEL_EVENTS = frozenset({
    'session.started', 'operation.started', 'operation.finished', 'session.closed'})
_active = None
_job = ContextVar('diagnostic_job_ref', default=None)
_detail = ContextVar('diagnostic_detail_fields', default=None)


def job_reference(value):
    if type(value) is str and 0 < len(value) <= 64:
        return hashlib.sha256(b'spt-diagnostic-job:' + value.encode('utf-8')).hexdigest()
    return None


def _error_summary(error):
    name = type(error).__name__
    result = {'type': name if name in ERROR_TYPES else 'Error', 'frames': []}
    # Never inspect source text, locals, args, message or exception chains.
    tb = error.__traceback__
    for _ in range(64):
        if tb is None:
            break
        frame = tb.tb_frame
        module = frame.f_globals.get('__name__')
        if type(module) is str and module in MODULES:
            name = frame.f_code.co_name
            result['frames'].append({'file': module.replace('.', '/') + '.py',
                'function': name if name in FUNCTIONS else '<other>', 'line': tb.tb_lineno})
            if len(result['frames']) > 8:
                result['frames'].pop(0)
        tb = tb.tb_next
    for name in ('errno', 'winerror'):
        value = getattr(error, name, None)
        if type(value) is int and 0 <= value <= 65535:
            result[name] = value
    return result


def _bounded_int_fields(fields, result, names, limit):
    """Copy each non-negative integer field at or below ``limit`` unchanged."""
    for name in names:
        value = fields.get(name)
        if type(value) is int and 0 <= value <= limit:
            result[name] = value


def _safe_fields(fields):
    # Pilih field aman dari allowlist; jangan ubah objek/pesan bebas menjadi teks
    # karena nilainya dapat memuat identitas pajak atau rahasia autentikasi.
    result = {}
    for name, allowed in ENUMS.items():
        value = fields.get(name)
        if type(value) is str and value in allowed:
            result[name] = value
    _bounded_int_fields(fields, result, COUNTERS, 10_000_000)
    _bounded_int_fields(fields, result,
                        ('mpn_request_first', 'mpn_request_rows', 'mpn_response_total',
                         'mpn_expected_rows', 'mpn_actual_rows'), 999_999_999)
    filter_mask = fields.get('mpn_filter_default_mask')
    if type(filter_mask) is int and 0 <= filter_mask <= 63:
        result['mpn_filter_default_mask'] = filter_mask
    catalog_mask = fields.get('mpn_catalog_type_mask')
    if type(catalog_mask) is int and 0 <= catalog_mask <= 15:
        result['mpn_catalog_type_mask'] = catalog_mask
    _bounded_int_fields(fields, result,
                        ('kkp_ram_total_bytes', 'kkp_ram_free_bytes', 'kkp_commit_limit_bytes',
                         'kkp_commit_available_bytes', 'kkp_chromium_working_set_bytes',
                         'kkp_chromium_private_bytes'), 1 << 50)
    _bounded_int_fields(fields, result,
                        ('kkp_owned_processes', 'kkp_chromium_processes', 'kkp_observed_remaining',
                         'kkp_identity_unknown'), 256)
    for name, limit in (('kkp_cpu_percent', 100), ('kkp_page_reads_sec', 10_000_000),
                        ('kkp_pages_input_sec', 10_000_000)):
        value = fields.get(name)
        if type(value) in (int, float) and 0 <= value <= limit:
            result[name] = round(value, 2)
    attempt = fields.get('runtime_resource_attempt')
    if type(attempt) is int and 1 <= attempt <= 5:
        result['runtime_resource_attempt'] = attempt
    # Per-table passive RPC dispatch/timing pair index, not a source row ID.
    rpc_sequence = fields.get('table_rpc_sequence')
    if type(rpc_sequence) is int and 1 <= rpc_sequence <= 48:
        result['table_rpc_sequence'] = rpc_sequence
    # Bounded aggregate disk estimate; never emit the candidate IDs or paths.
    estimate = fields.get('estimated_bytes')
    if type(estimate) is int and 0 <= estimate <= 1 << 50:
        result['estimated_bytes'] = estimate
    mismatch_count = fields.get('mpn_parent_mismatch_count')
    if type(mismatch_count) is int and 1 <= mismatch_count <= 7:
        result['mpn_parent_mismatch_count'] = mismatch_count
    # Comma-joined corporate sheet names, drawn only from the fixed FORMS enum.
    missing_forms = fields.get('corporate_missing_forms')
    if type(missing_forms) is str:
        tokens = [token for token in missing_forms.split(',') if token]
        if (len(tokens) <= len(_CORPORATE_FORM_NAMES)
                and len(set(tokens)) == len(tokens)
                and all(token in _CORPORATE_FORM_NAMES for token in tokens)):
            result['corporate_missing_forms'] = ','.join(tokens)
    # Comma-joined captured ``Data`` key names only; never a field value.
    for name in ('audit_program_data_added_keys', 'audit_program_data_removed_keys'):
        joined = fields.get(name)
        if type(joined) is not str:
            continue
        tokens = [token for token in joined.split(',') if token]
        if (tokens and len(tokens) <= 64 and len(set(tokens)) == len(tokens)
                and all(token.isalnum() and len(token) <= 120 for token in tokens)):
            result[name] = ','.join(tokens)
    readiness_budget = fields.get('mpn_readiness_budget_ms')
    if type(readiness_budget) in (int, float) and 0 <= readiness_budget <= 5000:
        result['mpn_readiness_budget_ms'] = round(readiness_budget, 2)
    for name in ('exit_code',):
        value = fields.get(name)
        if type(value) is int and -(2 ** 31) <= value < 2 ** 32:
            result[name] = value
    for name in ('table_click_ms', 'table_poll_ms', 'table_idle_ms', 'table_verify_ms', 'table_dom_ms',
                 'table_advance_renderer_ms', 'table_dom_renderer_ms',
                 'table_rpc_renderer_ms', 'table_rpc_residual_ms',
                 'table_rpc_thread_cpu_ms', 'table_rpc_direct_child_cpu_ms',
                 'table_rpc_nested_child_cpu_ms', 'table_first_page_last_finish_ms',
                 'kkp_guard_route_ms', 'kkp_guard_frame_ms', 'kkp_guard_rpc_ms',
                 'kkp_guard_renderer_ms', 'kkp_guard_residual_ms',
                 'kkp_eval_ms', 'kkp_script_ms', 'kkp_fetch_headers_ms',
                 'kkp_fetch_body_ms', 'kkp_fetch_ms', 'kkp_eval_residual_ms',
                 'kkp_resource_duration_ms', 'kkp_resource_ttfb_ms', 'kkp_resource_body_ms',
                 'kkp_body_await_residual_ms', 'kkp_renderer_gap_ms',
                 'mpn_filter_renderer_ms', 'mpn_filter_residual_ms'):
        value = fields.get(name)
        if type(value) in (int, float) and 0 <= value <= 604_800_000:
            result[name] = round(value, 2)
    status = fields.get('cli_http_status')
    if type(status) is int and 100 <= status <= 599:
        result['cli_http_status'] = status
    value = fields.get('duration_ms')
    if type(value) in (int, float) and 0 <= value <= 604_800_000:
        result['duration_ms'] = round(value, 2)
    _bounded_int_fields(fields, result,
                        ('kkp_response_chars', 'kkp_resource_encoded_bytes',
                         'kkp_resource_decoded_bytes'), 1 << 30)
    for name in ('cli_search_control_visible', 'headless',
                 'accepted', 'submitted', 'cached', 'panel_controlled', 'href_present',
                 'handler_present', 'kkp_focus_start', 'kkp_focus_end', 'kkp_renderer_stall',
                 'kkp_ews_unblock', 'my_cases_years_incomplete'):
        if type(fields.get(name)) is bool:
            result[name] = fields[name]
    return result


def _kkp_dropdown_fields(fields):
    control = fields.get('kkp_dropdown')
    if type(control) is not str or control not in _KKP_DROPDOWN_LABELS:
        return {}
    allowed = _KKP_DROPDOWN_LABELS[control]

    def caption(value):
        if type(value) is not str:
            return '<unreviewed>'
        if value in allowed:
            return value
        if (control == 'TaxReturnType' and len(value) <= 100
                and all(char.isascii() and char.isprintable() or char == '\u00a0' for char in value)
                and ' '.join(value.split()) == 'SPT Masa PPh Pasal 21/26'):
            return value
        return '<unreviewed>'

    result = {'kkp_dropdown': control, 'kkp_requested_label': caption(fields.get('kkp_requested_label'))}
    if fields.get('kkp_displayed_label') is not None:
        result['kkp_displayed_label'] = caption(fields['kkp_displayed_label'])
    options = fields.get('kkp_visible_options')
    if type(options) is list:
        result['kkp_visible_options'] = [caption(item) for item in options[:20]]
    return result


KKP_GRID_COLUMNS = ('action', 'process', 'owner', 'tax', 'period', 'worksheet', 'tax_object')


def _kkp_inventory_fields(fields):
    result = {}
    for name in ('kkp_expected_rows', 'kkp_observed_rows', 'kkp_missing_rows', 'kkp_extra_rows',
                 'kkp_identifier_only_rows'):
        value = fields.get(name)
        if type(value) is int and 0 <= value <= 500:
            result[name] = value
    columns = fields.get('kkp_different_columns')
    if type(columns) is str and len(columns) <= len(','.join(KKP_GRID_COLUMNS)):
        names = columns.split(',') if columns else []
        if names == [name for name in KKP_GRID_COLUMNS if name in names]:
            result['kkp_different_columns'] = columns
    return result


class DiagnosticLog:
    """One bounded queue and one file-owning daemon thread per process session."""

    def __init__(self, root, role, *, job_id=None, level='INFO', max_bytes=1048576,
                 backup_count=3, max_files=32, retention_days=7, queue_size=256):
        from .build_info import diagnostic_fields
        self._build = diagnostic_fields()
        self.session_id = uuid.uuid4().hex
        self.role = role
        # Immutable, worker-owned run provenance: label the run even when both
        # optional probes are skipped by their remaining-budget guards.
        # Never trust an event caller to supply or override this boolean.
        self._dom_rpc_probe_enabled = (
            role == 'worker' and os.environ.get('SPT_DIAG_DOM_RPC_PROBE') == '1')
        self._host_cpu_enabled = (
            role == 'worker' and os.environ.get('SPT_DIAG_HOST_CPU') == '1')
        self._list_restore_history_enabled = (
            role in ('worker', 'cli') and os.environ.get('SPT_LIST_RESTORE_HISTORY') == '1')
        # Capture GUI startup separately from the worker-owned run flag.
        # Never record the raw environment value, only exact opt-in equality.
        self._gui_host_cpu_at_start = (
            role == 'gui' and os.environ.get('SPT_DIAG_HOST_CPU') == '1')
        self.level = level if type(level) is str and level in LEVELS else 'INFO'
        self.job_ref = job_reference(job_id)
        self.dropped = 0
        self._closed = False
        self._failed = False
        self._started = time.monotonic()
        self._sequence = 0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._queue = queue.Queue(maxsize=queue_size if type(queue_size) is int and 1 <= queue_size <= 8192 else 256)
        root = Path(root)
        valid = (root.is_absolute() and '..' not in root.parts and type(role) is str
                 and role in ('gui', 'worker', 'cli') and self.level != 'OFF'
                 and type(max_bytes) is int and 512 <= max_bytes <= 1048576
                 and type(backup_count) is int and 1 <= backup_count <= 8
                 and type(max_files) is int and 1 <= max_files <= 128
                 and type(retention_days) is int and 0 <= retention_days <= 30)
        if not valid:
            self._closed = True
            return
        self._store_args = (root, role, self.session_id)
        self._store_options = dict(max_bytes=max_bytes, backup_count=backup_count,
                                   max_files=max_files, retention_days=retention_days)
        self._thread = threading.Thread(target=self._consume, name='spt-diagnostics', daemon=True)
        self._thread.start()
        self.record('session.started')

    @property
    def pending(self):
        return self._queue.qsize()

    def record(self, event, *, level='INFO', error=None, job_id=None, **fields):
        try:
            if (type(event) is not str or event not in EVENTS or type(level) is not str
                    or level not in LEVELS or LEVELS[level] < LEVELS[self.level]):
                return False
            with self._lock:
                if self._closed or self._failed:
                    return False
                self._sequence += 1
                row = {'schema': SCHEMA, 'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
                       'level': level, 'event': event, 'role': self.role,
                       'session_id': self.session_id, 'sequence': self._sequence,
                       'elapsed_ms': max(0, round((time.monotonic() - self._started) * 1000, 2)),
                       'python': '.'.join(map(str, sys.version_info[:3])),
                       'frozen': bool(getattr(sys, 'frozen', False)), **_safe_fields(fields), **self._build}
                if self.role == 'worker' and event == 'kkp.dropdown':
                    row.update(_kkp_dropdown_fields(fields))
                if self.role == 'worker' and event == 'kkp.inventory_difference':
                    row.update(_kkp_inventory_fields(fields))
                if self.role == 'worker' and event in _RUN_PROBE_LABEL_EVENTS:
                    # A fixed run-level flag, not a browser observation and not
                    # an assertion about source completeness. It cannot be
                    # overridden by untrusted event fields or caller input.
                    row['table_rpc_probe_enabled'] = self._dom_rpc_probe_enabled
                    row['table_host_cpu_enabled'] = self._host_cpu_enabled
                if self.role in ('worker', 'cli') and event in _RUN_PROBE_LABEL_EVENTS:
                    row['list_restore_history_enabled'] = self._list_restore_history_enabled
                if self.role == 'gui':
                    if event == 'session.started':
                        # Immutable evidence of the frozen GUI entrypoint.
                        row['table_host_cpu_gui_start_enabled'] = self._gui_host_cpu_at_start
                    elif event == 'worker.spawned':
                        # The controller samples these exact booleans at
                        # worker spawn; never serialize arbitrary env entries.
                        for name in ('table_host_cpu_gui_at_spawn',
                                     'table_host_cpu_worker_env_enabled'):
                            if type(fields.get(name)) is bool:
                                row[name] = fields[name]
                reference = job_reference(job_id) or _job.get() or self.job_ref
                if reference:
                    row['job_ref'] = reference
                if isinstance(error, BaseException):
                    row['error'] = _error_summary(error)
                self._queue.put_nowait(row)
                return True
        except queue.Full:
            # Logging tidak boleh menahan pekerjaan/Stop; antrean penuh cukup
            # dicatat sebagai jumlah event yang terbuang.
            with self._lock:
                self.dropped += 1
            return False
        except Exception:
            # Diagnostic input must never replace a business exception.
            return False

    def _consume(self):
        store = None
        try:
            store = SegmentStore(*self._store_args, **self._store_options)
            while not self._stop.is_set() or not self._queue.empty():
                try:
                    item = self._queue.get(timeout=0.05)
                except queue.Empty:
                    continue
                try:
                    if isinstance(item, threading.Event):
                        item.set()
                        continue
                    with self._lock:
                        if self.dropped:
                            item['dropped'] = self.dropped
                    line = json.dumps(item, ensure_ascii=True, separators=(',', ':'), allow_nan=False) + '\n'
                    if len(line.encode('utf-8')) > 4096:
                        with self._lock:
                            self.dropped += 1
                        continue
                    store.write(line)
                finally:
                    self._queue.task_done()
        except Exception:
            # Queue/store implementations may fail arbitrarily; diagnostics
            # become unavailable without replacing a product error or Stop.
            self._failed = True
        finally:
            try:
                if store is not None:
                    store.close()
            except Exception:
                # Owned store shutdown cannot replace the product outcome.
                self._failed = True
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, threading.Event):
                    item.set()
                self._queue.task_done()

    def flush(self, timeout=2):
        try:
            if self._failed or self._thread is None or not self._thread.is_alive():
                return False
            timeout = min(2, max(0, float(timeout)))
            deadline = time.monotonic() + timeout
            barrier = threading.Event()
            self._queue.put(barrier, timeout=timeout)
            return barrier.wait(max(0, deadline - time.monotonic())) and not self._failed
        except Exception:
            return False

    def close(self, timeout=2):
        try:
            with self._lock:
                if not self._closed:
                    self.record('session.closed')
                    self._closed = True
                    self._stop.set()
            if self._thread is not None and self._thread is not threading.current_thread():
                self._thread.join(timeout=min(2, max(0, float(timeout))))
        except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
            pass  # Shutdown must not replace the original outcome.

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def configured_level():
    value = os.environ.get('SPT_LOG_LEVEL', 'INFO')
    return value if value in LEVELS else 'INFO'


def default_root(workspace=None):
    try:
        override = os.environ.get('SPT_LOG_ROOT')
        if override is not None:
            return Path(override)
        if workspace is not None:
            return Path(workspace)
        if sys.platform == 'win32':
            from .paths import workspace_root
            return workspace_root()
        return Path.home() / '.local' / 'state' / 'spt-downloader'
    except Exception:
        # Resolving diagnostics is optional too. Relative roots are disabled,
        # never interpreted as permission to write into the working directory.
        # Path.home/workspace resolution may also raise RuntimeError; no ordinary
        # lookup failure may replace the CLI outcome, including logging OFF.
        return Path('.')


@contextmanager
def session(root, role, *, job_id=None, level=None):
    global _active
    previous = _active
    log = None
    try:
        try:
            log = DiagnosticLog(root, role, job_id=job_id, level=level or configured_level())
        except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
            # An unavailable logger must not prevent the caller from running.
            pass
        _active = log
        yield log
    finally:
        _active = previous
        if log is not None:
            try:
                log.close()
            except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                # Preserve the product outcome even when diagnostic shutdown fails.
                pass


@contextmanager
def job_context(job_id):
    token = _job.set(job_reference(job_id))
    try:
        yield
    finally:
        _job.reset(token)


def active():
    """Only active logging may install optional browser diagnostics."""
    return _active is not None and not _active._closed and _active.level != 'OFF'


def record(event, **fields):
    try:
        if _active is not None:
            return _active.record(event, **{**(_detail.get() or {}), **fields})
    except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
        # Optional instrumentation cannot replace an operation's error or Stop.
        pass
    return False


@contextmanager
def detail_context(**fields):
    # Only anonymous benchmark categories enter the inherited context.
    safe = _safe_fields(fields)
    token = _detail.set({k: safe[k] for k in ('ordinal', 'tax_kind', 'source_requested') if k in safe})
    try:
        yield
    finally:
        _detail.reset(token)


@contextmanager
def measure(phase, **fields):
    if _active is None:
        yield fields
        return
    start = time.monotonic()
    record('phase.started', phase=phase, **fields)
    try:
        yield fields
    except BaseException as error:
        blocked = type(error).__name__ == 'PortalAccessBlocked'
        cancelled = not blocked and (isinstance(error, KeyboardInterrupt) or type(error).__name__ == 'SetupCancelled')
        record('phase.cancelled' if cancelled else 'phase.failed', phase=phase,
               level='WARNING' if blocked else 'INFO' if cancelled else 'ERROR', error=error,
               **{**fields, 'status': 'BLOCKED' if blocked else 'CANCELLED' if cancelled else 'ERROR',
                  'duration_ms': (time.monotonic() - start) * 1000})
        raise
    record('phase.completed', phase=phase,
           **{**fields, 'duration_ms': (time.monotonic() - start) * 1000})


def traced(phase):
    def decorate(function):
        @wraps(function)
        def call(*args, **kwargs):
            with measure(phase):
                return function(*args, **kwargs)
        return call
    return decorate


def log_folder(workspace):
    root = default_root(workspace)
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('Diagnostic location unavailable')
    folder = root / 'logs'
    import stat
    for parent in (folder, *folder.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Diagnostic location is redirected')
    return folder


def self_test(root):
    """Actually emit/read synthetic logs; used by source and frozen GUI gates."""
    with session(root, 'gui', level='INFO') as log:
        record('operation.started')
        record('catalog.checkpoint', catalog_stage='planning')
        record('catalog.read', catalog_reason='available', count=2,
               payload='SYNTHETIC PRIVATE VALUE MUST NOT BE LOGGED')
        record('catalog.validation', catalog_reason='available', count=2)
        with detail_context(ordinal=1, tax_kind='ppn', source_requested='json-first'):
            with measure('return_detail') as benchmark:
                record('detail.source', source_used='json', source_reason='native_verified',
                       token='SYNTHETIC PRIVATE VALUE MUST NOT BE LOGGED')  # nosec B106 - Deliberate synthetic privacy sentinel, never a credential.
                benchmark.update(source_used='json', status='COMPLETE', body_rows=2, cached=False)
        record('auth.state', reason='waiting_redirect', expected_origin='satu', observed_origin='coretax')
        record('auth.state', reason='code_exchange_failed', exchange_failure='fetch_exception',
               transport_failure='tls', message='SYNTHETIC PRIVATE VALUE MUST NOT BE LOGGED')
        record('auth.request_blocked',reason='cross_origin_write',target_origin='coretax',method='POST',resource_type='fetch')
        record('auth.result', status='LOGIN_BLOCKED', reason='origin_mismatch',
               expected_origin='coretax', observed_origin='satu', submitted=False,
               password='SYNTHETIC PRIVATE VALUE MUST NOT BE LOGGED')  # nosec B106 - Deliberate synthetic privacy sentinel, never a credential.
        try:
            raise ValueError('SYNTHETIC PRIVATE VALUE MUST NOT BE LOGGED')
        except ValueError as error:
            record('operation.failed', error=error)
        if log is None or not log.flush():
            raise RuntimeError('Synthetic diagnostics self-test failed')
    text = ''.join(path.read_text(encoding='utf-8') for path in (Path(root) / 'logs').glob('diag-*.jsonl'))
    rows = [json.loads(line) for line in text.splitlines()]
    if ('SYNTHETIC PRIVATE' in text or not any(row['event'] == 'operation.failed' for row in rows)
            or not any(row['event'] == 'session.closed' for row in rows)):
        raise RuntimeError('Synthetic diagnostics self-test failed')
    if not (any(row.get('event') == 'catalog.checkpoint' and row.get('catalog_stage') == 'planning' for row in rows)
            and any(row.get('event') == 'catalog.read' and row.get('catalog_reason') == 'available'
                    and row.get('count') == 2 and 'payload' not in row for row in rows)
            and any(row.get('event') == 'catalog.validation' and row.get('catalog_reason') == 'available' for row in rows)):
        raise RuntimeError('Synthetic catalog diagnostics self-test failed')
    states = [row for row in rows if row['event'] == 'auth.state']
    results = [row for row in rows if row['event'] == 'auth.result']
    if (not any(row.get('reason') == 'waiting_redirect' and row.get('expected_origin') == 'satu'
                and row.get('observed_origin') == 'coretax' for row in states)
            or not any(row.get('reason') == 'code_exchange_failed' and row.get('exchange_failure') == 'fetch_exception'
                       and row.get('transport_failure') == 'tls' for row in states)
            or not any(row.get('status') == 'LOGIN_BLOCKED' and row.get('reason') == 'origin_mismatch'
                       and row.get('submitted') is False for row in results)):
        raise RuntimeError('Synthetic authentication diagnostics self-test failed')
    if not any(row.get('event')=='auth.request_blocked' and row.get('target_origin')=='coretax'
               and row.get('method')=='POST' and row.get('resource_type')=='fetch' for row in rows):
        raise RuntimeError('Synthetic request diagnostics self-test failed')
    benchmark = [row for row in rows if row.get('phase') == 'return_detail' and row['event'] == 'phase.completed']
    if not (len(benchmark) == 1 and benchmark[0].get('ordinal') == 1
            and benchmark[0].get('source_requested') == 'json-first'
            and benchmark[0].get('source_used') == 'json' and benchmark[0].get('body_rows') == 2):
        raise RuntimeError('Synthetic benchmark diagnostics self-test failed')
    return {'schema': SCHEMA, 'safe_logging': True}
