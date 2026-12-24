"""Siapkan worker terisolasi dengan Python dan dependency yang dikunci."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess  # nosec B404 - Reviewed owned process/runtime lifecycle; no untrusted command text.
import sys
import tempfile
import time

from .windows import ProcessJob
from . import diagnostics
from .build_info import read_build_info

UV_VERSION = '0.14.0'
PYTHON_PROFILES = {'production': '3.14.8'}
RUNTIME_LOCK = 'locks/runtime.txt'
# Daftar eksplisit ini adalah batas paket worker; jangan salin workspace
# secara rekursif karena profil, checkpoint, dan hasil pajak bersifat privat.
WORKER_FILES = (
    'coretax.py', 'coretax_browser.py', 'coretax_capture_budget.py', 'coretax_exporter.py', 'coretax_json.py', 'coretax_contract_literals.py', 'coretax_inventory.py',
    'coretax_portal_request.py', 'coretax_observer_gate.py', 'coretax_l3b_native.py', 'coretax_l9_pagination.py',
    'coretax_resume.py',
    'coretax_resume_layout.py', 'resources/resume_format.xlsx',
    'coretax_run_json.py',
    'coretax_mpn.py', 'coretax_mpn_browser.py',
    'coretax_mpn_export.py', 'coretax_mpn_ui.py', 'coretax_mpn_period_probe.py',
    'coretax_json_capture.py', 'coretax_corporate.py', 'coretax_pph21.py', 'resources/pph21_format.xlsx',
    'coretax_corporate_projection.py', 'coretax_corporate_projection_induk.py',
    'coretax_corporate_projection_l10a.py', 'coretax_corporate_projection_l10b.py',
    'coretax_corporate_projection_l10c.py', 'coretax_corporate_projection_l11a.py',
    'coretax_corporate_projection_l11b.py', 'coretax_corporate_projection_l11c.py',
    'coretax_corporate_projection_l1a.py', 'coretax_corporate_projection_l1d.py',
    'coretax_corporate_projection_l2.py', 'coretax_corporate_projection_l3.py',
    'coretax_corporate_projection_l4.py', 'coretax_corporate_projection_l6.py',
    'coretax_corporate_projection_l7.py', 'coretax_corporate_projection_l8.py',
    'coretax_corporate_projection_l9.py',
    'coretax_corporate_l10d.py',
    'coretax_pph21_json_bindings.py', 'coretax_pph21_observer.py', 'coretax_pph21_projection.py',
    'coretax_template_cells.py', 'coretax_masa_templates.py',
    'coretax_badan_template.py', 'resources/corporate_format.xlsx',
    'coretax_masa_json.py', 'coretax_masa_bindings.py',
    'coretax_masa_observer.py', 'coretax_masa_projection.py', 'coretax_unifikasi_json.py',
    'resources/ppn_format.xlsx', 'resources/unifikasi_format.xlsx',
    'coretax_attachments.py', 'coretax_financial_post.py', 'coretax_pdf.py', 'requirements.txt',
    'coretax_build_pins.py', 'resources/build-pins.json',
    RUNTIME_LOCK,
    'spt_desktop/__init__.py', 'spt_desktop/paths.py', 'spt_desktop/json_policy.py',
    'spt_desktop/credentials.py', 'spt_desktop/windows.py',
    'spt_desktop/events.py', 'spt_desktop/ui_state.py', 'spt_desktop/auth.py', 'spt_desktop/output.py',
    'spt_desktop/worker.py', 'spt_desktop/interaction.py', 'spt_desktop/output_windows.py',
    'spt_desktop/faktur.py', 'spt_desktop/faktur_checkpoint.py', 'spt_desktop/faktur_excel.py',
    'spt_desktop/kkp_plan.py', 'spt_desktop/kkp_browser.py', 'spt_desktop/kkp_catalog.py',
    'spt_desktop/kkp_api.py', 'spt_desktop/kkp_runtime_probe.py', 'spt_desktop/kkp_ews.py',
    'resources/kkp-catalog-default.json',
    'spt_desktop/diagnostics.py', 'spt_desktop/diagnostic_store.py',
    'spt_desktop/build_info.py', 'spt_desktop/publication_recovery.py',
    'spt_desktop/profile_lifecycle.py', 'spt_desktop/job_pruning.py', 'spt_desktop/job_maintenance.py',
    'spt_desktop/run_metadata.py',
    'coretax_detail_source.py',
    'spt_desktop/owned_process_cpu.py',
    'coretax_transport.py',
    'spt_desktop/event_messages.py',
    'spt_desktop/audit_program_api.py', 'spt_desktop/audit_program_browser.py',
    'spt_desktop/audit_program_payload.py', 'spt_desktop/audit_program.py',
    'spt_desktop/audit_program_load.py', 'spt_desktop/audit_program_catalog.py',
    'resources/audit-program-catalog-default.json',
)


class SetupCancelled(RuntimeError):
    pass


def resource_root() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


PYTHON_MIRROR_DIR = 'python-mirror'
WHEELS_DIR = 'wheels'


def bundle_root() -> Path:
    """Directory holding the optional offline bundle shipped next to the app.

    Frozen builds extract their resources into a temporary directory, so the
    bundle must live beside the executable instead of inside the archive."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def offline_bundle(environment):
    """Detect python-mirror/ and wheels/ and return (mirror_url, wheels_dir).

    The mirror URL must be a file:/// URL; uv rejects plain paths. The archive
    name on disk uses the decoded '+' form that uv requests after URL decoding.
    Wheels are returned for explicit --no-index --find-links sync flags.
    """
    root = bundle_root()
    mirror = root / PYTHON_MIRROR_DIR
    wheels = root / WHEELS_DIR
    mirror_url = None
    wheels_dir = None
    if mirror.is_dir():
        mirror_url = 'file:///' + mirror.resolve().as_posix()
        environment['UV_PYTHON_INSTALL_MIRROR'] = mirror_url
    if wheels.is_dir():
        wheels_dir = wheels.resolve()
    return mirror_url, wheels_dir


