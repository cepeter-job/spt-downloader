"""Synthetic offline migration tests. Never access live Downloads."""
import pytest

import coretax
from scripts import migrate_historical_output as migration

NPWP = '0000000000000001'
NAME = f'{NPWP} - PT SYNTHETIC'
ALIAS = f'{NPWP} - SYNTHETIC'
SCOPE = {'npwp': NPWP, 'year': 2025, 'year_basis': 'period',
         'taxpayer_name': 'PT SYNTHETIC'}


@pytest.fixture
def layout(tmp_path):
    downloads = tmp_path / 'Downloads'
    target = downloads / NAME / '2025'
    source = downloads / ALIAS / '2025'
    target.mkdir(parents=True)
    source.mkdir(parents=True)
    legacy = target / '20251201-100000-000000-abcd'
    legacy.mkdir()
    coretax.export_workbook({**SCOPE, 'complete': True, 'records': [],
                             'errors': [], 'audit': []},
                            legacy / 'resume.xlsx', include_details=False)
    run = source / '20251202-100000-000000-aaaaaaaaaaaa-faktur'
    faktur = run / 'Detail Faktur' / ('a' * 32)
    faktur.mkdir(parents=True)
    (faktur / 'Audit_Faktur.csv').write_bytes(b'synthetic audit')
    (faktur / 'empty').mkdir()
    (source / 'separate.txt').write_bytes(b'synthetic other result')
    return downloads, target, source, tmp_path / 'migration.json'


def _plan(layout):
    return migration.plan(layout[0], NPWP, 2025, 'period', NAME)


def _receipt(layout):
    receipt = _plan(layout)
    migration._write_plan(layout[3], receipt)
    return receipt


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob('*') if p.is_file()}


def test_dry_run_is_read_only_and_has_stable_digest(layout):
    downloads, target, source, receipt_path = layout
    before = _files(downloads)
    receipt = _plan(layout)
    assert receipt == _plan(layout)
    summary = migration._summary(receipt)
    assert summary['source_roots'] == 1
    assert summary['units_to_copy'] == 2
    assert summary['files_to_copy'] == 2
    assert len(receipt['sha256']) == 64
    assert before == _files(downloads)
    assert not receipt_path.exists()
    assert not (target / 'separate.txt').exists()
    assert source.exists()


@pytest.mark.skipif(migration.sys.platform != 'win32', reason='native Windows no-clobber activation')
def test_verified_copy_preserves_originals_and_relative_run_layout(layout):
    downloads, target, source, receipt_path = layout
    original = _files(source)
    previous = _files(target)
    receipt = _receipt(layout)
    assert migration.apply(receipt, receipt_path) == 2
    assert _files(source) == original
    assert _files(target) == {**previous, **original}
    assert list(downloads.glob('.spt-historical-*')) == []
    assert (target / '20251202-100000-000000-aaaaaaaaaaaa-faktur' /
            'Detail Faktur' / ('a' * 32) / 'empty').is_dir()
    assert migration.apply(receipt, receipt_path) == 2
    assert _files(target) == {**previous, **original}


def test_conflicting_unit_refused_before_copy(layout):
    _, target, source, _ = layout
    (target / 'separate.txt').write_bytes(b'existing different result')
    previous = _files(target)
    with pytest.raises(migration.MigrationRefused, match='content_conflict'):
        _plan(layout)
    assert _files(target) == previous
    assert (source / 'separate.txt').read_bytes() == b'synthetic other result'


def test_identical_unit_is_not_overwritten(layout):
    _, target, source, _ = layout
    (target / 'separate.txt').write_bytes((source / 'separate.txt').read_bytes())
    receipt = _plan(layout)
    assert 'separate.txt' not in receipt['plan']['additions']
    assert 'separate.txt' in receipt['plan']['baseline']


def test_case_collision_refused(layout):
    _, target, _, _ = layout
    (target / 'SEPARATE.TXT').write_bytes(b'synthetic other result')
    with pytest.raises(migration.MigrationRefused, match='case_collision'):
        _plan(layout)


def test_unfinished_publication_refused(layout):
    _, _, source, _ = layout
    (source / '.spt-interrupted').mkdir()
    with pytest.raises(migration.MigrationRefused, match='unfinished_publication'):
        _plan(layout)


def test_invalid_scope_receipt_refused(layout):
    _, _, source, _ = layout
    coretax.export_workbook({**SCOPE, 'npwp': '0000000000000002',
                             'complete': True, 'records': [], 'errors': [], 'audit': []},
                            source / 'resume.xlsx', include_details=False)
    with pytest.raises(ValueError, match='scope differs'):
        _plan(layout)


def test_receipt_tampering_refused(layout):
    _, _, _, receipt_path = layout
    _receipt(layout)
    raw = receipt_path.read_text(encoding='ascii')
    receipt_path.write_text(raw.replace('"year":2025', '"year":2026'), encoding='ascii')
    with pytest.raises(migration.MigrationRefused, match='plan_integrity'):
        migration.read_plan(receipt_path)


@pytest.mark.skipif(migration.sys.platform != 'win32', reason='native Windows activation')
@pytest.mark.parametrize('changed', ['source', 'destination'])
def test_apply_refuses_changed_snapshot(layout, changed):
    _, target, source, receipt_path = layout
    receipt = _receipt(layout)
    folder = source if changed == 'source' else target
    (folder / 'new.txt').write_bytes(b'changed after approval')
    previous = _files(target)
    with pytest.raises(migration.MigrationRefused, match=changed + '_changed'):
        migration.apply(receipt, receipt_path)
    assert _files(target) == previous


