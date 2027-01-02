"""Synthetic local diagnostics contracts; never use real taxpayer inputs."""
import ast
from concurrent.futures import ThreadPoolExecutor
import gc
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest


def diagnostics():
    assert importlib.util.find_spec('spt_desktop.diagnostics'), 'Safe diagnostics module is not implemented'
    return importlib.import_module('spt_desktop.diagnostics')


def records(root):
    return [json.loads(line) for file in sorted((root / 'logs').glob('diag-*.jsonl'))
            for line in file.read_text(encoding='utf-8').splitlines()]


@pytest.mark.parametrize('field', ['table_advance_renderer_ms', 'table_dom_renderer_ms'])
def test_renderer_timing_schema_keeps_bounded_numbers_and_rounds(field, tmp_path):
    d = diagnostics()
    with d.session(tmp_path, 'worker') as log:
        for value in (0, 1, 1.23456, 604_800_000):
            d.record('table.page_timing', **{field: value})
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'table.page_timing']
    assert [row.get(field) for row in events] == [0, 1, 1.23, 604_800_000]


def test_json_response_rejection_drops_unreviewed_fields_and_statuses(tmp_path):
    d = diagnostics()
    private = 'fixture-private-metadata'
    with d.session(tmp_path, 'worker', level='INFO') as log:
        for status in (100, 599, 99, 600, True, 200.0, private, None):
            d.record('json.response_rejected', level='WARNING', failed_endpoint_role=private,
                     json_response_error_category='privacy_inspection', json_response_http_status=status,
                     url=private, body=private)
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'json.response_rejected']
    assert [row.get('json_response_http_status') for row in events] == [
        100, 599, None, None, None, None, None, None]
    assert all(row['json_response_error_category'] == 'privacy_inspection' for row in events)
    assert all('failed_endpoint_role' not in row for row in events)
    assert private not in json.dumps(events)


def test_corporate_missing_forms_keeps_only_fixed_sheet_names(tmp_path):
    d = diagnostics()
    with d.session(tmp_path, 'worker') as log:
        d.record('corporate.observe_unavailable', level='WARNING',
                 corporate_observer_stage='grid', form_ordinal=10,
                 corporate_refusal_reason='incomplete_coverage',
                 corporate_missing_forms='L10-C,L10-D,L6,L11-B')
        # A foreign token, a duplicate, or free text must drop the whole field.
        d.record('corporate.observe_unavailable', level='WARNING',
                 corporate_observer_stage='grid', form_ordinal=10,
                 corporate_refusal_reason='incomplete_coverage',
                 corporate_missing_forms='L6,EVIL,<script>')
        d.record('corporate.observe_unavailable', level='WARNING',
                 corporate_observer_stage='grid', form_ordinal=10,
                 corporate_refusal_reason='incomplete_coverage',
                 corporate_missing_forms='L6,L6')
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'corporate.observe_unavailable']
    assert [row.get('corporate_missing_forms') for row in events] == [
        'L10-C,L10-D,L6,L11-B', None, None]


def test_kkp_diagnostics_only_record_reviewed_generic_dropdown_captions(tmp_path):
    d = diagnostics()
    worksheet = 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'
    private = 'SYNTHETIC_PRIVATE_TERMINAL_TEXT'
    with d.session(tmp_path, 'worker') as log:
        d.record('kkp.dropdown', kkp_dropdown='WorkingPaperType', kkp_requested_label=worksheet,
                 kkp_visible_options=[worksheet, private] + [worksheet] * 20,
                 kkp_displayed_label=private)
        d.record('kkp.dropdown', kkp_dropdown='WorkingPaperOwner', kkp_requested_label='Audit',
                 kkp_visible_options=['Audit'], kkp_displayed_label='Audit')
        d.record('kkp.dropdown', kkp_dropdown='TaxReturnType', kkp_requested_label='SPT Masa PPh Pasal 21/26',
                 kkp_visible_options=['SPT Masa  PPh Pasal 21/26', private],
                 kkp_displayed_label='SPT Masa\u00a0PPh Pasal 21/26')
        d.record('kkp.dropdown', kkp_dropdown='TaxPayerTIN', kkp_requested_label=private,
                 kkp_visible_options=[private], kkp_displayed_label=private)
        assert log.flush()
    worksheet_row, owner_row, tax_row, refused = [row for row in records(tmp_path) if row['event'] == 'kkp.dropdown']
    assert worksheet_row['kkp_requested_label'] == worksheet
    assert worksheet_row['kkp_visible_options'] == [worksheet, '<unreviewed>'] + [worksheet] * 18
    assert worksheet_row['kkp_displayed_label'] == '<unreviewed>'
    assert owner_row['kkp_displayed_label'] == 'Audit'
    assert tax_row['kkp_requested_label'] == 'SPT Masa PPh Pasal 21/26'
    assert tax_row['kkp_visible_options'] == ['SPT Masa  PPh Pasal 21/26', '<unreviewed>']
    assert tax_row['kkp_displayed_label'] == 'SPT Masa\u00a0PPh Pasal 21/26'
    assert 'kkp_requested_label' not in refused
    assert private not in json.dumps(records(tmp_path))


def test_kkp_object_and_load_diagnostics_keep_reviewed_values_only(tmp_path):
    d = diagnostics()
    tax_object = 'Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa'
    private = 'SYNTHETIC_PRIVATE_OBJECT_TEXT'
    with d.session(tmp_path, 'worker') as log:
        d.record('kkp.dropdown', kkp_dropdown='TaxObjectType', kkp_requested_label=tax_object,
                 kkp_visible_options=[tax_object, private], kkp_displayed_label=private)
        d.record('kkp.load_timing', operation='kkp', kkp_load_step='open_button', duration_ms=12.5)
        d.record('kkp.load_timing', operation='kkp', kkp_load_step=private, duration_ms=1)
        d.record('kkp.grid_readiness', operation='kkp', kkp_grid_state='table_hidden',
                 kkp_grid_read_timeouts=3)
        d.record('kkp.pagination_recovery', operation='kkp', kkp_pagination_recovery='primary_reload')
        d.record('kkp.inventory_difference', operation='kkp', kkp_inventory_stage='result_transient',
                 kkp_expected_rows=6, kkp_observed_rows=0, kkp_missing_rows=6, kkp_extra_rows=0)
        assert log.flush()
    rows = records(tmp_path)
    [dropdown] = [row for row in rows if row['event'] == 'kkp.dropdown']
    assert dropdown['kkp_requested_label'] == tax_object
    assert dropdown['kkp_visible_options'] == [tax_object, '<unreviewed>']
    assert dropdown['kkp_displayed_label'] == '<unreviewed>'
    reviewed, unreviewed = [row for row in rows if row['event'] == 'kkp.load_timing']
    assert reviewed['kkp_load_step'] == 'open_button' and reviewed['duration_ms'] == 12.5
    assert 'kkp_load_step' not in unreviewed
    [readiness] = [row for row in rows if row['event'] == 'kkp.grid_readiness']
    assert readiness['kkp_grid_state'] == 'table_hidden' and readiness['kkp_grid_read_timeouts'] == 3
    [recovery] = [row for row in rows if row['event'] == 'kkp.pagination_recovery']
    assert recovery['kkp_pagination_recovery'] == 'primary_reload'
    [difference] = [row for row in rows if row['event'] == 'kkp.inventory_difference']
    assert difference['kkp_inventory_stage'] == 'result_transient'
    assert difference['kkp_missing_rows'] == 6
    assert private not in json.dumps(rows)


def test_audit_program_diagnostics_keep_reviewed_values_only(tmp_path):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_AUDIT_TEXT'
    with d.session(tmp_path, 'worker') as log:
        d.record('audit_program.load_timing', operation='audit_program',
                 audit_program_load_step='frame', duration_ms=12.5)
        d.record('audit_program.load_timing', operation='audit_program',
                 audit_program_load_step=private, duration_ms=1)
        d.record('audit_program.api_call', operation='audit_program',
                 audit_program_api_outcome='ok', audit_program_api_status=200,
                 duration_ms=3)
        d.record('audit_program.view_call', operation='audit_program',
                 audit_program_api_outcome='rejected', audit_program_api_status=403)
        d.record('audit_program.routing_call', operation='audit_program',
                 audit_program_api_outcome='malformed', audit_program_api_status=500)
        assert log.flush()
    rows = records(tmp_path)
    reviewed, unreviewed = [row for row in rows if row['event'] == 'audit_program.load_timing']
    assert reviewed['operation'] == 'audit_program'
    assert reviewed['audit_program_load_step'] == 'frame'
    assert reviewed['duration_ms'] == 12.5
    assert 'audit_program_load_step' not in unreviewed
    api_call = next(row for row in rows if row['event'] == 'audit_program.api_call')
    assert api_call['operation'] == 'audit_program'
    assert api_call['audit_program_api_outcome'] == 'ok'
    assert api_call['audit_program_api_status'] == 200
    assert api_call['duration_ms'] == 3
    view_call = next(row for row in rows if row['event'] == 'audit_program.view_call')
    assert view_call['audit_program_api_outcome'] == 'rejected'
    assert view_call['audit_program_api_status'] == 403
    routing_call = next(row for row in rows if row['event'] == 'audit_program.routing_call')
    assert routing_call['audit_program_api_outcome'] == 'malformed'
    assert routing_call['audit_program_api_status'] == 500
    assert private not in json.dumps(rows)