def worker_source(root: Path) -> Path:
    source = Path(root) / 'app'
    if not all((source / name).is_file() for name in WORKER_FILES):
        raise RuntimeError('Sumber worker belum lengkap. Jalankan persiapan ulang.')
    return source


# This is an allowlist, not a blacklist of known injection names. Keep the
# Windows environment required by CPython, Chromium/Playwright, Win32 profile
# folders, subprocess lookup and corporate HTTPS/SOCKS networking. No debug,
# preload, user-site or package-index policy is forwarded from the GUI.
_OS_ENV_ALLOWLIST = frozenset({
    'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'OS',
    'PATH', 'PATHEXT', 'COMSPEC',
    'USERPROFILE', 'HOMEDRIVE', 'HOMEPATH', 'HOME',
    'APPDATA', 'LOCALAPPDATA', 'PROGRAMDATA', 'ALLUSERSPROFILE', 'PUBLIC',
    'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432',
    'COMMONPROGRAMFILES', 'COMMONPROGRAMFILES(X86)', 'COMMONPROGRAMW6432',
    'TEMP', 'TMP',
    'USERNAME', 'USERDOMAIN', 'USERDNSDOMAIN', 'LOGONSERVER',
    'PROCESSOR_ARCHITECTURE', 'PROCESSOR_ARCHITEW6432', 'NUMBER_OF_PROCESSORS',
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
    'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE',
    # Custom Node trust roots remain supported for managed Playwright drivers;
    # NODE_OPTIONS, NODE_PATH, NODE_DEBUG and TLS bypass flags are excluded.
    'NODE_EXTRA_CA_CERTS',
})
_UV_TRUST_ALLOWLIST = frozenset({'UV_NATIVE_TLS', 'UV_SYSTEM_CERTS'})
_OWNED_PYTHON_ENV = {
    'PYTHONUTF8': '1',
    'PYTHONIOENCODING': 'utf-8',
    'PYTHONNOUSERSITE': '1',
    'PYTHONBREAKPOINT': '0',
}


def _inherited_process_environment():
    """Snapshot only approved OS, proxy and trust variables.

    Match names case-insensitively for Windows. Preserve original key spelling
    and values because lower-case proxy variables are used in some networks.
    Never log or serialize the environment (proxy URLs may hold credentials).
    """
    return {name: value for name, value in os.environ.items()
            if name.upper() in _OS_ENV_ALLOWLIST}


