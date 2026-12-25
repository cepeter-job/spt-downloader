"""Jalankan subset Linux yang ditinjau dan seluruh pengujian regresi Windows."""
import argparse
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
import time


# Hanya modul portable yang telah ditinjau masuk jalur Linux tambahan. Windows
# selalu menjalankan seluruh tes, termasuk cabang khusus OS di modul portable.
PORTABLE_FILES = frozenset({
    'tests/test_branch_cleanup.py',
    'tests/test_browser_safety.py',
    'tests/test_ci_artifacts.py',
    'tests/test_ci_python_cache.py',
    'tests/test_ci_routing.py',
    'tests/test_ci_sharding.py',
    'tests/test_ci_four_shard_timing.py',
    'tests/test_coverage_ratchet.py',
    'tests/test_complexity_ratchet.py',
    'tests/test_length_ratchet.py',
    'tests/test_quality_inventory.py',
    'tests/test_workflow_contracts.py',
    'tests/test_dependency_locks.py',
    'tests/test_desktop_build.py',
    'tests/test_desktop_credentials.py',
    'tests/test_desktop_gui.py',
    'tests/test_desktop_lifecycle_audit.py',
    'tests/test_desktop_login_binding.py',
    'tests/test_desktop_login_check_transport.py',
    'tests/test_desktop_login_home.py',
    'tests/test_desktop_orchestration.py',
    'tests/test_desktop_output.py',
    'tests/test_desktop_runtime.py',
    'tests/test_desktop_worker.py',
    'tests/test_export_safety.py',
    'tests/test_exporter.py',
    'tests/test_output_safety.py',
    'tests/test_period_layout.py',
    'tests/test_split_output.py',
})
WINDOWS_TESTS = frozenset({
    'tests/test_ci_python_cache.py::test_real_windows_cold_install_and_tar_restore_reuse_the_exact_python',
    'tests/test_desktop_gui.py::test_simple_window_controls_and_partial_progress_are_real_tkinter',
})


def workload_for(nodeid):
    normalized = nodeid.replace('\\', '/')
    test = normalized.split('[', 1)[0]
    return ('portable' if normalized.split('::', 1)[0] in PORTABLE_FILES
            and test not in WINDOWS_TESTS else 'windows')


# Empirical, exact-node rebalancing for the two Windows shards.
# Baseline: successful main run 40449321039 on 2026-10-27; shard-0 was
# 1056.48s, shard-1 968.73s. These four shard-0 cases totalled ~42s.
# Moving ~42s between shards can reduce the ~88s gap without redistributing
# the other 6,375 collected tests or changing serial Windows coverage.
# Update only with measured successful-run evidence; unknown/renamed node IDs
# continue to use the stable hash partition.
_TIMED_SHARD_ONE = frozenset({
    'tests/test_corporate_template_layout.py::test_binding_stage_preserves_reference_geometry_and_approved_styles',
    'tests/test_desktop_dialog_layout.py::test_selection_reflow_preserves_data_and_owned_resources',
    'tests/test_native_panel_readiness.py::test_native_observer_retries_stale_post_click_binding[PPh Pasal 21/26]',
    'tests/test_masa_json_observer.py::test_all_masa_tabs_bind_real_requests_without_reading_tax_values[direct-PPN]',
})


