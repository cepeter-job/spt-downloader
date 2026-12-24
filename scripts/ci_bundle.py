"""Rakit bundel offline (python-mirror + wheels) untuk artefak Windows.

Dipanggil pada job package sebelum write-checksums:
    python -m scripts.ci_bundle assemble --dist dist --python-version 3.14.8

- python-mirror/<tag>/<arsip>: arsip CPython yang akan diminta uv (URL diambil
  dari katalog uv sendiri lewat `uv python install -v`), disimpan dengan nama
  '+' terdekode karena uv membuka berkas setelah URL decoding.
- wheels/*.whl: seluruh paket terkunci dari locks/runtime.txt, diunduh pip
  dengan --require-hashes sehingga setiap wheel cocok dengan lock.
uv sendiri sudah tertanam di dalam EXE; bundel hanya berisi Python dan wheels.
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from spt_desktop.runtime import PYTHON_PROFILES, PYTHON_MIRROR_DIR, WHEELS_DIR

DOWNLOAD_PATTERN = re.compile(r'DEBUG Downloading `([^`]+)`')
LOCK = 'locks/runtime.txt'


def python_archive_url(version):
    """Ask uv's own catalog which archive it would download for this version."""
    import uv

    selector = f'cpython-{version}-windows-x86_64-none'
    with tempfile.TemporaryDirectory(prefix='bundle-python-') as scratch:
        result = subprocess.run(
            [uv.find_uv_bin(), 'python', 'install', selector,
             '--install-dir', scratch, '--no-bin', '--no-registry', '-v'],
            capture_output=True, text=True, check=True, timeout=600)
    matches = DOWNLOAD_PATTERN.findall(result.stderr)
    suffix = 'x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
    urls = [url for url in matches
            if url.startswith(f'https://') and f'cpython-{version}' in url and suffix in url]
    if len(urls) != 1:
        raise RuntimeError('Katalog uv tidak memberikan satu arsip Python yang jelas.')
    return urls[0]


def stage_python_mirror(dist, version):
    url = python_archive_url(version)
    tag = url.split('/releases/download/', 1)[1].split('/', 1)[0]
    name = url.rsplit('/', 1)[1].replace('%2B', '+')
    target = dist / PYTHON_MIRROR_DIR / tag / name
    if target.parent.exists():
        raise RuntimeError('python-mirror sudah ada; rakit bundel pada dist bersih.')
    target.parent.mkdir(parents=True)
    print(f'Mengunduh {url}')
    with urllib.request.urlopen(url, timeout=600) as reply, target.open('wb') as sink:
        shutil.copyfileobj(reply, sink)
    return target


def stage_wheels(dist):
    wheels = dist / WHEELS_DIR
    wheels.mkdir(parents=True)
    subprocess.run([sys.executable, '-m', 'pip', 'download', '--require-hashes',
                    '--only-binary', ':all:', '-r', LOCK, '-d', str(wheels)],
                   check=True)
    locked = {line.split('==')[0].strip().lower() for line in Path(LOCK).read_text(
        encoding='utf-8').splitlines() if line.strip() and not line.lstrip().startswith(('#', '--hash'))}
    staged = {wheel.name.split('-')[0].lower() for wheel in wheels.glob('*.whl')}
    missing = locked - staged
    if missing:
        raise RuntimeError('Wheel tidak lengkap untuk: ' + ', '.join(sorted(missing)))
    return wheels


def assemble(dist, version):
    if version not in PYTHON_PROFILES.values():
        raise ValueError('Bundel memerlukan versi Python produksi yang ditinjau.')
    dist = Path(dist)
    if not (dist / 'SPTDownloader.exe').is_file():
        raise RuntimeError('Bundel dirakit setelah executable dibangun.')
    archive = stage_python_mirror(dist, version)
    wheels = stage_wheels(dist)
    print(f'Bundel: {archive.relative_to(dist)} + {len(list(wheels.glob("*.whl")))} wheels')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('assemble',))
    parser.add_argument('--dist', type=Path, default=Path('dist'))
    parser.add_argument('--python-version', required=True)
    args = parser.parse_args(argv)
    if args.command == 'assemble':
        assemble(args.dist, args.python_version)


if __name__ == '__main__':
    main()
