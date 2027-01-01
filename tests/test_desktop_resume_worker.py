"""Synthetic worker resume tests; no live browser or taxpayer data."""
import hashlib
import json
import subprocess
import sys
import textwrap
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from coretax_resume import persist_selection
from spt_desktop.job_maintenance import _resume_digest
from spt_desktop.interaction import select_records
from support_runs import fixture_run


def _start_child(script, args):
    return subprocess.Popen(
        [sys.executable, '-c', script, *args],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _wait_child_file(process, path, *, timeout=30):
    deadline = time.monotonic() + timeout
    while not path.exists():
        if process.poll() is not None:
            out, err = process.communicate(timeout=5)
            pytest.fail(f'child exited before ready: {out} {err}')
        if time.monotonic() >= deadline:
            pytest.fail(f'child did not create {path.name}')
        time.sleep(0.02)


def _stop_child(process, release):
    release.write_text('release', encoding='utf-8')
    try:
        return process.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise


def _identity(folder):
    selection = json.loads((folder / 'selection.json').read_text(encoding='utf-8'))
    inventory_raw = (folder / 'inventory.json').read_bytes()
    selection_raw = (folder / 'selection.json').read_bytes()
    return {'folder': list((folder.stat().st_dev, folder.stat().st_ino)),
            'inventory_sha256': hashlib.sha256(inventory_raw).hexdigest(),
            'selection_sha256': hashlib.sha256(selection_raw).hexdigest(),
            'npwp': '0000000000000001', 'year': 2025,
            'year_basis': 'period',
            'detail_source': selection['detail_source'],
            'selected_ids_sha256': _resume_digest(selection['selected_ids'])}


def _payload(job_id, folder):
    return json.dumps({'job_id': job_id, 'identity': _identity(folder)},
                      separators=(',', ':'), ensure_ascii=True)


def _snapshot(folder):
    return {path.name: path.read_bytes()
            for path in sorted(folder.iterdir()) if path.is_file()}


def resumable_folder(root, job_id, selected_ids=('21-january',), detail_source='json-first',
                     *, complete=False, sealed=False, cli_detail_scope=None):
    folder = root / 'jobs' / job_id
    folder.mkdir(parents=True)
    inventory = fixture_run()
    inventory['inventory_complete'] = True
    inventory['complete'] = False
    (folder / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    selected = select_records(inventory, list(selected_ids))
    persist_selection(selected, folder, detail_source=detail_source,
                      cli_detail_scope=cli_detail_scope)
    selected['complete'] = complete
    (folder / 'run.json').write_text(json.dumps(selected), encoding='utf-8')
    if sealed:
        (folder / '.spt-published-prune-v1.json').write_text('{}', encoding='utf-8')
    return folder, inventory, selected


def test_resume_refuses_missing_source_folder(tmp_path, monkeypatch):
    from spt_desktop import worker

    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Missing resume source must not start a browser'))
    identity = {'folder': [1, 2], 'inventory_sha256': '0' * 64,
                'selection_sha256': '1' * 64, 'npwp': '0000000000000001',
                'year': 2025, 'year_basis': 'period',
                'detail_source': 'dom', 'selected_ids_sha256': '2' * 64}
    payload = json.dumps({'job_id': 'nonexistent', 'identity': identity},
                         separators=(',', ':'), ensure_ascii=True)
    result = worker.run_job('0000000000000001', 2025, tmp_path, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False, resume_job=payload)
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
    # No bound picker identity exists for a manifest-less folder; even a
    # well-formed payload must refuse before any browser launch.
    identity = {'folder': list((folder.stat().st_dev, folder.stat().st_ino)),
                'inventory_sha256': '0' * 64, 'selection_sha256': '1' * 64,
                'npwp': inventory['npwp'], 'year': inventory['year'],
                'year_basis': inventory['year_basis'],
                'detail_source': 'dom', 'selected_ids_sha256': '2' * 64}
    payload = json.dumps({'job_id': 'legacy-job', 'identity': identity},
                         separators=(',', ':'), ensure_ascii=True)
    result = worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False, resume_job=payload)
    assert result == 1
    assert emitted[-1]['type'] == 'terminal' and emitted[-1]['status'] == 'ERROR'
    assert emitted[-1]['message'] == (
        'Ekspor terhenti. Periksa koneksi, izin Downloads, dan checkpoint lokal; '
        'tidak ada hasil COMPLETE.')
    assert failures and str(failures[-1]) == (
        'Legacy desktop selection has no manifest; rebuild offline or start a new job')
    assert not (root / 'jobs' / 'resumed-job').exists()


@pytest.mark.parametrize('custom_storage', [False, True])
def test_resume_uses_saved_detail_source_and_skips_selection_request(tmp_path, monkeypatch, custom_storage):
    from spt_desktop import worker
    from spt_desktop.desktop_preferences import save_preferences
    from spt_desktop.paths import snapshot_storage_folder

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(
        root, 'source-job', ('21-january', 'unifikasi'), detail_source='json-first')
    downloads = tmp_path / 'Downloads'
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    destination = downloads
    storage = None
    if custom_storage:
        destination = tmp_path / 'Custom'
        destination.mkdir()
        save_preferences(root, {'storage_folder': str(destination)})
        storage = snapshot_storage_folder(root, worker.downloads_folder)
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
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    monkeypatch.setattr(worker, 'publish_workbooks',
                        lambda data, source, output, *args, **kwargs: output / 'hasil-sintetis')
    monkeypatch.setattr(worker, 'seal_completed_job',
                        lambda *args, **kwargs: pytest.fail('Resume must not seal a fresh job folder'))
    requested = []

    def request(kind, payload, percent):
        requested.append(kind)
        pytest.fail('Resume must not ask for selection or overwrite consent')

    result = worker.run_job('ignored-npwp', 'ignored-year', root, 'resumed-job', 'msedge', True,
                            emitted.append, lambda: False,
                            requests=SimpleNamespace(request=request),
                            detail_source='dom', resume_job=_payload('source-job', folder),
                            storage_folder=storage)
    assert result == 0
    assert emitted[-1]['status'] == 'COMPLETE' and emitted[-1]['percent'] == 100
    assert Path(emitted[-1]['output']) == destination / 'hasil-sintetis'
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
                            emitted.append, lambda: False,
                            resume_job=_payload('bad-scope', folder))
    assert result == 1
    assert emitted[-1]['type'] == 'terminal' and emitted[-1]['status'] == 'ERROR'
    assert emitted[-1]['output'] is None
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_resume_refuses_invalid_identifier_and_cli_only_source(tmp_path, monkeypatch):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'cli-only-job', ('21-january',), detail_source='json-only')
    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Refused resume must not start a browser'))
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                          emitted.append, lambda: False, resume_job='bad id!') == 1
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                          emitted.append, lambda: False,
                          resume_job=_payload('cli-only-job', folder)) == 1
    assert emitted[-1]['status'] == 'ERROR'
    assert not (root / 'jobs' / 'resumed-job').exists()