# Selected from three successful 4-shard Windows runs, not from test counts.
# Only exact collected node IDs move. Renames and new cases keep the stable hash.
_TIMED_FOUR_SHARD_TARGETS = {
    "tests/test_corporate_template_layout.py::test_binding_stage_preserves_reference_geometry_and_approved_styles": 3,
    "tests/test_financial_discovery.py::test_financial_link_outside_the_detail_content_is_not_downloaded": 2,
    "tests/test_financial_discovery.py::test_financial_text_does_not_bind_an_unrecognized_file_table[<thead><tr><th>Other document</th></tr></thead>]": 2,
    "tests/test_mpn_detail_readiness_browser.py::test_detail_grid_failure_keeps_partial_and_one_inspected_action[missing-json-first]": 2,
    "tests/test_desktop_dialog_layout.py::test_selection_reflow_preserves_data_and_owned_resources": 2,
    "tests/test_ppn_json_build_budget.py::test_ppn_main_build_budget_is_bounded_and_scope_specific[ppn-main-ceiling]": 2,
    "tests/test_mpn_capture_browser.py::test_inspected_detail_action_has_a_bounded_dispatch_budget_without_repeating[5500-False-close]": 2,
    "tests/test_mpn_capture_browser.py::test_inspected_detail_action_has_a_bounded_dispatch_budget_without_repeating[5500-False-open]": 2,
    "tests/test_financial_capture.py::test_unsupported_or_absent_financial_control_keeps_structured_capture_partial[]": 2,
    "tests/test_financial_attachments.py::test_absent_financial_control_is_explicitly_partial_without_an_invented_file": 2,
    # KKP browser cases: runs 48582615384, 48590907758 and 48694327758.
    # On the latest run these four cases totalled 398.69s on shard 1.
    "tests/test_kkp_browser.py::test_confirmed_kkp_clicks_only_the_batch_and_stops_on_unmatched_row[verified]": 3,
    "tests/test_kkp_browser.py::test_confirmed_kkp_clicks_only_the_batch_and_stops_on_unmatched_row[optimistic_only]": 3,
    "tests/test_kkp_browser.py::test_confirmed_kkp_clicks_only_the_batch_and_stops_on_unmatched_row[covered_button]": 2,
    "tests/test_kkp_browser.py::test_confirmed_kkp_clicks_only_the_batch_and_stops_on_unmatched_row[form_drift]": 0,
}


def shard_for(nodeid, count):
    # SHA-256 memberi partisi yang sama di setiap runner; hash() bawaan Python
    # dapat berbeda antarproses dan membuat tes terlewat atau dijalankan ganda.
    # Hanya profil 2-shard dan 4-shard menerima pengecualian berdasarkan timing.
    if count == 2 and nodeid in _TIMED_SHARD_ONE:
        return 1
    if count == 4:
        target = _TIMED_FOUR_SHARD_TARGETS.get(nodeid)
        if target is not None:
            return target
    digest = hashlib.sha256(nodeid.encode('utf-8')).digest()
    return int.from_bytes(digest[:8], 'big') % count


# Checked-in, synthetic per-node setup/call/teardown medians from complete
# successful six/eight-shard runs. Digests avoid retaining raw parameter labels.
# The automatic twelve-shard mode and manual six/eight-shard modes read this
# file. Manual four/two-shard routing is unchanged. Missing or malformed
# timing evidence must fail closed.
_EXPERIMENTAL_WEIGHTS_PATH = Path(__file__).with_name('ci_experimental_weights.json')
_UNKNOWN_EXPERIMENTAL_WEIGHT_MS = 750


def parse_experimental_weights(document):
    if (not isinstance(document, dict)
            or set(document) != {'schema', 'source_commit', 'source_runs', 'weights_ms'}
            or type(document['schema']) is not int or document['schema'] != 1):
        raise ValueError('Invalid experimental timing manifest schema.')

    def hex_digest(value, length):
        return (isinstance(value, str) and len(value) == length
                and all(c in '0123456789abcdef' for c in value))

    runs, weights = document['source_runs'], document['weights_ms']
    if (not hex_digest(document['source_commit'], 40)
            or not isinstance(runs, list) or not runs
            or any(not isinstance(run, str) or not run.isascii() or not run.isdecimal()
                   or run.startswith('0') for run in runs)
            or len(set(runs)) != len(runs)
            or not isinstance(weights, dict) or not weights
            or any(not hex_digest(key, 64) or type(value) is not int
                   or not 1 <= value <= 3_600_000 for key, value in weights.items())):
        raise ValueError('Invalid experimental timing manifest evidence.')
    return weights


