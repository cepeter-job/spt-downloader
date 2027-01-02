"""Exercise startup ownership repair using only disposable synthetic caches."""
from contextlib import contextmanager, nullcontext
import ctypes
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from spt_desktop import runtime_ownership as ownership
from spt_desktop.runtime import WORKER_FILES


def test_cache_scope_is_exact_and_excludes_private_trees(tmp_path):
    entries = dict(ownership._cache_entries(tmp_path, WORKER_FILES))
    assert entries[tmp_path]
    for relative in WORKER_FILES:
        path = tmp_path / 'app' / relative
        assert entries[path] is False
        if path.suffix == '.py':
            for optimization in ('', '1', '2'):
                cached = Path(importlib.util.cache_from_source(str(path), optimization=optimization))
                assert entries[cached] is False
                assert entries[cached.parent]
    for name in ('runtime-ready.txt', 'runtime-ready.tmp', 'tools/uv.exe', 'app/build-info.json'):
        assert entries[tmp_path / name] is False
    assert all(path == tmp_path or path.is_relative_to(tmp_path) for path in entries)
    assert not any(path.relative_to(tmp_path).parts[:1] in (
        ('jobs',), ('profile',), ('migration-backups',), ('logs',), ('runtime',), ('python',), ('cache',))
        for path in entries)
    assert tmp_path / 'app' / 'unlisted.py' not in entries


def test_cache_scope_ignores_external_bytecode_prefix(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'pycache_prefix', str(tmp_path / 'unrelated'))
    root = tmp_path / 'workspace'
    entries = dict(ownership._cache_entries(root, ('coretax.py',)))
    assert root / 'app' / '__pycache__' / f'coretax.{sys.implementation.cache_tag}.pyc' in entries
    assert all(path.is_relative_to(root) for path in entries)
    with pytest.raises(PermissionError):
        list(ownership._cache_entries(root, ('../private.py',)))


class _FakeSecurity:
    def __init__(self, root, *, root_kind='user', denied=None):
        self.root = root
        self.root_kind = root_kind
        self.denied = denied
        self.visits = []

    @contextmanager
    def token(self, access):
        assert access == 8
        yield 'token'

    def token_info(self, token, kind):
        assert (token, kind) == ('token', 1)
        return 'user'

    @contextmanager
    def open_cache(self, path, *, directory):
        assert (path, directory) == (self.root, True)
        yield 'root'

    def owner_kind(self, handle, user):
        assert (handle, user) == ('root', 'user')
        return self.root_kind

    def normalize_entry(self, path, user, *, directory):
        assert user == 'user'
        self.visits.append((path, directory))
        if path == self.denied:
            raise PermissionError('synthetic denied')
        return path.name == 'runtime-ready.txt'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows cache ownership policy')
def test_startup_normalizes_existing_known_cache_only(tmp_path, monkeypatch):
    root = tmp_path / 'workspace'
    root.mkdir()
    app = root / 'app'
    app.mkdir()
    packaged = app / 'coretax.py'
    packaged.touch()
    marker = root / 'runtime-ready.txt'
    marker.touch()
    (app / 'unlisted.py').touch()
    (root / 'jobs').mkdir()
    fake = _FakeSecurity(root)
    monkeypatch.setattr(ownership, '_Security', lambda: fake)
    assert ownership.normalize_cache_ownership(root, ('coretax.py',)) == 1
    assert set(fake.visits) == {(app, True), (packaged, False), (marker, False)}
    assert ownership.normalize_cache_ownership(root / 'absent', ('coretax.py',)) == 0


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows cache ownership policy')
@pytest.mark.parametrize('problem', ['root-owner', 'admin-root', 'directory-instead-of-marker', 'denied'])
def test_startup_refuses_unsafe_or_inaccessible_cache(tmp_path, monkeypatch, problem):
    root = tmp_path / 'workspace'
    root.mkdir()
    marker = root / 'runtime-ready.txt'
    if problem == 'directory-instead-of-marker':
        marker.mkdir()
    else:
        marker.touch()
    fake = _FakeSecurity(root, root_kind={'root-owner': 'other', 'admin-root': 'administrators'}.get(problem, 'user'),
                         denied=marker if problem == 'denied' else None)
    monkeypatch.setattr(ownership, '_Security', lambda: fake)
    error_type = ownership.CacheDirectoryOwnerError if problem in ('root-owner', 'admin-root') else PermissionError
    with pytest.raises(error_type):
        ownership.normalize_cache_ownership(root, ())
    if problem != 'denied':
        assert fake.visits == []