@pytest.mark.parametrize('case', ['completed', 'sealed', 'cli-scope', 'replaced-selection'])
def test_resume_admission_refuses_drift_without_browser_or_mutation(
        tmp_path, monkeypatch, case):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    if case == 'completed':
        folder, _, _ = resumable_folder(root, 'source-job', ('21-january',),
                                        complete=True)
    elif case == 'sealed':
        folder, _, _ = resumable_folder(root, 'source-job', ('21-january',),
                                        sealed=True)
    elif case == 'cli-scope':
        folder, _, _ = resumable_folder(
            root, 'source-job', ('21-january',),
            cli_detail_scope='pph21-only')
    else:
        folder, _, _ = resumable_folder(root, 'source-job', ('21-january',))
        payload = _payload('source-job', folder)
        # Replace the selection with a different internally valid subset
        # after the picker bound its identity. Digests no longer match.
        inventory = json.loads((folder / 'inventory.json').read_text(encoding='utf-8'))
        selected = select_records(inventory, ['unifikasi'])
        (folder / 'selection.json').unlink()
        persist_selection(selected, folder, detail_source='json-first')
        (folder / 'run.json').write_text(json.dumps(selected), encoding='utf-8')
        before = _snapshot(folder)
        emitted = []
        monkeypatch.setattr(
            worker, 'playwright_factory',
            lambda: pytest.fail('Drifted resume must not start a browser'))
        assert worker.run_job('0000000000000001', 2025, root, 'resumed-job',
                              'msedge', True, emitted.append, lambda: False,
                              resume_job=payload) == 1
        assert emitted[-1]['status'] == 'ERROR'
        assert _snapshot(folder) == before
        assert not (root / 'jobs' / 'resumed-job').exists()
        return
    payload = _payload('source-job', folder)
    before = _snapshot(folder)
    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Ineligible resume must not start a browser'))
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
                          emitted.append, lambda: False, resume_job=payload) == 1
    assert emitted[-1]['status'] == 'ERROR'
    assert _snapshot(folder) == before
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_resume_refuses_manifest_swap_deterministically_without_browser(
        tmp_path, monkeypatch):
    """Old picker payload + replaced same-scope manifest must refuse exactly."""
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'source-job', ('21-january',))
    payload = _payload('source-job', folder)
    inventory = json.loads((folder / 'inventory.json').read_text(encoding='utf-8'))
    swapped = select_records(inventory, ['unifikasi'])
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    (scratch / 'inventory.json').write_bytes((folder / 'inventory.json').read_bytes())
    persist_selection(swapped, scratch, detail_source='json-first')
    (folder / 'selection.json').write_bytes((scratch / 'selection.json').read_bytes())
    (folder / 'run.json').write_text(json.dumps(swapped), encoding='utf-8')
    before = _snapshot(folder)
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(worker, 'playwright_factory',
                        lambda: pytest.fail('Drifted resume must not start a browser'))
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job',
                          'msedge', True, emitted.append, lambda: False,
                          resume_job=payload) == 1
    assert emitted[-1]['status'] == 'ERROR'
    assert failures and str(failures[-1]) == worker._RESUME_REFUSAL
    assert _snapshot(folder) == before
    assert not (root / 'jobs' / 'resumed-job').exists()


