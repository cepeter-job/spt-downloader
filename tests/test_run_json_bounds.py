"""Issue #509/#567: bounded streaming and reading for run.json checkpoints."""
import hashlib
import io
import json
from types import SimpleNamespace

import pytest

import coretax
import coretax_browser
import coretax_resume
import coretax_run_json
from spt_desktop import diagnostics
from spt_desktop import job_pruning as pruning
from spt_desktop import publication_recovery
from support_browser_protocol import SourcePage, run_fixture as browser_run_fixture
from support_runs import fixture_run
from support_selected_capture import synthetic_browser


def test_run_json_writer_compacts_and_fails_closed_above_bound(tmp_path, monkeypatch):
    path = tmp_path / 'run.json'
    coretax_browser._atomic_checkpoint(path, {'a': 1, 'text': 'synthetic'})
    assert path.read_bytes() == b'{"a":1,"text":"synthetic"}'
    assert coretax_run_json.load_run_json(path) == {'a': 1, 'text': 'synthetic'}
    old = path.read_bytes()

    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 16)
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        coretax_browser._atomic_checkpoint(path, {'text': 'x' * 100})
    assert path.read_bytes() == old
    assert not list(tmp_path.glob('run.json.*.tmp'))


def test_published_run_json_uses_same_compact_bounded_encoding(tmp_path):
    run = fixture_run()
    coretax.save_output(run, tmp_path)
    raw = (tmp_path / 'run.json').read_bytes()
    saved = coretax_run_json.load_run_json(tmp_path / 'run.json')
    assert raw == json.dumps(saved, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    assert b'\n' not in raw


def test_streamed_checkpoint_matches_compact_utf8_bytes_and_exact_bound(tmp_path, monkeypatch):
    value = {'text': 'é', 'items': ['漢字', 1, True, None],
             'nested': {'key': 'value'}}
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    assert len(raw) > len(raw.decode('utf-8'))
    path = tmp_path / 'run.json'
    writes = []

    class ChunkStream:
        def write(self, raw):
            writes.append(raw)
            return len(raw)

    chunked = {'items': list(range(20_000))}
    expected = json.dumps(chunked, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    assert coretax_run_json.write_run_json(ChunkStream(), chunked) == len(expected)
    assert len(writes) > 1 and b''.join(writes) == expected
    assert max(map(len, writes)) <= coretax_run_json.RUN_JSON_WRITE_BATCH_BYTES
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(raw))
    stream = io.BytesIO()
    assert coretax_run_json.write_run_json(stream, value) == len(raw)
    assert stream.getvalue() == raw
    assert coretax_run_json.run_json_sha256(value) == hashlib.sha256(raw).digest()
    coretax_browser._atomic_checkpoint(path, value)
    assert path.read_bytes() == raw
    old = path.read_bytes()

    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(raw) - 1)
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        coretax_browser._atomic_checkpoint(path, value)
    assert path.read_bytes() == old
    assert not list(tmp_path.glob('run.json.*.tmp'))


def test_oversized_stream_stops_before_complete_traversal(monkeypatch):
    class CountingValues(list):
        seen = 0

        def __iter__(self):
            for item in super().__iter__():
                self.seen += 1
                yield item

    values = CountingValues(range(100_000))
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 128)
    with pytest.raises(coretax_run_json.RunJsonTooLarge):
        coretax_run_json.write_run_json(io.BytesIO(), {'items': values})
    assert 0 < values.seen < 1000


def test_production_run_json_writers_use_shared_stream_writer(tmp_path, monkeypatch):
    writes = []
    write_run_json = coretax_run_json.write_run_json

    def record_write(stream, value):
        writes.append(value)
        return write_run_json(stream, value)

    monkeypatch.setattr(coretax_run_json, 'write_run_json', record_write)
    checkpoint = tmp_path / 'checkpoint' / 'run.json'
    checkpoint.parent.mkdir()
    coretax_browser._atomic_checkpoint(checkpoint, {'a': 1})
    assert checkpoint.read_bytes() == b'{"a":1}'
    assert writes == [{'a': 1}]

    run = fixture_run()
    folder = tmp_path / 'published'
    coretax.save_output(run, folder)
    saved = coretax_run_json.load_run_json(folder / 'run.json')
    assert saved['npwp'] == run['npwp'] and saved['year'] == run['year']
    assert len(writes) == 2 and writes[1]['npwp'] == saved['npwp']


