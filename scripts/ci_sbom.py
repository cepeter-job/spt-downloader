"""Inventory the final Windows distribution without executing its native bytes."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path, PurePosixPath
import re


NATIVE_COVERAGE = (
    'Bundled native files are hashed and inventoried, not vulnerability-audited by pip-audit. '
    'Python package advisories are audited separately. Microsoft Edge is an external, '
    'user-managed prerequisite and is not bundled. The application hash covers the '
    'PyInstaller bootloader; it is not a separate native vulnerability assessment.'
)
# Tcl/Tk 9 on Windows prefixes the Tk library with its Tcl major version.
_TK_LIBRARY = re.compile(r'(?:tk[0-9]+t?|tcl9tk[0-9]+t?)\.dll', re.IGNORECASE)
_TCL_LIBRARY = re.compile(r'tcl\d+t?\.dll', re.IGNORECASE)
_QT_NATIVE = {
    'pyside6/qt6core.dll': 'qt',
    'pyside6/qt6gui.dll': 'qt',
    'pyside6/qt6widgets.dll': 'qt',
    'pyside6/plugins/platforms/qwindows.dll': 'qt',
    'pyside6/qtcore.pyd': 'pyside6',
    'pyside6/qtgui.pyd': 'pyside6',
    'pyside6/qtwidgets.pyd': 'pyside6',
    'shiboken6/shiboken.pyd': 'shiboken6',
    'shiboken6/shiboken6.abi3.dll': 'shiboken6',
}


def _digest(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('SBOM requires a complete SHA-256 digest.')
    return value


def _native_path(value):
    if not isinstance(value, str):
        raise ValueError('Native inventory path is invalid.')
    path = value.replace('\\', '/')
    parts = PurePosixPath(path).parts
    if (not parts or path.startswith('/') or ':' in path
            or any(part in ('', '.', '..') for part in path.split('/'))):
        raise ValueError('Native inventory contains an unsafe path.')
    return path


def _properties(values):
    return [{'name': name, 'value': str(value)} for name, value in values.items()]


def _property_map(values):
    if not isinstance(values, list):
        raise ValueError('SBOM properties are missing.')
    result = {}
    for item in values:
        if (not isinstance(item, dict) or set(item) != {'name', 'value'}
                or not isinstance(item['name'], str) or not isinstance(item['value'], str)
                or item['name'] in result):
            raise ValueError('SBOM properties are malformed or duplicated.')
        result[item['name']] = item['value']
    return result


def _principal(path):
    name = PurePosixPath(path).name
    if re.fullmatch(r'python\d+\.dll', name, re.IGNORECASE):
        return 'python', 'validated frozen CPython self-test'
    if path.casefold() == 'tools/uv.exe':
        return 'uv', 'builder-verified bundled uv binary'
    if path.casefold() in _QT_NATIVE:
        return _QT_NATIVE[path.casefold()], 'validated frozen Qt self-test'
    return None, 'PE file version resource'


def _legacy_gui_native(path):
    name = PurePosixPath(path).name
    return (name.casefold() == '_tkinter.pyd'
            or bool(_TCL_LIBRARY.fullmatch(name))
            or bool(_TK_LIBRARY.fullmatch(name)))


def _required_native(paths):
    paths = {path.casefold() for path in paths}
    if any(_legacy_gui_native(path) for path in paths):
        return False
    principals = {_principal(path)[0] for path in paths}
    if not {'python', 'uv'} <= principals:
        return False
    return _QT_NATIVE.keys() <= paths


def make_sbom(*, build_info, executable_digest, native_files, runtime_packages,
              runtime_lock_digest, versions):
    from scripts.ci_artifact import validate_build_info

    validate_build_info(build_info)
    _digest(executable_digest)
    _digest(runtime_lock_digest)
    frontend = 'qt-widgets'
    gui_versions = ('qt', 'pyside6', 'shiboken6')
    if any(not re.fullmatch(r'\d+\.\d+\.\d+', str(versions.get(key, '')))
           for key in ('python', 'uv', 'pyinstaller', *gui_versions)):
        raise ValueError('SBOM requires observed interpreter, GUI, uv and builder versions.')
    components, seen = [], set()
    for entry in sorted(native_files, key=lambda item: item['path']):
        path = _native_path(entry['path'])
        if path.casefold() in seen:
            raise ValueError('Native inventory contains duplicate or colliding paths.')
        seen.add(path.casefold())
        if type(entry.get('size_bytes')) is not int or entry['size_bytes'] < 1:
            raise ValueError('Native inventory must record actual nonempty bytes: '
                             + repr(entry.get('path')))
        name = PurePosixPath(path).name
        principal, source = _principal(path)
        version = versions.get(principal, entry.get('file_version'))
        properties = {
            'spt:delivery': 'bundled-native', 'spt:archive_path': path,
            'spt:size_bytes': entry['size_bytes'],
            'spt:version_evidence': source if version else 'not present in PE resources',
        }
        component = {
            'type': 'application' if path.casefold() == 'tools/uv.exe' else 'library',
            'bom-ref': 'native:' + path, 'name': name,
            'hashes': [{'alg': 'SHA-256', 'content': _digest(entry['sha256'])}],
            'properties': _properties(properties),
        }
        if version:
            component['version'] = str(version)
        components.append(component)
    if not _required_native(seen):
        raise ValueError('SBOM lacks its required native GUI inventory or includes a mixed GUI.')
    if not {'playwright', 'openpyxl'} <= runtime_packages.keys():
        raise ValueError('SBOM is missing the managed worker dependency scope.')
    for name, version in sorted(runtime_packages.items()):
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+!-]*', version)):
            raise ValueError('Worker package pin is invalid.')
        purl = f'pkg:pypi/{name.lower().replace("_", "-")}@{version}'
        components.append({
            'type': 'library', 'bom-ref': purl, 'name': name, 'version': version, 'purl': purl,
            'properties': _properties({'spt:delivery': 'managed-worker-download'}),
        })
    return {
        'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1,
        'metadata': {
            'component': {
                'type': 'application', 'bom-ref': 'spt-downloader', 'name': 'SPTDownloader.exe',
                'version': build_info['commit'],
                'hashes': [{'alg': 'SHA-256', 'content': executable_digest}],
            },
            'tools': {'components': [{
                'type': 'application', 'name': 'PyInstaller', 'version': versions['pyinstaller'],
                'scope': 'excluded',
            }]},
            'properties': _properties({
                'spt:run_id': build_info['run_id'], 'spt:run_attempt': build_info['run_attempt'],
                'spt:runtime_lock_sha256': runtime_lock_digest,
                'spt:native_audit_coverage': NATIVE_COVERAGE,
                'spt:frontend': frontend,
            }),
        },
        'components': components,
        'dependencies': [{'ref': 'spt-downloader',
                          'dependsOn': [item['bom-ref'] for item in components]}],
    }


def _validated_frontend(data, build_info, executable_digest, frontend):
    if (not isinstance(data, dict) or data.get('bomFormat') != 'CycloneDX'
            or data.get('specVersion') != '1.6' or type(data.get('version')) is not int
            or data['version'] != 1 or not isinstance(data.get('metadata'), dict)):
        raise ValueError('Distribution SBOM format is invalid.')
    metadata = data['metadata']
    component = metadata.get('component', {})
    if (component.get('name') != 'SPTDownloader.exe' or component.get('version') != build_info['commit']
            or component.get('hashes') != [{'alg': 'SHA-256', 'content': _digest(executable_digest)}]):
        raise ValueError('Distribution SBOM does not match the executable and build identity.')
    properties = _property_map(metadata.get('properties'))
    recorded_frontend = properties.get('spt:frontend')
    if recorded_frontend != 'qt-widgets' or (frontend is not None and frontend != recorded_frontend):
        raise ValueError('Distribution SBOM frontend does not match the frozen report.')
    if (properties.get('spt:run_id') != build_info['run_id']
            or properties.get('spt:run_attempt') != str(build_info['run_attempt'])
            or properties.get('spt:native_audit_coverage') != NATIVE_COVERAGE):
        raise ValueError('Distribution SBOM run identity or audit coverage is invalid.')
    _digest(properties.get('spt:runtime_lock_sha256'))
    return recorded_frontend


def validate_sbom(data, *, build_info, executable_digest, frontend=None):
    """Check distribution binding using only stdlib on the provenance runner."""
    from scripts.ci_artifact import validate_build_info

    validate_build_info(build_info)
    recorded_frontend = _validated_frontend(data, build_info, executable_digest, frontend)
    components = data.get('components')
    if not isinstance(components, list) or not components:
        raise ValueError('Distribution SBOM has no native or worker components.')
    refs, native, worker = set(), [], {}
    for item in components:
        if not isinstance(item, dict) or not isinstance(item.get('bom-ref'), str):
            raise ValueError('Distribution SBOM component is malformed.')
        ref = item['bom-ref']
        if ref in refs:
            raise ValueError('Distribution SBOM component is duplicated.')
        refs.add(ref)
        props = _property_map(item.get('properties'))
        if ref.startswith('native:'):
            path = _native_path(props.get('spt:archive_path'))
            hashes = item.get('hashes')
            if (ref != 'native:' + path or props.get('spt:delivery') != 'bundled-native'
                    or not re.fullmatch(r'[1-9][0-9]*', props.get('spt:size_bytes', ''))
                    or not isinstance(hashes, list) or len(hashes) != 1
                    or hashes[0].get('alg') != 'SHA-256'):
                raise ValueError('Distribution SBOM native evidence is invalid.')
            _digest(hashes[0].get('content'))
            native.append(path.casefold())
        elif props.get('spt:delivery') == 'managed-worker-download':
            worker[item.get('name')] = item.get('version')
        else:
            raise ValueError('Distribution SBOM contains an unknown delivery scope.')
    if (len(native) != len(set(native)) or not _required_native(native)
            or not {'playwright', 'openpyxl'} <= worker.keys()):
        raise ValueError('Distribution SBOM lacks its required native and worker inventory.')


def _native_item(name, content, typecode='b'):
    """Inventory one extracted archive entry; empty package markers return None.

    PyInstaller's Windows CArchive marks every extracted data file as a binary
    entry (``os.access(X_OK)`` is always true there), so zero-byte package
    markers collected as data reach this inventory: an empty ``__init__.py``,
    a PEP 561 ``py.typed`` marker, or an installer ``REQUESTED`` marker inside
    a ``*.dist-info`` directory. Only those verified markers may be empty;
    every other empty binary entry is refused with its validated
    archive-relative path and type.
    """
    path = _native_path(name)
    if not content:
        marker = PurePosixPath(path)
        if (marker.name in ('__init__.py', 'py.typed')
                or (marker.name == 'REQUESTED'
                    and marker.parent.name.endswith('.dist-info'))):
            return None
        raise ValueError(
            f'Empty {typecode!r} archive entry is not an empty package marker: {path}')
    import pefile

    item = {'path': path, 'sha256': hashlib.sha256(content).hexdigest(),
            'size_bytes': len(content)}
    try:
        pe = pefile.PE(data=content, fast_load=True)
        try:
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
            fixed = getattr(pe, 'VS_FIXEDFILEINFO', [])
            if fixed:
                info = fixed[0]
                item['file_version'] = '.'.join(str(value) for value in (
                    info.FileVersionMS >> 16, info.FileVersionMS & 0xffff,
                    info.FileVersionLS >> 16, info.FileVersionLS & 0xffff))
        finally:
            pe.close()
    except pefile.PEFormatError:
        # Unknown version stays explicit; the actual bytes still have a hash.
        pass
    return item


def native_inventory(executable):
    # These packages already belong to the hash-locked build environment. This
    # parses the CArchive/PE bytes; it never loads a DLL or starts the executable.
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(executable))
    result = []
    for name, entry in sorted(archive.toc.items()):
        if entry[-1] != 'b':
            continue
        item = _native_item(name, archive.extract(name), entry[-1])
        if item is not None:
            result.append(item)
    return result


def create(folder, python_version):
    from scripts.ci_artifact import checked_build_info, checked_report
    from spt_desktop.runtime import UV_VERSION

    folder = Path(folder)
    report = checked_report(folder, python_version)
    identity = checked_build_info(folder)
    executable = folder / 'SPTDownloader.exe'
    root = Path(__file__).resolve().parents[1]
    lock = (root / 'locks/runtime.txt').read_bytes()
    packages = {}
    for line in lock.decode('utf-8').splitlines():
        if not line or line.startswith(('#', ' ', '\t')):
            continue
        match = re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9.+!-]*)(?: \\)?', line)
        if not match or match[1] in packages:
            raise ValueError('Runtime lock contains an unsupported or duplicated package pin.')
        packages[match[1]] = match[2]
    with executable.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    data = make_sbom(
        build_info=identity, executable_digest=digest,
        native_files=native_inventory(executable), runtime_packages=packages,
        runtime_lock_digest=hashlib.sha256(lock).hexdigest(),
        versions={**{key: report[key] for key in ('python', 'qt', 'pyside6', 'shiboken6')},
                  'uv': UV_VERSION, 'pyinstaller': importlib.metadata.version('pyinstaller')})
    validate_sbom(data, build_info=identity, executable_digest=digest, frontend=report['frontend'])
    (folder / 'distribution-sbom.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('create',))
    parser.add_argument('folder', type=Path)
    parser.add_argument('--python-version', required=True)
    args = parser.parse_args(argv)
    create(args.folder, args.python_version)
    print('Recorded the distribution SBOM with explicit native audit coverage limits.')


if __name__ == '__main__':
    main()
