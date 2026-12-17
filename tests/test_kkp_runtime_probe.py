import json
import sys
import subprocess  # nosec B404 - Fixed synthetic child, no shell or user input.
import threading

import pytest

from spt_desktop import diagnostics, kkp_runtime_probe as probe, owned_process_cpu


@pytest.mark.parametrize(('timings', 'expected'), [
    ({'kkp_eval_ms': 24226, 'kkp_resource_duration_ms': 131, 'kkp_resource_state': 'matched'},
     {'kkp_renderer_gap_ms': 24095, 'kkp_renderer_stall': True}),
    ({'kkp_eval_ms': 2528, 'kkp_resource_duration_ms': 2521, 'kkp_resource_state': 'matched'},
     {'kkp_renderer_gap_ms': 7, 'kkp_renderer_stall': False}),
    ({'kkp_eval_ms': 9000, 'kkp_resource_duration_ms': 100, 'kkp_resource_state': 'ambiguous'}, {}),
    ({'kkp_eval_ms': 9000, 'kkp_resource_state': 'matched'}, {}),
    ({'kkp_eval_ms': 10, 'kkp_resource_duration_ms': 20, 'kkp_resource_state': 'matched'},
     {'kkp_renderer_gap_ms': 0, 'kkp_renderer_stall': False}),
])
def test_renderer_gap(timings, expected):
    assert probe.stall_fields(timings) == expected


@pytest.mark.parametrize(('final_tree', 'identities', 'state'), [
    ({}, (0, 0), 'clear_observed'),
    ({}, (1, 0), 'remaining'),
    ({}, (0, 1), 'unavailable'),
    (None, (0, 0), 'unavailable'),
    ({88: (10, 0, 1, 1, 2, True)}, (0, 0), 'remaining'),
])
@pytest.mark.parametrize('action', ['update', 'read', 'write', 'delete'])
def test_monitor_samples_and_checks_cleanup_without_logging_identity(
        monkeypatch, tmp_path, final_tree, identities, state, action):
    monkeypatch.setenv(probe.ENABLE_ENV, '1')
    first = {987654: (7654321, 0, 1, 10, 20, False), 987655: (7654322, 0, 2, 30, 40, True)}
    trees = iter([first, final_tree])
    class Host:
        def sample(self):
            return {'kkp_ram_free_bytes': 1000, 'kkp_page_reads_sec': 10.5, 'kkp_cpu_percent': 20.5}
        def close(self):
            pass
    monkeypatch.setattr(probe, 'HostCounters', Host)
    monkeypatch.setattr(owned_process_cpu, 'supported', lambda: True)
    monkeypatch.setattr(owned_process_cpu, 'snapshot', lambda **_: next(trees))
    def remaining(seen):
        assert seen == {(987654, 7654321), (987655, 7654322)}
        return identities
    monkeypatch.setattr(owned_process_cpu, 'remaining_identities', remaining)
    ready = threading.Event()
    original = diagnostics.record
    def record(event, **fields):
        original(event, **fields)
        if event == 'kkp.runtime_sample':
            ready.set()
    monkeypatch.setattr(diagnostics, 'record', record)
    with diagnostics.session(tmp_path, 'worker') as log:
        with probe.monitor('synthetic-job', action):
            assert ready.wait(3)
        assert log.flush()
    raw = ''.join(p.read_text(encoding='utf-8') for p in (tmp_path/'logs').glob('diag-*.jsonl'))
    assert '987654' not in raw and '7654321' not in raw
    rows = [json.loads(line) for line in raw.splitlines()]
    sample, = [r for r in rows if r['event'] == 'kkp.runtime_sample']
    assert sample['kkp_action'] == action and sample['kkp_owned_processes'] == 2
    assert sample['kkp_chromium_processes'] == 1 and sample['kkp_chromium_working_set_bytes'] == 30
    assert sample['kkp_chromium_private_bytes'] == 40 and sample['kkp_page_reads_sec'] == 10.5
    cleanup, = [r for r in rows if r['event'] == 'kkp.runtime_cleanup']
    assert cleanup['kkp_cleanup_state'] == state


@pytest.mark.parametrize('value', [None, '0', 'true', '1'])
def test_monitor_disabled_does_not_start_native_queries(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(probe.ENABLE_ENV, raising=False)
    else:
        monkeypatch.setenv(probe.ENABLE_ENV, value)
    monkeypatch.setattr(diagnostics, 'active', lambda: value != '1')
    monkeypatch.setattr(owned_process_cpu, 'supported', lambda: True)
    monkeypatch.setattr(probe, 'HostCounters', lambda: pytest.fail('native query started'))
    with probe.monitor('job', 'read'):
        pass


def test_unavailable_tree_is_not_zero():
    assert probe._tree_fields(None) == {'kkp_tree_state': 'unavailable'}
    assert probe._tree_fields({})['kkp_owned_processes'] == 0
    too_large = dict.fromkeys(range(owned_process_cpu.MAX_OWNED_DESCENDANTS + 1))
    assert probe._tree_fields(too_large) == {'kkp_tree_state': 'unavailable'}


def test_probe_failure_does_not_replace_original_exception(tmp_path, monkeypatch):
    monkeypatch.setenv(probe.ENABLE_ENV, '1')
    monkeypatch.setattr(owned_process_cpu, 'supported', lambda: True)
    def fail():
        raise OSError('private data')
    monkeypatch.setattr(probe, 'HostCounters', fail)
    def boom():
        raise ValueError('original')
    with diagnostics.session(tmp_path, 'worker') as log:
        with pytest.raises(ValueError, match='original'):
            with probe.monitor('job', 'write'):
                boom()
        assert log.flush()
    raw = ''.join(p.read_text(encoding='utf-8') for p in (tmp_path/'logs').glob('diag-*.jsonl'))
    assert 'private data' not in raw and 'unavailable' in raw


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows native counter integration')
def test_native_host_and_owned_memory_read_only():
    host = probe.HostCounters()
    try:
        sample = host.sample()
        assert 0 < sample['kkp_ram_free_bytes'] <= sample['kkp_ram_total_bytes']
        assert sample['kkp_commit_limit_bytes'] > 0
        tree = owned_process_cpu.snapshot(memory=True)
        assert tree is not None
        assert all(len(v) == 6 for v in tree.values())
        assert owned_process_cpu.remaining_identities(set()) == (0, 0)
    finally:
        host.close()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows native process identity integration')
def test_native_owned_memory_and_cleanup_identity():
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)  # nosec B603 - Synthetic child.
    try:
        tree = owned_process_cpu.snapshot(memory=True)
        assert tree is not None and child.pid in tree
        created, _, depth, working, private, chromium = tree[child.pid]
        assert depth == 1 and working > 0 and private > 0 and not chromium
        identity = {(child.pid, created)}
        assert owned_process_cpu.remaining_identities(identity) == (1, 0)
        assert owned_process_cpu.remaining_identities({(child.pid, created + 1)}) == (0, 0)
    finally:
        child.terminate()
        child.wait(timeout=10)
    assert owned_process_cpu.remaining_identities(identity) == (0, 0)


def test_monitor_thread_start_failure_preserves_operation(monkeypatch):
    monkeypatch.setenv(probe.ENABLE_ENV, '1')
    monkeypatch.setattr(diagnostics, 'active', lambda: True)
    monkeypatch.setattr(owned_process_cpu, 'supported', lambda: True)
    def fail(*args, **kwargs):
        raise RuntimeError('thread unavailable')
    monkeypatch.setattr(probe.threading, 'Thread', fail)
    with probe.monitor('job', 'read'):
        assert True