def test_resume_swap_between_validation_and_load_never_replaces_subset(
        tmp_path, monkeypatch):
    """A concurrent manifest swap after validation cannot change the subset.

    Replacement bytes are prepared before monkeypatching. One hook writes
    them directly during capture admission. On Windows the held handles
    deny the write (PermissionError); on portable platforms the write may
    land, but the run derives from the held snapshot so the captured IDs
    remain the approved original subset. Zero publication of swapped data.
    """
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'source-job', ('21-january',))
    payload = _payload('source-job', folder)
    inventory = json.loads((folder / 'inventory.json').read_text(encoding='utf-8'))
    swapped = select_records(inventory, ['unifikasi'])
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    (scratch / 'inventory.json').write_bytes((folder / 'inventory.json').read_bytes())
    persist_selection(swapped, scratch, detail_source='json-first')
    swapped_bytes = (scratch / 'selection.json').read_bytes()
    assert swapped_bytes != (folder / 'selection.json').read_bytes()

    from coretax_resume import _selected as real_selected_fn
    attempts, denied = [], []

    def one_shot_swap(inv, saved, digest):
        if not attempts:
            attempts.append(1)
            try:
                (folder / 'selection.json').write_bytes(swapped_bytes)
            except PermissionError:
                denied.append(True)
        return real_selected_fn(inv, saved, digest)

    monkeypatch.setattr('coretax_resume._selected', one_shot_swap)
    emitted, captured = [], {}
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))

    def details(page, data, target, on_progress, check_cancel, **kwargs):
        captured['ids'] = [record['record_id'] for record in data['records']]
        data['complete'] = False
        return data

    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker.coretax, 'save_output', lambda data, target: None)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    monkeypatch.setattr(worker, 'publish_workbooks',
                        lambda *args, **kwargs: tmp_path / 'hasil-sintetis')
    result = worker.run_job('0000000000000001', 2025, root, 'resumed-job',
                            'msedge', True, emitted.append, lambda: False,
                            detail_source='dom', resume_job=payload)
    assert result == 2
    assert captured['ids'] == ['21-january']
    assert not (root / 'jobs' / 'resumed-job').exists()


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='native file-sharing denial is Windows-only')
def test_resume_holds_manifest_handles_and_denies_swap_during_capture(
        tmp_path, monkeypatch):
    """On Windows the held inventory/selection handles deny replacement."""
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'source-job', ('21-january',))
    payload = _payload('source-job', folder)
    inventory = json.loads((folder / 'inventory.json').read_text(encoding='utf-8'))
    swapped = select_records(inventory, ['unifikasi'])
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    (scratch / 'inventory.json').write_bytes((folder / 'inventory.json').read_bytes())
    persist_selection(swapped, scratch, detail_source='json-first')
    swapped_bytes = (scratch / 'selection.json').read_bytes()
    emitted, captured = [], {}
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))

    def details(page, data, target, on_progress, check_cancel, **kwargs):
        with pytest.raises(PermissionError):
            (folder / 'selection.json').write_bytes(swapped_bytes)
        captured['ids'] = [record['record_id'] for record in data['records']]
        data['complete'] = False
        return data

    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker.coretax, 'save_output', lambda data, target: None)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    monkeypatch.setattr(worker, 'publish_workbooks',
                        lambda *args, **kwargs: tmp_path / 'hasil-sintetis')
    assert worker.run_job('0000000000000001', 2025, root, 'resumed-job',
                          'msedge', True, emitted.append, lambda: False,
                          detail_source='dom', resume_job=payload) == 2
    assert captured['ids'] == ['21-january']
    # After the resume completes, custody is released and the manifest is
    # writable again.
    (folder / 'selection.json').write_bytes((folder / 'selection.json').read_bytes())