@pytest.mark.skipif(sys.platform != 'win32', reason='Native Windows token and file security')
def test_native_default_owner_and_mixed_cache(tmp_path):
    security = ownership._Security()
    with security.token(8 | 0x80) as token:
        user = security.token_info(token, 1)
        original = security.token_info(token, 4)
        legacy_admin = bool(security.advapi.IsWellKnownSid(security.sid(original), 26))
        try:
            assert ownership.normalize_process_owner() == (
                not bool(security.advapi.EqualSid(security.sid(user), security.sid(original))))
            assert ownership.normalize_process_owner() is False
            root = tmp_path / 'workspace'
            root.mkdir()
            app = root / 'app'
            app.mkdir()
            marker = root / 'runtime-ready.txt'
            module = app / 'coretax.py'
            private = root / 'private.txt'
            child = root / 'child.txt'
            if legacy_admin:
                pointer = ctypes.c_void_p(security.sid(original))
                assert security.advapi.SetTokenInformation(token, 4, ctypes.byref(pointer),
                                                           ctypes.sizeof(pointer))
            marker.write_bytes(b'synthetic fingerprint')
            module.write_bytes(b'synthetic resource')
            private.write_bytes(b'untouched')
            assert ownership.normalize_process_owner() == legacy_admin

            def dacl(path):
                acl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
                with security.open_cache(path, directory=False) as handle:
                    result = security.advapi.GetSecurityInfo(handle, 1, 4, None, None,
                                                             ctypes.byref(acl), None,
                                                             ctypes.byref(descriptor))
                    try:
                        assert result == 0 and acl.value
                        size = int.from_bytes(ctypes.string_at(acl.value + 2, 2), 'little')
                        return ctypes.string_at(acl, size)
                    finally:
                        if descriptor.value:
                            security.kernel.LocalFree(descriptor)

            original_acls = [dacl(marker), dacl(module)]
            assert ownership.normalize_cache_ownership(root, ('coretax.py',)) == (2 if legacy_admin else 0)
            assert [dacl(marker), dacl(module)] == original_acls
            with security.open_cache(marker, directory=False) as handle:
                with security.inherited_acl(handle) as (_, inherited):
                    assert inherited == original_acls[0]
            assert ownership.normalize_cache_ownership(root, ('coretax.py',)) == 0
            assert marker.read_bytes() == b'synthetic fingerprint'
            assert module.read_bytes() == b'synthetic resource'
            assert private.read_bytes() == b'untouched'
            with security.open_cache(private, directory=False) as handle:
                assert security.owner_kind(handle, user) == ('administrators' if legacy_admin else 'user')
            subprocess.run([sys.executable, '-c', 'import pathlib,sys; pathlib.Path(sys.argv[1]).touch()',
                            str(child)], check=True, timeout=20)
            with security.open_cache(child, directory=False) as handle:
                assert security.owner_kind(handle, user) == 'user'
            alias = root / 'runtime-ready.tmp'
            os.link(private, alias)
            with pytest.raises(PermissionError, match='Unsafe runtime cache entry'):
                ownership.normalize_cache_ownership(root, ('coretax.py',))
            assert private.read_bytes() == b'untouched'
        finally:
            pointer = ctypes.c_void_p(security.sid(original))
            assert security.advapi.SetTokenInformation(token, 4, ctypes.byref(pointer), ctypes.sizeof(pointer))


