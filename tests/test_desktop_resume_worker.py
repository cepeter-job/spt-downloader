"""Synthetic worker resume tests; no live browser or taxpayer data."""
import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import threading

import pytest

from coretax_resume import persist_selection
from spt_desktop.interaction import select_records
from support_runs import fixture_run


def resumable_folder(root, job_id, selected_ids=('21-january',), detail_source='json-first'):
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    inventory = fixture_run()
    inventory['inventory_complete'] = True
    inventory['complete'] = False
    (folder / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    selected = select_records(inventory, list(selected_ids))
    persist_selection(selected, folder, detail_source=detail_source)
    return folder, inventory, selected


def test_resume_refuses_missing_source_folder(tmp_path, monkeypatch):
    from spt_desktop import worker

    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Missing resume source must not start a browser'))
    result = worker.run_job('0000000000000001', 2025, tmp_path, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False, resume_job='nonexistent')
    assert result == 1
    assert emitted[-1]['type'] == 'terminal'
    assert emitted[-1]['status'] == 'ERROR'
    assert emitted[-1]['output'] is None
    assert not (tmp_path / 'jobs').exists()


@pytest.mark.parametrize('legacy_run', [False, True])
def test_resume_refuses_folder_without_selection_manifest(tmp_path, monkeypatch, legacy_run):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder = root / 'jobs' / 'legacy-job'
    folder.mkdir(parents=True)
    inventory = fixture_run()
    inventory['inventory_complete'] = True
    (folder / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    if legacy_run:
        (folder / 'run.json').write_text(
            json.dumps(select_records(inventory, ['21-january'])), encoding='utf-8')
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Manifest-less resume must not start a browser'))
    result = worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False, resume_job='legacy-job')
    assert result == 1
    assert emitted[-1]['type'] == 'terminal' and emitted[-1]['status'] == 'ERROR'
    assert emitted[-1]['message'] == (
        'Ekspor terhenti. Periksa koneksi, izin Downloads, dan checkpoint lokal; '
        'tidak ada hasil COMPLETE.')
    assert failures and str(failures[-1]) == (
        'Legacy desktop selection has no manifest; rebuild offline or start a new job')
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_resume_uses_saved_detail_source_and_skips_selection_request(tmp_path, monkeypatch):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(
        root, 'source-job', ('21-january', 'unifikasi'), detail_source='json-first')
    monkeypatch.delenv('SPT_L3B_ATTACHMENT_PILOT', raising=False)
    emitted, captured = [], {}
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))
    monkeypatch.setattr(worker, 'collect_inventory',
                        lambda *args, **kwargs: pytest.fail('Resume must not collect inventory'))
    monkeypatch.setattr(worker, '_inventory_options',
                        lambda *args, **kwargs: pytest.fail('Resume must not compute inventory options'))

    def details(page, data, target, on_progress, check_cancel, **kwargs):
        captured['folder'] = target
        captured['ids'] = [record['record_id'] for record in data['records']]
        captured['started_at'] = data.get('started_at')
        captured.update(kwargs)
        for ordinal, record in enumerate(data['records'], 1):
            record['capture_complete'] = True
            on_progress(data, ordinal)
        data['complete'] = True
        return data

    monkeypatch.setattr(worker, 'collect_details', details)
    saved = []
    monkeypatch.setattr(worker.coretax, 'save_output', lambda data, target: saved.append(target))
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    monkeypatch.setattr(worker, 'publish_workbooks',
                        lambda *args, **kwargs: tmp_path / 'hasil-sintetis')
    monkeypatch.setattr(worker, 'seal_completed_job',
                        lambda *args, **kwargs: pytest.fail('Resume must not seal a fresh job folder'))
    requested = []

    def request(kind, payload, percent):
        requested.append(kind)
        pytest.fail('Resume must not ask for selection or overwrite consent')

    result = worker.run_job('ignored-npwp', 'ignored-year', root, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False,
                            requests=SimpleNamespace(request=request),
                            detail_source='dom', resume_job='source-job')
    assert result == 0
    assert emitted[-1]['status'] == 'COMPLETE' and emitted[-1]['percent'] == 100
    assert requested == []
    assert captured['folder'] == folder
    assert captured['ids'] == ['21-january', 'unifikasi']
    assert captured['started_at'] == 'fixture'
    assert captured['detail_source'] == 'json-first'
    assert captured['masa_api_first'] == 'all'
    assert captured['l3b_api_first'] is False
    assert 'on_attachment_progress' in captured
    assert saved == [folder]
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_resume_validates_checkpoint_scope(tmp_path, monkeypatch):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder = root / 'jobs' / 'bad-scope'
    folder.mkdir(parents=True)
    inventory = fixture_run()
    inventory['npwp'] = '12345'
    raw = json.dumps(inventory).encode('utf-8')
    (folder / 'inventory.json').write_bytes(raw)
    selection = {'schema': 1, 'inventory_sha256': hashlib.sha256(raw).hexdigest(),
                 'scope': {'npwp': inventory['npwp'], 'year': inventory['year'],
                           'year_basis': inventory['year_basis']},
                 'inventory_count': len(inventory['records']),
                 'selected_ids': [record['record_id'] for record in inventory['records']],
                 'detail_source': 'dom'}
    (folder / 'selection.json').write_text(json.dumps(selection), encoding='utf-8')
    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Invalid checkpoint scope must not start a browser'))
    result = worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False, resume_job='bad-scope')
    assert result == 1
    assert emitted[-1]['type'] == 'terminal' and emitted[-1]['status'] == 'ERROR'
    assert emitted[-1]['output'] is None
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_resume_refuses_invalid_identifier_and_cli_only_source(tmp_path, monkeypatch):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    resumable_folder(root, 'cli-only-job', ('21-january',), detail_source='json-only')
    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Refused resume must not start a browser'))
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                          emitted.append, lambda: False, resume_job='bad id!') == 1
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                          emitted.append, lambda: False, resume_job='cli-only-job') == 1
    assert emitted[-1]['status'] == 'ERROR'
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_export_refuses_cli_only_source_before_workspace(tmp_path, monkeypatch):
    from spt_desktop import worker

    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('CLI-only source must not start a browser'))
    assert worker.run_job('0000000000000001', 2025, tmp_path, 'fresh-job', 'msedge', True,
                          emitted.append, lambda: False, detail_source='json-only') == 1
    assert emitted[-1]['status'] == 'ERROR'
    assert not (tmp_path / 'jobs').exists()