def test_concurrent_resume_refuses_second_worker_before_browser_or_mutation(
        tmp_path, monkeypatch):
    """A second worker cannot admit a source held by an active resume."""
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'source-job', ('21-january',))
    payload = _payload('source-job', folder)
    before = _snapshot(folder)
    entered, release = threading.Event(), threading.Event()
    browser_calls, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)

    def authenticate(*args, **kwargs):
        browser_calls.append(1)
        if len(browser_calls) == 1:
            entered.set()
            assert release.wait(5)
        return context, object()

    monkeypatch.setattr(worker, 'authenticate_owned', authenticate)

    def details(page, data, target, on_progress, check_cancel, **kwargs):
        data['complete'] = False
        return data

    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker.coretax, 'save_output', lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    monkeypatch.setattr(worker, 'publish_workbooks',
                        lambda *args, **kwargs: tmp_path / 'hasil-sintetis')
    first_events, second_events, first_result = [], [], []

    def run_first():
        first_result.append(worker.run_job(
            '0000000000000001', 2025, root, 'resumed-one', 'msedge', True,
            first_events.append, lambda: False, resume_job=payload))

    thread = threading.Thread(target=run_first)
    thread.start()
    try:
        assert entered.wait(5)
        assert worker.run_job(
            '0000000000000001', 2025, root, 'resumed-two', 'msedge', True,
            second_events.append, lambda: False, resume_job=payload) == 1
        assert second_events[-1]['type'] == 'terminal'
        assert second_events[-1]['status'] == 'ERROR'
        assert failures and str(failures[-1]) == worker._RESUME_REFUSAL
        assert browser_calls == [1]
        assert _snapshot(folder) == before
    finally:
        release.set()
        thread.join(10)
    assert not thread.is_alive()
    assert first_result == [2]


def test_fresh_attestation_refuses_subset_swap_between_persist_and_certify(
        tmp_path, monkeypatch):
    """A coherent same-scope manifest swapped after persist is never certified."""
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    inventory_run = fixture_run()
    inventory_run['inventory_complete'] = True
    inventory_run['complete'] = False
    swapped = []
    real_persist = worker.persist_selection

    def inventory(page, npwp, year, basis, folder, **kwargs):
        (folder / 'inventory.json').write_text(json.dumps(inventory_run), encoding='utf-8')
        return inventory_run

    def swapping_persist(selected, folder, *, detail_source='dom', cli_detail_scope=None):
        real_persist(selected, folder, detail_source=detail_source,
                     cli_detail_scope=cli_detail_scope)
        if swapped:
            return
        swapped.append(True)
        raw_inventory = (folder / 'inventory.json').read_bytes()
        other = select_records(json.loads(raw_inventory.decode('utf-8')), ['unifikasi'])
        scratch = tmp_path / 'scratch'
        scratch.mkdir()
        (scratch / 'inventory.json').write_bytes(raw_inventory)
        real_persist(other, scratch, detail_source=detail_source)
        (folder / 'selection.json').write_bytes(
            (scratch / 'selection.json').read_bytes())

    monkeypatch.setattr(worker, 'collect_inventory', inventory)
    monkeypatch.setattr(worker, 'persist_selection', swapping_persist)
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))
    monkeypatch.setattr(worker, 'collect_details',
                        lambda *args, **kwargs: pytest.fail('Swapped selection must not capture'))
    monkeypatch.setattr(worker.coretax, 'save_output',
                        lambda *args, **kwargs: pytest.fail('Swapped selection must not publish'))
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    requests = SimpleNamespace(request=lambda kind, payload, percent: {
        'selected_ids': ['21-january']})
    result = worker.run_job('0000000000000001', '2025', root, 'fresh-job',
                            'msedge', True, emitted.append, lambda: False,
                            requests=requests)
    assert result == 1
    assert emitted[-1]['type'] == 'terminal' and emitted[-1]['status'] == 'ERROR'
    assert all(event.get('type') != 'resume_attest' for event in emitted)
    assert failures and str(failures[-1]) == worker._RESUME_REFUSAL
    assert swapped == [True]
    assert not (tmp_path / 'Downloads').exists()


