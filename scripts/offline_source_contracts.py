"""Developer-only offline source-contract report; never grants source admission.

Run from the repository root with python -m scripts.offline_source_contracts.
Only fixed synthetic pytest selectors are accepted. No live capture, credentials,
caller-supplied files, runtime pin overlays, or portal requests are inputs.
"""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import NamedTuple


class Check(NamedTuple):
    code: str
    family: str
    mode: str
    category: str
    selector: str
    minimum: int
    roles: tuple
    fixtures: tuple


def _check(code, family, mode, category, module, function, minimum=1, roles=(), fixtures=()):
    return Check(code, family, mode, category, 'tests/' + module + '.py::' + function,
                 minimum, roles, tuple('tests/' + name + '.py' for name in fixtures))


# Explicit reviewed test inventory, not discovery of arbitrary captures or tests.
# A role denotes the contract under test, not proof that a live build is admitted.
_CIT = ('main', 'cit', 'vendor')
_L1 = ('main', 'l1')
_L2 = ('main', 'l2')
_L3 = ('main', 'l3')
CHECKS = (
    _check('badan-induk-parity', 'badan', 'mapping', 'identity',
           'test_induk_identity_parity', 'test_induk_identity_declarations_match_in_order', roles=_CIT),
    _check('badan-induk-drift', 'badan', 'mapping', 'identity',
           'test_induk_identity_parity', 'test_one_sided_identity_drift_is_detected', 12, _CIT),
    _check('badan-primary', 'badan', 'native', 'ownership',
           'test_json_adapter', 'test_primary_shape_never_replaces_trusted_endpoint_and_request_binding', 3, _CIT),
    _check('badan-required', 'badan', 'native', 'required-field',
           'test_json_adapter', 'test_missing_verified_source_or_form_binding_is_safe_ineligible', 7, _CIT),
    _check('badan-presence', 'badan', 'native', 'optional-null',
           'test_json_adapter', 'test_missing_payload_is_not_manufactured_as_explicit_null_source', 4, _CIT),
    _check('badan-grid', 'badan', 'native', 'count',
           'test_json_adapter', 'test_unproven_grid_pages_are_ineligible_not_counted_as_complete', 5, _CIT),
    _check('badan-empty-grid', 'badan', 'native', 'valid-empty',
           'test_json_adapter', 'test_empty_grid_is_complete_only_with_explicit_bound_zero_total', 2, _CIT),
    _check('badan-control-l10c', 'badan', 'native', 'control',
           'test_corporate_l10c_controls', 'test_v2_independent_contract_refuses_mutated_control_evidence', roles=_CIT),
    _check('badan-control-l11b', 'badan', 'native', 'type',
           'test_corporate_l11b_controls', 'test_nonboolean_source_still_refuses', 3, _CIT),
    _check('badan-build', 'badan', 'native', 'build',
           'test_corporate_l11b_controls', 'test_rotated_pins_cannot_grant_control_permission', roles=_CIT),
    _check('badan-dom-headers', 'badan', 'dom', 'mapping',
           'test_corporate_dom_attachment_headers', 'test_dom_header_contract_preserves_original_layout', 11,
           fixtures=('test_corporate_dom_total_footer',)),
    _check('badan-dom-control', 'badan', 'dom', 'control',
           'test_corporate_dom_attachment_headers', 'test_dom_header_refusal_leaves_both_controls_and_layout_unchanged',
           fixtures=('test_corporate_dom_total_footer',)),
    _check('badan-retained-mapping', 'badan', 'mapping', 'reviewed-omission',
           'test_corporate_mapping_extensions', 'test_retained_evidence_classification_does_not_clear_mapping', 6, _CIT),
    _check('pph21-native', 'pph21', 'native', 'catalog',
           'test_pph21_json_projection', 'test_complete_attempt_projects_all_forms_rows_footers_and_preserves_original_sources',
           roles=_L1, fixtures=('support/pph21_projection_fixture', 'masa_json_fixtures')),
    _check('pph21-mapping', 'pph21', 'native', 'mapping',
           'test_pph21_json_projection', 'test_json_sections_export_all_five_clean_sheets_with_money_numeric_and_identifiers_text',
           roles=_L1, fixtures=('support/pph21_projection_fixture', 'masa_json_fixtures', 'test_pph21_template')),
    _check('pph21-grid', 'pph21', 'native', 'required-grid',
           'test_pph21_json_projection', 'test_incomplete_or_unreviewed_projection_stays_ineligible',
           roles=_L1, fixtures=('support/pph21_projection_fixture', 'masa_json_fixtures')),
    _check('pph21-build', 'pph21', 'native', 'build',
           'test_pph21_observer_gates', 'test_pph21_refresh_needs_both_loaded_role_digests', roles=_L1),
    _check('pph21-branch', 'pph21', 'native', 'valid-empty',
           'test_pph21_branch_summary', 'test_branch_summary_complete_native_workbook', 3, _L1,
           ('support/pph21_projection_fixture', 'masa_json_fixtures')),
    _check('pph21-branch-drift', 'pph21', 'native', 'type',
           'test_offline_source_drift_fixtures', 'test_branch_required_schema_drift_refuses_native', 5, _L1,
           ('test_pph21_branch_summary', 'support/pph21_projection_fixture', 'masa_json_fixtures')),
    _check('pph21-branch-ownership', 'pph21', 'native', 'ownership',
           'test_pph21_branch_summary', 'test_branch_summary_rejects_unproved_or_contradictory_evidence', 14, _L1,
           ('support/pph21_projection_fixture', 'masa_json_fixtures')),
    _check('pph21-branch-dom', 'pph21', 'dom', 'mapping',
           'test_pph21_branch_summary', 'test_unreviewed_branch_dom_table_retains_raw_evidence',
           fixtures=('support/pph21_projection_fixture', 'masa_json_fixtures')),
    _check('ppn-native', 'ppn', 'native', 'mapping',
           'test_ppn_json_choice_guards', 'test_complete_native_packet_choice_reaches_final_compact_saved_workbook',
           roles=_L2, fixtures=('masa_projection_fixture', 'test_ppn_json_amendment')),
    _check('ppn-required', 'ppn', 'native', 'required-field',
           'test_ppn_json_choice_guards', 'test_missing_normal_primary_status_cannot_certify_submitted_lifecycle',
           roles=_L2, fixtures=('masa_projection_fixture', 'test_ppn_json_amendment')),
    _check('ppn-enum', 'ppn', 'native', 'enum',
           'test_ppn_json_choice_guards', 'test_unproved_choice_dependencies_do_not_gain_native_eligibility',
           roles=_L2, fixtures=('masa_projection_fixture', 'test_ppn_json_amendment')),
    _check('ppn-build', 'ppn', 'native', 'build',
           'test_ppn_json_choice_guards', 'test_reviewed_active_calendar_passes_complete_native_adapter',
           roles=_L2, fixtures=('masa_projection_fixture', 'test_ppn_json_amendment')),
    _check('unifikasi-native', 'unifikasi', 'native', 'catalog',
           'test_unifikasi_json_pipeline', 'test_full_native_projection_includes_source_labels_and_all_forms', 4, _L3,
           ('support/unifikasi_projection_fixture',)),
    _check('unifikasi-control', 'unifikasi', 'native', 'control',
           'test_unifikasi_json_pipeline', 'test_incomplete_declaration_options_cannot_claim_native_coverage', 3, _L3,
           ('support/unifikasi_projection_fixture',)),
    _check('unifikasi-reference', 'unifikasi', 'native', 'ownership',
           'test_unifikasi_json_pipeline', 'test_missing_reference_custody_never_grants_native_coverage', 3, _L3,
           ('support/unifikasi_projection_fixture',)),
    _check('masa-build', 'masa', 'native', 'build',
           'test_ppn_json_choice_guards', 'test_masa_refresh_refuses_fetch_only_assets', 3,
           ('main', 'l2', 'l3')),
    _check('masa-observed-catalog', 'masa', 'native', 'catalog',
           'test_masa_json_observer', 'test_all_masa_tabs_bind_real_requests_without_reading_tax_values', 4,
           ('main', 'l2', 'l3'), ('masa_observer_fixture', 'support_masa_native')),
    _check('masa-observed-drift', 'masa', 'native', 'required-grid',
           'test_masa_json_observer', 'test_unknown_or_incomplete_structure_never_claims_observed_coverage', 11,
           ('main', 'l2'), ('masa_observer_fixture', 'support_masa_native')),
    _check('masa-observed-owner', 'masa', 'native', 'ownership',
           'test_masa_json_observer', 'test_source_contradictions_fail_closed_even_without_build_eligibility', 4,
           ('main', 'l2'), ('masa_observer_fixture', 'support_masa_native')),
    _check('capture-failed-request', 'shared', 'native', 'incomplete',
           'test_json_capture', 'test_failed_request_logs_only_fixed_endpoint_role', 17,
           fixtures=('support_json_network',)),
    _check('publication-status', 'shared', 'publication', 'complete-partial',
           'test_json_output_folder', 'test_new_desktop_publishes_only_workbooks_with_private_evidence', 3),
    _check('publication-custody', 'shared', 'publication', 'ownership',
           'test_json_output_folder', 'test_new_desktop_refuses_modified_original_private_json'),
    _check('publication-stop', 'shared', 'publication', 'incomplete',
           'test_cli_failure_recovery', 'test_capture_failure_checkpoints_partial_without_retrying_export', 2),
)
_MAX_NODES = 2048
_PHASES = ('setup', 'call', 'teardown')


