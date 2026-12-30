"""Synthetic, offline contracts for the resumable desktop job scanner."""
from contextlib import contextmanager
import hashlib
import json
import os

import pytest

from spt_desktop.job_maintenance import resumable_jobs
from spt_desktop.job_pruning import SEAL


def _write(path, value):
    path.write_text(json.dumps(value, separators=(',', ':')), encoding='utf-8')


def _job(root, job_id, *, complete=False, inventory=True, selection=True,
         detail_source='json-first', selected_ids=('21-january', 'unifikasi'),
         sealed=False, cli_scope=None, run_scope=None, run_complete_marker=True):
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    records = [{'record_id': record_id} for record_id in selected_ids]
    raw = json.dumps({
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'records': records}, separators=(',', ':')).encode('utf-8')
    if inventory:
        (folder / 'inventory.json').write_bytes(raw)
    if selection:
        manifest = {
            'schema': 1, 'inventory_sha256': hashlib.sha256(raw).hexdigest(),
            'scope': {'npwp': '0000000000000001', 'year': 2025,
                      'year_basis': 'period'},
            'inventory_count': len(records),
            'selected_ids': list(selected_ids),
            'detail_source': detail_source}
        if cli_scope is not None:
            manifest['cli_detail_scope'] = cli_scope
        _write(folder / 'selection.json', manifest)
    if complete is not None:
        run = {'complete': complete, 'records': []}
        if run_scope is not None:
            run.update(run_scope)
        elif run_complete_marker:
            run.update({'npwp': '0000000000000001', 'year': 2025,
                        'year_basis': 'period'})
        _write(folder / 'run.json', run)
    if sealed:
        (folder / SEAL).write_text('{}', encoding='utf-8')
    return folder


def test_lists_partial_job_with_inventory_and_selection(tmp_path):
    folder = _job(tmp_path, 'a' * 32, complete=False, detail_source='json-first',
                  selected_ids=('21-january', 'unifikasi'))
    os.utime(folder, (1_700_000_000, 1_700_000_000))
    jobs = resumable_jobs(tmp_path)
    assert len(jobs) == 1
    entry = jobs[0]
    assert set(entry) == {'job_id', 'npwp', 'year', 'detail_source',
                          'selected_count', 'checkpoint_time',
                          'source_identity'}
    assert entry['job_id'] == 'a' * 32
    assert entry['npwp'] == '0000000000000001'
    assert entry['year'] == '2025'
    assert entry['detail_source'] == 'json-first'
    assert entry['selected_count'] == 2
    assert entry['checkpoint_time'] == pytest.approx(1_700_000_000.0)
    identity = entry['source_identity']
    assert set(identity) == {'folder', 'inventory_sha256', 'selection_sha256',
                             'npwp', 'year', 'year_basis', 'detail_source',
                             'selected_ids_sha256'}
    assert identity['folder'][1] == folder.stat().st_ino
    assert identity['npwp'] == '0000000000000001'
    assert identity['year'] == 2025
    assert identity['year_basis'] == 'period'
    assert identity['detail_source'] == 'json-first'


def test_skips_completed_job(tmp_path):
    _job(tmp_path, 'a' * 32, complete=True)
    _job(tmp_path, 'b' * 32, complete=False)
    assert [job['job_id'] for job in resumable_jobs(tmp_path)] == ['b' * 32]


def test_skips_legacy_job_without_selection(tmp_path):
    _job(tmp_path, 'a' * 32, complete=False, selection=False)
    assert resumable_jobs(tmp_path) == []


def test_skips_folder_without_inventory(tmp_path):
    _job(tmp_path, 'a' * 32, complete=False, inventory=False)
    _job(tmp_path, 'b' * 32, complete=None, inventory=False, selection=False)
    assert resumable_jobs(tmp_path) == []


def test_skips_unreadable_run_json(tmp_path):
    corrupt = _job(tmp_path, 'a' * 32, complete=False)
    (corrupt / 'run.json').write_text('{not json', encoding='utf-8')
    missing = _job(tmp_path, 'b' * 32, complete=False)
    (missing / 'run.json').unlink()
    not_object = _job(tmp_path, 'c' * 32, complete=False)
    _write(not_object / 'run.json', [])
    assert resumable_jobs(tmp_path) == []