def test_resume_integrity_failure_before_publish_refuses_without_save(
        tmp_path, monkeypatch):
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'source-job', ('21-january',))
    payload = _payload('source-job', folder)
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))

    def details(page, data, target, on_progress, check_cancel, **kwargs):
        data['complete'] = False
        return data

    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker, '_verify_held',
                        lambda held: (_ for _ in ()).throw(
                            ValueError(worker._RESUME_REFUSAL)))
    monkeypatch.setattr(worker.coretax, 'save_output',
                        lambda *args, **kwargs: pytest.fail('Refused integrity must not save'))
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    result = worker.run_job('0000000000000001', 2025, root, 'resumed-job',
                            'msedge', True, emitted.append, lambda: False,
                            resume_job=payload)
    assert result == 1
    assert emitted[-1]['type'] == 'terminal' and emitted[-1]['status'] == 'ERROR'
    assert failures and str(failures[-1]) == worker._RESUME_REFUSAL


def test_verify_held_check_detects_changed_bytes_as_refusal(tmp_path):
    from spt_desktop import worker

    path = tmp_path / 'selection.json'
    path.write_bytes(b'{"original":true}')
    state = worker._file_state(path.lstat())
    stream = path.open('rb')
    try:
        bad = (path, None, stream, state, hashlib.sha256(b'{"swapped":true}').hexdigest())
        with pytest.raises(ValueError, match=worker._RESUME_REFUSAL):
            worker._verify_held((bad,))
        good = (path, None, stream, state, hashlib.sha256(path.read_bytes()).hexdigest())
        worker._verify_held((good,))
    finally:
        stream.close()


def test_close_held_releases_all_handles_and_records_errors(monkeypatch):
    from spt_desktop import worker

    exits, records = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        records.append((event, fields))
        return real_record(event, **fields)

    class Holder:
        def __init__(self, fail):
            self.fail = fail

        def __exit__(self, *args):
            exits.append(self.fail)
            if self.fail:
                raise OSError('synthetic release failure')

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    held = (('first', Holder(True), None, None, None),
            ('second', Holder(False), None, None, None))
    errors = worker._close_held(held, job_id='job-1')
    assert len(errors) == 1 and isinstance(errors[0], OSError)
    assert exits == [True, False]
    assert any(event == 'operation.failed'
               and fields.get('reason') == 'resume_custody_release'
               and isinstance(fields.get('error'), OSError)
               for event, fields in records)


