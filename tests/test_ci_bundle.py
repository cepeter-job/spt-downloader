"""Bundle assembly parses uv's own catalog URL and stages a complete wheelhouse."""
import importlib.util
import subprocess
from pathlib import Path

import pytest


def bundle_module():
    source = Path(__file__).resolve().parents[1] / 'scripts' / 'ci_bundle.py'
    assert source.is_file(), 'Offline bundle assembly is missing'
    spec = importlib.util.spec_from_file_location('ci_bundle', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


URL = ('https://releases.astral.sh/github/python-build-standalone/releases/download/20261013/'
       'cpython-3.14.8%2B20261013-x86_64-pc-windows-msvc-install_only_stripped.tar.gz')
DEBUG = f'DEBUG Downloading `{URL}`\n'


def test_python_archive_url_takes_the_single_catalog_download(monkeypatch):
    module = bundle_module()
    monkeypatch.setitem(__import__('sys').modules, 'uv',
                        __import__('types').SimpleNamespace(find_uv_bin=lambda: 'uv.exe'))

    def run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, '', DEBUG)

    monkeypatch.setattr(module.subprocess, 'run', run)
    assert module.python_archive_url('3.14.8') == URL


@pytest.mark.parametrize('stderr', ['', DEBUG + DEBUG, 'DEBUG Downloading `https://other.invalid/x.tar.gz`\n'])
def test_python_archive_url_refuses_ambiguous_catalog_output(monkeypatch, stderr):
    module = bundle_module()
    monkeypatch.setitem(__import__('sys').modules, 'uv',
                        __import__('types').SimpleNamespace(find_uv_bin=lambda: 'uv.exe'))

    def run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, '', stderr)

    monkeypatch.setattr(module.subprocess, 'run', run)
    with pytest.raises(RuntimeError, match='Katalog'):
        module.python_archive_url('3.14.8')


def test_stage_python_mirror_decodes_name_and_refuses_existing_bundle(monkeypatch, tmp_path):
    module = bundle_module()
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'SPTDownloader.exe').write_bytes(b'synthetic')
    monkeypatch.setattr(module, 'python_archive_url', lambda version: URL)
    monkeypatch.setattr(module.urllib.request, 'urlopen',
                        lambda url, timeout: _Reply(b'SYNTHETIC ARCHIVE'))

    staged = module.stage_python_mirror(dist, '3.14.8')

    assert staged == (dist / 'python-mirror' / '20261013' /
                      'cpython-3.14.8+20261013-x86_64-pc-windows-msvc-install_only_stripped.tar.gz')
    assert staged.read_bytes() == b'SYNTHETIC ARCHIVE'
    with pytest.raises(RuntimeError, match='sudah ada'):
        module.stage_python_mirror(dist, '3.14.8')


class _Reply:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, amount=-1):
        data, self.payload = self.payload, b''
        return data


def test_stage_wheels_downloads_hash_locked_and_requires_every_package(monkeypatch, tmp_path):
    module = bundle_module()
    lock = tmp_path / 'runtime.txt'
    lock.write_text('openpyxl==3.1.5 \\\n    --hash=sha256:' + 'a' * 64 +
                    '\nplaywright==1.63.0 \\\n    --hash=sha256:' + 'b' * 64 + '\n',
                    encoding='utf-8')
    monkeypatch.setattr(module, 'LOCK', str(lock))
    calls = []

    def staged(names):
        def run(argv, check=True):
            calls.append(argv)
            target = Path(argv[argv.index('-d') + 1])
            for name in names:
                (target / name).write_bytes(b'w')
            return subprocess.CompletedProcess(argv, 0, '', '')
        return run

    incomplete = tmp_path / 'incomplete'
    incomplete.mkdir()
    monkeypatch.setattr(module.subprocess, 'run', staged(['openpyxl-3.1.5-py2.py3-none-any.whl']))
    with pytest.raises(RuntimeError, match='playwright'):
        module.stage_wheels(incomplete)

    complete = tmp_path / 'complete'
    complete.mkdir()
    monkeypatch.setattr(module.subprocess, 'run', staged(
        ['openpyxl-3.1.5-py2.py3-none-any.whl', 'playwright-1.63.0-py3-none-win_amd64.whl']))
    wheels = module.stage_wheels(complete)
    assert wheels == complete / 'wheels'
    assert calls and '--require-hashes' in calls[0] and '--only-binary' in calls[0]


def test_assemble_requires_reviewed_python_and_a_built_executable(tmp_path):
    module = bundle_module()
    dist = tmp_path / 'dist'
    dist.mkdir()
    with pytest.raises(ValueError, match='produksi'):
        module.assemble(dist, '3.11.17')
    with pytest.raises(RuntimeError, match='executable'):
        module.assemble(dist, '3.14.8')