def test_streamed_checkpoint_interrupt_keeps_prior_bytes_and_removes_temp(tmp_path, monkeypatch):
    path = tmp_path / 'run.json'
    prior = b'{"synthetic":"prior"}'
    path.write_bytes(prior)

    def interrupted(stream, value):
        stream.write(b'{"synthetic":"partial"')
        stream.flush()
        raise KeyboardInterrupt()

    monkeypatch.setattr(coretax_run_json, 'write_run_json', interrupted)
    with pytest.raises(KeyboardInterrupt):
        coretax_browser._atomic_checkpoint(path, {'synthetic': 'replacement'})
    assert path.read_bytes() == prior
    assert not list(tmp_path.glob('run.json.*.tmp'))


def test_interrupted_published_run_json_staging_keeps_prior_publication(tmp_path, monkeypatch):
    run = fixture_run()
    coretax.save_output(run, tmp_path)
    before = {path.relative_to(tmp_path).as_posix(): path.read_bytes()
              for path in tmp_path.rglob('*') if path.is_file()}
    replacement = fixture_run()
    replacement['taxpayer_name'] = 'SYNTHETIC UPDATED NAME'

    def interrupted(stream, value):
        stream.write(b'{"synthetic":')
        stream.flush()
        raise KeyboardInterrupt()

    monkeypatch.setattr(coretax_run_json, 'write_run_json', interrupted)
    with pytest.raises(KeyboardInterrupt):
        coretax.save_output(replacement, tmp_path)
    assert {path.relative_to(tmp_path).as_posix(): path.read_bytes()
            for path in tmp_path.rglob('*') if path.is_file()} == before
    assert not list(tmp_path.glob('.spt-export-*'))
    assert 'output_files' not in replacement


def test_publish_manifest_digest_mismatch_refuses_before_any_move(tmp_path, monkeypatch):
    initial = fixture_run()
    coretax.save_output(initial, tmp_path)
    durable = {path.relative_to(tmp_path).as_posix(): path.read_bytes()
               for path in tmp_path.rglob('*') if path.is_file()}
    prior_staging = {path.name for path in tmp_path.glob('.spt-export-*')}
    replacement = fixture_run()
    replacement['taxpayer_name'] = 'SYNTHETIC REPLACEMENT NAME'

    monkeypatch.setattr(coretax_run_json, 'run_json_sha256', lambda value: b'\x00' * 32)
    with pytest.raises(ValueError, match='Staged run.json differs'):
        coretax.save_output(replacement, tmp_path)

    durable_after = {
        path.relative_to(tmp_path).as_posix(): path.read_bytes()
        for path in tmp_path.rglob('*')
        if path.is_file() and not path.relative_to(tmp_path).parts[0].startswith('.spt-export-')
    }
    assert durable_after == durable
    assert 'output_files' not in replacement
    retained = [path for path in tmp_path.glob('.spt-export-*') if path.name not in prior_staging]
    assert len(retained) == 1 and retained[0].is_dir()
    assert not (retained[0] / 'backup').exists()
    staged_run = coretax_run_json.load_run_json(retained[0] / 'run.json')
    assert staged_run['taxpayer_name'] == 'SYNTHETIC REPLACEMENT NAME'
    assert (retained[0] / 'run.json').read_bytes() == json.dumps(
        staged_run, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    assert not list(tmp_path.rglob('backup'))


def test_cli_scope_reader_rejects_oversized_run_json(tmp_path, monkeypatch):
    run = fixture_run()
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 64)
    (tmp_path / 'run.json').write_text(
        json.dumps({key: run[key] for key in ('npwp', 'year', 'year_basis')}
                   | {'padding': 'x' * 200}), encoding='utf-8')
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        coretax._check_output_scope(run, tmp_path)