def test_independent_resume_refuses_active_fresh_export_checkpoint(
        tmp_path, monkeypatch):
    """A separate process cannot resume a fresh export's live checkpoint."""
    from spt_desktop import worker

    root = tmp_path / 'workspace'
    ready, release = tmp_path / 'ready', tmp_path / 'release'
    script = textwrap.dedent('''
        import json, sys, time
        from contextlib import nullcontext
        from pathlib import Path
        from types import SimpleNamespace
        root = Path(sys.argv[1])
        ready = Path(sys.argv[2])
        release = Path(sys.argv[3])
        sys.path.insert(0, sys.argv[4])
        from support_runs import fixture_run
        from coretax_browser import CaptureCancelled
        from spt_desktop import worker
        run = fixture_run()
        run['inventory_complete'] = True
        run['complete'] = False

        def inventory(page, npwp, year, basis, folder, **kwargs):
            (folder / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
            return run

        def request(kind, payload, percent):
            if kind != 'selection':
                raise AssertionError(kind)
            return {'selected_ids': ['21-january']}

        def details(page, data, folder, on_progress, check_cancel, **kwargs):
            data['complete'] = False
            (folder / 'run.json').write_text(json.dumps(data), encoding='utf-8')
            ready.write_text('ready', encoding='utf-8')
            deadline = time.time() + 30
            while not release.exists() and time.time() < deadline:
                time.sleep(0.02)
            raise CaptureCancelled('synthetic fresh pause complete')

        worker.playwright_factory = lambda: nullcontext(object())
        worker.authenticate_owned = lambda *args: (
            SimpleNamespace(close=lambda: None), object())
        worker.collect_inventory = inventory
        worker.collect_details = details
        worker.downloads_folder = lambda: root / 'Downloads'
        requests = SimpleNamespace(request=request)
        sys.exit(worker.run_job(
            '0000000000000001', '2025', root, 'fresh-job', 'msedge', True,
            lambda event: None, lambda: False, requests=requests))
    ''')
    child = _start_child(script, [
        str(root), str(ready), str(release), str(Path(__file__).resolve().parent)])
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(
        worker, 'playwright_factory',
        lambda: pytest.fail('Concurrent resume must not launch a browser'))
    try:
        _wait_child_file(child, ready)
        folder = root / 'jobs' / 'fresh-job'
        payload = _payload('fresh-job', folder)
        before = _snapshot(folder)
        assert worker.run_job(
            '0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
            emitted.append, lambda: False, resume_job=payload) == 1
        assert emitted[-1]['type'] == 'terminal'
        assert emitted[-1]['status'] == 'ERROR'
        assert failures and str(failures[-1]) == worker._RESUME_REFUSAL
        assert _snapshot(folder) == before
    finally:
        _stop_child(child, release)
    assert child.returncode == 4


def test_separate_process_fence_blocks_fresh_resume_and_maintenance(
        tmp_path, monkeypatch):
    """A genuine second process excludes fresh, resume and deletion owners."""
    from spt_desktop import job_pruning as pruning
    from spt_desktop import worker
    from spt_desktop.job_maintenance import (
        delete_incomplete_jobs, inspect_job_storage, record_terminal_status)

    root = tmp_path / 'workspace'
    source_job = 'a' * 32
    fresh_job = 'b' * 32
    folder, _, _ = resumable_folder(root, source_job, ('21-january',))
    assert record_terminal_status(root, source_job, 'PARTIAL')
    preview = inspect_job_storage(root)
    removable = {row['id'] for row in preview['removable']}
    assert source_job in removable
    approvals = tuple((row['id'], row['digest']) for row in preview['removable'])
    ready, release = tmp_path / 'ready', tmp_path / 'release'
    script = textwrap.dedent('''
        import sys, time
        from pathlib import Path
        from spt_desktop.job_pruning import SourceResumeFence
        root = Path(sys.argv[1])
        ready = Path(sys.argv[3])
        release = Path(sys.argv[4])
        fences = []
        for job_id in sys.argv[2].split(','):
            fence = SourceResumeFence(root, job_id)
            fence.acquire()
            fences.append(fence)
        ready.write_text('ready', encoding='utf-8')
        deadline = time.time() + 60
        while not release.exists() and time.time() < deadline:
            time.sleep(0.02)
        for fence in fences:
            fence.release()
    ''')
    child = _start_child(script, [
        str(root), f'{fresh_job},{source_job}', str(ready), str(release)])
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(
        worker, 'playwright_factory',
        lambda: pytest.fail('Busy fence must not launch a browser'))
    monkeypatch.setattr(pruning, '_windows', lambda: True)
    try:
        _wait_child_file(child, ready)
        assert worker.run_job(
            '0000000000000001', 2025, root, fresh_job, 'msedge', True,
            emitted.append, lambda: False, detail_source='dom') == 1
        assert emitted[-1]['status'] == 'ERROR'
        assert not (root / 'jobs' / fresh_job).exists()
        payload = _payload(source_job, folder)
        before = _snapshot(folder)
        assert worker.run_job(
            '0000000000000001', 2025, root, 'resumed-job', 'msedge', True,
            emitted.append, lambda: False, resume_job=payload) == 1
        assert emitted[-1]['status'] == 'ERROR'
        assert failures and str(failures[-1]) == worker._RESUME_REFUSAL
        assert _snapshot(folder) == before
        result = delete_incomplete_jobs(root, approvals, report_reasons=True)
        assert result == {'removed': 0, 'incomplete': True,
                          'rejected': ('active_resume',)}
        assert folder.is_dir()
    finally:
        _stop_child(child, release)