@pytest.mark.skipif(migration.sys.platform != 'win32', reason='native Windows activation')
def test_recovery_after_move_before_readback(layout, monkeypatch):
    downloads, target, source, receipt_path = layout
    receipt = _receipt(layout)
    original = _files(source)
    previous = _files(target)
    move = migration.move_no_replace

    def interrupted_move(staged, destination):
        move(staged, destination)
        raise KeyboardInterrupt

    monkeypatch.setattr(migration, 'move_no_replace', interrupted_move)
    with pytest.raises(KeyboardInterrupt):
        migration.apply(receipt, receipt_path)
    assert _files(source) == original
    assert all(_files(target)[name] == data for name, data in previous.items())
    monkeypatch.setattr(migration, 'move_no_replace', move)
    assert migration.apply(receipt, receipt_path) == 2
    assert _files(target) == {**previous, **original}
    assert _files(source) == original
    assert list(downloads.glob('.spt-historical-*'))


@pytest.mark.skipif(migration.sys.platform != 'win32', reason='native Windows activation')
def test_checksum_failure_retains_source_and_existing_destination(layout, monkeypatch):
    downloads, target, source, receipt_path = layout
    receipt = _receipt(layout)
    before_source, before_target = _files(source), _files(target)
    real = migration.shutil.copyfileobj

    def corrupt(inp, out, length):
        real(inp, out, length)
        out.write(b'corruption')

    monkeypatch.setattr(migration.shutil, 'copyfileobj', corrupt)
    with pytest.raises(migration.MigrationRefused, match='copy_checksum'):
        migration.apply(receipt, receipt_path)
    assert _files(source) == before_source
    assert _files(target) == before_target
    assert list(downloads.glob('.spt-historical-*'))


def test_plan_refuses_reparse_source_child(layout):
    import subprocess
    import sys

    downloads, _, source, _ = layout
    outside = downloads.parent / 'outside'
    outside.mkdir()
    link = source / 'redirected'
    if sys.platform == 'win32':
        subprocess.run(['cmd', '/d', '/c', 'mklink', '/J', str(link), str(outside)],
                       check=True, capture_output=True, timeout=10)
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match='symbolic link or reparse point'):
        _plan(layout)
    assert list(outside.iterdir()) == []


def test_cli_wrong_approval_never_calls_apply(layout, monkeypatch, capsys):
    _, _, _, receipt_path = layout
    _receipt(layout)
    monkeypatch.setattr(migration.sys, 'argv', [
        'migration', 'apply', '--receipt', str(receipt_path),
        '--approve-sha256', '0' * 64])
    monkeypatch.setattr(migration, 'apply', lambda *_: pytest.fail('must not activate'))
    assert migration.main() == 2
    assert capsys.readouterr().out == 'REFUSED approval_mismatch\n'


def test_receipt_not_written_over_existing_file(layout):
    receipt = _receipt(layout)
    with pytest.raises(FileExistsError):
        migration._write_plan(layout[3], receipt)
    assert migration.read_plan(layout[3]) == receipt

def test_nested_directory_conflict_never_merges_partial_run(layout):
    _, target, source, _ = layout
    run = '20251202-100000-000000-aaaaaaaaaaaa-faktur'
    existing = target / run
    existing.mkdir()
    (existing / 'different.txt').write_bytes(b'other data')
    with pytest.raises(migration.MigrationRefused, match='content_conflict'):
        _plan(layout)
    assert (source / run).is_dir()


@pytest.mark.skipif(migration.sys.platform != 'win32', reason='native Windows activation')
def test_recovery_refuses_changed_previously_installed_unit(layout, monkeypatch):
    _, target, source, receipt_path = layout
    receipt = _receipt(layout)
    move = migration.move_no_replace

    def interrupted_move(staged, destination):
        move(staged, destination)
        raise KeyboardInterrupt

    monkeypatch.setattr(migration, 'move_no_replace', interrupted_move)
    with pytest.raises(KeyboardInterrupt):
        migration.apply(receipt, receipt_path)
    copied = target / '20251202-100000-000000-aaaaaaaaaaaa-faktur'
    (copied / 'unexpected.txt').write_bytes(b'changed after interruption')
    before = _files(target)
    original = _files(source)
    monkeypatch.setattr(migration, 'move_no_replace', move)
    with pytest.raises(migration.MigrationRefused, match='destination_changed'):
        migration.apply(receipt, receipt_path)
    assert _files(target) == before
    assert _files(source) == original


def test_dry_run_cli_writes_only_private_receipt(layout, monkeypatch, capsys):
    downloads, target, _, receipt_path = layout
    before = _files(downloads)
    monkeypatch.setattr(migration.sys, 'argv', [
        'migration', 'dry-run', '--downloads', str(downloads), '--npwp', NPWP,
        '--year', '2025', '--target-name', NAME, '--receipt', str(receipt_path)])
    assert migration.main() == 0
    summary = migration.json.loads(capsys.readouterr().out)
    assert summary == migration._summary(migration.read_plan(receipt_path))
    assert _files(downloads) == before
    assert not (target / 'separate.txt').exists()


def test_dry_run_rejects_receipt_inside_downloads(layout, monkeypatch):
    downloads, target, _, _ = layout
    receipt_path = target / 'receipt.json'
    monkeypatch.setattr(migration.sys, 'argv', [
        'migration', 'dry-run', '--downloads', str(downloads), '--npwp', NPWP,
        '--year', '2025', '--target-name', NAME, '--receipt', str(receipt_path)])
    assert migration.main() == 2
    assert not receipt_path.exists()