def worker_environment():
    """Minimal inherited environment for the authenticated Python/Node worker.

    Do not inherit Python startup hooks, preload/debug flags, Playwright
    overrides, untrusted Node options, uv policy, or virtualenv selectors.
    The owned Playwright CA manager supplies NODE_USE_SYSTEM_CA on Windows.
    """
    environment = _inherited_process_environment()
    environment.update(_OWNED_PYTHON_ENV)
    # Explicit, fixed-value diagnostic permission for the owned worker only.
    # Do not broaden the OS allowlist or pass this flag to uv/bootstrap.
    if os.environ.get('SPT_DIAG_DOM_RPC_PROBE') == '1':
        environment['SPT_DIAG_DOM_RPC_PROBE'] = '1'
    # Separate read-only Win32 child-CPU sampling for existing RPCs.
    if os.environ.get('SPT_DIAG_HOST_CPU') == '1':
        environment['SPT_DIAG_HOST_CPU'] = '1'
    # Explicit opt-in L3-B attachment progress pilot; never on by default.
    if os.environ.get('SPT_L3B_ATTACHMENT_PILOT') == '1':
        environment['SPT_L3B_ATTACHMENT_PILOT'] = '1'
    # Opt-in KKP host memory/paging/process telemetry, never passed to bootstrap.
    if os.environ.get('SPT_DIAG_KKP_RUNTIME') == '1':
        environment['SPT_DIAG_KKP_RUNTIME'] = '1'
    # Controlled comparison for returning to an exact inspected list.
    if os.environ.get('SPT_LIST_RESTORE_HISTORY') == '1':
        environment['SPT_LIST_RESTORE_HISTORY'] = '1'
    # Exact comparison/rollback values for KKP reads only, not bootstrap.
    kkp_read_rpc = os.environ.get('SPT_KKP_COMBINED_READ_RPC')
    if kkp_read_rpc in ('0', '1'):
        environment['SPT_KKP_COMBINED_READ_RPC'] = kkp_read_rpc
    # Independent exact comparison/rollback values for KKP writes, not bootstrap.
    kkp_write_rpc = os.environ.get('SPT_KKP_COMBINED_WRITE_RPC')
    if kkp_write_rpc in ('0', '1'):
        environment['SPT_KKP_COMBINED_WRITE_RPC'] = kkp_write_rpc
    return environment


def bootstrap_environment(root: Path):
    """Minimal uv/Python bootstrap environment with owned storage and policy."""
    root = Path(root).resolve()
    environment = _inherited_process_environment()
    # These two uv settings affect certificate trust but cannot redirect an
    # index, interpreter, cache or package installation to an unowned path.
    environment.update({name: value for name, value in os.environ.items()
                        if name.upper() in _UV_TRUST_ALLOWLIST})
    environment.update(_OWNED_PYTHON_ENV)
    environment.update({'UV_NO_CONFIG': '1',
                        'UV_PYTHON_INSTALL_DIR': str(root / 'python'),
                        'UV_CACHE_DIR': str(root / 'cache')})
    return environment


def _cancel(cancelled):
    if cancelled():
        raise SetupCancelled('Persiapan dibatalkan; dapat dicoba lagi.')


