"""Issue #509: one bounded policy for run.json writers and readers."""
import json

import pytest

import coretax
import coretax_resume
import coretax_run_json
from coretax_browser import _atomic_checkpoint
from spt_desktop import job_pruning as pruning
from support_runs import fixture_run


def test_run_json_writer_compacts_and_fails_closed_above_bound(tmp_path, monkeypatch):
    path = tmp_path / 'run.json'
    _atomic_checkpoint(path, {'a': 1, 'text': 'synthetic'})
    assert path.read_bytes() == b'{"a":1,"text":"synthetic"}'
    assert coretax_run_json.load_run_json(path) == {'a': 1, 'text': 'synthetic'}
    old = path.read_bytes()

    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 16)
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        _atomic_checkpoint(path, {'text': 'x' * 100})
    assert path.read_bytes() == old
    assert not list(tmp_path.glob('run.json.*.tmp'))


def test_published_run_json_uses_same_compact_bounded_encoding(tmp_path):
    run = fixture_run()
    coretax.save_output(run, tmp_path)
    raw = (tmp_path / 'run.json').read_bytes()
    saved = coretax_run_json.load_run_json(tmp_path / 'run.json')
    assert raw == coretax_run_json.encode_run_json(saved)
    assert b'\n' not in raw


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
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--from-json', str(source), '--output', str(tmp_path / 'out')])
    assert exc.value.code == 2
    assert 'run.json exceeds' in capsys.readouterr().err


def test_legacy_resume_run_json_reader_rejects_oversized_checkpoint(tmp_path, monkeypatch):
    folder = tmp_path / 'job'
    folder.mkdir()
    inventory = {'npwp': '0000000000000001', 'year': 2025,
                 'year_basis': 'period', 'records': []}
    (folder / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    (folder / 'run.json').write_text(json.dumps(inventory) + ' ' * 400, encoding='utf-8')
    monkeypatch.setattr(coretax_resume, '_MAX_BYTES', 512)
    with pytest.raises(coretax_run_json.RunJsonTooLarge, match='run.json exceeds'):
        coretax_resume.load_resume_inventory(folder)


def test_desktop_pruning_keeps_the_shared_run_json_bound(tmp_path, monkeypatch):
    assert pruning._MAX_RUN_BYTES == coretax_run_json.RUN_JSON_MAX_BYTES
    path = tmp_path / 'run.json'
    path.write_bytes(b'{"complete":true}' + b' ' * 200)
    monkeypatch.setattr(pruning, '_MAX_RUN_BYTES', 32)
    with pytest.raises(pruning._MetadataTooLarge):
        pruning._read_run_metadata(path, deadline=float('inf'), context='synthetic')