def _hash_sources(root, paths):
    digest = hashlib.sha256()
    for path in sorted(set(paths)):
        # Normalize only checkout line endings, never source payloads.
        data = (root / path).read_text(encoding='utf-8').encode('utf-8')
        digest.update(path.encode('utf-8') + b'\0' + data + b'\0')
    return digest.hexdigest()


def provenance(root):
    return {
        'fixture_version': 1,
        'reviewed_bundle_sha256': _hash_sources(root, ('resources/build-pins.json',)),
        'fixture_sha256': {check.code: _hash_sources(root, (check.selector.split('::')[0], *check.fixtures))
                           for check in CHECKS},
    }


class Recorder:
    """Store only selected node identity internally, with bounded phase counts."""

    def __init__(self, checks=CHECKS):
        self.checks = checks
        self.selected = {}
        self.phases = {}
        self.invalid = False

    def pytest_collection_finish(self, session):
        self.selected = {}
        if len(session.items) > _MAX_NODES:
            self.invalid = True
            return
        for item in session.items:
            node = item.nodeid
            matches = [c.code for c in self.checks
                       if node == c.selector or node.startswith(c.selector + '[')]
            if len(matches) != 1 or node in self.selected:
                self.invalid = True
                continue
            self.selected[node] = matches[0]

    def pytest_runtest_logreport(self, report):
        if report.nodeid not in self.selected or report.when not in _PHASES:
            self.invalid = True
            return
        key = (report.nodeid, report.when)
        if key in self.phases:
            self.invalid = True
            return
        if report.outcome == 'failed':
            self.phases[key] = 'failed'
        elif report.outcome == 'passed' and not hasattr(report, 'wasxfail'):
            self.phases[key] = 'passed'
        else:
            self.phases[key] = 'unverified'

    def results(self):
        rows = []
        counts = Counter(self.selected.values())
        for check in self.checks:
            verified = 0
            failed = False
            for node, code in self.selected.items():
                if code != check.code:
                    continue
                phases = [self.phases.get((node, phase)) for phase in _PHASES]
                failed |= 'failed' in phases
                verified += phases == ['passed'] * 3
            selected = counts[check.code]
            status = ('failed' if failed else 'verified'
                      if not self.invalid and selected >= check.minimum and verified == selected
                      else 'unverified')
            rows.append({'code': check.code, 'family': check.family, 'mode': check.mode,
                         'category': check.category, 'roles': list(check.roles),
                         'expected_minimum': check.minimum, 'selected': selected,
                         'verified': verified, 'status': status})
        return rows


