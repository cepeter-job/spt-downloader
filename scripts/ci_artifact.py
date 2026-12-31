"""Hitung checksum dan baca kembali daftar berkas artefak Windows yang diizinkan."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from build_desktop import validate_qt_report, validate_report
from spt_desktop.build_info import is_valid_build_info
from spt_desktop.runtime import PYTHON_PROFILES


BASE_PAYLOAD = ('SPTDownloader.exe', 'LICENSE.txt', 'README.txt', 'build-selftest.json')
UPDATE_JSON = 'update.json'
LEGACY_PAYLOAD = BASE_PAYLOAD + ('build-info.json', 'distribution-sbom.json')
PAYLOAD = LEGACY_PAYLOAD + (UPDATE_JSON,)
MANIFEST = 'SHA256SUMS.txt'


def trusted_main_push():
    return (os.environ.get('GITHUB_EVENT_NAME') == 'push'
            and os.environ.get('GITHUB_REF') == 'refs/heads/main')


def selected_payload(folder):
    """Require eight files on trusted-main CI, seven on PR/dispatch CI.

    Outside GitHub Actions, accept either exact format so historical artifacts
    can still be inspected locally without forge event variables.
    """
    folder = Path(folder)
    update = folder / UPDATE_JSON
    if 'GITHUB_EVENT_NAME' in os.environ or 'GITHUB_REF' in os.environ:
        with_update = trusted_main_push()
        if not with_update and (update.exists() or update.is_symlink()):
            raise ValueError('update.json is forbidden outside a trusted main push.')
    else:
        with_update = update.exists() or update.is_symlink()
    return PAYLOAD if with_update else LEGACY_PAYLOAD


def checked_report(folder, python_version, *, require_qt=False):
    for name in BASE_PAYLOAD:
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Artifact file is missing or not a regular file: ' + name)
    report = json.loads((folder / 'build-selftest.json').read_text(encoding='utf-8'))
    if report.get('python') != python_version or report.get('python_implementation') != 'CPython':
        raise ValueError('Artifact reports the wrong Python version or implementation.')
    expected = {'ok': True, 'frozen': True, 'uv_bundled': True, 'bits': 64,
                'credentials_accessed': False, 'live_scrape': False, 'free_threaded': False}
    # JSON angka 1/0 tidak boleh menyamar sebagai boolean bukti self-test,
    # walaupun perbandingan nilai Python menganggapnya sama dengan True/False.
    if any(type(report.get(key)) is not type(value) or report[key] != value
           for key, value in expected.items()):
        raise ValueError('Artifact has an unsuccessful or unsafe frozen self-test report.')
    profile = next((name for name, version in PYTHON_PROFILES.items() if version == python_version), None)
    if not profile or report.get('build_profile') != profile:
        raise ValueError('Artifact build profile does not match its Python version.')
    try:
        if require_qt or report.get('frontend') == 'qt-widgets':
            validate_qt_report(report, profile)
        else:
            validate_report(report, profile)
    except RuntimeError as error:
        raise ValueError('Artifact lacks the required frozen GUI or worker evidence: ' + str(error)) from error
    return report


def validate_build_info(data):
    if not is_valid_build_info(data):
        raise ValueError('Distribution build-info.json identity is missing or invalid.')
    return data


def checked_build_info(folder):
    path = Path(folder) / 'build-info.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError('Distribution build-info.json is missing or not a regular file.')
    return validate_build_info(json.loads(path.read_text(encoding='utf-8')))


def write_build_info(folder, python_version):
    if python_version not in PYTHON_PROFILES.values():
        raise ValueError('Build identity requires a reviewed Python version.')
    attempt = os.environ.get('GITHUB_RUN_ATTEMPT', '')
    data = validate_build_info({
        'schema': 1, 'commit': os.environ.get('GITHUB_SHA', ''),
        'run_id': os.environ.get('GITHUB_RUN_ID', ''),
        'run_attempt': int(attempt) if attempt.isascii() and attempt.isdecimal() else None,
    })
    path = Path(folder) / 'build-info.json'
    if path.is_symlink():
        raise ValueError('Refusing a linked build-info.json destination.')
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def checked_update_json(folder, identity):
    path = Path(folder) / UPDATE_JSON
    if (path.is_symlink() or not path.is_file() or path.stat().st_size > 4096):
        raise ValueError('Distribution update.json is missing, linked or oversized.')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not is_valid_build_info(data) or data != identity:
        raise ValueError('Distribution update.json does not match the immutable build identity.')
    return data


def write_update_json(folder, python_version):
    if not trusted_main_push():
        raise ValueError('update.json may only be generated on a trusted main push.')
    if python_version not in PYTHON_PROFILES.values():
        raise ValueError('Update manifest requires a reviewed Python version.')
    identity = checked_build_info(folder)
    path = Path(folder) / UPDATE_JSON
    if path.exists() or path.is_symlink():
        raise ValueError('Refusing to overwrite an existing update.json destination.')
    path.write_text(json.dumps(identity, indent=2) + '\n', encoding='utf-8')


def checked_distribution(folder, report):
    from scripts.ci_sbom import validate_sbom

    identity = checked_build_info(folder)
    frontend = report.get('frontend', 'tk')
    if frontend == 'qt-widgets' and report.get('build_info') != identity:
        raise ValueError('Frozen Qt report does not match the distribution build identity.')
    path = folder / 'distribution-sbom.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError('Distribution SBOM is missing or not a regular file.')
    with (folder / 'SPTDownloader.exe').open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    validate_sbom(json.loads(path.read_text(encoding='utf-8')),
                   build_info=identity, executable_digest=digest, frontend=frontend)
    return identity


def checksums(folder):
    lines = []
    for name in selected_payload(folder):
        with (folder / name).open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        lines.append(f'{digest}  {name}\n')
    return ''.join(lines)


def write_checksums(folder, python_version, *, require_qt=False):
    folder = Path(folder)
    report = checked_report(folder, python_version, require_qt=require_qt)
    identity = checked_distribution(folder, report)
    if UPDATE_JSON in selected_payload(folder):
        checked_update_json(folder, identity)
    (folder / MANIFEST).write_text(checksums(folder), encoding='ascii')


def verify(folder, python_version, *, require_qt=False):
    folder = Path(folder)
    # Periksa isi arsip sebelum hash: manifest yang benar tidak mengesahkan
    # berkas tambahan seperti profil browser atau log pribadi.
    payload = selected_payload(folder)
    if {path.name for path in folder.iterdir()} != set(payload) | {MANIFEST}:
        raise ValueError('Downloaded artifact differs from the exact context-specific allowlist.')
    report = checked_report(folder, python_version, require_qt=require_qt)
    identity = checked_distribution(folder, report)
    if UPDATE_JSON in payload:
        checked_update_json(folder, identity)
    path = folder / MANIFEST
    if path.is_symlink() or not path.is_file() or path.read_text(encoding='ascii') != checksums(folder):
        raise ValueError('Artifact SHA256SUMS is incomplete or does not match the downloaded bytes.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('build-info', 'update-json', 'write-checksums', 'verify'))
    parser.add_argument('folder', type=Path)
    parser.add_argument('--python-version', required=True)
    args = parser.parse_args(argv)
    functions = {'build-info': write_build_info, 'update-json': write_update_json,
                 'write-checksums': write_checksums, 'verify': verify}
    options = {'require_qt': True} if args.command in ('write-checksums', 'verify') else {}
    functions[args.command](args.folder, args.python_version, **options)
    print('Completed ' + args.command + ' for Python ' + args.python_version)


if __name__ == '__main__':
    main()