@diagnostics.traced('runtime')
def _run(argv, env, cancelled, timeout=900):
    _cancel(cancelled)
    # Simpan diagnostik besar di berkas sementara agar RAM tetap terbatas.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with ProcessJob() as job:
            process = job.spawn([str(value) for value in argv], env=env,
                                stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
            deadline = time.monotonic() + timeout
            try:
                while process.poll() is None:
                    _cancel(cancelled)
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Persiapan melewati batas waktu. Periksa koneksi lalu coba lagi.')
                    try:
                        process.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                job.close()
                process.wait(timeout=10)
        stdout.seek(0)
        stderr.seek(0)
        out = stdout.read(65536).decode('utf-8', errors='replace')
        err = stderr.read(65536).decode('utf-8', errors='replace')
        diagnostics.record('runtime.command', exit_code=process.returncode)
        if process.returncode:
            # URL indeks dan diagnostik proxy bisa berisi rahasia; jangan teruskan stderr mentah.
            raise RuntimeError(f'Persiapan gagal (kode {process.returncode}). Periksa koneksi/proxy, lalu coba lagi.')
        return subprocess.CompletedProcess(argv, process.returncode, out, err)


def _probe_python(python, expected, env, cancelled, packages=False):
    if not Path(python).is_file() or 'windowsapps' in str(python).casefold():
        return None
    script = (
        'import sys,struct,json,platform,sysconfig; from pathlib import Path; '
        'info={"implementation":platform.python_implementation(),'
        '"version":list(sys.version_info[:3]),"bits":struct.calcsize("P")*8,'
        '"free_threaded":bool(sysconfig.get_config_var("Py_GIL_DISABLED")),'
        '"base_executable":str(Path(getattr(sys,"_base_executable",sys.executable)).resolve()),'
        '"executable":sys.executable,"packages":{}}; '
    )
    if packages:
        script += 'import importlib.metadata\n'
        script += 'for name in ' + repr(tuple(expected)) + ':\n'
        script += ' try: info["packages"][name]=importlib.metadata.version(name); __import__(name.replace("-","_"))\n'
        script += ' except (importlib.metadata.PackageNotFoundError,ImportError,OSError): info["packages"][name]=None\n'
    script += '\nprint(json.dumps(info))'
    try:
        result = _run([str(python), '-c', script], env, cancelled, timeout=30)
        info = json.loads(result.stdout)
        if not isinstance(info, dict):
            return None
        return info
    except (RuntimeError, OSError, ValueError):
        _cancel(cancelled)
        return None


def python_version(profile='production'):
    try:
        return PYTHON_PROFILES[profile]
    except KeyError:
        raise ValueError('Nama profil Python tidak dikenal.') from None


def _compatible(info, profile='production'):
    version = [int(part) for part in python_version(profile).split('.')]
    return bool(info and info.get('implementation') == 'CPython'
                and info.get('version') == version and info.get('bits') == 64
                and info.get('free_threaded') is False)


def _managed(info, root):
    if not info or not isinstance(info.get('base_executable'), str):
        return False
    base = Path(info['base_executable'])
    return base.is_absolute() and base.resolve().is_relative_to((root / 'python').resolve())


def locked_requirements(path):
    """Baca pin universal worker; tolak lock tanpa hash atau sintaks instalasi tambahan."""
    contents = Path(path).read_text(encoding='utf-8')
    lines = '\n'.join(line.split('#', 1)[0] for line in contents.splitlines())
    lines = lines.replace('\\\n', ' ')
    expected = {}
    for line in lines.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9.+_-]+)'
                             r'(?:\s+--hash=sha256:[0-9a-f]{64})+', line)
        if not match:
            raise RuntimeError('Format lock worker tidak valid; setiap pin harus memiliki hash SHA-256.')
        name = re.sub(r'[-_.]+', '-', match[1]).lower()
        if name in expected:
            raise RuntimeError('Paket duplikat dalam lock worker.')
        expected[name] = match[2]
    if not expected:
        raise RuntimeError('Lock worker kosong.')
    return expected


# Five attempts, at most 750 ms of deliberate waiting per filesystem operation.
_RESOURCE_RETRY_DELAYS = (0.05, 0.10, 0.20, 0.40)


def _resource_access(name, stage, operation, cancelled):
    for attempt in range(1, len(_RESOURCE_RETRY_DELAYS) + 2):
        _cancel(cancelled)
        try:
            return operation()
        except OSError as error:
            retry = ((isinstance(error, PermissionError)
                      or getattr(error, 'winerror', None) in (32, 33))
                     and attempt <= len(_RESOURCE_RETRY_DELAYS))
            diagnostics.record('runtime.resource_access', level='WARNING' if retry else 'ERROR',
                               runtime_resource=name, runtime_resource_stage=stage,
                               runtime_resource_outcome='retry' if retry else 'failed',
                               runtime_resource_attempt=attempt, error=error)
            if not retry:
                raise
            _cancel(cancelled)
            time.sleep(_RESOURCE_RETRY_DELAYS[attempt - 1])
    raise AssertionError('Unreachable resource retry state')


def _resource_is_file(path):
    # Path.is_file() can suppress access errors on Python 3.14. Only genuine
    # absence is a cache miss; permission failures must be retried or refused.
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _atomic_resource_write(destination, data, name, cancelled, *, mode_source=None):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.resource-',
                                         suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if mode_source is not None:
            shutil.copymode(mode_source, temporary)
        _cancel(cancelled)
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            # Retry only our own uniquely named file, never scan or remove
            # another process's staged resource. Cleanup cannot mask the outcome.
            for cleanup_attempt in range(2):
                try:
                    temporary.unlink(missing_ok=True)
                    break
                except OSError as error:
                    if (cleanup_attempt == 0 and not cancelled()
                            and (isinstance(error, PermissionError)
                                 or getattr(error, 'winerror', None) in (32, 33))):
                        time.sleep(0.05)
                        continue
                    diagnostics.record('runtime.resource_access', level='ERROR',
                                       runtime_resource=name, runtime_resource_stage='temporary_cleanup',
                                       runtime_resource_outcome='failed', error=error)
                    break


