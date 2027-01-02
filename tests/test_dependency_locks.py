"""Regenerasi lock tidak boleh mengubah pin ketika pemeriksaan atau resolusi gagal."""
import importlib
import os
from pathlib import Path
import subprocess

import pytest


@pytest.fixture
def locks(tmp_path, monkeypatch):
    updater = importlib.import_module('scripts.update_locks')
    (tmp_path / 'locks').mkdir()
    for name in ('runtime', 'test', 'build', 'audit', 'quality'):
        (tmp_path / 'locks' / f'{name}.txt').write_text('pin semula\n', encoding='utf-8')
    tools = tmp_path / 'tools'
    tools.mkdir()
    uv = tools / ('uv.exe' if os.name == 'nt' else 'uv')
    uv.touch()
    uv.chmod(0o755)
    monkeypatch.setenv('PATH', str(tools))
    state = {'payload': 'pin semula\n', 'fail': None, 'commands': []}

    def resolve(command, **kwargs):
        assert command[0] == str(uv)
        if '--version' in command:
            return subprocess.CompletedProcess(command, 0, f'uv {updater.UV_VERSION} (synthetic)\n')
        state['commands'].append(command)
        output = Path(command[command.index('--output-file') + 1])
        if output.stem == state['fail']:
            raise subprocess.CalledProcessError(1, command)
        output.write_text(state['payload'], encoding='utf-8')
        return subprocess.CompletedProcess(command, 0, '')

    monkeypatch.setattr(updater.subprocess, 'run', resolve)
    return updater, tmp_path, state


def test_lock_check_detects_drift_without_modifying_committed_files(locks):
    updater, root, state = locks
    state['payload'] = 'pin hasil resolusi baru\n'
    before = {path.name: path.read_bytes() for path in (root / 'locks').iterdir()}
    changed = updater.update_locks(root, check=True)
    assert set(changed) == {'runtime', 'test', 'build', 'audit', 'quality'}
    assert {path.name: path.read_bytes() for path in (root / 'locks').iterdir()} == before


def test_failed_resolution_preserves_every_existing_lock(locks):
    updater, root, state = locks
    state.update(payload='pin baru\n', fail='build')
    with pytest.raises(subprocess.CalledProcessError):
        updater.update_locks(root)
    assert all(path.read_text(encoding='utf-8') == 'pin semula\n'
               for path in (root / 'locks').iterdir())


def test_quality_resolution_failure_preserves_every_existing_lock(locks):
    updater, root, state = locks
    (root / 'locks' / 'quality.txt').write_text('pin semula\n', encoding='utf-8')
    before = {path.name: path.read_bytes() for path in (root / 'locks').iterdir()}
    state.update(payload='pin baru\n', fail='quality')
    with pytest.raises(subprocess.CalledProcessError):
        updater.update_locks(root)
    assert {path.name: path.read_bytes() for path in (root / 'locks').iterdir()} == before


def test_unchanged_lock_check_passes(locks):
    updater, root, _ = locks
    assert updater.update_locks(root, check=True) == []


def test_successful_regeneration_updates_all_changed_locks(locks):
    updater, root, state = locks
    state['payload'] = 'pin baru\n'
    assert len(updater.update_locks(root)) == 5
    assert all(path.read_text(encoding='utf-8') == 'pin baru\n'
               for path in (root / 'locks').iterdir())

def test_lock_resolver_uses_exact_production_python_with_universal_hashes(locks):
    updater, root, state = locks
    updater.update_locks(root, check=True)
    assert len(state['commands']) == len(updater.LOCK_INPUTS)
    for command in state['commands']:
        assert command[command.index('--python-version') + 1] == updater.python_version()
        assert '--universal' in command
        assert '--generate-hashes' in command
        assert '--only-binary' in command


def test_lock_updater_requires_uv_in_an_absolute_path_entry(locks, monkeypatch):
    updater, root, _ = locks
    monkeypatch.chdir(root / 'tools')
    monkeypatch.setenv('PATH', '.')

    with pytest.raises(RuntimeError, match='uv.*PATH'):
        updater.update_locks(root, check=True)


def test_lock_updater_cli_has_no_executable_override(locks):
    updater, _, _ = locks
    with pytest.raises(SystemExit) as error:
        updater.main(['--check', '--uv', 'synthetic-tool'])
    assert error.value.code == 2


def _lock_pin_hashes(lock_text):
    """Map each logical requirement (name -> (version, [sha256 hashes])).

    Physical continuation lines belong to their pin, so every hash stays tied
    to its own name/version.
    """
    pins = {}
    lines = lock_text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line or line.startswith('#'):
            continue
        name, _, rest = line.removesuffix('\\').strip().partition('==')
        hashes = []
        while index < len(lines):
            stripped = lines[index].strip()
            if not stripped.startswith('--hash='):
                break
            spec, _, digest = stripped.removeprefix('--hash=').partition(':')
            assert spec == 'sha256' and len(digest) == 64, stripped
            hashes.append(digest)
            index += 1
        pins[name] = (rest, hashes)
    return pins


def test_desktop_qt_lock_pins_the_gui_only_theme_stack():
    root = Path(__file__).resolve().parents[1]
    pins = _lock_pin_hashes(
        (root / 'locks' / 'desktop-qt-windows.txt').read_text(encoding='utf-8'))
    expected = {'pyside6-essentials': '6.12.1', 'shiboken6': '6.12.1',
                'qt-material': '2.17', 'jinja2': '3.1.6', 'markupsafe': '3.0.4'}
    for name, version in expected.items():
        assert name in pins, name
        assert pins[name][0] == version
        assert len(pins[name][1]) == 1 and len(pins[name][1][0]) == 64, name
        int(pins[name][1][0], 16)
    runtime = (root / 'locks' / 'runtime.txt').read_text(encoding='utf-8')
    assert not any(name in runtime for name in ('qt-material', 'jinja2', 'markupsafe'))


def test_lock_pin_hashes_keep_wrong_version_and_missing_hash_tied_to_their_pin():
    digest = 'a' * 64
    pins = _lock_pin_hashes(
        'qt-material==9.9.9 \\\n    --hash=sha256:' + digest + '\n'
        'jinja2==3.1.6 \\\n'
        'markupsafe==3.0.4 \\\n    --hash=sha256:' + digest + '\n')
    assert pins['qt-material'] == ('9.9.9', [digest])
    assert pins['jinja2'] == ('3.1.6', [])
    assert pins['markupsafe'][1] == [digest]