def test_audit_program_refusal_reason_enum_matches_raised_reasons():
    root = Path(__file__).resolve().parents[1]

    def strings(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.IfExp):
            return strings(node.body) | strings(node.orelse)
        return set()

    reasons = set()
    for name in ('audit_program_api.py', 'audit_program_browser.py',
                 'audit_program_load.py', 'audit_program_payload.py'):
        tree = ast.parse((root / 'spt_desktop' / name).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in ('AuditProgramRefused', 'AuditProgramWriteNotSent')
                    and node.args):
                reasons |= strings(node.args[0])
            # Bound evidence carries its refusal reason in the third tuple item.
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Tuple)
                    and any(isinstance(target, ast.Name) and target.id == 'expected'
                            for target in node.targets)):
                for item in node.value.elts:
                    if isinstance(item, ast.Tuple) and len(item.elts) == 3:
                        reasons |= strings(item.elts[2])
    assert reasons == set(diagnostics().ENUMS['audit_program_refusal_reason'])


def test_my_cases_partial_diagnostic_keeps_only_counts_and_fixed_enums(tmp_path):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_CASE_VALUE'
    with d.session(tmp_path, 'worker') as log:
        d.record('my_cases.list_partial', level='WARNING', operation='my_cases',
                 my_cases_selection='audit_program', my_cases_partial_reason='total_mismatch',
                 my_cases_total=9, my_cases_admitted=8, my_cases_rows=8, my_cases_pages=1,
                 my_cases_years_incomplete=False, case_number=private, npwp=private)
        d.record('my_cases.list_partial', level='WARNING', operation='my_cases',
                 my_cases_selection=private, my_cases_partial_reason=private,
                 my_cases_total=10_000_001, my_cases_admitted=-1, my_cases_rows=private,
                 my_cases_pages=True, my_cases_years_incomplete='yes')
        d.record('my_cases.list_partial', level='WARNING',
                 my_cases_total=2, my_cases_rows=1)
        assert log.flush()
    reviewed, unreviewed, unversioned = [
        row for row in records(tmp_path) if row['event'] == 'my_cases.list_partial']
    assert reviewed['my_cases_selection'] == 'audit_program'
    assert reviewed['my_cases_partial_reason'] == 'total_mismatch'
    assert reviewed['my_cases_total'] == 9
    assert reviewed['my_cases_admitted'] == 8
    assert reviewed['my_cases_rows'] == 8
    assert reviewed['my_cases_pages'] == 1
    assert reviewed['my_cases_years_incomplete'] is False
    assert 'case_number' not in reviewed and 'npwp' not in reviewed
    fields = {name for name in unreviewed if name.startswith('my_cases_')}
    assert fields <= {'my_cases_total', 'my_cases_pages'}
    assert unversioned['my_cases_total'] == 2
    assert unversioned['my_cases_rows'] == 1
    assert private not in json.dumps(records(tmp_path))


def test_kkp_inventory_diagnostics_keep_counts_and_fixed_column_names(tmp_path):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_ROW_ID'
    with d.session(tmp_path, 'worker') as log:
        d.record('kkp.inventory_difference', operation='kkp', kkp_inventory_stage='verification',
                 kkp_expected_rows=4, kkp_observed_rows=4, kkp_missing_rows=1, kkp_extra_rows=1,
                 kkp_identifier_only_rows=0, kkp_different_columns='period,tax_object', row_id=private)
        d.record('kkp.inventory_difference', kkp_inventory_stage=private, kkp_observed_rows=501,
                 kkp_different_columns='period,' + private)
        assert log.flush()
    first, second = [row for row in records(tmp_path) if row['event'] == 'kkp.inventory_difference']
    assert first['kkp_inventory_stage'] == 'verification'
    assert first['kkp_different_columns'] == 'period,tax_object'
    assert first['kkp_expected_rows'] == first['kkp_observed_rows'] == 4
    assert first['kkp_missing_rows'] == first['kkp_extra_rows'] == 1
    assert first['kkp_identifier_only_rows'] == 0
    assert not any(field.startswith('kkp_') for field in second)
    assert private not in json.dumps(records(tmp_path))


@pytest.mark.parametrize('field', ['table_advance_renderer_ms', 'table_dom_renderer_ms'])
def test_renderer_timing_schema_drops_invalid_private_values_without_coercion(field, tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('Timing diagnostics must not stringify objects')
        def __float__(self):
            raise AssertionError('Timing diagnostics must not coerce objects')
    values = [None, 'SYNTHETIC_PRIVATE_RENDERER_VALUE', True, False, float('nan'),
              float('inf'), float('-inf'), -1, 604_800_001, Untrusted()]
    with d.session(tmp_path, 'worker') as log:
        for value in values:
            d.record('table.page_timing', **{field: value})
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'table.page_timing']
    assert len(events) == len(values)
    assert all(field not in row for row in events)
    assert 'SYNTHETIC_PRIVATE_RENDERER_VALUE' not in json.dumps(events)


@pytest.mark.parametrize('step', [
    'reset_probe', 'reset_click', 'reset_marker_wait', 'reset_overlay_wait',
    'advance_probe', 'advance_click', 'advance_marker_wait', 'advance_overlay_wait',
    'other', 'total',
])
def test_native_paginator_timing_keeps_only_fixed_enums_and_bounded_aggregates(
        tmp_path, step):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_PAGINATOR_REQUEST'
    with d.session(tmp_path, 'worker') as log:
        d.record('native.paginator_timing', native_paginator_step=step,
                 duration_ms=100.12345, count=2,
                 request_json=private, url=private, marker=private)
        d.record('native.paginator_timing', native_paginator_step=private,
                 duration_ms=float('nan'), count=True,
                 request_json=private, url=private)
        assert log.flush()
    events = [row for row in records(tmp_path)
              if row['event'] == 'native.paginator_timing']
    assert len(events) == 2
    assert events[0]['native_paginator_step'] == step
    assert events[0]['duration_ms'] == 100.12
    assert events[0]['count'] == 2
    assert 'native_paginator_step' not in events[1]
    assert 'duration_ms' not in events[1]
    assert 'count' not in events[1]
    assert private not in json.dumps(events)


@pytest.mark.parametrize('scope', ['target_datatable', 'other_datatable', 'blockui',
                                  'mixed', 'none', 'unavailable'])
def test_initial_loading_diagnostic_keeps_only_fixed_categories_and_counts(tmp_path, scope):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_DOM_INITIAL_LOADING_REQUEST'
    with d.session(tmp_path, 'worker') as log:
        d.record('table.initial_loading', table_initial_stage='first_idle_timeout',
                 table_loading_scope=scope, table_loading_first_match='unavailable',
                 table_owner_state='held', table_request_scope='other_unbound',
                 form_ordinal=1, table_ordinal=2,
                 table_request_observed=4, table_request_finished=2,
                 table_request_failed=1, table_request_pending=1,
                 request_url=private, headers=private, payload=private,
                 error=ValueError(private))
        d.record('table.initial_loading', table_initial_stage=private,
                 table_loading_scope=private, table_loading_first_match=private,
                 table_owner_state=private, table_request_scope=private,
                 table_request_observed=True, table_request_pending=-1,
                 request_url=private)
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'table.initial_loading']
    assert len(events) == 2
    first, second = events
    assert first['table_initial_stage'] == 'first_idle_timeout'
    assert first['table_loading_scope'] == scope
    assert first['table_owner_state'] == 'held'
    assert first['table_request_observed'] == 4
    assert first['table_request_pending'] == 1
    assert first['form_ordinal'] == 1 and first['table_ordinal'] == 2
    assert 'table_loading_scope' not in second and 'table_initial_stage' not in second
    assert 'table_request_observed' not in second and 'table_request_pending' not in second
    assert private not in json.dumps(events)


def test_mpn_source_rejection_schema_keeps_only_fixed_stage_and_safe_error(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_MPN_VALUE'
    with d.session(tmp_path, 'worker') as log:
        d.record('mpn.source_rejected', mpn_source_stage='ownership', error=ValueError(secret),
                 url=secret, headers=secret, body=secret, message=secret, npwp=secret)
        d.record('mpn.source_rejected', mpn_source_stage=secret)
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'mpn.source_rejected']
    assert len(rows) == 2, 'MPN source rejection schema is missing'
    assert rows[0]['mpn_source_stage'] == 'ownership'
    assert rows[0]['error']['type'] == 'ValueError'
    assert 'mpn_source_stage' not in rows[1]
    assert secret not in json.dumps(rows)