def _sync_resource(name, destination, data, cancelled, *, mode_source=None):
    _resource_access(name, 'destination_mkdir',
                     lambda: destination.parent.mkdir(parents=True, exist_ok=True), cancelled)
    present = _resource_access(name, 'destination_check',
                               lambda: _resource_is_file(destination), cancelled)
    if present:
        current = _resource_access(name, 'destination_read', destination.read_bytes, cancelled)
        if current == data:
            return
    _resource_access(name, 'destination_write',
                     lambda: _atomic_resource_write(destination, data, name, cancelled,
                                                    mode_source=mode_source), cancelled)


def _uv(root, source, env, cancelled):
    # Frozen builds own their verified tool; even --version must not execute PATH uv.
    installed = None if getattr(sys, 'frozen', False) else shutil.which('uv')
    candidates = [Path(installed)] if installed else []
    bundled = source / 'tools' / 'uv.exe'
    name = 'tools/uv.exe'
    if _resource_access(name, 'source_check', lambda: _resource_is_file(bundled), cancelled):
        target = root / name
        data = _resource_access(name, 'source_read', bundled.read_bytes, cancelled)
        _sync_resource(name, target, data, cancelled, mode_source=bundled)
        candidates.append(target)
    for candidate in candidates:
        try:
            result = _run([str(candidate), '--version'], env, cancelled, timeout=15)
            if re.match(r'uv\s+' + re.escape(UV_VERSION) + r'(?:\s|$)', result.stdout):
                return candidate
        except (OSError, RuntimeError):
            _cancel(cancelled)
    raise RuntimeError('uv yang sesuai tidak tersedia. Gunakan executable resmi beserta resource-nya.')


def _resources(source, root, cancelled=lambda: False):
    digest = hashlib.sha256()
    app = root / 'app'
    for name in WORKER_FILES:
        original = source / name
        if not _resource_access(name, 'source_check', lambda: _resource_is_file(original), cancelled):
            raise RuntimeError(f'Resource aplikasi tidak lengkap: {name}')
        data = _resource_access(name, 'source_read', original.read_bytes, cancelled)
        digest.update(name.encode('utf-8') + b'\0' + data)
        _sync_resource(name, app / name, data, cancelled)
    name = 'build-info.json'
    identity = source / name
    destination = app / name
    if _resource_access(name, 'source_check', lambda: _resource_is_file(identity), cancelled):
        metadata = _resource_access(name, 'source_read',
                                    lambda: read_build_info(source, strict_io=True), cancelled)
        if metadata is None:
            raise RuntimeError('Metadata build aplikasi tidak valid.')
        data = json.dumps(metadata, sort_keys=True).encode('ascii')
        digest.update(b'build-info.json\0' + data)
        _sync_resource(name, destination, data, cancelled)
    else:
        # A source checkout must not inherit the identity of an older frozen build.
        _resource_access(name, 'destination_remove', lambda: destination.unlink(missing_ok=True), cancelled)
    expected = _resource_access(RUNTIME_LOCK, 'destination_read',
                                lambda: locked_requirements(app / RUNTIME_LOCK), cancelled)
    direct = {}
    requirements = _resource_access('requirements.txt', 'destination_read',
                                    lambda: (app / 'requirements.txt').read_text(encoding='utf-8'), cancelled)
    for line in requirements.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'([A-Za-z0-9_-]+)==([A-Za-z0-9.+_-]+)', line)
        if not match:
            raise RuntimeError('Requirements worker harus berisi versi paket yang dipin secara eksplisit.')
        direct[match[1]] = match[2]
    if not direct:
        raise RuntimeError('Requirements worker kosong.')
    if any(expected.get(name) != version for name, version in direct.items()):
        raise RuntimeError('Lock worker tidak sesuai requirements. Perbarui lock sebelum build.')
    return digest.hexdigest(), expected