@lru_cache(maxsize=1)
def experimental_weights():
    return parse_experimental_weights(json.loads(
        _EXPERIMENTAL_WEIGHTS_PATH.read_text(encoding='utf-8')))


def shard_assignments(nodes, count):
    """Deterministic integer-weight LPT over the complete collection."""
    if count not in (6, 8, 12):
        return {node: shard_for(node, count) for node in nodes}
    measured = experimental_weights()
    digests = {node: hashlib.sha256(node.encode('utf-8')).hexdigest() for node in nodes}
    weights = {node: measured.get(digest, _UNKNOWN_EXPERIMENTAL_WEIGHT_MS)
               for node, digest in digests.items()}
    loads = [0] * count
    assigned = {}
    for node in sorted(weights, key=lambda n: (-weights[n], digests[n], n)):
        target = min(range(count), key=lambda i: (loads[i], i))
        assigned[node] = target
        loads[target] += weights[node]
    return assigned


def pytest_addoption(parser):
    group = parser.getgroup('CI workload routing')
    group.addoption('--ci-workload', choices=('all', 'portable', 'windows'), default='all')
    group.addoption('--ci-manifest', help='Write synthetic node IDs and runner metadata.')
    group.addoption('--ci-benchmark', action='store_true',
                    help='Measure a separate full-suite benchmark without changing production.')
    group.addoption('--ci-shard', choices=tuple(f'{index}/{count}' for count in (2, 4, 6, 8, 12) for index in range(count)),
                    help='Run one Windows shard with an evidence manifest.')


class _OutcomeRecorder:
    """Retain terminal statuses only, never assertion text or skip reasons."""

    def __init__(self, config):
        self.config = config

    def pytest_runtest_logreport(self, report):
        outcomes = self.config._ci_outcomes
        status = report.outcome
        if hasattr(report, 'wasxfail'):
            status = 'xfailed' if report.skipped else 'xpassed'
        # Lists deliberately preserve duplicate reports. A rerun or duplicate
        # call must not silently replace an earlier skipped or failed phase.
        outcomes.setdefault(report.nodeid, {}).setdefault(report.when, []).append(status)
        self.config._ci_timings.setdefault(report.nodeid, {}).setdefault(report.when, []).append(report.duration)


def pytest_configure(config):
    if config.getoption('--ci-manifest'):
        config._ci_outcomes = {}
        config._ci_timings = {}
        config.pluginmanager.register(_OutcomeRecorder(config), 'ci-terminal-outcomes')


def pytest_sessionstart(session):
    config = session.config
    benchmark, shard = config.getoption('--ci-benchmark'), config.getoption('--ci-shard')
    if benchmark or shard:
        if config.getoption('--ci-workload') != 'windows' or not config.getoption('--ci-manifest'):
            from pytest import UsageError
            raise UsageError('Benchmark or sharding requires Windows workload and an evidence manifest.')
    if config.getoption('--ci-manifest'):
        config._ci_started = time.monotonic()
        config._ci_setup_seconds = None
        # Setup melintasi interpreter dengan clock monotonik Windows yang bisa
        # berbeda; hanya durasi sesi pytest memakai satu clock monotonik.
        marker = os.environ.get('CI_SETUP_STARTED')
        if marker:
            from pytest import UsageError
            try:
                measured = time.time() - float(marker)
            except ValueError as exc:
                raise UsageError('CI setup marker is not numeric.') from exc
            if not math.isfinite(measured) or measured < 0:
                raise UsageError('CI setup timestamp is invalid or the wall clock moved backwards.')
            config._ci_setup_seconds = measured



