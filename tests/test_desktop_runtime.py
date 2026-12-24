"""Bootstrap decisions use synthetic subprocess results, not live downloads."""
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest


PACKAGES = {'playwright': '1.63.0', 'openpyxl': '3.1.5', 'greenlet': '3.5.6',
            'pyee': '13.0.1', 'et-xmlfile': '2.0.0', 'typing-extensions': '4.16.0'}
LOCK = '\n'.join(f'{name}=={version} --hash=sha256:' + 'a' * 64
                 for name, version in PACKAGES.items()) + '\n'


def runtime_module():
    assert importlib.util.find_spec('spt_desktop.runtime'), 'Portable runtime setup is not implemented'
    return importlib.import_module('spt_desktop.runtime')


def test_python_314_is_the_only_release_profile():
    runtime = runtime_module()
    assert runtime.PYTHON_PROFILES == {'production': '3.14.8'}
    assert runtime.python_version() == '3.14.8'
    with pytest.raises(ValueError, match='profil'):
        runtime.python_version('candidate')


def test_windows_cli_setup_uses_the_same_exact_production_runtime():
    runtime = runtime_module()
    script = (Path(__file__).resolve().parents[1] / 'setup.cmd').read_text(encoding='utf-8')
    version = runtime.python_version()
    assert f'cpython-{version}-windows-x86_64-none' in script
    assert f'--python {version}+gil' in script
    assert 'cpython-3.11.17-' not in script


class SyntheticCommands:
    def __init__(self, root, source):
        self.root = root
        self.source = source
        self.calls = []
        self.system = source / 'system-python.exe'
        self.system.touch()
        self.uv = source / 'uv.exe'
        self.uv.touch()
        self.system_version = [3, 11, 17]
        self.system_bits = 64
        self.managed_version = [3, 11, 17]
        self.free_threaded = False
        self.base_outside = False
        self.package_versions = dict(PACKAGES)
        self.imports_ok = True
        self.fail_install = False

    def run(self, argv, env, cancelled, timeout=900):
        argv = [str(v) for v in argv]
        self.calls.append(argv)
        if cancelled():
            raise RuntimeError('Setup dibatalkan')
        if '--version' in argv:
            return subprocess.CompletedProcess(argv, 0, f'uv {runtime_module().UV_VERSION} (synthetic)\n', '')
        if '-c' in argv:
            candidate = Path(argv[0])
            info = {'implementation': 'CPython', 'version': self.system_version if candidate == self.system else self.managed_version,
                    'bits': self.system_bits if candidate == self.system else 64,
                    'free_threaded': self.free_threaded,
                    'base_executable': str(self.system if self.base_outside else self.root / 'python' / 'python.exe'),
                    'executable': str(candidate), 'packages': {}}
            if 'importlib.metadata' in argv[-1] and self.imports_ok:
                info['packages'] = dict(self.package_versions)
            return subprocess.CompletedProcess(argv, 0, json.dumps(info), '')
        if argv[1:3] == ['python', 'install']:
            assert '--no-bin' in argv and '--no-registry' in argv
            # Katalog unduhan uv 0.12.22 memakai varian default, bukan selector +gil.
            downloads = {'cpython-3.11.17-windows-x86_64-none': [3, 11, 17],
                         'cpython-3.14.8-windows-x86_64-none': [3, 14, 8]}
            if argv[3] not in downloads:
                raise RuntimeError('No download found for request: ' + argv[3])
            self.managed_version = downloads[argv[3]]
            self.base_outside = False
            managed = self.root / 'python' / 'python.exe'
            managed.parent.mkdir(parents=True, exist_ok=True)
            managed.touch()
        if argv[1:3] == ['python', 'find']:
            return subprocess.CompletedProcess(argv, 0, str(self.root / 'python' / 'python.exe') + '\n', '')
        if len(argv) > 1 and argv[1] == 'venv':
            environment = self.root / 'runtime' / 'Scripts' / 'python.exe'
            environment.parent.mkdir(parents=True, exist_ok=True)
            environment.touch()
        if argv[1:3] in (['pip', 'install'], ['pip', 'sync']) and self.fail_install:
            raise RuntimeError('Synthetic dependency download failure')
        return subprocess.CompletedProcess(argv, 0, '', '')


def test_missing_required_runtime_fails_instead_of_skipping(monkeypatch, tmp_path):
    monkeypatch.setattr(importlib.util, 'find_spec', lambda name: None)
    try:
        with pytest.raises(AssertionError, match='Portable runtime setup is not implemented'):
            setup.__wrapped__(monkeypatch, tmp_path)
    except pytest.skip.Exception:
        pytest.fail('A missing required runtime must fail its consumers, not skip them')


@pytest.fixture
def setup(monkeypatch, tmp_path):
    runtime = runtime_module()
    source = tmp_path / 'bundled'
    source.mkdir()
    for relative in runtime.WORKER_FILES:
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('playwright==1.63.0\nopenpyxl==3.1.5\n' if relative == 'requirements.txt'
                        else LOCK if relative == 'locks/runtime.txt'
                        else '# Synthetic resource payload, never a live worker\n', encoding='utf-8')
    (source / 'locks').mkdir(exist_ok=True)
    (source / 'locks' / 'runtime.txt').write_text(LOCK, encoding='utf-8')
    tools = source / 'tools'
    tools.mkdir()
    (tools / 'uv.exe').write_bytes(b'synthetic bundled uv')
    root = tmp_path / 'Workspace 日本'
    commands = SyntheticCommands(root, source)
    monkeypatch.setattr(runtime, 'resource_root', lambda: source)
    monkeypatch.setattr(runtime, '_run', commands.run)
    monkeypatch.setattr(runtime.shutil, 'which', lambda name: str(commands.uv) if name == 'uv' else None)
    return runtime, root, source, commands


def test_runtime_uses_managed_patched_python_and_hashed_isolated_dependencies(setup):
    runtime, root, source, commands = setup
    notices = []
    assert not (root / 'python').exists()
    python = runtime.ensure_runtime(root, notices.append, lambda: False)
    assert python == root / 'runtime' / 'Scripts' / 'python.exe'
    assert runtime.worker_source(root) == root / 'app'
    assert (root / 'app' / 'requirements.txt').read_text() == (source / 'requirements.txt').read_text()
    assert any(c[1] == 'venv' and str(root / 'python' / 'python.exe') in c for c in commands.calls)
    assert not any(str(commands.system) in c for c in commands.calls)
    installs = [c for c in commands.calls if c[1:3] == ['python', 'install']]
    assert len(installs) == 1
    assert installs[0][3:] == ['cpython-3.14.8-windows-x86_64-none', '--install-dir',
                              str(root / 'python'), '--no-bin', '--no-registry']
    syncs = [c for c in commands.calls if c[1:3] == ['pip', 'sync']]
    assert len(syncs) == 1 and '--require-hashes' in syncs[0] and '--only-binary' in syncs[0]
    assert str(root / 'app' / 'locks' / 'runtime.txt') in syncs[0]
    assert notices