def success(exitcode, rows):
    return exitcode == 0 and bool(rows) and all(row['status'] == 'verified' for row in rows)


def main():
    if len(sys.argv) != 1:
        print('Usage: python -m scripts.offline_source_contracts', file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[1]
    recorder = Recorder()
    try:
        if Path.cwd().resolve() != root:
            raise ValueError('wrong working directory')
        evidence = provenance(root)
        import pytest
        # Disable terminal and cache output; never copy test IDs, assertion
        # text, captured stdout, exceptions, private paths or source values.
        with open(os.devnull, 'w', encoding='utf-8') as sink:
            with redirect_stdout(sink), redirect_stderr(sink):
                exitcode = pytest.main(['-o', 'addopts=', '-p', 'no:terminal',
                                        '-p', 'no:cacheprovider',
                                        *[c.selector for c in CHECKS]], plugins=[recorder])
        rows = recorder.results()
        ok = success(exitcode, rows)
        result = {'schema_version': 1, 'scope': 'synthetic-offline-only',
                  'status': 'verified' if ok else 'unverified',
                  'provenance': evidence, 'checks': rows}
    except Exception:
        ok = False
        result = {'schema_version': 1, 'scope': 'synthetic-offline-only',
                  'status': 'unverified', 'reason': 'report_unavailable'}
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