def pytest_collection_modifyitems(config, items):
    workload = config.getoption('--ci-workload')
    # Simpan koleksi penuh sebelum filter agar agregator dapat mendeteksi tes
    # yang hilang, bukan sekadar membandingkan jumlah tes yang kebetulan lulus.
    all_nodes = sorted(item.nodeid for item in items)
    if workload == 'portable':
        selected, excluded = [], []
        for item in items:
            (selected if workload_for(item.nodeid) == workload else excluded).append(item)
        items[:] = selected
        config.hook.pytest_deselected(items=excluded)
    shard = config.getoption('--ci-shard')
    if shard:
        index = int(shard.split('/')[0])
        count = int(shard.split('/')[1])
        assignments = shard_assignments(all_nodes, count)
        selected, excluded = [], []
        for item in items:
            (selected if assignments[item.nodeid] == index else excluded).append(item)
        items[:] = selected
        config.hook.pytest_deselected(items=excluded)
    manifest = config.getoption('--ci-manifest')
    if manifest:
        cache_hit = os.environ.get('CI_UV_CACHE_HIT')
        python_cache_hit = os.environ.get('CI_PYTHON_CACHE_HIT')
        report = {
            'workload': workload, 'python': platform.python_version(),
            'platform': sys.platform, 'commit': os.environ.get('GITHUB_SHA', ''),
            'run_id': os.environ.get('GITHUB_RUN_ID', ''),
            'run_attempt': os.environ.get('GITHUB_RUN_ATTEMPT', ''),
            'setup_seconds': config._ci_setup_seconds,
            'setup_clock': 'unix-wall' if config._ci_setup_seconds is not None else None,
            'cache_hit': cache_hit if cache_hit in {'true', 'false'} else None,
            'python_cache_hit': python_cache_hit if python_cache_hit in {'true', 'false'} else None,
            'all': all_nodes, 'selected': sorted(item.nodeid for item in items),
        }
        if shard:
            report['shard'] = {'index': int(shard.split('/')[0]), 'count': int(shard.split('/')[1])}
        Path(manifest).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    if not config.getoption('--ci-manifest'):
        return
    path = Path(config.getoption('--ci-manifest'))
    if not path.exists():
        return
    report = json.loads(path.read_text(encoding='utf-8'))
    report['exitstatus'] = int(exitstatus)
    report['elapsed_seconds'] = time.monotonic() - config._ci_started
    report['outcomes'] = dict(sorted(config._ci_outcomes.items()))
    # Diagnostic only: exact synthetic identities and phase durations, never captured values.
    report['timings'] = dict(sorted(config._ci_timings.items()))
    path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


def _checked_inventory(report, workload, target, python_version, commit, run_id, run_attempt):
    if not isinstance(report, dict):
        raise ValueError('Test evidence is not an object.')
    if any(not isinstance(value, str) or not value.strip() for value in (run_id, run_attempt)):
        raise ValueError('Expected workflow run and attempt are required.')
    # Bukti dari rerun/attempt lain tidak boleh dipakai untuk melengkapi shard
    # yang gagal atau belum selesai pada eksekusi workflow ini.
    expected = {'workload': workload, 'platform': target,
                'python': python_version, 'commit': commit,
                'run_id': run_id, 'run_attempt': run_attempt}
    if any(report.get(key) != value for key, value in expected.items()):
        raise ValueError('Test evidence does not match this runner, commit, Python, workload or run.')
    if type(report.get('exitstatus')) is not int or report['exitstatus'] != 0:
        raise ValueError('Test evidence does not record a successful completed pytest session.')
    for key in ('all', 'selected'):
        nodes = report.get(key)
        if (not isinstance(nodes, list)
                or any(not isinstance(node, str) or not node.strip() for node in nodes)):
            raise ValueError('Test inventory is absent or malformed.')
        if len(nodes) != len(set(nodes)):
            raise ValueError('Test inventory contains duplicate test IDs.')
    if not report['all']:
        raise ValueError('The full test inventory is empty.')
    outcomes = report.get('outcomes')
    if not isinstance(outcomes, dict) or set(outcomes) != set(report['selected']):
        raise ValueError('Completed test outcomes do not match the selected inventory.')
    completed = {phase: ['passed'] for phase in ('setup', 'call', 'teardown')}
    if any(phases != completed for phases in outcomes.values()):
        raise ValueError('Every selected test must complete each phase once without skip or xfail.')
    return set(report['all']), set(report['selected'])