def test_cli_from_json_reader_rejects_oversized_run_json(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 64)
    source = tmp_path / 'source.json'
    source.write_bytes(json.dumps(fixture_run()).encode('utf-8') + b' ' * 200)
    log_root = tmp_path / 'diagnostic'
    monkeypatch.setenv('SPT_LOG_ROOT', str(log_root))
    monkeypatch.setenv('SPT_LOG_LEVEL', 'INFO')
    code = coretax.main(['--from-json', str(source), '--output', str(tmp_path / 'out')])
    assert code == 1
    assert coretax_run_json.RUN_JSON_TOO_LARGE in capsys.readouterr().err
    assert not (tmp_path / 'out').exists()
    rows = [json.loads(line) for path in sorted((log_root / 'logs').glob('diag-*.jsonl'))
            for line in path.read_text(encoding='utf-8').splitlines()]
    failed = next(row for row in rows
                  if row['event'] == 'operation.failed' and row.get('reason') == 'run_json_too_large')
    assert failed['status'] == 'ERROR' and failed['error']['type'] == 'RunJsonTooLarge'
    finished = next(row for row in rows if row['event'] == 'operation.finished')
    assert (finished['exit_code'], finished['status']) == (1, 'ERROR')


def test_cli_from_json_augmented_writer_size_refusal_keeps_prior_durable_bytes(
        tmp_path, monkeypatch, capsys):
    run = fixture_run()
    raw = json.dumps(run, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    source = tmp_path / 'source.json'
    source.write_bytes(raw)
    folder = tmp_path / 'output'
    folder.mkdir()
    prior = json.dumps({key: run[key] for key in ('npwp', 'year', 'year_basis')},
                       separators=(',', ':')).encode('utf-8')
    (folder / 'run.json').write_bytes(prior)
    # The valid input fits, but staged publication adds output metadata above the cap.
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(raw) + 1)
    log_root = tmp_path / 'diagnostic'
    monkeypatch.setenv('SPT_LOG_ROOT', str(log_root))
    monkeypatch.setenv('SPT_LOG_LEVEL', 'INFO')
    code = coretax.main(['--from-json', str(source), '--output', str(folder)])
    assert code == 1
    stderr = capsys.readouterr().err
    assert coretax_run_json.RUN_JSON_TOO_LARGE in stderr
    assert 'BLOCKED' not in stderr
    assert (folder / 'run.json').read_bytes() == prior
    assert not (folder / 'resume.xlsx').exists()
    assert not list(folder.glob('.spt-export-*'))
    rows = [json.loads(line) for path in sorted((log_root / 'logs').glob('diag-*.jsonl'))
            for line in path.read_text(encoding='utf-8').splitlines()]
    failed = [row for row in rows
              if row['event'] == 'operation.failed' and row.get('reason') == 'run_json_too_large']
    assert failed and failed[-1]['status'] == 'ERROR'
    assert failed[-1]['error']['type'] == 'RunJsonTooLarge'
    finished = next(row for row in rows if row['event'] == 'operation.finished')
    assert (finished['exit_code'], finished['status']) == (1, 'ERROR')


def test_legacy_resume_run_json_reader_rejects_oversized_checkpoint(tmp_path, monkeypatch):
    folder = tmp_path / 'job'
    folder.mkdir()
    inventory = {'npwp': '0000000000000001', 'year': 2025,
                 'year_basis': 'period', 'records': []}
    (folder / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    (folder / 'run.json').write_text(json.dumps(inventory) + ' ' * 2000, encoding='utf-8')
    monkeypatch.setattr(coretax_resume, '_MAX_BYTES', 512)
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        coretax_resume.load_resume_inventory(folder)


def test_desktop_pruning_keeps_the_shared_run_json_bound(tmp_path, monkeypatch):
    assert pruning._MAX_RUN_BYTES == coretax_run_json.RUN_JSON_MAX_BYTES
    # The seal/marker limit stays independent from the run aggregate.
    assert pruning._MAX_SEAL_BYTES == 128 * 1024
    path = tmp_path / 'run.json'
    path.write_bytes(b'{"complete":true}' + b' ' * 200)
    monkeypatch.setattr(pruning, '_MAX_RUN_BYTES', 32)
    with pytest.raises(pruning._MetadataTooLarge, match='run.json exceeds'):
        pruning._read_run_metadata(path, deadline=float('inf'), context='synthetic')


@pytest.mark.parametrize('raw', [
    json.dumps({'npwp': '0000000000000001', 'year': 2025,
                'year_basis': 'period'}).encode('utf-16'),
    json.dumps({'npwp': '0000000000000001', 'year': 2025,
                'year_basis': 'period'}).encode('utf-32'),
    b'{"npwp":"0000000000000001","year":2025,"year_basis":"period","bad":"\xff"}',
])
def test_run_json_reader_requires_strict_utf8(tmp_path, monkeypatch, raw):
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(raw) + 1)
    path = tmp_path / 'run.json'
    path.write_bytes(raw)
    with pytest.raises((UnicodeDecodeError, json.JSONDecodeError)):
        coretax_run_json.load_run_json(path)