@pytest.mark.skipif(sys.platform != 'win32', reason='Native Windows ACL policy')
def test_native_cache_rejects_protected_dacl(tmp_path):
    security = ownership._Security()
    with security.token(8 | 0x80) as token:
        user = security.token_info(token, 1)
        original = security.token_info(token, 4)
        legacy_admin = bool(security.advapi.IsWellKnownSid(security.sid(original), 26))
        try:
            ownership.normalize_process_owner()
            root = tmp_path / 'workspace'
            root.mkdir()
            if legacy_admin:
                pointer = ctypes.c_void_p(security.sid(original))
                assert security.advapi.SetTokenInformation(token, 4, ctypes.byref(pointer),
                                                           ctypes.sizeof(pointer))
            marker = root / 'runtime-ready.txt'
            marker.write_bytes(b'synthetic')
            ownership.normalize_process_owner()
            with security.open_cache(marker, directory=False, write_owner=True) as handle:
                with security.inherited_acl(handle) as (acl, _):
                    result = security.advapi.SetSecurityInfo(handle, 1, 0x80000004,
                                                             None, None, acl, None)
                    assert result == 0
                with pytest.raises(PermissionError, match='Custom runtime cache ACL'):
                    with security.inherited_acl(handle):
                        pytest.fail('Protected DACL must not be returned')
            if legacy_admin:
                with pytest.raises(PermissionError, match='Custom runtime cache ACL'):
                    ownership.normalize_cache_ownership(root, ())
            with security.open_cache(marker, directory=False) as handle:
                assert security.owner_kind(handle, user) == ('administrators' if legacy_admin else 'user')
            assert marker.read_bytes() == b'synthetic'
        finally:
            pointer = ctypes.c_void_p(security.sid(original))
            assert security.advapi.SetTokenInformation(token, 4, ctypes.byref(pointer), ctypes.sizeof(pointer))


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows GUI startup')
def test_startup_normalization_runs_after_lock_and_before_app(monkeypatch, tmp_path):
    import spt_qt

    seen = []

    class Application:
        def exec(self):
            seen.append('loop')
            return 0

    class Controller:
        active = False

    class Window:
        def __init__(self, *args, **kwargs):
            seen.append('app')
            self.controller = Controller()

        def show_fitted(self):
            seen.append('show')

        def close(self):
            seen.append('close')

    @contextmanager
    def lock(path):
        assert path == tmp_path
        seen.append('lock')
        yield
        seen.append('unlock')

    def normalize(path, files):
        assert path == tmp_path
        assert files == WORKER_FILES
        seen.append('normalize')
        return 2

    def session(*args):
        seen.append('session')
        return nullcontext()

    monkeypatch.setattr(spt_qt, 'QApplication', lambda args: Application())
    monkeypatch.setattr(spt_qt, 'apply_theme', lambda application, theme: seen.append(theme))
    monkeypatch.setattr(spt_qt, 'normalize_process_owner', lambda: seen.append('owner'))
    monkeypatch.setattr(spt_qt.diagnostics, 'default_root', lambda: tmp_path)
    monkeypatch.setattr(spt_qt.diagnostics, 'session', session)
    monkeypatch.setattr(spt_qt, 'workspace_root', lambda: tmp_path)
    monkeypatch.setattr(spt_qt, 'InstanceLock', lock)
    monkeypatch.setattr(spt_qt, 'normalize_cache_ownership', normalize)
    monkeypatch.setattr(spt_qt, 'QtWorkspaceApp', Window)
    assert spt_qt.main([]) == 0
    assert seen == ['owner', 'session', 'lock', 'normalize', 'light', 'app', 'show', 'loop', 'close', 'unlock']


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows GUI startup')
@pytest.mark.parametrize('error_type, suffix', [(PermissionError, ''),
    (ownership.CacheDirectoryOwnerError, '.directory'), (ownership.CacheSharingError, '.sharing')])