def test_mpn_scoped_only_and_reference_guard_diagnostics_are_admitted(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_MPN_VALUE'
    with d.session(tmp_path, 'worker') as log:
        d.record('mpn.scoped_only_verified', pages=2, mpn_actual_rows=3, npwp=secret, body=secret)
        d.record('mpn.reference_guard_failed', mpn_guard_error='timeout', url=secret)
        assert log.flush()
    events = {row['event']: row for row in records(tmp_path)}
    assert events['mpn.scoped_only_verified']['pages'] == 2
    assert events['mpn.scoped_only_verified']['mpn_actual_rows'] == 3
    assert events['mpn.reference_guard_failed']['mpn_guard_error'] == 'timeout'
    assert secret not in json.dumps(events)


@pytest.mark.parametrize('reason', [
    'navigation', 'frame', 'method', 'page_route', 'request_url', 'resource_kind',
])
def test_mpn_ownership_reason_schema_keeps_only_reviewed_fixed_category(tmp_path, reason):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_MPN_OWNERSHIP'
    with d.session(tmp_path, 'worker') as log:
        d.record('mpn.source_rejected', mpn_source_stage='ownership',
                 mpn_ownership_reason=reason, url=secret, headers=secret,
                 body=secret, expected_url=secret, observed_url=secret)
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'mpn.source_rejected']
    assert event.get('mpn_ownership_reason') == reason, 'Reviewed ownership reason was discarded'
    assert secret not in json.dumps(records(tmp_path))


def test_mpn_ownership_reason_schema_rejects_arbitrary_values_without_stringifying(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('An ownership diagnostic must not stringify arbitrary values')
    class UntrustedString(str):
        __hash__ = None
    with d.session(tmp_path, 'worker') as log:
        for value in ['SYNTHETIC_PRIVATE_MPN_OWNERSHIP', Untrusted(), True, None,
                      UntrustedString('frame'), [], {}]:
            d.record('mpn.source_rejected', mpn_source_stage='ownership', mpn_ownership_reason=value)
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'mpn.source_rejected']
    assert len(events) == 7
    assert all('mpn_ownership_reason' not in e for e in events)
    assert 'SYNTHETIC_PRIVATE_MPN_OWNERSHIP' not in json.dumps(events)


def test_corporate_l9_detail_gate_keeps_only_reviewed_fixed_reason(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_L9_DETAIL'
    with d.session(tmp_path, 'worker') as log:
        d.record('corporate.l9_detail_gate', corporate_l9_detail_gate='providers',
                 url=secret, headers=secret, body=secret)
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'corporate.l9_detail_gate']
    assert event.get('corporate_l9_detail_gate') == 'providers', 'Reviewed L9 gate reason was discarded'
    assert secret not in json.dumps(records(tmp_path))


def test_corporate_l9_detail_gate_rejects_arbitrary_values_without_stringifying(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('A gate diagnostic must not stringify arbitrary values')
    with d.session(tmp_path, 'worker') as log:
        for value in ['SYNTHETIC_PRIVATE_L9_DETAIL', Untrusted(), True, None, [], {}]:
            d.record('corporate.l9_detail_gate', corporate_l9_detail_gate=value)
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'corporate.l9_detail_gate']
    assert len(events) == 6
    assert all('corporate_l9_detail_gate' not in e for e in events)
    assert 'SYNTHETIC_PRIVATE_L9_DETAIL' not in json.dumps(events)


def test_corporate_l10c_detail_gate_keeps_only_reviewed_fixed_reason(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_L10C_DETAIL'
    with d.session(tmp_path, 'worker') as log:
        d.record('corporate.l10c_detail_gate', corporate_l10c_detail_gate='table_metadata',
                 url=secret, headers=secret, body=secret)
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'corporate.l10c_detail_gate']
    assert event.get('corporate_l10c_detail_gate') == 'table_metadata', 'Reviewed L10-C gate reason was discarded'
    assert secret not in json.dumps(records(tmp_path))


def test_corporate_l10c_detail_gate_admits_each_state_unavailable_why(tmp_path):
    """Every value-free why code the JS stop() can emit must survive the
    allowlist, otherwise the gate reason is silently dropped and the
    projection_incomplete blocker stays a black box."""
    d = diagnostics()
    whys = ('budget', 'ancestors', 'target_disconnected', 'owner_chain',
            'controls', 'controls_years', 'controls_tins', 'controls_radios',
            'controls_business', 'radio_inputs', 'current_controls', 'enabled')
    values = ['history_bind_' + phase + '_state_' + phase + '_unavailable_' + why
              for phase in ('start', 'end') for why in whys]
    values += ['history_bind_' + phase + '_state_' + phase + '_unavailable_controls_business_' + str(count)
               for phase in ('start', 'end') for count in (0, 3, 5, 7, 20)]
    with d.session(tmp_path, 'worker') as log:
        for value in values:
            d.record('corporate.l10c_detail_gate', corporate_l10c_detail_gate=value)
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'corporate.l10c_detail_gate']
    kept = [e.get('corporate_l10c_detail_gate') for e in events]
    assert kept == values, 'A reviewed state-unavailable why code was discarded'


def test_corporate_l10c_detail_gate_rejects_arbitrary_values_without_stringifying(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('A gate diagnostic must not stringify arbitrary values')
    with d.session(tmp_path, 'worker') as log:
        for value in ['SYNTHETIC_PRIVATE_L10C_DETAIL', Untrusted(), True, None, [], {}]:
            d.record('corporate.l10c_detail_gate', corporate_l10c_detail_gate=value)
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'corporate.l10c_detail_gate']
    assert len(events) == 6
    assert all('corporate_l10c_detail_gate' not in e for e in events)
    assert 'SYNTHETIC_PRIVATE_L10C_DETAIL' not in json.dumps(events)


def test_search_schema_keeps_bounded_metadata_and_discards_request_material(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_SEARCH_VALUE'
    with d.session(tmp_path, 'worker') as log:
        d.record('search.result', search_result='timeout', search_observation='limited',
                 search_table='empty', search_requests=128, search_responses=127,
                 search_failed=1, search_http_2xx=125, search_http_4xx=2,
                 search_http_403=1, search_http_429=1, duration_ms=1250,
                 url=secret, headers=secret, body=secret, npwp=secret, message=secret)
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'search.result']
    assert event['search_result'] == 'timeout' and event['search_observation'] == 'limited'
    assert event['search_table'] == 'empty' and event['search_requests'] == 128
    assert event['search_responses'] == 127 and event['search_failed'] == 1
    assert event['search_http_403'] == event['search_http_429'] == 1
    assert event['duration_ms'] == 1250
    assert secret not in json.dumps(records(tmp_path))