def _non_utf8_json(value, kind):
    if kind == 'malformed':
        return json.dumps(value).encode('utf-8').replace(b'0000000000000001',
                                                        b'000000000000000\xff')
    return json.dumps(value).encode(kind)


@pytest.mark.parametrize('kind', ['utf-16', 'utf-32', 'malformed'])
def test_cli_scope_reader_rejects_non_utf8_run_json(tmp_path, kind):
    run = fixture_run()
    scope = {key: run[key] for key in ('npwp', 'year', 'year_basis')}
    (tmp_path / 'run.json').write_bytes(_non_utf8_json(scope, kind))
    with pytest.raises((UnicodeDecodeError, json.JSONDecodeError)):
        coretax._check_output_scope(run, tmp_path)


@pytest.mark.parametrize('kind', ['utf-16', 'utf-32', 'malformed'])
def test_cli_from_json_rejects_non_utf8_run_json(tmp_path, kind):
    source = tmp_path / 'source.json'
    source.write_bytes(_non_utf8_json(fixture_run(), kind))
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--from-json', str(source), '--output', str(tmp_path / 'out')])
    assert exc.value.code == 2
    assert not (tmp_path / 'out').exists()


def _fake_cli_browser(monkeypatch, inventory):
    page = SimpleNamespace(set_viewport_size=lambda _: None,
                           is_closed=lambda: False, close=lambda: None)
    context = SimpleNamespace(new_page=lambda: page, close=lambda: None)

    class Driver:
        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(
                launch_persistent_context=lambda *args, **kwargs: context))

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(coretax, 'sync_playwright', lambda: Driver())
    monkeypatch.setattr(coretax, 'system_ca_manager', lambda manager: manager)
    monkeypatch.setattr(coretax, 'authenticate', lambda *args, **kwargs: None)
    monkeypatch.setattr(coretax, 'collect_inventory', inventory)


def test_live_cli_oversized_publication_reports_size_refusal_and_keeps_prior_run(
        tmp_path, monkeypatch, capsys):
    run = fixture_run()
    folder = tmp_path / 'result'
    folder.mkdir()
    prior = json.dumps({key: run[key] for key in ('npwp', 'year', 'year_basis')},
                       separators=(',', ':')).encode('utf-8')
    (folder / 'run.json').write_bytes(prior)

    def inventory(page, npwp, year, basis, destination, **kwargs):
        assert destination == folder
        return fixture_run()

    real_save_output = coretax.save_output

    def refused_publication(current, destination, **kwargs):
        # Exercise the real staging writer, then force the shared bound so the
        # refusal crosses the same live terminal boundary as an oversized run.
        monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 256)
        return real_save_output(current, destination, **kwargs)

    _fake_cli_browser(monkeypatch, inventory)
    monkeypatch.setattr(coretax, 'save_output', refused_publication)
    code = coretax._main(['--npwp', run['npwp'], '--year', '2025',
                          '--output', str(folder), '--inventory-only',
                          '--non-interactive'])
    assert code == 1
    stderr = capsys.readouterr().err
    assert coretax_run_json.RUN_JSON_TOO_LARGE in stderr
    assert 'BLOCKED: capture/export failed' not in stderr
    assert (folder / 'run.json').read_bytes() == prior
    assert not (folder / 'resume.xlsx').exists()
    assert not list(folder.glob('.spt-export-*'))