def test_startup_ownership_failure_does_not_open_app(monkeypatch, tmp_path, error_type, suffix):
    import spt_qt

    messages = []
    events = []

    def denied(*args):
        raise error_type('synthetic denial')

    def refuse_app(*args):
        pytest.fail('App must not start when ownership check fails')

    monkeypatch.setattr(spt_qt, 'normalize_cache_ownership', denied)
    monkeypatch.setattr(spt_qt, 'QtWorkspaceApp', refuse_app)
    monkeypatch.setattr(spt_qt.QMessageBox, 'critical', lambda *args, **kwargs: messages.append(args) or 1)
    monkeypatch.setattr(spt_qt.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    assert spt_qt._run_gui(SimpleNamespace(exec=lambda: pytest.fail('Ownership failure opened the app')), tmp_path) == 1
    assert len(messages) == 1
    assert messages[0][2] == spt_qt.copy_text('bootstrap.dialog.body.runtime.ownership' + suffix)
    assert events[0][0] == 'runtime.cache_ownership'
    assert events[0][1]['status'] == 'ERROR'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows GUI startup')
@pytest.mark.parametrize('fail', [False, True])
def test_default_owner_runs_before_diagnostic_session(monkeypatch, tmp_path, fail):
    import spt_qt

    seen = []

    def owner():
        seen.append('owner')
        if fail:
            raise OSError('synthetic token failure')

    @contextmanager
    def session(*args):
        seen.append('session')
        yield

    class Application:
        def exec(self):
            return 0

    monkeypatch.setattr(spt_qt, 'QApplication', lambda args: Application())
    monkeypatch.setattr(spt_qt, 'apply_theme', lambda application: None)
    monkeypatch.setattr(spt_qt, 'normalize_process_owner', owner)
    monkeypatch.setattr(spt_qt.diagnostics, 'default_root', lambda: None)
    monkeypatch.setattr(spt_qt.diagnostics, 'session', session)
    monkeypatch.setattr(spt_qt, 'workspace_root', lambda: tmp_path)
    monkeypatch.setattr(spt_qt, 'InstanceLock', lambda path: nullcontext())
    monkeypatch.setattr(spt_qt, '_run_gui', lambda application, workspace: seen.append('gui') or 0)
    monkeypatch.setattr(spt_qt.QMessageBox, 'critical', lambda *args, **kwargs: seen.append('error') or 1)
    assert spt_qt.main([]) == int(fail)
    assert seen == (['owner', 'error'] if fail else ['owner', 'session', 'gui'])


@pytest.mark.skipif(sys.platform != 'win32', reason='Native Windows handle boundary')
@pytest.mark.parametrize('codes, attributes, mismatch, expected', [
    ([32, 33, 0], 0, False, None),
    ([32] * 5, 0, False, ownership.CacheSharingError),
    ([5], 0, False, PermissionError),
    ([0], 0x400, False, PermissionError),
    ([0], 0, True, PermissionError),
])
def test_open_cache_sharing_and_handle_identity(tmp_path, monkeypatch, codes, attributes, mismatch, expected):
    security = object.__new__(ownership._Security)
    attempts, waits, closed = [], [], []
    path = tmp_path / 'runtime-ready.txt'

    def create(*args):
        code = codes[len(attempts)]
        attempts.append(code)
        ctypes.set_last_error(code)
        return ctypes.c_void_p(-1).value if code else 7

    def info(handle, pointer):
        pointer._obj.attributes = attributes
        pointer._obj.links = 1
        return True

    def final_path(handle, buffer, size, flags):
        buffer.value = chr(92) * 2 + '?' + chr(92) + str(path)
        if mismatch:
            buffer.value += '.other'
        return len(buffer.value)

    security.kernel = SimpleNamespace(CreateFileW=create, GetFileInformationByHandle=info,
                                      GetFinalPathNameByHandleW=final_path, CloseHandle=closed.append)
    monkeypatch.setattr(ownership.time, 'sleep', waits.append)
    if expected is None:
        with security.open_cache(path, directory=False) as handle:
            assert handle == 7
    else:
        with pytest.raises(expected) as exc:
            with security.open_cache(path, directory=False):
                pytest.fail('Unsafe or unavailable handle must not be yielded')
        if expected is ownership.CacheSharingError:
            assert exc.value.winerror == 32
    assert attempts == codes
    assert waits == list(ownership._SHARING_RETRY_DELAYS[:sum(code in (32, 33) for code in codes)])
    assert closed == ([7] if 0 in codes else [])


@pytest.mark.parametrize('directory, kind, expected', [
    (True, 'administrators', ownership.CacheDirectoryOwnerError),
    (False, 'other', PermissionError),
])
def test_normalize_entry_refuses_without_opening_for_write(tmp_path, directory, kind, expected):
    security = object.__new__(ownership._Security)
    calls = []

    @contextmanager
    def open_cache(path, *, directory, write_owner=False):
        calls.append(write_owner)
        yield 7

    security.open_cache = open_cache
    security.owner_kind = lambda handle, user: kind
    with pytest.raises(expected):
        security.normalize_entry(tmp_path, 'user', directory=directory)
    assert calls == [False]


@pytest.mark.parametrize('data, message', [
    (None, 'Custom runtime cache ACL'),
    (bytes([2, 0, 8, 0, 1, 0, 0, 0]), 'Invalid runtime cache ACE'),
    (bytes([2, 0, 12, 0, 1, 0, 0, 0, 0, 16, 2, 0]), 'Non-inherited runtime cache ACE'),
])
def test_inherited_acl_refuses_null_or_malformed_ace(data, message):
    security = object.__new__(ownership._Security)
    buffer = ctypes.create_string_buffer(data) if data is not None else None
    freed = []

    def get_security(handle, object_type, flags, owner, group, acl, sacl, descriptor):
        acl._obj.value = ctypes.addressof(buffer) if buffer is not None else None
        descriptor._obj.value = 42
        return 0

    def control(descriptor, control, revision):
        control._obj.value = 0
        return True

    security.advapi = SimpleNamespace(GetSecurityInfo=get_security, GetSecurityDescriptorControl=control)
    security.kernel = SimpleNamespace(LocalFree=lambda value: freed.append(value.value))
    with pytest.raises(PermissionError, match=message):
        with security.inherited_acl(7):
            pytest.fail('Unsafe ACL must not be yielded')
    assert freed == [42]