def test_source_fence_slots_are_bounded_and_collisions_refuse(tmp_path):
    from spt_desktop import job_pruning as pruning

    root = tmp_path / 'workspace'
    slots = {}
    first = second = None
    for index in range(pruning._SOURCE_LOCK_SLOTS + 1):
        job_id = f'{index:032x}'
        slot = pruning._source_lock_slot(job_id)
        if slot in slots:
            first, second = slots[slot], job_id
            break
        slots[slot] = job_id
    assert first is not None and second is not None
    fence = pruning.SourceResumeFence(root, first)
    fence.acquire()
    try:
        with pytest.raises(RuntimeError, match='Resume source is busy'):
            pruning.SourceResumeFence(root, second).acquire()
    finally:
        fence.release()
    for index in range(pruning._SOURCE_LOCK_SLOTS + 100):
        with pruning.SourceResumeFence(root, f'{index:032x}'):
            pass
    lock_dir = root / '.spt-source-locks'
    assert len(list(lock_dir.iterdir())) <= pruning._SOURCE_LOCK_SLOTS
    jobs_dir = root / 'jobs'
    assert not jobs_dir.exists() or not list(jobs_dir.glob('.spt-resume-*'))


def test_legacy_resume_lock_tombstones_do_not_poison_job_enumeration(tmp_path):
    from spt_desktop import job_maintenance as maintenance
    from spt_desktop import job_pruning as pruning

    root = tmp_path / 'workspace'
    folder, _, _ = resumable_folder(root, 'a' * 32, ('21-january',))
    jobs_dir = root / 'jobs'
    for index in range(4500):
        (jobs_dir / ('.spt-resume-' + f'{index:032x}' + '.lock')).write_bytes(b'')
    found, recovery = maintenance._job_directories(root)
    assert [name for _, name, _ in found] == ['a' * 32] and not recovery
    assert [job['job_id'] for job in maintenance.resumable_jobs(root)] == ['a' * 32]
    assert pruning._candidates(root, 0, None) == [folder]