def test_orders_newest_first_and_respects_limit(tmp_path):
    oldest = _job(tmp_path, 'a' * 32, complete=False)
    middle = _job(tmp_path, 'b' * 32, complete=False)
    newest = _job(tmp_path, 'c' * 32, complete=False)
    skipped = _job(tmp_path, 'd' * 32, complete=True)
    for index, folder in enumerate((oldest, middle, newest), 1):
        os.utime(folder, (1_700_000_000 + index, 1_700_000_000 + index))
    os.utime(skipped, (1_700_000_010, 1_700_000_010))
    assert [job['job_id'] for job in resumable_jobs(tmp_path)] == [
        'c' * 32, 'b' * 32, 'a' * 32]
    assert [job['job_id'] for job in resumable_jobs(tmp_path, limit=2)] == [
        'c' * 32, 'b' * 32]
    assert resumable_jobs(tmp_path, limit=0) == []


def test_missing_jobs_directory_returns_empty(tmp_path):
    assert resumable_jobs(tmp_path) == []


def test_skips_sealed_job(tmp_path):
    _job(tmp_path, 'a' * 32, complete=False, sealed=True)
    _job(tmp_path, 'b' * 32, complete=False)
    assert [job['job_id'] for job in resumable_jobs(tmp_path)] == ['b' * 32]


def test_skips_cli_scope_and_run_scope_mismatch(tmp_path):
    _job(tmp_path, 'a' * 32, complete=False, cli_scope='pph21-only')
    _job(tmp_path, 'b' * 32, complete=False,
         run_scope={'npwp': '0000000000000099', 'year': 2025,
                    'year_basis': 'period'})
    _job(tmp_path, 'c' * 32, complete=False)
    assert [job['job_id'] for job in resumable_jobs(tmp_path)] == ['c' * 32]


def test_skips_missing_complete_flag(tmp_path):
    folder = _job(tmp_path, 'a' * 32, complete=False, run_complete_marker=False)
    (folder / 'run.json').write_text(json.dumps({
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'records': []}), encoding='utf-8')
    assert resumable_jobs(tmp_path) == []


def test_scan_candidate_and_byte_budgets(tmp_path):
    for char in 'abcd':
        _job(tmp_path, char * 32, complete=False)
    assert len(resumable_jobs(tmp_path, max_candidates=2)) == 2
    assert resumable_jobs(tmp_path, max_bytes=10) == []
    assert resumable_jobs(tmp_path, max_candidates=0) == []


def test_scan_tiny_budget_reads_no_checkpoint_content(tmp_path, monkeypatch):
    from spt_desktop import job_maintenance as maintenance

    _job(tmp_path, 'a' * 32, complete=False)
    opened = []

    def counting_locked_file(path):
        opened.append(path.name)
        raise AssertionError('tiny budget must not open checkpoint content')

    monkeypatch.setattr(maintenance, 'locked_file', counting_locked_file)
    # A 10-byte budget must refuse at preflight: no result, and no content
    # stream is ever opened.
    assert resumable_jobs(tmp_path, max_bytes=10) == []
    assert opened == []


def test_scan_charges_refused_candidates_against_budget(tmp_path):
    # Newest folder is invalid (sealed); it must consume budget so the
    # older valid folder is not read beyond max_bytes.
    sealed = _job(tmp_path, 'b' * 32, complete=False, sealed=True)
    valid = _job(tmp_path, 'a' * 32, complete=False)
    os.utime(sealed, (1_700_000_020, 1_700_000_020))
    os.utime(valid, (1_700_000_010, 1_700_000_010))
    sealed_size = sum((sealed / name).stat().st_size
                      for name in ('inventory.json', 'selection.json', 'run.json'))
    valid_size = sum((valid / name).stat().st_size
                     for name in ('inventory.json', 'selection.json', 'run.json'))
    assert resumable_jobs(
        tmp_path, max_bytes=sealed_size + valid_size - 1) == []