@diagnostics.traced('runtime')
def ensure_runtime(root: Path, on_status, cancelled, *, python_profile='production') -> Path:
    """Return a verified isolated worker interpreter for the production profile.

    Use pinned uv/Python and hash-locked dependencies, with explicit worker
    resource allowlisting and validated reuse. on_status receives fixed setup
    progress; cancelled is checked across preparation. Refuse changed/unsafe
    resources or environment; installation success does not authorize a job."""
    _cancel(cancelled)
    version = python_version(python_profile)
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    source = resource_root()
    on_status('Memeriksa resource dan Python worker…')
    fingerprint, expected = _resources(source, root, cancelled)
    fingerprint = hashlib.sha256(f'{fingerprint}\0{version}\0{UV_VERSION}'.encode('ascii')).hexdigest()
    environment = bootstrap_environment(root)
    mirror_url, wheels_dir = offline_bundle(environment)
    if mirror_url or wheels_dir:
        diagnostics.record('runtime.bundle', python_mirror=mirror_url is not None,
                           wheels=wheels_dir is not None)
    python = root / 'runtime' / 'Scripts' / 'python.exe'
    ready = root / 'runtime-ready.txt'
    info = _probe_python(python, expected, environment, cancelled, packages=True)
    # Penanda ready hanya berlaku bila sumber, lock, Python, dan uv masih cocok;
    # versi paket serta asal interpreter tetap diperiksa ulang sebelum dipakai.
    if (_compatible(info, python_profile) and _managed(info, root)
            and info.get('packages') == expected
            and _resource_access('runtime-ready.txt', 'destination_check',
                                 lambda: _resource_is_file(ready), cancelled)
            and _resource_access('runtime-ready.txt', 'destination_read',
                                 lambda: ready.read_text(encoding='ascii'), cancelled).strip() == fingerprint):
        diagnostics.record('runtime.reused')
        on_status('Python dan dependensi siap.')
        return python
    diagnostics.record('runtime.install')
    _resource_access('runtime-ready.txt', 'destination_remove',
                     lambda: ready.unlink(missing_ok=True), cancelled)
    uv = _uv(root, source, environment, cancelled)
    if not _compatible(info, python_profile) or not _managed(info, root):
        # Gunakan versi patch terkelola yang tepat, termasuk saat mengganti worker 3.11 lama.
        request = version + '+gil'
        # +gil berlaku untuk pencarian instalasi; katalog unduhan uv memakai kunci varian default.
        download = f'cpython-{version}-windows-x86_64-none'
        on_status(f'Memasang Python portable {version} x64 di workspace…')
        _run([uv, 'python', 'install', download, '--install-dir', str(root / 'python'),
              '--no-bin', '--no-registry'], environment, cancelled)
        # Abaikan virtualenv shell pengembang; hanya interpreter managed dasar yang dicari.
        result = _run([uv, 'python', 'find', request, '--managed-python', '--system', '--no-python-downloads'],
                      environment, cancelled, timeout=30)
        base = Path(result.stdout.strip())
        if not base.is_absolute() or not base.resolve().is_relative_to((root / 'python').resolve()):
            raise RuntimeError('Python portable berada di luar workspace; persiapan dihentikan.')
        if not _compatible(_probe_python(base, expected, environment, cancelled), python_profile):
            raise RuntimeError(f'Python portable tidak memenuhi CPython {version} x64 dengan GIL.')
        on_status('Menyiapkan environment worker terisolasi…')
        _run([uv, 'venv', str(root / 'runtime'), '--python', str(base), '--clear'],
             environment, cancelled, timeout=60)
    on_status('Memasang dependensi menggunakan uv…')
    sync = [uv, 'pip', 'sync', '--python', str(python), '--require-hashes', '--only-binary', ':all:']
    if wheels_dir is not None:
        # Offline wheelhouse: hashes in the lock still verify every wheel.
        sync += ['--no-index', '--find-links', str(wheels_dir)]
    sync.append(str(root / 'app' / RUNTIME_LOCK))
    _run(sync, environment, cancelled)
    _cancel(cancelled)
    info = _probe_python(python, expected, environment, cancelled, packages=True)
    if (not _compatible(info, python_profile) or not _managed(info, root)
            or info.get('packages') != expected):
        raise RuntimeError('Verifikasi Python/dependensi gagal; persiapan belum selesai.')
    # Terbitkan penanda siap hanya setelah probe interpreter dan seluruh paket lolos.
    _sync_resource('runtime-ready.txt', ready, fingerprint.encode('ascii'), cancelled)
    on_status('Python dan dependensi siap.')
    return python
