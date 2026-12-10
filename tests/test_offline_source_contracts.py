"""Report contract tests; never use live captures or arbitrary test selectors."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import offline_source_contracts as report


ROOT = Path(__file__).resolve().parents[1]


def test_inventory_references_existing_synthetic_tests_and_roles():
    assert {check.family for check in report.CHECKS} >= {'badan', 'pph21', 'ppn', 'unifikasi'}
    assert {check.mode for check in report.CHECKS} >= {'native', 'dom', 'publication'}
    assert len({check.code for check in report.CHECKS}) == len(report.CHECKS)
    assert len({check.selector for check in report.CHECKS}) == len(report.CHECKS)
    for check in report.CHECKS:
        path, function = check.selector.split('::')
        assert path.startswith('tests/test_')
        tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
        assert any(isinstance(node, ast.FunctionDef) and node.name == function
                   for node in tree.body), check.code
        for fixture in check.fixtures:
            assert fixture.startswith('tests/')
            assert (ROOT / fixture).is_file(), check.code
        assert check.minimum >= 1


def test_report_provenance_is_deterministic_and_public_only():
    first = report.provenance(ROOT)
    assert first == report.provenance(ROOT)
    assert first['fixture_version'] == 1
    assert len(first['reviewed_bundle_sha256']) == 64
    assert set(first['fixture_sha256']) == {c.code for c in report.CHECKS}
    assert all(len(value) == 64 for value in first['fixture_sha256'].values())
    assert 'https://' not in json.dumps(first)


def _recorder():
    check = report.Check('example', 'badan', 'native', 'required-field',
                         'tests/test_example.py::test_contract', 2, ('main',), ())
    recorder = report.Recorder((check,))
    nodes = [check.selector + '[a]', check.selector + '[b]']
    recorder.pytest_collection_finish(SimpleNamespace(items=[
        SimpleNamespace(nodeid=node) for node in nodes]))
    return recorder, nodes


def _phase(recorder, node, phase, status, **extra):
    recorder.pytest_runtest_logreport(SimpleNamespace(
        nodeid=node, when=phase, outcome=status, **extra))


def _pass(recorder, node):
    for phase in ('setup', 'call', 'teardown'):
        _phase(recorder, node, phase, 'passed')


def test_report_counts_all_selected_phases_without_leaking_node_ids():
    recorder, nodes = _recorder()
    for node in reversed(nodes):
        _pass(recorder, node)
    rows = recorder.results()
    assert rows == [{'code': 'example', 'family': 'badan', 'mode': 'native',
                     'category': 'required-field', 'roles': ['main'],
                     'expected_minimum': 2, 'selected': 2, 'verified': 2,
                     'status': 'verified'}]
    assert 'test_example' not in json.dumps(rows)


@pytest.mark.parametrize('defect,status', [
    ('failure', 'failed'), ('skip', 'unverified'), ('xfail', 'unverified'),
    ('duplicate', 'unverified'), ('missing-phase', 'unverified'),
    ('missing-case', 'unverified'), ('unknown-node', 'unverified'),
])
def test_report_cannot_certify_missing_or_untrustworthy_evidence(defect, status):
    recorder, nodes = _recorder()
    _pass(recorder, nodes[0])
    if defect == 'missing-case':
        recorder.pytest_collection_finish(SimpleNamespace(items=[
            SimpleNamespace(nodeid=nodes[0])]))
    elif defect == 'missing-phase':
        _phase(recorder, nodes[1], 'setup', 'passed')
    elif defect == 'failure':
        _phase(recorder, nodes[1], 'call', 'failed', longrepr='PRIVATE_SENTINEL')
    elif defect == 'skip':
        _phase(recorder, nodes[1], 'setup', 'skipped')
    elif defect == 'xfail':
        _phase(recorder, nodes[1], 'call', 'passed', wasxfail='PRIVATE_SENTINEL')
    else:
        _pass(recorder, nodes[1])
        if defect == 'duplicate':
            _phase(recorder, nodes[1], 'call', 'passed')
        else:
            _pass(recorder, 'PRIVATE_SENTINEL')
    rows = recorder.results()
    assert rows[0]['status'] == status
    assert 'PRIVATE_SENTINEL' not in json.dumps(rows)


def test_terminal_exit_is_fail_closed_even_if_all_selected_tests_pass():
    recorder, nodes = _recorder()
    for node in nodes:
        _pass(recorder, node)
    assert report.success(0, recorder.results())
    assert not report.success(2, recorder.results())
    assert not report.success(0, [])
    assert not report.success(0, [{'status': 'unverified'}])