def test_search_schema_rejects_private_or_malformed_categories_without_coercion(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('Diagnostic categories must never stringify arbitrary values')
    with d.session(tmp_path, 'worker') as log:
        d.record('search.result', search_result=Untrusted(), search_observation='PRIVATE',
                 search_table=True, search_requests=True, search_responses=-1,
                 search_http_403=10_000_001, search_http_429=Untrusted())
        assert log.flush()
    event, = [r for r in records(tmp_path) if r['event'] == 'search.result']
    assert not any(k.startswith('search_') for k in event)


@pytest.mark.parametrize('failure', [
    'fetch_exception', 'http_rejected', 'redirect_rejected', 'response_url_changed',
    'callback_changed', 'fulfill_exception',
])
def test_auth_exchange_failure_keeps_fixed_category_without_transport_secrets(tmp_path, failure):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_EXCHANGE_VALUE'
    with d.session(tmp_path, 'worker') as log:
        d.record('auth.state', reason='code_exchange_failed', exchange_failure=failure,
                 url=secret, body=secret, headers=secret, response=secret, message=secret)
        assert log.flush()
    rows = [row for row in records(tmp_path) if row['event'] == 'auth.state']
    assert [row.get('exchange_failure') for row in rows] == [failure]
    assert not {'url', 'body', 'headers', 'response', 'message'} & rows[0].keys()
    assert secret not in json.dumps(records(tmp_path))


def test_auth_exchange_failure_rejects_arbitrary_values_without_stringifying(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('Exchange diagnostics must not stringify transport exceptions')
    with d.session(tmp_path, 'worker') as log:
        for value in ('SYNTHETIC_PRIVATE_EXCHANGE_VALUE', Untrusted(), None, 500, True):
            d.record('auth.state', reason='code_exchange_failed', exchange_failure=value)
        assert log.flush()
    rows = [row for row in records(tmp_path) if row['event'] == 'auth.state']
    assert len(rows) == 5 and all('exchange_failure' not in row for row in rows)
    assert 'SYNTHETIC_PRIVATE_EXCHANGE_VALUE' not in json.dumps(records(tmp_path))


@pytest.mark.parametrize('category', ['timeout', 'tls', 'dns', 'proxy', 'connection', 'context_closed', 'unknown'])
def test_auth_transport_failure_keeps_only_fixed_subcategory(tmp_path, category):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_TRANSPORT_VALUE'
    with d.session(tmp_path, 'worker') as log:
        d.record('auth.state', reason='code_exchange_failed', exchange_failure='fetch_exception',
                 transport_failure=category, message=secret, url=secret, headers=secret, body=secret)
        assert log.flush()
    rows = [row for row in records(tmp_path) if row['event'] == 'auth.state']
    assert [row.get('transport_failure') for row in rows] == [category]
    assert not {'message', 'url', 'headers', 'body'} & rows[0].keys()
    assert secret not in json.dumps(records(tmp_path))


def test_auth_transport_failure_discards_untrusted_values_without_stringifying(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('Transport subcategories must not stringify arbitrary values')
    with d.session(tmp_path, 'worker') as log:
        for value in ('SYNTHETIC_PRIVATE_TRANSPORT_VALUE', Untrusted(), None, 500, True):
            d.record('auth.state', transport_failure=value)
        assert log.flush()
    rows = [row for row in records(tmp_path) if row['event'] == 'auth.state']
    assert len(rows) == 5 and all('transport_failure' not in row for row in rows)


@pytest.mark.parametrize('state', ['missing', 'hidden', 'outside_view', 'visible', 'ambiguous', 'unavailable'])
def test_panel_timeout_schema_keeps_only_safe_structural_metadata(tmp_path, state):
    d = diagnostics()
    secret = 'SYNTHETIC_PANEL_PRIVATE_0012345678901234'
    with d.session(tmp_path, 'worker') as log:
        d.record('capture.panel_timeout', level='WARNING', panel_state=state,
                 tab_state='selected', panel_controlled=True, panel_matches=0,
                 document_panel_matches=1, tab_views=2, duration_ms=123.5,
                 outerHTML=secret, panel_id=secret, aria_controls=secret, url=secret,
                 caption=secret, value=secret)
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'capture.panel_timeout']
    assert len(events) == 1, 'The serializer must retain the bounded panel-timeout event'
    row = events[0]
    assert row['panel_state'] == state and row['tab_state'] == 'selected'
    assert row['panel_controlled'] is True
    assert row['panel_matches'] == 0 and row['document_panel_matches'] == 1
    assert row['tab_views'] == 2 and row['duration_ms'] == 123.5
    assert not {'outerHTML', 'panel_id', 'aria_controls', 'url', 'caption', 'value'} & row.keys()
    assert secret not in json.dumps(records(tmp_path))


def test_panel_timeout_schema_rejects_untrusted_structural_values(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('Structural diagnostics must not stringify arbitrary input')
    with d.session(tmp_path, 'worker') as log:
        d.record('capture.panel_timeout', level='WARNING', panel_state=Untrusted(),
                 tab_state='SYNTHETIC_PRIVATE', panel_controlled='true', panel_matches=True,
                 document_panel_matches=10_000_001, tab_views=Untrusted(), duration_ms=Untrusted())
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'capture.panel_timeout']
    assert len(events) == 1
    assert not {'panel_state', 'tab_state', 'panel_controlled', 'panel_matches',
                'document_panel_matches', 'tab_views', 'duration_ms'} & events[0].keys()


def test_diagnostics_are_explicit_jsonl_with_safe_metadata_and_no_stdout(tmp_path, capsys):
    d = diagnostics()
    with d.session(tmp_path, 'worker', job_id='synthetic-job', level='INFO') as log:
        d.record('operation.started', operation='export')
        d.record('operation.finished', status='COMPLETE', exit_code=0)
        assert log.flush()
    rows = records(tmp_path)
    assert {'session.started', 'session.closed', 'operation.started', 'operation.finished'} <= {r['event'] for r in rows}
    assert all(r['schema'] == 1 and r['role'] == 'worker' for r in rows)
    assert len({r['session_id'] for r in rows}) == 1
    assert len({r['sequence'] for r in rows}) == len(rows)
    assert all(r['timestamp'].endswith('Z') for r in rows)
    assert all('job_id' not in r and r.get('job_ref') != 'synthetic-job' for r in rows)
    assert capsys.readouterr() == ('', '')


@pytest.mark.parametrize('field', ['npwp', 'year', 'account', 'password', 'token', 'cookie', 'url', 'path', 'message', 'payload', 'record_id', 'hash'])
def test_sensitive_fields_and_exception_content_never_enter_any_log(tmp_path, field):
    d = diagnostics()
    secret = 'SYNTHETIC_SECRET_0012345678901234'
    try:
        raise ValueError(secret + ' https://user:password@private.invalid/?token=secret')
    except ValueError as error:
        with d.session(tmp_path, 'cli', level='DEBUG') as log:
            d.record('operation.failed', error=error, **{field: secret}, status='ERROR')
            assert log.flush()
    data = '\n'.join(p.read_text(encoding='utf-8') for p in (tmp_path / 'logs').glob('*.jsonl'))
    assert secret not in data and 'private.invalid' not in data and 'user:password' not in data
    row = next(r for r in records(tmp_path) if r['event'] == 'operation.failed')
    assert row['error']['type'] == 'ValueError'
    assert field not in row and 'message' not in row['error']
    assert all(set(frame) == {'file', 'function', 'line'} for frame in row['error']['frames'])
    assert 'test_diagnostics.py' not in data


def test_untrusted_values_are_not_stringified_or_used_as_numeric_counters(tmp_path):
    d = diagnostics()
    class Untrusted:
        def __str__(self):
            raise AssertionError('Must never stringify arbitrary diagnostic values')
    with d.session(tmp_path, 'gui') as log:
        d.record('operation.finished', status=Untrusted(), count=Untrusted(), processed=True,
                 total=1234567890123456, message=Untrusted())
        assert log.flush()
    row = next(r for r in records(tmp_path) if r['event'] == 'operation.finished')
    assert not {'status', 'count', 'processed', 'total', 'message'} & row.keys()


def test_level_filter_and_closed_logger_do_not_write_extra_events(tmp_path):
    d = diagnostics()
    log = d.DiagnosticLog(tmp_path, 'gui', level='INFO')
    assert not log.record('progress', level='DEBUG', processed=1)
    assert log.record('operation.started')
    log.close(); log.close()
    before = records(tmp_path)
    assert not log.record('operation.failed')
    assert records(tmp_path) == before and not any(r['event'] == 'progress' for r in before)


def test_off_and_relative_roots_do_not_create_files(tmp_path, monkeypatch):
    d = diagnostics()
    monkeypatch.chdir(tmp_path)
    with d.session(tmp_path / 'disabled', 'gui', level='OFF'):
        d.record('operation.started')
    with d.session(Path('relative'), 'worker'):
        d.record('operation.started')
    assert list(tmp_path.iterdir()) == []


def test_rotation_is_bounded_and_preserves_unrelated_files(tmp_path):
    d = diagnostics()
    folder = tmp_path / 'logs'; folder.mkdir()
    unrelated = folder / 'user-notes.txt'; unrelated.write_text('DO NOT DELETE')
    with d.DiagnosticLog(tmp_path, 'worker', max_bytes=1024, backup_count=3, queue_size=512) as log:
        for i in range(150):
            log.record('progress', level='INFO', processed=i, total=150)
        assert log.flush()
    files = list(folder.glob('diag-*.jsonl'))
    assert 1 <= len(files) <= 3
    assert all(p.stat().st_size <= 1024 for p in files)
    rows = records(tmp_path)
    assert rows[-1]['event'] == 'session.closed'
    assert any(r.get('processed') == 149 for r in rows)
    assert all(len(line.encode('utf-8')) <= 4096 for p in files for line in p.read_text().splitlines())
    assert unrelated.read_text() == 'DO NOT DELETE'


def test_threads_write_valid_unique_sequences_without_shared_records(tmp_path):
    d = diagnostics()
    with d.DiagnosticLog(tmp_path, 'worker', queue_size=1024) as log:
        def emit(_):
            for i in range(50):
                assert log.record('progress', processed=i)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(emit, range(4)))
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'progress']
    assert len(rows) == 200 and len({r['sequence'] for r in rows}) == 200


def test_queue_overflow_is_bounded_and_reported_without_blocking(tmp_path, monkeypatch):
    d = diagnostics()
    started, release = threading.Event(), threading.Event()
    original = d.SegmentStore.write
    producer_done = threading.Event()
    writer_threads = []
    def slow_write(store, line):
        writer_threads.append(threading.current_thread())
        started.set()
        assert release.wait(10)
        return original(store, line)
    monkeypatch.setattr(d.SegmentStore, 'write', slow_write)
    log = d.DiagnosticLog(tmp_path, 'worker', queue_size=4)
    try:
        log.record('operation.started')
        assert started.wait(3)
        def produce():
            for _ in range(100):
                log.record('progress', processed=1)
            producer_done.set()
        producer = threading.Thread(target=produce, daemon=True); producer.start()
        assert producer_done.wait(1), 'Producers must not wait for the blocked sink'
        assert not log.flush(timeout=0.05)
        assert log.dropped > 0 and log.pending <= 4
        assert all(t is not threading.current_thread() for t in writer_threads)
    finally:
        release.set(); log.close()
    assert any(r.get('dropped', 0) > 0 for r in records(tmp_path))


def test_storage_failure_is_silent_and_does_not_change_original_exception(tmp_path, monkeypatch, capsys):
    d = diagnostics()
    def fail(*_):
        raise OSError('SYNTHETIC PASSWORD from filesystem')
    monkeypatch.setattr(d.SegmentStore, 'write', fail)
    original = ValueError('SYNTHETIC PRIVATE ORIGINAL')
    @d.traced('export')
    def operation():
        raise original
    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(ValueError) as caught:
            operation()
        assert caught.value is original
        log.flush()
    assert capsys.readouterr() == ('', '')


