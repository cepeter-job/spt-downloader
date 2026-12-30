"""Synthetic, offline contracts for the resumable desktop job scanner."""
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

    folder = _job(tmp_path, 'a' * 32, complete=False)
    opened = []
    real_open = maintenance.pruning._plain

    def counting_plain(path, *, directory=False):
        info = real_open(path, directory=directory)
        return info

    monkeypatch.setattr(maintenance.pruning, '_plain', counting_plain)
    # A 10-byte budget must refuse at preflight: no result, and the scan
    # stops instead of decoding every checkpoint.
    assert resumable_jobs(tmp_path, max_bytes=10) == []
    # Refused candidates charge their preflight size, so a second folder
    # that would fit alone is still refused once the budget is spent.
    _job(tmp_path, 'b' * 32, complete=False)
    assert len(resumable_jobs(tmp_path, max_candidates=1)) == 1


def test_scan_charges_refused_candidates_against_budget(tmp_path):
    # Newest folder is invalid (sealed); it must consume budget so the
    # older valid folder is not read beyond max_bytes.
    sealed = _job(tmp_path, 'b' * 32, complete=False, sealed=True)
    valid = _job(tmp_path, 'a' * 32, complete=False)
    sealed_size = sum((sealed / name).stat().st_size
                      for name in ('inventory.json', 'selection.json', 'run.json'))
    valid_size = sum((valid / name).stat().st_size
                     for name in ('inventory.json', 'selection.json', 'run.json'))
    assert resumable_jobs(
        tmp_path, max_bytes=sealed_size + valid_size - 1) == []


def test_scan_aborts_when_cancelled(tmp_path):
    for char in 'abc':
        _job(tmp_path, char * 32, complete=False)

    def cancelled():
        raise RuntimeError('scan cancelled')

    with pytest.raises(RuntimeError, match='scan cancelled'):
        resumable_jobs(tmp_path, check_cancel=cancelled)