def test_failed_cli_run_checkpoint_size_refusal_keeps_prior_durable_bytes(
        tmp_path, monkeypatch, capsys):
    run = fixture_run()
    prior = json.dumps({key: run[key] for key in ('npwp', 'year', 'year_basis')},
                       separators=(',', ':')).encode('utf-8')
    (tmp_path / 'run.json').write_bytes(prior)
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(prior) + 100)
    assert coretax._failed_cli_run(run, tmp_path) == 1
    assert coretax_run_json.RUN_JSON_TOO_LARGE in capsys.readouterr().err
    assert (tmp_path / 'run.json').read_bytes() == prior
    assert not list(tmp_path.glob('run.json.*.tmp'))


def test_desktop_worker_reports_oversized_checkpoint_without_publication(
        tmp_path, monkeypatch):
    from spt_desktop import worker

    state = {}
    synthetic_browser(worker, monkeypatch, state)
    run = fixture_run()
    run['inventory_complete'] = True
    folder = tmp_path / 'workspace' / 'jobs' / 'synthetic-run-json'
    prior = json.dumps({key: run[key] for key in ('npwp', 'year', 'year_basis')},
                       separators=(',', ':')).encode('utf-8')
    events = []

    def inventory(page, npwp, year, basis, destination, **kwargs):
        destination.mkdir(parents=True, exist_ok=True)
        (destination / 'run.json').write_bytes(prior)
        (destination / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
        return run

    def details(page, data, destination, on_progress, check_cancel):
        for ordinal in range(1, len(data['records']) + 1):
            check_cancel()
            on_progress(data, ordinal)
        return data

    monkeypatch.setattr(worker, 'collect_inventory', inventory)
    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 256)
    requests = SimpleNamespace(request=lambda kind, payload, percent: {
        'selected_ids': [record['record_id'] for record in payload['records']]})

    code = worker.run_job('0000000000000001', '2025', tmp_path / 'workspace',
                          'synthetic-run-json', 'msedge', True, events.append,
                          lambda: False, requests=requests)

    assert code == 1
    terminal = [event for event in events if event['type'] == 'terminal']
    assert len(terminal) == 1 and terminal[0]['status'] == 'ERROR'
    assert terminal[0]['message_code'] == 'terminal.run_json_too_large'
    assert '128 MiB' in terminal[0]['message'] and terminal[0]['percent'] < 100
    assert (folder / 'run.json').read_bytes() == prior
    assert not (tmp_path / 'Downloads').exists()
    assert state['browser_closed'] and state['driver_closed']


@pytest.mark.parametrize('active,expected', [
    ('CaptureCancelled', coretax_browser.CaptureCancelled),
    ('PortalAccessBlocked', coretax_browser.PortalAccessBlocked),
    ('KeyboardInterrupt', KeyboardInterrupt),
])
def test_collector_finalization_size_refusal_preserves_active_exception(
        tmp_path, monkeypatch, active, expected):
    prior = b'{"complete":false,"scope":"prior"}' + b' ' * 200
    (tmp_path / 'run.json').write_bytes(prior)
    progress_calls = []

    def refuse(*args, **kwargs):
        error = {'CaptureCancelled': coretax_browser.CaptureCancelled('Synthetic Stop'),
                 'PortalAccessBlocked': coretax_browser.PortalAccessBlocked('Synthetic block'),
                 'KeyboardInterrupt': KeyboardInterrupt()}[active]
        raise error

    # The real collector reaches its per-record finalization, where the record
    # checkpoint fits but the aggregate checkpoint exceeds the bound.
    monkeypatch.setattr(coretax_browser, 'capture_detail', refuse)
    monkeypatch.setattr(coretax_browser, 'wait_idle', lambda *args, **kwargs: None)
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 400)
    with pytest.raises(expected):
        coretax_browser.collect_details(
            SourcePage(), browser_run_fixture(), tmp_path,
            on_progress=lambda *args: progress_calls.append(args))

    assert progress_calls == [], 'Unwinding must not schedule a workbook export'
    assert (tmp_path / 'run.json').read_bytes() == prior