def test_source_fence_recovers_after_holder_process_death(tmp_path):
    from spt_desktop.job_pruning import SourceResumeFence

    root = tmp_path / 'workspace'
    job_id = 'a' * 32
    ready = tmp_path / 'ready'
    script = textwrap.dedent('''
        import sys, time
        from pathlib import Path
        from spt_desktop.job_pruning import SourceResumeFence
        root = Path(sys.argv[1])
        fence = SourceResumeFence(root, sys.argv[3])
        fence.acquire()
        Path(sys.argv[2]).write_text('ready', encoding='utf-8')
        while True:
            time.sleep(1)
    ''')
    child = _start_child(script, [str(root), str(ready), job_id])
    try:
        _wait_child_file(child, ready)
        with pytest.raises(RuntimeError, match='Resume source is busy'):
            SourceResumeFence(root, job_id).acquire()
        child.kill()
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
        if child.stdout is not None:
            child.stdout.close()
        if child.stderr is not None:
            child.stderr.close()
    with SourceResumeFence(root, job_id) as fence:
        assert fence is not None


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='Windows case-insensitive path alias regression')
def test_windows_case_alias_retains_same_source_fence(tmp_path, monkeypatch):
    from spt_desktop import job_pruning as pruning
    from spt_desktop import worker
    from spt_desktop.job_maintenance import (
        delete_incomplete_jobs, inspect_job_storage, record_terminal_status)

    root = tmp_path / 'workspace'
    source_job = 'abcdef0123456789abcdef0123456789'
    alias = source_job.upper()
    folder, _, _ = resumable_folder(root, source_job, ('21-january',))
    assert record_terminal_status(root, source_job, 'PARTIAL')
    preview = inspect_job_storage(root)
    approvals = tuple((row['id'], row['digest']) for row in preview['removable'])
    assert source_job in {row['id'] for row in preview['removable']}
    ready, release = tmp_path / 'ready', tmp_path / 'release'
    script = textwrap.dedent('''
        import sys, time
        from pathlib import Path
        from spt_desktop.job_pruning import SourceResumeFence
        root = Path(sys.argv[1])
        fence = SourceResumeFence(root, sys.argv[3])
        fence.acquire()
        Path(sys.argv[2]).write_text('ready', encoding='utf-8')
        while not Path(sys.argv[4]).exists():
            time.sleep(0.02)
        fence.release()
    ''')
    child = _start_child(script, [
        str(root), str(ready), source_job, str(release)])
    emitted, failures = [], []
    real_record = worker.diagnostics.record

    def record(event, **fields):
        if event == 'operation.failed':
            failures.append(fields.get('error'))
        return real_record(event, **fields)

    monkeypatch.setattr(worker.diagnostics, 'record', record)
    monkeypatch.setattr(
        worker, 'playwright_factory',
        lambda: pytest.fail('Case alias must not launch a browser'))
    monkeypatch.setattr(pruning, '_windows', lambda: True)
    try:
        _wait_child_file(child, ready)
        payload = _payload(alias, folder)
        before = _snapshot(folder)
        assert worker.run_job(
            '0000000000000001', 2025, root, 'resumed-alias', 'msedge', True,
            emitted.append, lambda: False, resume_job=payload) == 1
        assert emitted[-1]['type'] == 'terminal'
        assert emitted[-1]['status'] == 'ERROR'
        assert failures and str(failures[-1]) == worker._RESUME_REFUSAL
        assert _snapshot(folder) == before
        result = delete_incomplete_jobs(root, approvals, report_reasons=True)
        assert result == {'removed': 0, 'incomplete': True,
                          'rejected': ('active_resume',)}
        assert folder.is_dir()
    finally:
        _stop_child(child, release)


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
    identity = {'folder': [1, 2], 'inventory_sha256': '0' * 64,
                'selection_sha256': '1' * 64, 'npwp': '0000000000000001',
                'year': 2025, 'year_basis': 'period',
                'detail_source': 'dom', 'selected_ids_sha256': '2' * 64}
    payload = json.dumps({'job_id': 'source-job', 'identity': identity},
                         separators=(',', ':'), ensure_ascii=True)
    assert worker.main(['--root', str(tmp_path), '--job-id', 'resumed-job',
                        '--resume-job', payload, '--account', '']) == 0
    assert len(seen) == 1 and seen[0].resume_job == payload
    assert seen[0].npwp is None and seen[0].year is None


@pytest.mark.parametrize('other_tool', ['--mpn-only', '--workspace-scope', '--workspace-reader', '--faktur'])
def test_main_rejects_resume_job_with_other_tool_or_invalid_id(tmp_path, monkeypatch, other_tool):
    from spt_desktop import worker

    entered = []
    monkeypatch.setattr(worker, '_authorized', lambda args: entered.append(args) or 0)
    identity = {'folder': [1, 2], 'inventory_sha256': '0' * 64,
                'selection_sha256': '1' * 64, 'npwp': '0000000000000001',
                'year': 2025, 'year_basis': 'period',
                'detail_source': 'dom', 'selected_ids_sha256': '2' * 64}
    payload = json.dumps({'job_id': 'source-job', 'identity': identity},
                         separators=(',', ':'), ensure_ascii=True)
    with pytest.raises(SystemExit, match='2'):
        worker.main(['--root', str(tmp_path), '--job-id', 'resumed-job',
                     '--resume-job', payload, other_tool])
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
    identity = {'folder': [1, 2], 'inventory_sha256': '0' * 64,
                'selection_sha256': '1' * 64, 'npwp': '0000000000000001',
                'year': 2025, 'year_basis': 'period',
                'detail_source': 'dom', 'selected_ids_sha256': '2' * 64}
    payload = json.dumps({'job_id': 'source-job', 'identity': identity},
                         separators=(',', ':'), ensure_ascii=True)
    args = SimpleNamespace(resume_reader=False, audit_program=False, kkp_ews_upload=False,
                           kkp_ews=False, kkp=False, faktur=False, detail_source='dom',
                           account='', mpn_only=False, mpn_scoped_only=False,
                           resume_job=payload, npwp=None, year=None,
                           root=Path('fixture-root'), job_id='resumed-job',
                           browser='msedge', visible=True)
    assert worker._run_operation(args, None, lambda event: None, lambda: None,
                                 None, threading.Event()) == 0
    assert seen['resume_job'] == payload
    assert seen['account'] == ''
