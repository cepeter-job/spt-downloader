"""Synthetic, offline contracts for the resumable desktop job scanner."""
import json
import os

import pytest

from spt_desktop.job_maintenance import resumable_jobs


def _write(path, value):
    path.write_text(json.dumps(value, separators=(',', ':')), encoding='utf-8')


def _job(root, job_id, *, complete=False, inventory=True, selection=True,
         detail_source='json-first', selected_ids=('21-january', 'unifikasi')):
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    records = [{'record_id': record_id} for record_id in selected_ids]
    if inventory:
        _write(folder / 'inventory.json', {
            'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
            'records': records})
    if selection:
        _write(folder / 'selection.json', {
            'schema': 1, 'inventory_sha256': '0' * 64,
            'scope': {'npwp': '0000000000000001', 'year': 2025,
                      'year_basis': 'period'},
            'inventory_count': len(records),
            'selected_ids': list(selected_ids),
            'detail_source': detail_source})
    if complete is not None:
        _write(folder / 'run.json', {'complete': complete, 'records': []})
    return folder


def test_lists_partial_job_with_inventory_and_selection(tmp_path):
    folder = _job(tmp_path, 'a' * 32, complete=False, detail_source='json-first',
                  selected_ids=('21-january', 'unifikasi'))
    os.utime(folder, (1_700_000_000, 1_700_000_000))
    jobs = resumable_jobs(tmp_path)
    assert len(jobs) == 1
    entry = jobs[0]
    assert set(entry) == {'job_id', 'npwp', 'year', 'detail_source',
                          'selected_count', 'checkpoint_time'}
    assert entry['job_id'] == 'a' * 32
    assert entry['npwp'] == '0000000000000001'
    assert entry['year'] == '2025'
    assert entry['detail_source'] == 'json-first'
    assert entry['selected_count'] == 2
    assert entry['checkpoint_time'] == pytest.approx(1_700_000_000.0)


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