@pytest.mark.parametrize('active,expected', [
    ('CaptureCancelled', coretax_browser.CaptureCancelled),
    ('KeyboardInterrupt', KeyboardInterrupt),
])
@pytest.mark.parametrize('bound', [400, 10_000_000])
def test_collector_recovery_probe_cancellation_keeps_precedence(
        tmp_path, monkeypatch, active, expected, bound):
    prior = b'{"complete":false,"scope":"prior"}' + b' ' * 200
    (tmp_path / 'run.json').write_bytes(prior)
    progress_calls = []
    armed = []

    def fail_ordinary(*args, **kwargs):
        # Arm cancellation only once the ordinary failure is being handled,
        # so the next check_cancel call is the real recovery probe's.
        armed.append(True)
        raise RuntimeError('Synthetic restoration failure')

    def cancel(check_cancel):
        if armed:
            error = {'CaptureCancelled': coretax_browser.CaptureCancelled('Synthetic Stop'),
                     'KeyboardInterrupt': KeyboardInterrupt()}[active]
            armed.clear()
            raise error
        check_cancel()

    monkeypatch.setattr(coretax_browser, 'capture_detail', fail_ordinary)
    monkeypatch.setattr(coretax_browser, 'wait_idle', lambda *args, **kwargs: None)
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', bound)
    with pytest.raises(expected):
        coretax_browser.collect_details(
            SourcePage(), browser_run_fixture(), tmp_path,
            on_progress=lambda *args: progress_calls.append(args),
            check_cancel=lambda: cancel(lambda: None))

    assert progress_calls == [], 'Unwinding must not schedule a workbook export'
    if bound < 1000:
        # Above the aggregate cap: the refusal never replaces the prior bytes.
        assert (tmp_path / 'run.json').read_bytes() == prior


def test_collector_finalization_size_refusal_is_fatal_without_active_exception(
        tmp_path, monkeypatch):
    prior = b'{"complete":false}' + b' ' * 200
    (tmp_path / 'run.json').write_bytes(prior)
    monkeypatch.setattr(coretax_browser, 'capture_detail', lambda *args, **kwargs: {
        'sections': [], 'capture_complete': True, 'errors': []})
    monkeypatch.setattr(coretax_browser, 'wait_idle', lambda *args, **kwargs: None)
    # Above the durable record checkpoint, below the aggregate checkpoint.
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 400)
    with pytest.raises(coretax_run_json.RunJsonTooLarge):
        coretax_browser.collect_details(SourcePage(), browser_run_fixture(), tmp_path)
    assert (tmp_path / 'run.json').read_bytes() == prior


def test_collector_ignores_unrelated_caller_exception_within_bound(tmp_path, monkeypatch):
    prior = b'{"complete":false}' + b' ' * 200
    (tmp_path / 'run.json').write_bytes(prior)
    progress = []
    monkeypatch.setattr(coretax_browser, 'capture_detail', lambda *args, **kwargs: {
        'sections': [], 'capture_complete': True, 'errors': []})
    monkeypatch.setattr(coretax_browser, 'wait_idle', lambda *args, **kwargs: None)
    try:
        raise LookupError('Unrelated caller failure')
    except LookupError:
        run = coretax_browser.collect_details(
            SourcePage(), browser_run_fixture(), tmp_path,
            on_progress=lambda *args: progress.append(args))
    # A caller-handled exception is not this record unwinding: progress runs.
    assert len(progress) == len(run['records'])


def test_collector_ignores_unrelated_caller_exception_above_bound(tmp_path, monkeypatch):
    prior = b'{"complete":false}' + b' ' * 200
    (tmp_path / 'run.json').write_bytes(prior)
    progress = []
    monkeypatch.setattr(coretax_browser, 'capture_detail', lambda *args, **kwargs: {
        'sections': [], 'capture_complete': True, 'errors': []})
    monkeypatch.setattr(coretax_browser, 'wait_idle', lambda *args, **kwargs: None)
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 400)
    with pytest.raises(coretax_run_json.RunJsonTooLarge):
        try:
            raise LookupError('Unrelated caller failure')
        except LookupError:
            coretax_browser.collect_details(
                SourcePage(), browser_run_fixture(), tmp_path,
                on_progress=lambda *args: progress.append(args))
    assert progress == []
    assert (tmp_path / 'run.json').read_bytes() == prior