def check_windows_inventories(windows, python_version, commit, *, run_id, run_attempt, attempt_map=None):
    """Validate original serial or shard evidence and return its full collection."""
    reports = [windows] if isinstance(windows, dict) else windows
    if not isinstance(reports, list) or len(reports) not in (1, 2, 4, 6, 8, 12):
        raise ValueError('Expected one serial Windows report or exactly two, four, six, eight or twelve shard reports.')
    all_nodes = None
    for index, report in enumerate(reports):
        slot = 'serial' if len(reports) == 1 else f'shard-{index}'
        producer_attempt = attempt_map[slot] if attempt_map is not None else run_attempt
        full, selected = _checked_inventory(
            report, 'windows', 'win32', python_version, commit, run_id, producer_attempt)
        if all_nodes is None:
            all_nodes = full
        elif full != all_nodes:
            raise ValueError('Windows collectors disagree about the complete test inventory.')
        if len(reports) == 1:
            if 'shard' in report or selected != full:
                raise ValueError('Serial Windows evidence must execute every collected test without sharding.')
            continue
        count = len(reports)
        shard = report.get('shard')
        if (not isinstance(shard, dict)
                or type(shard.get('index')) is not int or type(shard.get('count')) is not int
                or shard != {'index': index, 'count': count}):
            raise ValueError(f'Expected ordered Windows shard identities 0/{count}..{count - 1}/{count}.')
        # Shard harus cocok dengan partisi identitas masing-masing; jumlah
        # total yang sama saja masih dapat menyembunyikan duplikasi dan celah.
        expected = {node for node, target in shard_assignments(full, count).items() if target == index}
        if not expected or selected != expected:
            raise ValueError('Shard evidence does not match its exact Windows test partition.')
    return all_nodes


def check_inventories(portable, windows, python_version, commit, *, run_id, run_attempt,
                      attempt_map=None):
    portable_attempt = attempt_map['portable'] if attempt_map is not None else run_attempt
    all_nodes, selected = _checked_inventory(
        portable, 'portable', 'linux', python_version, commit, run_id, portable_attempt)
    if 'shard' in portable:
        raise ValueError('The portable workload must not be sharded.')
    windows_nodes = check_windows_inventories(
        windows, python_version, commit, run_id=run_id, run_attempt=run_attempt,
        attempt_map=attempt_map)
    if all_nodes != windows_nodes:
        raise ValueError('Portable and Windows collectors disagree about the full test inventory.')
    if selected != {node for node in all_nodes if workload_for(node) == 'portable'}:
        raise ValueError('Executed tests do not follow the reviewed workload routing.')
    return len(all_nodes)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Verify full Windows coverage and the extra Linux subset.')
    parser.add_argument('portable', type=Path)
    parser.add_argument('windows', type=Path, nargs='+')
    parser.add_argument('--python-version', required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--run-attempt', required=True)
    parser.add_argument('--windows-mode', choices=('serial', 'two-shards', 'four-shards', 'six-shards', 'eight-shards', 'twelve-shards'))
    parser.add_argument('--producer-manifest', type=Path)
    args = parser.parse_args(argv)
    attempt_map = None
    if args.producer_manifest is not None:
        if args.windows_mode is None:
            raise ValueError('A producer manifest requires an explicit Windows mode')
        from scripts.ci_attempts import validated_attempts
        attempt_map = validated_attempts(
            json.loads(args.producer_manifest.read_text(encoding='utf-8')),
            commit=args.commit, run_id=args.run_id, run_attempt=args.run_attempt,
            python=args.python_version, mode=args.windows_mode)
    count = check_inventories(json.loads(args.portable.read_text(encoding='utf-8')),
                              [json.loads(path.read_text(encoding='utf-8')) for path in args.windows],
                              args.python_version, args.commit,
                              run_id=args.run_id, run_attempt=args.run_attempt,
                              attempt_map=attempt_map)
    print(f'Verified full Windows inventory and matching Linux subset: {count} tests.')


if __name__ == '__main__':
    main()