def test_previously_ready_311_worker_is_rebuilt_for_314(setup):
    runtime, root, _, commands = setup
    previous = root / 'runtime' / 'Scripts' / 'python.exe'
    previous.parent.mkdir(parents=True)
    previous.touch()
    ready = root / 'runtime-ready.txt'
    ready.write_text('legacy-311-fingerprint', encoding='ascii')
    assert commands.managed_version == [3, 11, 17]

    result = runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert result == previous
    assert commands.managed_version == [3, 14, 8]
    assert ready.read_text(encoding='ascii') != 'legacy-311-fingerprint'
    assert any(call[1:3] == ['python', 'install'] and
               call[3] == 'cpython-3.14.8-windows-x86_64-none' for call in commands.calls)
    assert any(call[1] == 'venv' and '--clear' in call for call in commands.calls)


@pytest.mark.parametrize('version,bits', [([3, 11, 17], 64), ([3, 14, 7], 64),
                                        ([3, 14, 9], 64), ([3, 14, 8], 32)])
def test_unsupported_interpreter_is_rejected(version, bits):
    runtime = runtime_module()
    assert not runtime._compatible({'implementation': 'CPython', 'version': version,
                                    'bits': bits, 'free_threaded': False})


def test_retired_candidate_profile_never_creates_a_runtime(setup):
    runtime, root, _, commands = setup
    with pytest.raises(ValueError, match='profil'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False, python_profile='candidate')
    assert commands.calls == [] and not root.exists()


def test_unknown_profile_never_creates_or_downloads_a_runtime(setup):
    runtime, root, _, commands = setup
    with pytest.raises(ValueError, match='profil'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False, python_profile='3.15')
    assert commands.calls == [] and not root.exists()


def test_missing_python_and_uv_use_only_bundled_and_managed_tools(setup, monkeypatch):
    runtime, root, source, commands = setup
    monkeypatch.setattr(runtime.shutil, 'which', lambda _: None)
    python = runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert python.is_relative_to(root)
    assert (root / 'tools' / 'uv.exe').read_bytes() == (source / 'tools' / 'uv.exe').read_bytes()
    assert any(c[1:3] == ['python', 'install'] for c in commands.calls)


def test_frozen_bootstrap_never_executes_matching_path_uv(setup, monkeypatch):
    runtime, root, source, commands = setup
    monkeypatch.setattr(runtime.sys, 'frozen', True, raising=False)

    runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert commands.calls
    assert not any(Path(call[0]) == commands.uv for call in commands.calls), \
        'A frozen application must not execute the unverified PATH tool, even for --version.'
    assert any(Path(call[0]) == root / 'tools' / 'uv.exe' for call in commands.calls)
    assert (root / 'tools' / 'uv.exe').read_bytes() == (source / 'tools' / 'uv.exe').read_bytes()