def test_desktop_stop_size_refusal_keeps_cancellation_precedence(tmp_path, monkeypatch):
    from spt_desktop import worker

    state = {}
    synthetic_browser(worker, monkeypatch, state)
    run = fixture_run()
    run['inventory_complete'] = True
    folder = tmp_path / 'workspace' / 'jobs' / 'synthetic-stop-json'
    prior = b'{"complete":false}' + b' ' * 1000
    events = []

    def inventory(page, npwp, year, basis, destination, **kwargs):
        destination.mkdir(parents=True, exist_ok=True)
        (destination / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
        return run

    def details(page, data, destination, on_progress, check_cancel, **kwargs):
        (destination / 'run.json').write_bytes(prior)
        raise worker.CaptureCancelled('Synthetic Stop after durable bytes')

    monkeypatch.setattr(worker, 'collect_inventory', inventory)
    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 64)
    requests = SimpleNamespace(request=lambda kind, payload, percent: {
        'selected_ids': [record['record_id'] for record in payload['records']]})

    code = worker.run_job('0000000000000001', '2025', tmp_path / 'workspace',
                          'synthetic-stop-json', 'msedge', True, events.append,
                          lambda: False, requests=requests)

    assert code == 4
    terminal = [event for event in events if event['type'] == 'terminal']
    assert len(terminal) == 1 and terminal[0]['status'] == 'CANCELLED'
    assert terminal[0]['percent'] < 100 and terminal[0]['output'] is None
    assert (folder / 'run.json').read_bytes() == prior
    assert not (tmp_path / 'Downloads').exists()
    assert state['browser_closed'] and state['driver_closed']


def test_run_json_refusal_diagnostic_keeps_fixed_type_and_reason(tmp_path):
    error = coretax_run_json.RunJsonTooLarge(coretax_run_json.RUN_JSON_TOO_LARGE)
    with diagnostics.session(tmp_path, 'cli') as log:
        diagnostics.record('operation.failed', error=error, status='ERROR',
                           reason='run_json_too_large')
        assert log.flush()
    rows = [json.loads(line) for path in sorted((tmp_path / 'logs').glob('diag-*.jsonl'))
            for line in path.read_text(encoding='utf-8').splitlines()]
    row = next(item for item in rows if item['event'] == 'operation.failed')
    assert row['error']['type'] == 'RunJsonTooLarge'
    assert row['reason'] == 'run_json_too_large'


def test_publication_recovery_keeps_run_and_manifest_bounds_independent(tmp_path, monkeypatch):
    assert publication_recovery._MAX_RUN_BYTES == coretax_run_json.RUN_JSON_MAX_BYTES
    assert publication_recovery._MAX_MANIFEST == 64 * 1024 * 1024
    monkeypatch.setattr(publication_recovery, '_MAX_RUN_BYTES', 128)
    monkeypatch.setattr(publication_recovery, '_MAX_MANIFEST', 64)

    run_path = tmp_path / 'run.json'
    # Above the old 64-byte manifest cap, below the new 128-byte run cap.
    run_path.write_bytes(b'{"schema":1}' + b' ' * 100)
    assert publication_recovery._read(run_path, max_bytes=publication_recovery._MAX_RUN_BYTES) == {'schema': 1}
    run_path.write_bytes(b'{"schema":1}' + b' ' * 200)
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        publication_recovery._read(run_path, max_bytes=publication_recovery._MAX_RUN_BYTES)

    manifest_path = tmp_path / 'manifest.json'
    manifest_path.write_bytes(b'{"schema":1}' + b' ' * 100)
    with pytest.raises(ValueError, match='Publication recovery manifest is too large'):
        publication_recovery._read(manifest_path, max_bytes=publication_recovery._MAX_MANIFEST)


def test_run_json_bound_counts_exact_utf8_bytes(tmp_path, monkeypatch):
    value = {'text': 'é', 'items': ['漢字']}
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    assert len(raw) > len(json.dumps(value, ensure_ascii=False, separators=(',', ':')))
    path = tmp_path / 'run.json'
    path.write_bytes(raw)
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(raw))
    assert coretax_run_json.load_run_json(path) == value
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', len(raw) - 1)
    with pytest.raises(coretax_run_json.RunJsonTooLarge):
        coretax_run_json.load_run_json(path)