def test_main_accepts_resume_job_without_scope_flags(tmp_path, monkeypatch):
    from spt_desktop import worker

    seen = []
    monkeypatch.setattr(worker, '_authorized', lambda args: seen.append(args) or 0)
    assert worker.main(['--root', str(tmp_path), '--job-id', 'resumed-job',
                        '--resume-job', 'source-job', '--account', '']) == 0
    assert len(seen) == 1 and seen[0].resume_job == 'source-job'
    assert seen[0].npwp is None and seen[0].year is None


def test_main_rejects_resume_job_with_mpn_flags_or_invalid_id(tmp_path, monkeypatch):
    from spt_desktop import worker

    entered = []
    monkeypatch.setattr(worker, '_authorized', lambda args: entered.append(args) or 0)
    with pytest.raises(SystemExit, match='2'):
        worker.main(['--root', str(tmp_path), '--job-id', 'resumed-job',
                     '--resume-job', 'source-job', '--mpn-only'])
    assert worker.main(['--root', str(tmp_path), '--job-id', 'resumed-job',
                        '--resume-job', 'bad id!']) == 1
    assert entered == []


def test_run_operation_forwards_resume_job(monkeypatch):
    from spt_desktop import worker

    seen = {}

    def fake_run(npwp, year, root, job_id, browser, headless, emit, cancelled, **kwargs):
        seen.update(kwargs)
        return 0

    monkeypatch.setattr(worker, 'run_job', fake_run)
    args = SimpleNamespace(resume_reader=False, audit_program=False, kkp_ews_upload=False,
                           kkp_ews=False, kkp=False, faktur=False, detail_source='dom',
                           account='', mpn_only=False, mpn_scoped_only=False,
                           resume_job='source-job', npwp=None, year=None,
                           root=Path('fixture-root'), job_id='resumed-job',
                           browser='msedge', visible=True)
    assert worker._run_operation(args, None, lambda event: None, lambda: None,
                                 None, threading.Event()) == 0
    assert seen['resume_job'] == 'source-job'
    assert seen['account'] == ''