def test_safe_trace_keeps_application_location_without_source_or_locals(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_SECRET_IN_FRAME'
    namespace = {'__name__': 'coretax'}
    exec(compile("def main():\n    private='" + secret + "'\n    raise ValueError(private)\n", '/private/user/coretax.py', 'exec'), namespace)
    with d.session(tmp_path, 'cli') as log:
        try:
            namespace['main']()
        except ValueError as error:
            d.record('operation.failed', error=error)
        assert log.flush()
    row = next(r for r in records(tmp_path) if r['event'] == 'operation.failed')
    assert {'file': 'coretax.py', 'function': 'main', 'line': 3} in row['error']['frames']
    assert secret not in json.dumps(row) and '/private' not in json.dumps(row)


def test_separate_processes_use_independent_files_with_same_job_reference(tmp_path):
    diagnostics()
    code = "from pathlib import Path; from spt_desktop.diagnostics import session,record\nimport sys\nwith session(Path(sys.argv[1]), 'worker', job_id='same-synthetic-job') as log:\n record('operation.started'); assert log.flush()\n"
    processes = [subprocess.Popen([sys.executable, '-c', code, str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    for process in processes:
        out, err = process.communicate(timeout=20)
        assert process.returncode == 0 and not out and not err
    rows = [r for r in records(tmp_path) if r['event'] == 'operation.started']
    assert len(rows) == 2 and len({r['session_id'] for r in rows}) == 2
    assert len({r['job_ref'] for r in rows}) == 1
    assert len(rows[0]['job_ref']) == 64 and int(rows[0]['job_ref'], 16) >= 0
    files = list((tmp_path / 'logs').glob('diag-*.jsonl'))
    assert len(files) == 2
    assert all(len({json.loads(line)['session_id'] for line in p.read_text().splitlines()}) == 1 for p in files)


def test_redirected_log_directory_is_rejected_without_touching_target(tmp_path):
    d = diagnostics()
    root = tmp_path / 'workspace'; root.mkdir()
    outside = tmp_path / 'outside'; outside.mkdir()
    alias = root / 'logs'
    if sys.platform == 'win32':
        result = subprocess.run(['cmd', '/d', '/c', 'mklink', '/J', str(alias), str(outside)], capture_output=True)
        assert result.returncode == 0
    else:
        alias.symlink_to(outside, target_is_directory=True)
    try:
        with d.session(root, 'gui') as log:
            d.record('operation.started'); log.flush()
        assert list(outside.iterdir()) == []
    finally:
        alias.rmdir() if sys.platform == 'win32' else alias.unlink()


def test_worker_error_has_safe_diagnostics_and_keeps_one_terminal(tmp_path, monkeypatch):
    d = diagnostics()
    from spt_desktop import worker
    def fail():
        raise ValueError('SYNTHETIC_PRIVATE_TAX_BODY')
    monkeypatch.setattr(worker, 'playwright_factory', fail)
    events = []
    with d.session(tmp_path, 'worker', job_id='test-worker') as log:
        result = worker.run_job('0000000000000001', '2025', tmp_path, 'test-worker', 'msedge', True,
                                events.append, lambda: False)
        assert log.flush()
    assert result == 1 and len([e for e in events if e['type'] == 'terminal']) == 1
    assert events[-1]['status'] == 'ERROR'
    errors = [r for r in records(tmp_path) if 'error' in r]
    assert errors and 'SYNTHETIC_PRIVATE_TAX_BODY' not in json.dumps(errors)
    assert '0000000000000001' not in json.dumps(records(tmp_path))


def test_controller_exit_mismatch_is_recorded_but_never_certified(tmp_path):
    d = diagnostics()
    from spt_desktop.controller import JobController
    from types import SimpleNamespace
    events = []
    controller = JobController(tmp_path, events.append)
    controller.active = True; controller.job_id = 'controller-fixture'
    controller.process = SimpleNamespace(stdin=None, stdout=None, stderr=None)
    controller._terminal = {'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                            'percent': 100, 'output': 'SYNTHETIC_PRIVATE_PATH'}
    with d.session(tmp_path, 'gui') as log:
        controller._finish(1)
        assert log.flush()
    assert events[-1]['status'] == 'ERROR' and events[-1]['output'] is None
    assert any(r['event'] == 'worker.finished' and r['status'] == 'ERROR' for r in records(tmp_path))


def test_worker_resources_explicitly_include_diagnostics_modules():
    from spt_desktop.runtime import WORKER_FILES
    assert {'spt_desktop/diagnostics.py', 'spt_desktop/diagnostic_store.py'} <= set(WORKER_FILES)


def test_frozen_report_requires_exercised_diagnostics():
    from support_build_reports import qt_report
    from build_desktop import validate_qt_report
    data = qt_report(); data.pop('diagnostics', None)
    with pytest.raises(RuntimeError, match='Qt self-test'):
        validate_qt_report(data)


@pytest.mark.parametrize('field', ['phase', 'status', 'operation', 'kind'])
def test_allowlisted_fields_still_reject_arbitrary_private_values(tmp_path, field):
    d = diagnostics()
    secret = 'SYNTHETIC_SECRET_INSIDE_ALLOWED_FIELD'
    with d.session(tmp_path, 'cli', level='DEBUG') as log:
        d.record('operation.started', **{field: secret})
        d.record(secret, message=secret)
        assert log.flush()
    assert secret not in json.dumps(records(tmp_path))


def test_retention_preserves_active_session_and_unrelated_hardlinks(tmp_path):
    d = diagnostics()
    active = d.DiagnosticLog(tmp_path, 'gui', max_files=3)
    active.record('operation.started'); assert active.flush()
    original = list((tmp_path / 'logs').glob('diag-*.jsonl'))[0]
    try:
        for _ in range(5):
            with d.DiagnosticLog(tmp_path, 'worker', max_files=3) as other:
                other.record('operation.started'); assert other.flush()
        assert original.is_file()
        assert len(list((tmp_path / 'logs').glob('diag-*.jsonl'))) <= 3
        active.record('operation.finished'); assert active.flush()
    finally:
        active.close()
    sentinel = tmp_path / 'outside'; sentinel.write_text('SYNTHETIC DO NOT TOUCH')
    link = tmp_path / 'logs' / ('diag-cli-' + 'a' * 32 + '-00000.jsonl')
    os.link(sentinel, link)
    os.utime(link, (0, 0))
    with d.DiagnosticLog(tmp_path, 'cli', max_files=3) as other:
        other.record('operation.started'); other.flush()
    assert sentinel.read_text() == 'SYNTHETIC DO NOT TOUCH' and link.exists()


def test_no_capacity_or_bad_root_disables_logging_not_the_operation(tmp_path, capsys):
    d = diagnostics()
    with d.DiagnosticLog(tmp_path, 'gui', max_files=1) as active:
        active.record('operation.started'); assert active.flush()
        with d.DiagnosticLog(tmp_path, 'worker', max_files=1) as blocked:
            blocked.record('operation.started'); blocked.flush()
        assert len(list((tmp_path / 'logs').glob('diag-*.jsonl'))) == 1
    bad = tmp_path / 'regular-file'; bad.write_text('SENTINEL')
    with d.session(bad, 'cli'):
        d.record('operation.started')
    assert bad.read_text() == 'SENTINEL' and capsys.readouterr() == ('', '')


def test_old_inactive_logs_expire_without_deleting_unrecognized_names(tmp_path):
    d = diagnostics()
    with d.DiagnosticLog(tmp_path, 'cli') as old:
        old.record('operation.started'); assert old.flush()
    old_files = list((tmp_path / 'logs').glob('diag-*.jsonl'))
    for path in old_files:
        os.utime(path, (0, 0))
    note = tmp_path / 'logs' / 'foreign.jsonl'; note.write_text('PRESERVE')
    with d.DiagnosticLog(tmp_path, 'gui') as fresh:
        fresh.record('operation.started'); assert fresh.flush()
    assert all(not path.exists() for path in old_files)
    assert note.read_text() == 'PRESERVE'


def test_close_returns_while_sink_is_stalled(tmp_path, monkeypatch):
    d = diagnostics()
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()
    original = d.SegmentStore.write
    def stalled(store, line):
        entered.set(); release.wait(10); return original(store, line)
    monkeypatch.setattr(d.SegmentStore, 'write', stalled)
    log = d.DiagnosticLog(tmp_path, 'gui')
    try:
        log.record('operation.started'); assert entered.wait(3)
        def close():
            log.close(timeout=0.05); closed.set()
        threading.Thread(target=close, daemon=True).start()
        assert closed.wait(0.5), 'Close cannot wait indefinitely for disk I/O'
    finally:
        release.set(); log.close()


@pytest.mark.parametrize('mode', ['INFO', 'OFF', 'BROKEN'])
def test_worker_protocol_stdout_is_identical_with_logs_off_on_or_failed(tmp_path, mode):
    diagnostics()
    code = r"""import io,json,sys
from pathlib import Path
from spt_desktop import worker,diagnostics
if sys.argv[2]=='BROKEN':
 def fail(*args): raise OSError('SYNTHETIC DISK ERROR PRIVATE')
 diagnostics.SegmentStore.write=fail
import threading
finished=threading.Event()
class Commands:
 sent=False
 def readline(self, *args):
  if not self.sent:
   self.sent=True
   return json.dumps({'job_id':'test-job','command':'start'})+'\n'
  finished.wait(10)
  return ''
sys.stdin=Commands()
def fake(*args,**kwargs):
 print('SYNTHETIC PRIVATE DIAGNOSTIC',file=sys.stderr)
 args[6]({'job_id':'test-job','type':'terminal','status':'BLOCKED','percent':0,'output':None})
 finished.set()
 return 3
worker.run_job=fake
raise SystemExit(worker.main(['--root',sys.argv[1],'--job-id','test-job','--npwp','0000000000000001','--year','2025']))
"""
    env = os.environ.copy(); env['SPT_LOG_LEVEL'] = 'OFF' if mode == 'OFF' else 'INFO'
    result = subprocess.run([sys.executable, '-c', code, str(tmp_path), mode], capture_output=True, text=True, env=env, timeout=20)
    assert result.returncode == 3
    assert result.stdout == json.dumps({'job_id':'test-job','type':'terminal','status':'BLOCKED','percent':0,'output':None})+'\n'
    assert result.stderr == 'SYNTHETIC PRIVATE DIAGNOSTIC\n'
    assert 'SYNTHETIC PRIVATE' not in json.dumps(records(tmp_path))
    if mode == 'INFO':
        assert records(tmp_path), 'Enabled logger must actually run in the parity case'
    elif mode == 'OFF':
        assert not (tmp_path / 'logs').exists()


def test_frozen_diagnostic_evidence_is_positive_and_fail_closed():
    from support_build_reports import qt_report
    from build_desktop import validate_qt_report
    data = qt_report(); data['diagnostics'] = {'schema': 1, 'safe_logging': True}
    validate_qt_report(data)
    for value in [None, {}, {'schema': 1, 'safe_logging': False}, {'schema': True, 'safe_logging': True}]:
        data['diagnostics'] = value
        with pytest.raises(RuntimeError, match='Qt self-test'):
            validate_qt_report(data)


def test_source_selftest_really_exercises_private_logging(tmp_path):
    from PySide6.QtWidgets import QApplication
    from spt_desktop.qt_self_test import self_test
    QApplication.instance() or QApplication([])
    target = tmp_path / 'selftest.json'
    assert self_test(target) == 0
    data = json.loads(target.read_text())
    assert data['diagnostics'] == {'schema': 1, 'safe_logging': True}


@pytest.mark.parametrize('level', ['INFO', 'OFF'])
def test_root_lookup_failure_cannot_prevent_cli_execution(tmp_path, monkeypatch, level):
    d = diagnostics()
    import coretax
    monkeypatch.setenv('SPT_LOG_LEVEL', level)
    monkeypatch.delenv('SPT_LOG_ROOT', raising=False)
    monkeypatch.setattr(d.sys, 'platform', 'linux')
    def unavailable_home(cls):
        raise RuntimeError('SYNTHETIC USER HOME UNAVAILABLE')
    monkeypatch.setattr(Path, 'home', classmethod(unavailable_home))
    monkeypatch.setattr(coretax, '_main', lambda argv: 42)
    assert coretax.main([]) == 42


def test_simultaneous_first_sessions_both_survive_directory_creation_race(tmp_path, monkeypatch):
    d = diagnostics()
    barrier = threading.Barrier(2)
    mkdir = Path.mkdir
    contenders = []
    def concurrent_creation(path, *args, **kwargs):
        if path == tmp_path / 'logs':
            contenders.append(threading.get_ident())
            barrier.wait(timeout=3)
        return mkdir(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'mkdir', concurrent_creation)
    first, second = d.DiagnosticLog(tmp_path, 'gui'), d.DiagnosticLog(tmp_path, 'worker')
    try:
        first.record('operation.started'); second.record('operation.started')
        assert first.flush() and second.flush()
    finally:
        first.close(); second.close()
    assert len(contenders) == 2 and len(set(contenders)) == 2
    assert len({r['session_id'] for r in records(tmp_path)}) == 2


def test_crashed_sessions_without_segments_do_not_leave_unbounded_leases(tmp_path):
    d = diagnostics()
    folder = tmp_path / 'logs'; folder.mkdir()
    stale = [folder / ('diag-cli-' + format(i, '032x') + '.active') for i in range(5)]
    for path in stale:
        path.touch()
    note = folder / 'unrelated.active'; note.write_text('PRESERVE')
    with d.DiagnosticLog(tmp_path, 'gui') as log:
        log.record('operation.started'); assert log.flush()
    assert all(not path.exists() for path in stale)
    assert note.read_text() == 'PRESERVE'


@pytest.mark.parametrize('mode', ['INFO', 'OFF', 'BROKEN'])
def test_cli_offline_output_is_unchanged_and_not_copied_to_logs(tmp_path, monkeypatch, capsys, mode):
    d = diagnostics()
    import coretax
    from support_runs import fixture_run
    run = fixture_run()
    source = tmp_path / 'source.json'; source.write_text(json.dumps(run), encoding='utf-8')
    destination = tmp_path / 'output'
    log_root = tmp_path / 'diagnostic'
    monkeypatch.setenv('SPT_LOG_ROOT', str(log_root))
    monkeypatch.setenv('SPT_LOG_LEVEL', 'OFF' if mode == 'OFF' else 'INFO')
    if mode == 'BROKEN':
        def fail(*args):
            raise OSError('SYNTHETIC PRIVATE DISK ERROR')
        monkeypatch.setattr(d.SegmentStore, 'write', fail)
    code = coretax.main(['--from-json', str(source), '--output', str(destination)])
    assert code == (0 if run['complete'] else 2)
    stdout, stderr = capsys.readouterr()
    assert stdout.startswith('Resume rebuilt and verified: ' + str((destination / 'resume.xlsx').resolve()) + '\n')
    assert stdout.count('SPT files: ') == 1 and stderr == ''
    data = json.dumps(records(log_root))
    assert run['npwp'] not in data and str(source) not in data and 'SYNTHETIC PRIVATE' not in data

@pytest.mark.parametrize('field', ['reason', 'expected_origin', 'observed_origin', 'submitted'])
@pytest.mark.parametrize('private', ['SYNTHETIC_ACCOUNT_AND_PASSWORD',
    'https://satu.intranet.pajak.go.id/login?token=SYNTHETIC_TOKEN'])
def test_auth_diagnostics_only_accept_fixed_categories(tmp_path, field, private):
    d = diagnostics()
    with d.session(tmp_path, 'worker') as log:
        assert d.record('auth.state', operation='login_check', phase='authentication',
                        reason='waiting_redirect', expected_origin='satu', observed_origin='coretax')
        assert d.record('auth.result', status='LOGIN_BLOCKED', reason='origin_mismatch',
                        expected_origin='coretax', observed_origin='satu', submitted=False)
        assert d.record('auth.result', **{field: private}, password=private, url=private)
        assert log.flush()
    rows = records(tmp_path)
    observed = next(row for row in rows if row['event'] == 'auth.state')
    assert (observed['reason'], observed['expected_origin'], observed['observed_origin']) == (
        'waiting_redirect', 'satu', 'coretax')
    result = next(row for row in rows if row['event'] == 'auth.result')
    assert result['reason'] == 'origin_mismatch' and result['submitted'] is False
    contaminated = [row for row in rows if row['event'] == 'auth.result'][-1]
    assert field not in contaminated and 'password' not in contaminated and 'url' not in contaminated
    assert private not in json.dumps(rows)


def test_auth_categories_do_not_stringify_untrusted_values(tmp_path):
    d = diagnostics()
    class Private:
        def __str__(self):
            raise AssertionError('Private values must not be stringified')
    with d.session(tmp_path, 'worker') as log:
        assert d.record('auth.result', reason=Private(), expected_origin=Private(),
                        observed_origin=Private(), submitted=Private())
        assert log.flush()
    row = next(row for row in records(tmp_path) if row['event'] == 'auth.result')
    assert not {'reason', 'expected_origin', 'observed_origin', 'submitted'} & row.keys()


def test_source_and_frozen_diagnostic_selftest_exercises_auth_categories(tmp_path):
    d = diagnostics()
    assert d.self_test(tmp_path) == {'schema': 1, 'safe_logging': True}
    rows = records(tmp_path)
    state = next((r for r in rows if r['event'] == 'auth.state'), None)
    result = next((r for r in rows if r['event'] == 'auth.result'), None)
    assert state is not None and result is not None
    assert state['reason'] == 'waiting_redirect' and state['expected_origin'] == 'satu'
    assert state['observed_origin'] == 'coretax'
    assert result['reason'] == 'origin_mismatch' and result['status'] == 'LOGIN_BLOCKED'
    assert result['submitted'] is False



@pytest.mark.parametrize(('result', 'trigger'), [
    ('started', 'automatic'), ('already_pending', 'manual'),
    ('deferred_active', 'automatic'), ('invalid_build', 'manual'),
    ('up_to_date', 'automatic'), ('update_available', 'manual'),
    ('unavailable', 'automatic'), ('notice_deferred', 'automatic'),
])
def test_update_check_diagnostics_keep_only_bounded_safe_fields(tmp_path, result, trigger):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_UPDATE_URL_OR_TOKEN'
    with d.session(tmp_path, 'gui') as log:
        d.record('update.check', update_check_result=result, update_check_trigger=trigger,
                 duration_ms=123.456, url=secret, manifest=secret, commit=secret,
                 run_id=secret, exception=ValueError(secret), message=secret)
        d.record('update.check', update_check_result=secret, update_check_trigger=secret,
                 duration_ms=float('nan'), body=secret)
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'update.check']
    assert len(events) == 2
    assert events[0]['update_check_result'] == result
    assert events[0]['update_check_trigger'] == trigger
    assert events[0]['duration_ms'] == 123.46
    assert 'update_check_result' not in events[1]
    assert 'update_check_trigger' not in events[1]
    assert 'duration_ms' not in events[1]
    assert secret not in json.dumps(events)


def test_update_check_diagnostics_reject_objects_and_out_of_range_duration(tmp_path):
    d = diagnostics()

    class Untrusted:
        def __str__(self):
            raise AssertionError('Update diagnostics must not stringify unknown data')

    with d.session(tmp_path, 'gui') as log:
        for bad in (Untrusted(), True, None, 42, 'PRIVATE'):
            d.record('update.check', update_check_result=bad, update_check_trigger=bad,
                     duration_ms=-1, extra=bad)
        d.record('update.check', update_check_result='up_to_date',
                 update_check_trigger='automatic', duration_ms=604_800_001)
        assert log.flush()
    events = [row for row in records(tmp_path) if row['event'] == 'update.check']
    assert len(events) == 6
    assert all('duration_ms' not in row for row in events)
    assert all('update_check_result' not in row for row in events[:5])
    assert all('update_check_trigger' not in row for row in events[:5])

@pytest.mark.parametrize('step', [
    'size_action', 'pilot_guard', 'first_lookup', 'first_click', 'first_idle',
    'first_navigation', 'previous_rewind', 'previous_stop_check',
    'previous_lookup', 'previous_state', 'previous_click',
    'previous_idle', 'previous_verify', 'previous_limit_lookup',
    'total_pre_read',
])
def test_large_dom_reset_diagnostic_only_emits_fixed_bounded_metadata(tmp_path, step):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_DOM_RESET_MARKER'
    with d.session(tmp_path, 'worker') as log:
        d.record('table.reset_timing', table_reset_step=step, duration_ms=120000.1234,
                 count=7, form_ordinal=4, table_ordinal=3,
                 url=private, response=private, marker=private, request=private,
                 headers=private, body=private)
        d.record('table.reset_timing', table_reset_step=private,
                 duration_ms=float('inf'), count=-1, source_total=private,
                 form_ordinal=True, table_ordinal=private)
        assert log.flush()
    entries = [row for row in records(tmp_path) if row['event'] == 'table.reset_timing']
    assert len(entries) == 2
    assert entries[0]['table_reset_step'] == step
    assert entries[0]['duration_ms'] == 120000.12
    assert entries[0]['count'] == 7
    assert entries[0]['form_ordinal'] == 4 and entries[0]['table_ordinal'] == 3
    assert 'table_reset_step' not in entries[1]
    assert 'duration_ms' not in entries[1]
    assert 'count' not in entries[1]
    assert 'form_ordinal' not in entries[1]
    assert 'table_ordinal' not in entries[1]
    assert private not in json.dumps(entries)


def test_large_dom_reset_diagnostic_does_not_stringify_untrusted_fields(tmp_path, monkeypatch):
    d = diagnostics()
    # Keep the real sink and its flush contract.
    gc.collect()
    written = threading.Event()
    original_write = d.SegmentStore.write

    def observe_write(store, line):
        original_write(store, line)
        if json.loads(line)['event'] == 'table.reset_timing':
            written.set()

    monkeypatch.setattr(d.SegmentStore, 'write', observe_write)

    class Untrusted:
        def __str__(self):
            raise AssertionError('Reset diagnostics cannot stringify private objects')

    with d.session(tmp_path, 'worker', level='INFO') as log:
        assert d.record('table.reset_timing', table_reset_step=Untrusted(),
                        duration_ms=-1, count=True, request=Untrusted())
        assert written.wait(10), 'The real writer did not persist the reset event'
        assert log.flush()
    event, = [row for row in records(tmp_path) if row['event'] == 'table.reset_timing']
    assert 'table_reset_step' not in event
    assert 'duration_ms' not in event
    assert 'count' not in event


def test_dom_rpc_probe_schema_admits_only_bounded_timings_and_fixed_states(tmp_path):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_DOM_TIMING_SENTINEL'
    with d.session(tmp_path, 'worker') as log:
        d.record('table.browser_rpc_probe', table_rpc_stage='before_previous_lookup',
                 table_rpc_state='absent', form_ordinal=4, table_ordinal=3,
                 duration_ms=110000, table_rpc_renderer_ms=0.6,
                 table_rpc_residual_ms=109999.4, url=secret, selector=secret,
                 html=secret, headers=secret, body=secret, control=secret)
        d.record('table.browser_rpc_probe', table_rpc_stage=secret,
                 table_rpc_state=secret, table_rpc_renderer_ms=secret,
                 table_rpc_residual_ms=-1, duration_ms=float('nan'),
                 form_ordinal=True, table_ordinal=10_000_001)
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']
    assert len(rows) == 2
    assert rows[0]['table_rpc_stage'] == 'before_previous_lookup'
    assert rows[0]['table_rpc_state'] == 'absent'
    assert rows[0]['table_rpc_renderer_ms'] == 0.6
    assert rows[0]['table_rpc_residual_ms'] == 109999.4
    assert rows[0]['duration_ms'] == 110000
    assert not {'table_rpc_stage', 'table_rpc_state', 'table_rpc_renderer_ms',
                'table_rpc_residual_ms', 'duration_ms', 'form_ordinal',
                'table_ordinal'} & rows[1].keys()
    assert secret not in json.dumps(rows)


@pytest.mark.parametrize('value,enabled', [('1', True), ('0', False),
                                           ('true', False), ('', False)])
@pytest.mark.parametrize('terminal_status', ['COMPLETE', 'PARTIAL'])
def test_dom_rpc_probe_run_is_labeled_at_start_and_terminal_even_without_probes(
        tmp_path, monkeypatch, value, enabled, terminal_status):
    d = diagnostics()
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', value)
    with d.session(tmp_path, 'worker', level='INFO') as log:
        # Caller-supplied flags must never override trusted run provenance.
        d.record('operation.started', table_rpc_probe_enabled=not enabled)
        d.record('operation.finished', status=terminal_status,
                 table_rpc_probe_enabled=not enabled)
        assert log.flush()
    rows = records(tmp_path)
    tagged = [r for r in rows if r['event'] in (
        'session.started', 'operation.started', 'operation.finished',
        'session.closed')]
    assert len(tagged) == 4
    assert [r['table_rpc_probe_enabled'] for r in tagged] == [enabled] * 4
    assert next(r for r in tagged if r['event'] == 'operation.finished')[
        'status'] == terminal_status
    assert not any(r['event'] == 'table.browser_rpc_probe' for r in rows)


@pytest.mark.parametrize('role', ['gui', 'cli'])
def test_dom_rpc_probe_run_marker_is_worker_scoped_not_caller_supplied(
        tmp_path, monkeypatch, role):
    d = diagnostics()
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    with d.session(tmp_path, role, level='INFO') as log:
        d.record('operation.started', table_rpc_probe_enabled=True)
        d.record('operation.finished', status='PARTIAL',
                 table_rpc_probe_enabled=True)
        assert log.flush()
    rows = records(tmp_path)
    assert all('table_rpc_probe_enabled' not in r for r in rows)


def test_passive_existing_rpc_timing_fields_are_strictly_allowlisted(tmp_path):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_RPC_STRING'
    with d.session(tmp_path, 'worker') as log:
        d.record('table.existing_rpc_timing',
                 table_existing_rpc_stage='cursor_snapshot',
                 table_existing_rpc_outcome='returned',
                 duration_ms=56087.42, table_rpc_thread_cpu_ms=0.6,
                 table_rpc_renderer_ms=0.3, table_rpc_residual_ms=56087.12,
                 form_ordinal=4, table_ordinal=3, url=private,
                 selector=private, result=private, body=private, html=private)
        d.record('table.existing_rpc_timing',
                 table_existing_rpc_stage=private,
                 table_existing_rpc_outcome=private,
                 duration_ms=-1, table_rpc_thread_cpu_ms=private,
                 table_rpc_renderer_ms=float('nan'), table_rpc_residual_ms=-8,
                 form_ordinal=True, table_ordinal=10000001, body=private)
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert len(rows) == 2
    assert rows[0]['table_existing_rpc_stage'] == 'cursor_snapshot'
    assert rows[0]['table_existing_rpc_outcome'] == 'returned'
    assert rows[0]['table_rpc_thread_cpu_ms'] == 0.6
    assert rows[0]['table_rpc_renderer_ms'] == 0.3
    assert rows[0]['table_rpc_residual_ms'] == 56087.12
    assert not ({'table_existing_rpc_stage', 'table_existing_rpc_outcome',
                 'duration_ms', 'table_rpc_thread_cpu_ms',
                 'table_rpc_renderer_ms', 'table_rpc_residual_ms',
                 'form_ordinal', 'table_ordinal'} & rows[1].keys())
    assert private not in json.dumps(rows)


def test_pilot_label_rpc_stage_accepts_only_exact_diagnostic_enum(tmp_path):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_PILOT_SELECTOR'
    with d.session(tmp_path, 'worker') as log:
        d.record('table.existing_rpc_timing',
                 table_existing_rpc_stage='pilot_label_lookup',
                 table_existing_rpc_outcome='returned',
                 duration_ms=55080.5, table_rpc_thread_cpu_ms=0,
                 table_host_cpu_state='unavailable',
                 form_ordinal=4, table_ordinal=3,
                 selector=private, body=private)
        d.record('table.existing_rpc_timing',
                 table_existing_rpc_stage=private,
                 table_existing_rpc_outcome='returned',
                 selector=private, body=private)
        assert log.flush()
    rows = [r for r in records(tmp_path)
            if r['event'] == 'table.existing_rpc_timing']
    assert len(rows) == 2
    assert rows[0]['table_existing_rpc_stage'] == 'pilot_label_lookup'
    assert rows[0]['table_host_cpu_state'] == 'unavailable'
    assert rows[0]['duration_ms'] == 55080.5
    assert 'table_existing_rpc_stage' not in rows[1]
    assert private not in json.dumps(rows)


@pytest.mark.parametrize('value,enabled', [
    ('1', True), ('0', False), ('true', False),
    (' 1', False), ('', False), (None, False)])
def test_gui_host_cpu_start_marker_is_immutable_and_exact(
        tmp_path, monkeypatch, value, enabled):
    d = diagnostics()
    # Keep the real sink and its flush contract.
    gc.collect()
    private = 'SYNTHETIC_PRIVATE_ENVIRONMENT_CONTENT'
    if value is None:
        monkeypatch.delenv('SPT_DIAG_HOST_CPU', raising=False)
    else:
        monkeypatch.setenv('SPT_DIAG_HOST_CPU', value)
    with d.session(tmp_path, 'gui') as log:
        # A caller cannot override the snapshot of GUI initialization.
        d.record('session.started', table_host_cpu_gui_start_enabled=not enabled,
                 table_host_cpu_gui_at_spawn=True,
                 table_host_cpu_worker_env_enabled=True, raw_environment=private)
        d.record('operation.started', table_host_cpu_gui_at_spawn=True,
                 table_host_cpu_worker_env_enabled=True, raw_environment=private)
        assert log.flush()
    rows = records(tmp_path)
    starts = [r for r in rows if r['event'] == 'session.started']
    assert len(starts) == 2
    assert all(r['table_host_cpu_gui_start_enabled'] is enabled for r in starts)
    assert all('table_host_cpu_gui_at_spawn' not in r for r in starts)
    assert all('table_host_cpu_worker_env_enabled' not in r for r in starts)
    assert all('table_host_cpu_gui_at_spawn' not in r
               for r in rows if r['event'] == 'operation.started')
    assert private not in json.dumps(rows)


def test_worker_spawn_markers_accept_only_gui_booleans(tmp_path):
    d = diagnostics()
    private = 'SYNTHETIC_PRIVATE_WORKER_ENV'
    class Untrusted:
        def __bool__(self):
            raise TypeError('must not coerce diagnostic marker')
    with d.session(tmp_path, 'gui') as log:
        d.record('worker.spawned', table_host_cpu_gui_at_spawn=True,
                 table_host_cpu_worker_env_enabled=False,
                 env=private, command_line=private)
        d.record('worker.spawned', table_host_cpu_gui_at_spawn='1',
                 table_host_cpu_worker_env_enabled=Untrusted(), env=private)
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'worker.spawned']
    assert len(rows) == 2
    assert rows[0]['table_host_cpu_gui_at_spawn'] is True
    assert rows[0]['table_host_cpu_worker_env_enabled'] is False
    assert 'table_host_cpu_gui_at_spawn' not in rows[1]
    assert 'table_host_cpu_worker_env_enabled' not in rows[1]
    assert private not in json.dumps(rows)
    other = tmp_path / 'worker'
    with d.session(other, 'worker') as log:
        d.record('worker.spawned', table_host_cpu_gui_at_spawn=True,
                 table_host_cpu_worker_env_enabled=True)
        assert log.flush()
    worker_rows = [r for r in records(other) if r['event'] == 'worker.spawned']
    assert all('table_host_cpu_gui_at_spawn' not in r and
               'table_host_cpu_worker_env_enabled' not in r for r in worker_rows)


def test_host_cpu_event_schema_and_run_marker_are_bounded(tmp_path, monkeypatch):
    d = diagnostics()
    secret = 'SYNTHETIC_PRIVATE_HOST_CPU_VALUE'
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', '1')
    with d.session(tmp_path, 'worker') as log:
        d.record('table.existing_rpc_timing', table_host_cpu_state='paired',
                 table_rpc_direct_child_cpu_ms=1.237,
                 table_rpc_nested_child_cpu_ms=5.778,
                 table_existing_rpc_stage='cursor_snapshot',
                 form_ordinal=4, table_ordinal=3,
                 pid=secret, process_name=secret, command_line=secret,
                 process_path=secret, request_body=secret)
        d.record('table.existing_rpc_timing', table_host_cpu_state=secret,
                 table_rpc_direct_child_cpu_ms=-1,
                 table_rpc_nested_child_cpu_ms=secret)
        d.record('operation.started', table_host_cpu_enabled=False)
        assert log.flush()
    rows = records(tmp_path)
    start, = [r for r in rows if r['event'] == 'session.started']
    operation, = [r for r in rows if r['event'] == 'operation.started']
    assert start['table_host_cpu_enabled'] is True
    assert operation['table_host_cpu_enabled'] is True
    cpu_rows = [r for r in rows if r['event'] == 'table.existing_rpc_timing']
    assert cpu_rows[0]['table_host_cpu_state'] == 'paired'
    assert cpu_rows[0]['table_rpc_direct_child_cpu_ms'] == 1.24
    assert cpu_rows[0]['table_rpc_nested_child_cpu_ms'] == 5.78
    assert 'table_host_cpu_state' not in cpu_rows[1]
    assert 'table_rpc_direct_child_cpu_ms' not in cpu_rows[1]
    assert 'table_rpc_nested_child_cpu_ms' not in cpu_rows[1]
    assert secret not in json.dumps(rows)


def test_passive_rpc_dispatch_pair_budget_and_failed_observer(tmp_path, monkeypatch):
    import coretax_browser as driver

    d = diagnostics()
    slots = [0]
    with d.session(tmp_path, 'worker') as log:
        for _ in range(driver.PASSIVE_RPC_MAX_EVENTS_PER_TABLE + 2):
            with driver._timed_existing_rpc('cursor_turn', 3, 500, slots):
                pass
        assert log.flush()
    rows = records(tmp_path)
    starts = [row for row in rows if row['event'] == 'table.existing_rpc_started']
    ends = [row for row in rows if row['event'] == 'table.existing_rpc_timing']
    assert len(starts) == len(ends) == 48
    assert [row['table_rpc_sequence'] for row in starts] == list(range(1, 49))
    assert [row['table_rpc_sequence'] for row in ends] == list(range(1, 49))
    assert all(a['sequence'] < b['sequence'] for a, b in zip(starts, ends))

    def unavailable(*args, **kwargs):
        raise OSError('Synthetic logger failure')

    monkeypatch.setattr(driver.diagnostics, 'active', lambda: True)
    monkeypatch.setattr(driver.diagnostics, 'record', unavailable)
    with pytest.raises(driver.CaptureCancelled, match='synthetic stop'):
        with driver._timed_existing_rpc('cursor_turn', 3, 500, [0]):
            raise driver.CaptureCancelled('synthetic stop')


def test_rpc_dispatch_pair_index_is_strictly_bounded(tmp_path):
    d = diagnostics()
    with d.session(tmp_path, 'worker') as log:
        for value in (1, 48, 0, 49, True, 'PRIVATE'):
            d.record('table.existing_rpc_started',
                     table_existing_rpc_stage='cursor_turn', table_rpc_sequence=value)
        assert log.flush()
    rows = [row for row in records(tmp_path)
            if row['event'] == 'table.existing_rpc_started']
    assert [row.get('table_rpc_sequence') for row in rows] == [
        1, 48, None, None, None, None]


def test_kkp_rpc_profile_fields_accept_only_bounded_numeric_values():
    from spt_desktop.diagnostics import _safe_fields

    fields = _safe_fields({'kkp_eval_ms': 10.123, 'kkp_script_ms': 'private',
                           'kkp_fetch_ms': float('nan'), 'kkp_fetch_body_ms': True,
                           'kkp_fetch_headers_ms': -1, 'kkp_guard_rpc_ms': 604800001,
                           'kkp_guard_renderer_ms': 1.234, 'kkp_guard_residual_ms': 2.0})
    assert fields == {'kkp_eval_ms': 10.12, 'kkp_guard_renderer_ms': 1.23,
                      'kkp_guard_residual_ms': 2.0}


def test_kkp_visibility_and_resource_profile_rejects_untrusted_fields():
    from spt_desktop.diagnostics import _safe_fields

    assert _safe_fields({'kkp_visibility_start': 'visible', 'kkp_visibility_end': 'private',
                         'kkp_focus_start': False, 'kkp_focus_end': 1,
                         'kkp_resource_state': 'matched', 'kkp_response_chars': 123,
                         'kkp_resource_encoded_bytes': True, 'kkp_resource_decoded_bytes': 2 ** 31,
                         'kkp_resource_ttfb_ms': 1.234, 'kkp_body_await_residual_ms': float('inf'),
                         'resource_url': 'private'}) == {
        'kkp_visibility_start': 'visible', 'kkp_focus_start': False,
        'kkp_resource_state': 'matched', 'kkp_response_chars': 123, 'kkp_resource_ttfb_ms': 1.23}