def test_frozen_bootstrap_rejects_missing_bundle_without_path_fallback(setup, monkeypatch):
    runtime, root, source, commands = setup
    monkeypatch.setattr(runtime.sys, 'frozen', True, raising=False)
    (source / 'tools' / 'uv.exe').unlink()

    with pytest.raises(RuntimeError, match='uv|resource'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert not any(Path(call[0]) == commands.uv for call in commands.calls)
    assert not (root / 'runtime-ready.txt').exists()


def test_frozen_bootstrap_rejects_wrong_bundle_without_path_fallback(setup, monkeypatch):
    runtime, root, _, commands = setup
    monkeypatch.setattr(runtime.sys, 'frozen', True, raising=False)

    def wrong_bundle(argv, env, cancelled, timeout=900):
        result = commands.run(argv, env, cancelled, timeout)
        if Path(argv[0]) == root / 'tools' / 'uv.exe' and '--version' in argv:
            return subprocess.CompletedProcess(argv, 0, 'uv 0.0.0 (synthetic wrong bundle)\n', '')
        return result

    monkeypatch.setattr(runtime, '_run', wrong_bundle)
    with pytest.raises(RuntimeError, match='uv'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert not any(Path(call[0]) == commands.uv for call in commands.calls)
    assert not (root / 'runtime-ready.txt').exists()


def test_bootstrap_ignores_external_uv_policy_but_preserves_proxy_and_certificates(setup, monkeypatch):
    runtime, root, _, commands = setup
    blocked = {
        'UV_PYTHON_DOWNLOADS_JSON_URL': 'https://catalog.invalid/python.json',
        'UV_PYTHON_INSTALL_MIRROR': 'https://mirror.invalid/python',
        'UV_CONFIG_FILE': str(root.parent / 'unrelated-uv.toml'),
        'UV_INDEX_URL': 'https://index.invalid/simple',
        'UV_INSECURE_HOST': 'mirror.invalid',
        'UV_NO_VERIFY_HASHES': '1',
        'UV_FUTURE_POLICY_OVERRIDE': 'unreviewed',
    }
    preserved = {
        'HTTPS_PROXY': 'http://proxy.invalid:8080',
        'HTTP_PROXY': 'http://proxy.invalid:8080',
        'ALL_PROXY': 'http://proxy.invalid:8080',
        'NO_PROXY': 'localhost,127.0.0.1',
        'SSL_CERT_FILE': str(root.parent / 'corporate-ca.pem'),
        'SSL_CERT_DIR': str(root.parent / 'corporate-ca'),
        'REQUESTS_CA_BUNDLE': str(root.parent / 'requests-ca.pem'),
        'UV_NATIVE_TLS': 'true',
        'UV_SYSTEM_CERTS': 'true',
    }
    for name, value in (blocked | preserved).items():
        monkeypatch.setenv(name, value)
    observed = []

    def capture_environment(argv, env, cancelled, timeout=900):
        observed.append(dict(env))
        return commands.run(argv, env, cancelled, timeout)

    monkeypatch.setattr(runtime, '_run', capture_environment)
    runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert observed
    for environment in observed:
        assert not set(blocked).intersection(environment), 'Inherited uv policy reached the owned bootstrap.'
        assert environment.get('UV_NO_CONFIG') == '1', 'User/project uv configuration discovery remains enabled.'
        assert environment['UV_PYTHON_INSTALL_DIR'] == str(root / 'python')
        assert environment['UV_CACHE_DIR'] == str(root / 'cache')
        assert all(environment.get(name) == value for name, value in preserved.items())
    assert all(os.environ.get(name) == value for name, value in (blocked | preserved).items())


def test_optional_build_identity_is_copied_to_the_owned_worker(setup):
    runtime, root, source, _ = setup
    identity = {'schema': 1, 'commit': 'a' * 40, 'run_id': '123', 'run_attempt': 1}
    (source / 'build-info.json').write_text(json.dumps(identity), encoding='utf-8')

    runtime.ensure_runtime(root, lambda _: None, lambda: False)

    copied = root / 'app' / 'build-info.json'
    assert copied.is_file(), 'The worker cannot report the identity of its bundled source.'
    assert json.loads(copied.read_text(encoding='utf-8')) == identity


def test_source_runtime_does_not_keep_an_old_frozen_build_identity(setup):
    runtime, root, _, _ = setup
    stale = root / 'app' / 'build-info.json'
    stale.parent.mkdir(parents=True)
    stale.write_text(json.dumps({'schema': 1, 'commit': 'b' * 40, 'run_id': '1', 'run_attempt': 1}),
                     encoding='utf-8')

    runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert not stale.exists(), 'A source worker must not inherit the identity of an older frozen build.'


def test_inherited_python_preference_cannot_conflict_with_owned_selection(setup, monkeypatch):
    runtime, root, _, commands = setup
    monkeypatch.setenv('UV_PYTHON_PREFERENCE', 'only-managed')
    original_run = commands.run

    def reject_conflicting_preference(argv, env, cancelled, timeout=900):
        # uv 0.12.22 menolak --managed-python jika opsi preferensi diwarisi dari environment.
        if '--managed-python' in argv and 'UV_PYTHON_PREFERENCE' in env:
            raise RuntimeError('the argument --managed-python cannot be used with --python-preference')
        return original_run(argv, env, cancelled, timeout)

    monkeypatch.setattr(runtime, '_run', reject_conflicting_preference)
    python = runtime.ensure_runtime(root, lambda _: None, lambda: False, python_profile='production')
    assert python.is_file()
    assert (root / 'runtime-ready.txt').is_file()


def test_active_developer_venv_cannot_shadow_the_owned_managed_python(setup, monkeypatch):
    runtime, root, source, commands = setup
    developer_venv = source / 'developer-venv'
    developer_venv.mkdir()
    monkeypatch.setenv('VIRTUAL_ENV', str(developer_venv))
    original_run = commands.run

    def find_with_active_venv(argv, env, cancelled, timeout=900):
        command = [str(value) for value in argv]
        # Perilaku uv 0.12.22: find tetap mengutamakan VIRTUAL_ENV tanpa --system,
        # sekalipun --managed-python sudah diberikan dan versi tepat tersedia.
        if (command[1:3] == ['python', 'find'] and env.get('VIRTUAL_ENV')
                and '--system' not in command):
            return subprocess.CompletedProcess(command, 0, str(commands.system) + '\n', '')
        return original_run(argv, env, cancelled, timeout)

    monkeypatch.setattr(runtime, '_run', find_with_active_venv)
    python = runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert python == root / 'runtime' / 'Scripts' / 'python.exe'
    assert (root / 'runtime-ready.txt').is_file()


def test_vulnerable_installed_uv_is_rejected_in_favor_of_patched_bundle(setup, monkeypatch):
    runtime, root, source, commands = setup
    original_run = commands.run

    def installed_old_uv(argv, env, cancelled, timeout=900):
        if Path(argv[0]) == commands.uv and '--version' in argv:
            commands.calls.append([str(value) for value in argv])
            return subprocess.CompletedProcess(argv, 0, 'uv 0.12.16 (synthetic vulnerable version)\n', '')
        return original_run(argv, env, cancelled, timeout)

    monkeypatch.setattr(runtime, '_run', installed_old_uv)
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    installations = [call for call in commands.calls if call[1:3] == ['pip', 'sync']]
    assert installations and all(Path(call[0]) == root/'tools'/'uv.exe' for call in installations)


def test_ready_environment_is_reverified_and_does_not_reinstall(setup):
    runtime, root, _, commands = setup
    first = runtime.ensure_runtime(root, lambda _: None, lambda: False)
    commands.calls.clear()
    second = runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert first == second
    assert not any(len(c) > 1 and c[1] == 'venv' for c in commands.calls)
    assert not any(c[1:3] in (['pip', 'install'], ['pip', 'sync']) for c in commands.calls)
    assert any('-c' in c and 'importlib.metadata' in c[-1] for c in commands.calls)


def test_changed_requirements_cannot_be_mistaken_for_ready(setup):
    runtime, root, source, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    commands.calls.clear()
    (source / 'requirements.txt').write_text('playwright==1.63.0\nopenpyxl==3.1.5\n# changed source\n', encoding='utf-8')
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert any(c[1:3] == ['pip', 'sync'] for c in commands.calls)
    assert (root / 'app' / 'requirements.txt').read_bytes() == (source / 'requirements.txt').read_bytes()


def test_changed_transitive_lock_invalidates_ready_fingerprint(setup):
    runtime, root, source, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    fingerprint = (root / 'runtime-ready.txt').read_text()
    commands.calls.clear()
    lock = source / 'locks' / 'runtime.txt'
    lock.write_text(LOCK.replace('a' * 64, 'b' * 64), encoding='utf-8')
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert (root / 'runtime-ready.txt').read_text() != fingerprint
    assert any(c[1:3] == ['pip', 'sync'] for c in commands.calls)
    assert (root / 'app' / 'locks' / 'runtime.txt').read_bytes() == lock.read_bytes()


@pytest.mark.parametrize('contents', ['playwright==1.63.0\n',
                                     'playwright>=1 --hash=sha256:' + 'a' * 64,
                                     '-r ../requirements.txt\n'])
def test_invalid_lock_fails_before_any_subprocess(setup, contents):
    runtime, root, source, commands = setup
    (source / 'locks' / 'runtime.txt').write_text(contents, encoding='utf-8')
    with pytest.raises(RuntimeError, match='lock|hash'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert commands.calls == []


def test_ready_runtime_rejects_transitive_version_drift(setup):
    runtime, root, _, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    commands.calls.clear()
    commands.package_versions['greenlet'] = '0.0.0'
    with pytest.raises(RuntimeError, match='dependensi'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert any(c[1:3] == ['pip', 'sync'] for c in commands.calls)
    assert not (root / 'runtime-ready.txt').exists()


def test_existing_runtime_backed_by_system_python_is_recreated(setup):
    runtime, root, _, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    commands.calls.clear()
    commands.base_outside = True
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert any(c[1] == 'venv' for c in commands.calls)


def test_free_threaded_python_is_not_an_approved_runtime():
    runtime = runtime_module()
    assert not runtime._compatible({'implementation': 'CPython', 'version': [3, 14, 8],
                                    'bits': 64, 'free_threaded': True}, 'production')


def test_probe_imports_transitive_distributions_with_hyphenated_names(monkeypatch):
    runtime = runtime_module()
    def run(argv, env, cancelled, timeout=900):
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=True, timeout=timeout)
    monkeypatch.setattr(runtime, '_run', run)
    expected = {'et-xmlfile': 'unused', 'typing-extensions': 'unused'}
    info = runtime._probe_python(Path(sys.executable), expected, os.environ.copy(),
                                 lambda: False, packages=True)
    assert info is not None and all(info['packages'].values())
    assert info['base_executable'] and info['free_threaded'] is False


def test_failed_dependency_setup_is_retryable_and_never_marked_ready(setup):
    runtime, root, _, commands = setup
    commands.fail_install = True
    with pytest.raises(RuntimeError, match='dependency'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert not (root / 'runtime-ready.txt').exists()
    commands.fail_install = False
    assert runtime.ensure_runtime(root, lambda _: None, lambda: False).exists()
    assert (root / 'runtime-ready.txt').exists()


def test_import_verification_failure_cannot_mark_ready(setup):
    runtime, root, _, commands = setup
    commands.imports_ok = False
    with pytest.raises(RuntimeError, match='dependensi|dependencies'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert not (root / 'runtime-ready.txt').exists()


def test_cancelled_setup_never_starts_installation(setup):
    runtime, root, _, commands = setup
    with pytest.raises(RuntimeError, match='dibatalkan'):
        runtime.ensure_runtime(root, lambda _: None, lambda: True)
    assert commands.calls == []
    assert not (root / 'runtime-ready.txt').exists()


def test_source_payload_is_explicit_and_excludes_outputs_profiles_and_gui():
    runtime = runtime_module()
    assert 'coretax.py' in runtime.WORKER_FILES
    assert 'coretax_l9_pagination.py' in runtime.WORKER_FILES
    assert 'requirements.txt' in runtime.WORKER_FILES
    assert 'locks/runtime.txt' in runtime.WORKER_FILES
    assert 'spt_desktop/run_metadata.py' in runtime.WORKER_FILES
    assert 'spt_desktop/job_maintenance.py' in runtime.WORKER_FILES
    assert not any(any(x in name for x in ['output/', 'profile/', '.venv/', 'tests/', 'app.py'])
                   for name in runtime.WORKER_FILES)


def test_allowlisted_owned_environments_strip_untrusted_startup_hooks(monkeypatch, tmp_path):
    runtime = runtime_module()
    injected = {
        'PYTHONPATH': 'SYNTHETIC_MALICIOUS_MODULE_PATH',
        'PYTHONHOME': 'SYNTHETIC_PYTHONHOME',
        'PYTHONSTARTUP': 'SYNTHETIC_STARTUP_SCRIPT',
        'PYTHONBREAKPOINT': 'malicious.module.breakpoint',
        'PYTHONINSPECT': '1',
        'PYTHONWARNINGS': 'error',
        'PYTHONUSERBASE': 'SYNTHETIC_USERSITE',
        'VIRTUAL_ENV': 'SYNTHETIC_UNOWNED_VENV',
        'NODE_OPTIONS': '--require SYNTHETIC_PRELOAD.js',
        'NODE_PATH': 'SYNTHETIC_UNOWNED_NODE_PATH',
        'NODE_DEBUG': 'pw:api',
        'NODE_TLS_REJECT_UNAUTHORIZED': '0',
        'NODE_USE_SYSTEM_CA': '0',
        'PLAYWRIGHT_BROWSERS_PATH': 'SYNTHETIC_BROWSER_OVERRIDE',
        'PLAYWRIGHT_NODEJS_PATH': 'SYNTHETIC_DRIVER_OVERRIDE',
        'PWDEBUG': 'console',
        'DEBUG': 'pw:api',
        'UV_INDEX_URL': 'https://synthetic.invalid/simple',
        'UV_NO_CONFIG': '0',
        'UV_PYTHON_INSTALL_MIRROR': 'https://synthetic.invalid/downloads',
        'PIP_INDEX_URL': 'https://synthetic.invalid/index',
        'ELECTRON_RUN_AS_NODE': '1',
        'UNREVIEWED_POLICY_VAR': 'SECRET',
    }
    for name, value in injected.items():
        monkeypatch.setenv(name, value)
    for environment in (runtime.worker_environment(),
                        runtime.bootstrap_environment(tmp_path / 'Owned workspace')):
        assert set(injected).isdisjoint(environment.keys() - {
            'PYTHONBREAKPOINT', 'UV_NO_CONFIG'})
        assert environment['PYTHONBREAKPOINT'] == '0'
        assert environment['PYTHONNOUSERSITE'] == '1'
        assert environment['PYTHONUTF8'] == '1'
        assert environment['PYTHONIOENCODING'] == 'utf-8'
        assert environment.get('UV_NO_CONFIG', '1') == '1'
    assert 'UV_NO_CONFIG' not in runtime.worker_environment()
    assert 'PYTHONSTARTUP' not in runtime.worker_environment()
    assert all(os.environ.get(name) == value for name, value in injected.items())


def test_allowlist_preserves_windows_shell_network_proxy_and_custom_trust(
        monkeypatch, tmp_path):
    runtime = runtime_module()
    supported = {
        'SystemRoot': r'C:\\SYNTHETIC_WINDOWS',
        'WINDIR': r'C:\\SYNTHETIC_WINDOWS',
        'PATH': r'C:\\SYNTHETIC_WINDOWS\\System32;C:\\SYNTHETIC_PROGRAM',
        'PATHEXT': '.COM;.EXE;.BAT',
        'ComSpec': r'C:\\SYNTHETIC_WINDOWS\\System32\\cmd.exe',
        'USERPROFILE': r'C:\\Users\\SYNTHETIC USER',
        'LOCALAPPDATA': r'C:\\Users\\SYNTHETIC USER\\AppData\\Local',
        'APPDATA': r'C:\\Users\\SYNTHETIC USER\\AppData\\Roaming',
        'TEMP': r'C:\\Users\\SYNTHETIC USER\\AppData\\Local\\Temp',
        'TMP': r'C:\\Users\\SYNTHETIC USER\\AppData\\Local\\Temp',
        'HTTPS_PROXY': 'http://127.0.0.1:1080',
        'HTTP_PROXY': 'http://proxy.invalid:8080',
        'ALL_PROXY': 'socks5://127.0.0.1:1080',
        'NO_PROXY': 'localhost,127.0.0.1,.internal.invalid',
        'SSL_CERT_FILE': str(tmp_path / 'synthetic CA.pem'),
        'SSL_CERT_DIR': str(tmp_path / 'synthetic certificates'),
        'REQUESTS_CA_BUNDLE': str(tmp_path / 'synthetic requests CA.pem'),
        'CURL_CA_BUNDLE': str(tmp_path / 'synthetic CURL CA.pem'),
        'NODE_EXTRA_CA_CERTS': str(tmp_path / 'synthetic node CA.pem'),
    }
    for name, value in supported.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv('UV_NATIVE_TLS', 'true')
    monkeypatch.setenv('UV_SYSTEM_CERTS', 'true')
    for make in (runtime.worker_environment, lambda: runtime.bootstrap_environment(tmp_path)):
        actual = make()
        for name, value in supported.items():
            matching = [v for key, v in actual.items() if key.upper() == name.upper()]
            assert matching == [value], name
        assert not {'NODE_OPTIONS', 'PWDEBUG', 'PYTHONPATH'} & actual.keys()
    worker = runtime.worker_environment()
    bootstrap = runtime.bootstrap_environment(tmp_path)
    assert 'UV_NATIVE_TLS' not in worker and 'UV_SYSTEM_CERTS' not in worker
    assert bootstrap['UV_NATIVE_TLS'] == 'true' and bootstrap['UV_SYSTEM_CERTS'] == 'true'
    assert bootstrap['UV_NO_CONFIG'] == '1'
    assert bootstrap['UV_CACHE_DIR'] == str(tmp_path / 'cache')
    assert bootstrap['UV_PYTHON_INSTALL_DIR'] == str(tmp_path / 'python')
    assert all(os.environ.get(name) == value for name, value in supported.items())


@pytest.mark.parametrize('name', [
    'NODE_OPTIONS', 'NODE_PATH', 'PLAYWRIGHT_BROWSERS_PATH', 'PYTHONPATH',
    'PYTHONINSPECT', 'PYTHONBREAKPOINT', 'UV_INDEX_URL',
])
def test_owned_environment_policy_is_case_insensitive(monkeypatch, name):
    runtime = runtime_module()
    monkeypatch.setenv(name.lower(), 'SYNTHETIC_UNTRUSTED')
    environment = runtime.worker_environment()
    assert not any(key.upper() == name for key in environment
                   if key.upper() != 'PYTHONBREAKPOINT')
    if name == 'PYTHONBREAKPOINT':
        assert environment['PYTHONBREAKPOINT'] == '0'


def test_lowercase_proxy_spelling_is_forwarded_without_interpreter_overrides(
        monkeypatch):
    runtime = runtime_module()
    monkeypatch.setenv('https_proxy', 'socks5://127.0.0.1:1080')
    monkeypatch.setenv('no_proxy', 'localhost,127.0.0.1')
    monkeypatch.setenv('node_options', '--require BAD.js')
    worker = runtime.worker_environment()
    bootstrap = runtime.bootstrap_environment(Path('SYNTHETIC_ROOT'))
    for environment in (worker, bootstrap):
        assert any(k.upper() == 'HTTPS_PROXY' and v == 'socks5://127.0.0.1:1080'
                   for k, v in environment.items())
        assert any(k.upper() == 'NO_PROXY' and v == 'localhost,127.0.0.1'
                   for k, v in environment.items())
        assert not any(k.upper() == 'NODE_OPTIONS' for k in environment)


@pytest.mark.parametrize('value,enabled', [
    ('1', True),
    ('0', False),
    ('true', False),
    (' 1', False),
    ('SYNTHETIC_UNTRUSTED', False),
])
def test_dom_rpc_probe_is_forwarded_only_as_fixed_worker_diagnostic_value(
        monkeypatch, tmp_path, value, enabled):
    runtime = runtime_module()
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', value)
    worker = runtime.worker_environment()
    bootstrap = runtime.bootstrap_environment(tmp_path)
    assert worker.get('SPT_DIAG_DOM_RPC_PROBE') == ('1' if enabled else None)
    assert 'SPT_DIAG_DOM_RPC_PROBE' not in bootstrap
    assert 'SPT_DIAG_DOM_RPC_PROBE' not in runtime._OS_ENV_ALLOWLIST


def test_dom_rpc_probe_is_not_forwarded_by_default(monkeypatch):
    runtime = runtime_module()
    monkeypatch.delenv('SPT_DIAG_DOM_RPC_PROBE', raising=False)
    assert 'SPT_DIAG_DOM_RPC_PROBE' not in runtime.worker_environment()


@pytest.mark.parametrize('value,forward', [('1', True), ('0', False), ('true', False),
                                           (' 1', False), ('', False)])
def test_l3b_attachment_pilot_is_forwarded_only_as_fixed_worker_value(
        monkeypatch, tmp_path, value, forward):
    runtime = runtime_module()
    monkeypatch.setenv('SPT_L3B_ATTACHMENT_PILOT', value)
    worker = runtime.worker_environment()
    bootstrap = runtime.bootstrap_environment(tmp_path)
    assert worker.get('SPT_L3B_ATTACHMENT_PILOT') == ('1' if forward else None)
    assert 'SPT_L3B_ATTACHMENT_PILOT' not in bootstrap
    assert 'SPT_L3B_ATTACHMENT_PILOT' not in runtime._OS_ENV_ALLOWLIST


def test_l3b_attachment_pilot_is_not_forwarded_by_default(monkeypatch):
    runtime = runtime_module()
    monkeypatch.delenv('SPT_L3B_ATTACHMENT_PILOT', raising=False)
    assert 'SPT_L3B_ATTACHMENT_PILOT' not in runtime.worker_environment()


@pytest.mark.parametrize('value,forward', [('1', True), ('0', False), ('true', False),
                                            (' 1', False), ('', False)])
def test_host_cpu_sampling_only_passes_explicit_worker_flag(
        monkeypatch, tmp_path, value, forward):
    runtime = runtime_module()
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', value)
    assert runtime.worker_environment().get('SPT_DIAG_HOST_CPU') == (
        '1' if forward else None)
    assert 'SPT_DIAG_HOST_CPU' not in runtime.bootstrap_environment(tmp_path)
    assert 'SPT_DIAG_HOST_CPU' not in runtime._OS_ENV_ALLOWLIST


@pytest.mark.parametrize('value', [None, '0', 'true', '1'])
def test_kkp_combined_rpc_exact_worker_override(monkeypatch, tmp_path, value):
    from spt_desktop.runtime import worker_environment, bootstrap_environment

    if value is None:
        monkeypatch.delenv('SPT_KKP_COMBINED_READ_RPC', raising=False)
    else:
        monkeypatch.setenv('SPT_KKP_COMBINED_READ_RPC', value)
    assert worker_environment().get('SPT_KKP_COMBINED_READ_RPC') == (value if value in ('0', '1') else None)
    assert 'SPT_KKP_COMBINED_READ_RPC' not in bootstrap_environment(tmp_path)


@pytest.mark.parametrize('value', [None, '0', 'true', '1'])
def test_kkp_combined_write_exact_worker_override(monkeypatch, tmp_path, value):
    from spt_desktop.runtime import worker_environment, bootstrap_environment

    if value is None:
        monkeypatch.delenv('SPT_KKP_COMBINED_WRITE_RPC', raising=False)
    else:
        monkeypatch.setenv('SPT_KKP_COMBINED_WRITE_RPC', value)
    assert worker_environment().get('SPT_KKP_COMBINED_WRITE_RPC') == (value if value in ('0', '1') else None)
    assert 'SPT_KKP_COMBINED_WRITE_RPC' not in bootstrap_environment(tmp_path)


@pytest.mark.parametrize('value', ['0', '1', 'true', ''])
def test_kkp_runtime_probe_only_passes_explicit_worker_flag(tmp_path, monkeypatch, value):
    runtime = runtime_module()
    monkeypatch.setenv('SPT_DIAG_KKP_RUNTIME', value)
    assert runtime.worker_environment().get('SPT_DIAG_KKP_RUNTIME') == ('1' if value == '1' else None)
    assert 'SPT_DIAG_KKP_RUNTIME' not in runtime.bootstrap_environment(tmp_path)
    assert 'SPT_DIAG_KKP_RUNTIME' not in runtime._OS_ENV_ALLOWLIST


def test_runtime_resource_diagnostic_allowlist_matches_packaged_files():
    runtime = runtime_module()
    diagnostics = runtime.diagnostics
    assert diagnostics.ENUMS['runtime_resource'] == frozenset(
        (*runtime.WORKER_FILES, 'build-info.json', 'tools/uv.exe', 'runtime-ready.txt'))
    assert diagnostics._safe_fields({
        'runtime_resource': 'spt_desktop/faktur.py',
        'runtime_resource_stage': 'destination_read',
        'runtime_resource_outcome': 'retry',
        'runtime_resource_attempt': 2,
    }) == {
        'runtime_resource': 'spt_desktop/faktur.py',
        'runtime_resource_stage': 'destination_read',
        'runtime_resource_outcome': 'retry',
        'runtime_resource_attempt': 2,
    }
    assert diagnostics._safe_fields({
        'runtime_resource': 'C:/private/1234567890123456.xlsx',
        'runtime_resource_stage': 'arbitrary private path',
        'runtime_resource_attempt': 6,
    }) == {}


@pytest.mark.parametrize('stage', ['source_check', 'source_read', 'destination_check', 'destination_read'])
def test_resource_transient_permission_error_retries_exact_stage(setup, monkeypatch, stage):
    runtime, root, source, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    commands.calls.clear()
    name = 'spt_desktop/faktur.py'
    target = (source if stage.startswith('source') else root / 'app') / name
    method = 'stat' if stage.endswith('check') else 'read_bytes'
    original = getattr(Path, method)
    calls = []
    events = []
    waits = []

    def temporarily_locked(path, *args, **kwargs):
        if path == target:
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError(13, 'private path must not be logged')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, method, temporarily_locked)
    monkeypatch.setattr(runtime.time, 'sleep', waits.append)
    monkeypatch.setattr(runtime.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert len(calls) >= 2
    assert waits == [0.05]
    failures = [fields for event, fields in events if event == 'runtime.resource_access']
    assert len(failures) == 1
    assert failures[0]['runtime_resource'] == name
    assert failures[0]['runtime_resource_stage'] == stage
    assert failures[0]['runtime_resource_outcome'] == 'retry'
    assert failures[0]['runtime_resource_attempt'] == 1
    assert not any(call[1:3] == ['pip', 'sync'] for call in commands.calls)


@pytest.mark.parametrize('permanent', [False, True])
def test_resource_atomic_replace_handles_transient_or_permanent_lock(setup, monkeypatch, permanent):
    runtime, root, source, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    commands.calls.clear()
    name = 'spt_desktop/faktur.py'
    destination = root / 'app' / name
    previous = destination.read_bytes()
    fingerprint = (root / 'runtime-ready.txt').read_bytes()
    replacement = b'# changed trusted resource\n'
    (source / name).write_bytes(replacement)
    replace = os.replace
    attempts = []
    waits = []
    events = []

    def locked_replace(temporary, target):
        if target == destination:
            attempts.append(temporary)
            assert destination.read_bytes() == previous
            assert temporary.parent == destination.parent
            assert temporary.read_bytes() == replacement
            if permanent or len(attempts) == 1:
                raise PermissionError(13, 'synthetic resource sharing conflict')
        return replace(temporary, target)

    monkeypatch.setattr(runtime.os, 'replace', locked_replace)
    monkeypatch.setattr(runtime.time, 'sleep', waits.append)
    monkeypatch.setattr(runtime.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    if permanent:
        with pytest.raises(PermissionError):
            runtime.ensure_runtime(root, lambda _: None, lambda: False)
        assert len(attempts) == 5
        assert waits == [0.05, 0.10, 0.20, 0.40]
        assert destination.read_bytes() == previous
        assert (root / 'runtime-ready.txt').read_bytes() == fingerprint
        assert commands.calls == []
    else:
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
        assert len(attempts) == 2
        assert waits == [0.05]
        assert destination.read_bytes() == replacement
        assert (root / 'runtime-ready.txt').read_bytes() != fingerprint
    assert all(not temporary.exists() for temporary in attempts)
    failures = [fields for event, fields in events if event == 'runtime.resource_access']
    assert all(fields['runtime_resource'] == name and
               fields['runtime_resource_stage'] == 'destination_write' for fields in failures)
    assert [fields['runtime_resource_attempt'] for fields in failures] == list(range(1, len(failures) + 1))
    assert failures[-1]['runtime_resource_outcome'] == ('failed' if permanent else 'retry')
    assert failures[-1]['level'] == ('ERROR' if permanent else 'WARNING')


def test_resource_retry_honors_cancellation_and_non_permission_failure(setup, monkeypatch):
    runtime, root, source, commands = setup
    name = 'spt_desktop/faktur.py'
    stopped = []
    waits = []

    def denied():
        raise PermissionError(13, 'synthetic')

    def stop(delay):
        waits.append(delay)
        stopped.append(True)

    monkeypatch.setattr(runtime.time, 'sleep', stop)
    with pytest.raises(runtime.SetupCancelled):
        runtime._resource_access(name, 'source_read', denied, lambda: bool(stopped))
    assert waits == [0.05]
    assert commands.calls == []

    def disk_failure():
        raise OSError(28, 'synthetic disk full')

    with pytest.raises(OSError, match='disk full'):
        runtime._resource_access(name, 'destination_write', disk_failure, lambda: False)
    assert waits == [0.05]


def test_runtime_build_identity_read_permission_is_retried(setup, monkeypatch):
    runtime, root, source, commands = setup
    identity = {'schema': 1, 'commit': 'a' * 40, 'run_id': '123', 'run_attempt': 1}
    target = source / 'build-info.json'
    target.write_text(json.dumps(identity), encoding='utf-8')
    original = Path.open
    attempts = []
    waits = []

    def locked(path, *args, **kwargs):
        if path == target:
            attempts.append(path)
            if len(attempts) == 1:
                raise PermissionError(13, 'synthetic')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', locked)
    monkeypatch.setattr(runtime.time, 'sleep', waits.append)
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert len(attempts) == 2
    assert waits == [0.05]
    assert json.loads((root / 'app' / 'build-info.json').read_text()) == identity


@pytest.mark.parametrize('strict_io', [False, True])
def test_build_identity_malformed_json_is_rejected_even_in_strict_mode(tmp_path, strict_io):
    from spt_desktop.build_info import read_build_info

    (tmp_path / 'build-info.json').write_text('{malformed', encoding='utf-8')
    assert read_build_info(tmp_path, strict_io=strict_io) is None


def test_build_identity_oversize_and_changed_file_are_refused(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from spt_desktop.build_info import read_build_info

    target = tmp_path / 'build-info.json'
    target.write_bytes(b'x' * 4097)
    assert read_build_info(tmp_path, strict_io=True) is None
    target.write_text(json.dumps({
        'schema': 1, 'commit': 'a' * 40, 'run_id': '123', 'run_attempt': 1,
    }), encoding='utf-8')

    def changed_identity(_fd):
        before = target.lstat()
        return SimpleNamespace(st_dev=before.st_dev, st_ino=before.st_ino,
                               st_size=before.st_size + 1)

    with monkeypatch.context() as patch:
        patch.setattr(os, 'fstat', changed_identity)
        assert read_build_info(tmp_path, strict_io=True) is None


@pytest.mark.parametrize('strict_io', [False, True])
def test_build_identity_permission_policy(tmp_path, monkeypatch, strict_io):
    from spt_desktop.build_info import read_build_info

    target = tmp_path / 'build-info.json'
    original = Path.lstat

    def denied(path, *args, **kwargs):
        if path == target:
            raise PermissionError(13, 'synthetic inaccessible identity')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'lstat', denied)
    if strict_io:
        with pytest.raises(PermissionError):
            read_build_info(tmp_path, strict_io=True)
    else:
        assert read_build_info(tmp_path) is None


def test_runtime_refuses_invalid_build_identity_before_starting_worker(setup):
    runtime, root, source, commands = setup
    (source / 'build-info.json').write_text('{malformed', encoding='utf-8')
    with pytest.raises(RuntimeError, match='Metadata build aplikasi tidak valid'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert commands.calls == []
    assert not (root / 'runtime-ready.txt').exists()
    assert not (root / 'app' / 'build-info.json').exists()


def test_atomic_resource_cleanup_error_preserves_original_failure(tmp_path, monkeypatch):
    runtime = runtime_module()
    name = 'spt_desktop/faktur.py'
    destination = tmp_path / 'faktur.py'
    destination.write_bytes(b'old')
    replacement_error = PermissionError(13, 'synthetic replace failure')
    temporary_files = []
    events = []
    original_unlink = Path.unlink

    def denied_replace(temporary, target):
        assert target == destination
        temporary_files.append(temporary)
        raise replacement_error

    def denied_cleanup(path, *args, **kwargs):
        if path in temporary_files:
            raise PermissionError(13, 'synthetic cleanup failure')
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(runtime.os, 'replace', denied_replace)
        patch.setattr(Path, 'unlink', denied_cleanup)
        patch.setattr(runtime.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
        with pytest.raises(PermissionError) as caught:
            runtime._atomic_resource_write(destination, b'new', name, lambda: False)
        assert caught.value is replacement_error
    assert destination.read_bytes() == b'old'
    assert len(temporary_files) == 1
    assert temporary_files[0].read_bytes() == b'new'
    temporary_files[0].unlink()
    assert len(events) == 1
    event, fields = events[0]
    assert event == 'runtime.resource_access'
    assert fields['runtime_resource'] == name
    assert fields['runtime_resource_stage'] == 'temporary_cleanup'
    assert fields['runtime_resource_outcome'] == 'failed'
    assert 'runtime_resource_attempt' not in fields


def test_atomic_resource_cancel_before_replace_keeps_existing_file(tmp_path):
    runtime = runtime_module()
    destination = tmp_path / 'faktur.py'
    destination.write_bytes(b'old')
    with pytest.raises(runtime.SetupCancelled):
        runtime._atomic_resource_write(destination, b'new', 'spt_desktop/faktur.py', lambda: True)
    assert destination.read_bytes() == b'old'
    assert list(tmp_path.iterdir()) == [destination]


def test_runtime_missing_allowlisted_resource_cannot_start_worker(setup):
    runtime, root, source, commands = setup
    (source / 'spt_desktop/faktur.py').unlink()
    with pytest.raises(RuntimeError, match='Resource aplikasi tidak lengkap: spt_desktop/faktur.py'):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert commands.calls == []
    assert not (root / 'runtime-ready.txt').exists()


@pytest.mark.parametrize('requirements, message', [
    ('playwright>=1\n', 'Requirements worker harus'),
    ('# empty\n', 'Requirements worker kosong'),
    ('playwright==0.0.1\n', 'Lock worker tidak sesuai requirements'),
])
def test_runtime_invalid_direct_pins_fail_closed(setup, requirements, message):
    runtime, root, source, commands = setup
    (source / 'requirements.txt').write_text(requirements, encoding='utf-8')
    with pytest.raises(RuntimeError, match=message):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert commands.calls == []
    assert not (root / 'runtime-ready.txt').exists()


def test_resource_check_non_directory_component_is_absent(tmp_path):
    runtime = runtime_module()
    component = tmp_path / 'file'
    component.touch()
    assert not runtime._resource_is_file(component / 'child')


def test_atomic_resource_cleanup_retries_only_owned_temporary(tmp_path, monkeypatch):
    runtime = runtime_module()
    destination = tmp_path / 'faktur.py'
    destination.write_bytes(b'old')
    unrelated = tmp_path / '.resource-other.tmp'
    unrelated.write_bytes(b'other process')
    original_unlink = Path.unlink
    temporary_files = []
    cleanup_calls = []
    waits = []
    replacement_error = PermissionError(13, 'synthetic replace failure')

    def denied_replace(temporary, target):
        assert target == destination
        temporary_files.append(temporary)
        raise replacement_error

    def temporarily_locked(path, *args, **kwargs):
        if path in temporary_files:
            cleanup_calls.append(path)
            if len(cleanup_calls) == 1:
                raise PermissionError(13, 'synthetic cleanup sharing conflict')
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(runtime.os, 'replace', denied_replace)
        patch.setattr(Path, 'unlink', temporarily_locked)
        patch.setattr(runtime.time, 'sleep', waits.append)
        with pytest.raises(PermissionError) as caught:
            runtime._atomic_resource_write(destination, b'new', 'spt_desktop/faktur.py', lambda: False)
        assert caught.value is replacement_error
    assert cleanup_calls == temporary_files * 2
    assert waits == [0.05]
    assert not temporary_files[0].exists()
    assert unrelated.read_bytes() == b'other process'
    assert destination.read_bytes() == b'old'


@pytest.mark.parametrize('stage', ['destination_check', 'destination_read', 'destination_remove', 'destination_write'])
def test_runtime_ready_marker_has_bounded_resource_access(setup, monkeypatch, stage):
    runtime, root, source, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    ready = root / 'runtime-ready.txt'
    if stage in ('destination_remove', 'destination_write'):
        ready.write_text('old-fingerprint', encoding='ascii')
    real = {'destination_check': Path.stat, 'destination_read': Path.read_text,
            'destination_remove': Path.unlink, 'destination_write': os.replace}[stage]
    attempts = []
    waits = []
    events = []

    def locked(*args, **kwargs):
        target = args[1] if stage == 'destination_write' else args[0]
        if target == ready:
            attempts.append(target)
            if len(attempts) == 1:
                raise PermissionError(13, 'synthetic marker sharing conflict')
        return real(*args, **kwargs)

    if stage == 'destination_write':
        monkeypatch.setattr(runtime.os, 'replace', locked)
    else:
        monkeypatch.setattr(Path, {'destination_check': 'stat', 'destination_read': 'read_text',
                                  'destination_remove': 'unlink'}[stage], locked)
    monkeypatch.setattr(runtime.time, 'sleep', waits.append)
    monkeypatch.setattr(runtime.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert len(attempts) >= 2
    assert waits == [0.05]
    failures = [fields for event, fields in events if event == 'runtime.resource_access']
    assert len(failures) == 1
    assert failures[0]['runtime_resource'] == 'runtime-ready.txt'
    assert failures[0]['runtime_resource_stage'] == stage
    assert failures[0]['runtime_resource_attempt'] == 1


def test_ready_marker_permanent_access_failure_does_not_authorize_reuse(setup, monkeypatch):
    runtime, root, source, commands = setup
    runtime.ensure_runtime(root, lambda _: None, lambda: False)
    ready = root / 'runtime-ready.txt'
    fingerprint = ready.read_bytes()
    original = Path.read_text
    waits = []

    def denied(path, *args, **kwargs):
        if path == ready:
            raise PermissionError(13, 'synthetic marker denial')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', denied)
    monkeypatch.setattr(runtime.time, 'sleep', waits.append)
    commands.calls.clear()
    with pytest.raises(PermissionError):
        runtime.ensure_runtime(root, lambda _: None, lambda: False)
    assert waits == [0.05, 0.10, 0.20, 0.40]
    assert ready.read_bytes() == fingerprint
    assert not any(call[1:3] == ['pip', 'sync'] for call in commands.calls)


def test_isolated_worker_can_import_l9_pagination(tmp_path):
    import shutil

    runtime = runtime_module()
    app = tmp_path / 'app'
    for name in runtime.WORKER_FILES:
        dest = app / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(runtime.resource_root() / name, dest)
    # Run from the explicit resource payload, not the development checkout.
    probe = (
        'import sys; from pathlib import Path; '
        'sys.path.insert(0, str(Path.cwd())); '
        'import coretax_l9_pagination as l9; '
        'assert Path(l9.__file__).resolve() == Path.cwd() / "coretax_l9_pagination.py"; '
        'from coretax_l9_pagination import valid_query, page_shape, plan'
    )
    result = subprocess.run([sys.executable, '-I', '-c', probe], cwd=app,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr

def test_offline_bundle_mirror_and_wheels_drive_offline_bootstrap(setup, monkeypatch):
    runtime, root, source, commands = setup
    monkeypatch.setattr(runtime, 'bundle_root', lambda: source)
    archive = 'cpython-3.14.8+20261013-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
    (source / 'python-mirror' / '20261013').mkdir(parents=True)
    (source / 'python-mirror' / '20261013' / archive).write_bytes(b'synthetic archive')
    (source / 'wheels').mkdir()
    (source / 'wheels' / 'openpyxl-3.1.5-py2.py3-none-any.whl').write_bytes(b'synthetic wheel')
    observed = []

    def capture(argv, env, cancelled, timeout=900):
        observed.append((list(argv), dict(env)))
        return commands.run(argv, env, cancelled, timeout)

    monkeypatch.setattr(runtime, '_run', capture)
    runtime.ensure_runtime(root, lambda _: None, lambda: False)

    installs = [argv for argv, _ in observed if argv[1:3] == ['python', 'install']]
    assert installs and all(
        env.get('UV_PYTHON_INSTALL_MIRROR') == 'file:///' + (source / 'python-mirror').resolve().as_posix()
        for _, env in observed)
    syncs = [argv for argv, _ in observed if argv[1:3] == ['pip', 'sync']]
    assert len(syncs) == 1
    assert '--no-index' in syncs[0] and '--find-links' in syncs[0]
    assert str((source / 'wheels').resolve()) in syncs[0]
    assert '--require-hashes' in syncs[0], 'Offline wheels are still hash-verified against the lock.'


def test_absent_offline_bundle_keeps_network_bootstrap(setup, monkeypatch):
    runtime, root, _, commands = setup
    empty = root.parent / 'empty-bundle'
    empty.mkdir()
    monkeypatch.setattr(runtime, 'bundle_root', lambda: empty)
    observed = []

    def capture(argv, env, cancelled, timeout=900):
        observed.append((list(argv), dict(env)))
        return commands.run(argv, env, cancelled, timeout)

    monkeypatch.setattr(runtime, '_run', capture)
    runtime.ensure_runtime(root, lambda _: None, lambda: False)

    assert observed
    assert all('UV_PYTHON_INSTALL_MIRROR' not in env for _, env in observed)
    assert all('--no-index' not in argv for argv, _ in observed)


def test_frozen_bundle_root_is_next_to_the_executable(monkeypatch, tmp_path):
    runtime = runtime_module()
    exe = tmp_path / 'ship' / 'SPTDownloader.exe'
    exe.parent.mkdir(parents=True)
    exe.touch()
    monkeypatch.setattr(runtime.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(runtime.sys, 'executable', str(exe))
    assert runtime.bundle_root() == exe.parent
    monkeypatch.setattr(runtime.sys, 'frozen', False, raising=False)
    assert runtime.bundle_root() == runtime.resource_root()