def test_scan_refuses_size_drift_between_preflight_and_open(tmp_path, monkeypatch):
    from spt_desktop import job_maintenance as maintenance

    folder = _job(tmp_path, 'a' * 32, complete=False)
    real_preflight = maintenance._resume_preflight_sizes

    def lying_preflight(folder_arg, byte_budget, check_cancel):
        sizes = real_preflight(folder_arg, byte_budget, check_cancel)
        # Pretend selection.json was smaller at preflight than it is now.
        sizes['selection.json'] = max(1, sizes['selection.json'] - 1)
        return sizes

    monkeypatch.setattr(maintenance, '_resume_preflight_sizes', lying_preflight)
    assert resumable_jobs(tmp_path) == []


def test_scan_cancellation_while_reading_is_polled(tmp_path):
    for char in 'ab':
        _job(tmp_path, char * 32, complete=False)
    calls = []

    def cancelled():
        calls.append(1)
        if len(calls) >= 3:
            raise RuntimeError('cancelled mid-scan')

    with pytest.raises(RuntimeError, match='cancelled mid-scan'):
        resumable_jobs(tmp_path, check_cancel=cancelled)
    assert len(calls) >= 3


@pytest.mark.parametrize('target', ['inventory.json', 'selection.json'])
def test_scan_cancellation_during_checkpoint_content_is_polled(
        tmp_path, monkeypatch, target):
    from spt_desktop import job_maintenance as maintenance

    _job(tmp_path, 'a' * 32, complete=False)
    cancelled = []
    real_locked = maintenance.locked_file

    @contextmanager
    def proxy_locked(path):
        with real_locked(path) as handle:
            class Reader:
                def fileno(self):
                    return handle.fileno()

                def read(self, size=-1):
                    data = handle.read(size)
                    if path.name == target:
                        cancelled.append(True)
                    return data

            yield Reader()

    def check_cancel():
        if cancelled:
            raise RuntimeError('cancelled during checkpoint content')

    monkeypatch.setattr(maintenance, 'locked_file', proxy_locked)
    with pytest.raises(RuntimeError, match='cancelled during checkpoint content'):
        resumable_jobs(tmp_path, check_cancel=check_cancel)
    assert cancelled


def test_scan_cancellation_during_run_stream_is_polled(tmp_path, monkeypatch):
    from spt_desktop import job_maintenance as maintenance

    folder = _job(tmp_path, 'a' * 32, complete=False)
    run = json.loads((folder / 'run.json').read_text(encoding='utf-8'))
    run['padding'] = 'x' * (600 * 1024)
    (folder / 'run.json').write_text(json.dumps(run, separators=(',', ':')),
                                     encoding='utf-8')
    cancelled = []
    real_locked = maintenance.pruning.locked_file

    @contextmanager
    def proxy_locked(path):
        with real_locked(path) as handle:
            class Reader:
                def fileno(self):
                    return handle.fileno()

                def read(self, size=-1):
                    data = handle.read(size)
                    if path.name == 'run.json':
                        cancelled.append(True)
                    return data

            yield Reader()

    def check_cancel():
        if cancelled:
            raise RuntimeError('cancelled during run stream')

    monkeypatch.setattr(maintenance.pruning, 'locked_file', proxy_locked)
    with pytest.raises(RuntimeError, match='cancelled during run stream'):
        resumable_jobs(tmp_path, check_cancel=check_cancel)
    assert cancelled


def test_scan_cancellation_after_checkpoint_decode_is_polled(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from spt_desktop import job_maintenance as maintenance

    _job(tmp_path, 'a' * 32, complete=False)
    cancelled = []
    real_json = maintenance.json
    real_loads = real_json.loads

    def loads(raw):
        value = real_loads(raw)
        cancelled.append(True)
        return value

    def check_cancel():
        if cancelled:
            raise RuntimeError('cancelled after decode')

    monkeypatch.setattr(maintenance, 'json', SimpleNamespace(
        loads=loads, dumps=real_json.dumps))
    with pytest.raises(RuntimeError, match='cancelled after decode'):
        resumable_jobs(tmp_path, check_cancel=check_cancel)
    assert cancelled


def test_scan_aborts_when_cancelled(tmp_path):
    for char in 'abc':
        _job(tmp_path, char * 32, complete=False)

    def cancelled():
        raise RuntimeError('scan cancelled')

    with pytest.raises(RuntimeError, match='scan cancelled'):
        resumable_jobs(tmp_path, check_cancel=cancelled)
