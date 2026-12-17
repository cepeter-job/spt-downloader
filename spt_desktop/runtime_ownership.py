"""Normalize Windows-owned application cache without granting access or elevating."""
from contextlib import contextmanager
import ctypes
import ctypes.wintypes as w
import os
from pathlib import Path
import stat
import sys
import time


class CacheDirectoryOwnerError(PermissionError):
    """Directory ownership requires separately authorized manual repair."""


class CacheSharingError(OSError):
    """An open still failed after bounded sharing-violation retries."""


_SHARING_RETRY_DELAYS = (0.05, 0.10, 0.20, 0.40)


class _FileInfo(ctypes.Structure):
    _fields_ = [
        ('attributes', w.DWORD), ('creation', w.FILETIME), ('access', w.FILETIME),
        ('write', w.FILETIME), ('volume', w.DWORD), ('size_high', w.DWORD),
        ('size_low', w.DWORD), ('links', w.DWORD), ('index_high', w.DWORD),
        ('index_low', w.DWORD),
    ]


class _Security:
    """Use native handles; preserve inherited ACLs and never enable privileges."""

    def __init__(self):
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.advapi = ctypes.WinDLL('advapi32', use_last_error=True)
        for dll, name, args, result in (
            (self.kernel, 'GetCurrentProcess', [], w.HANDLE),
            (self.kernel, 'CloseHandle', [w.HANDLE], w.BOOL),
            (self.kernel, 'LocalFree', [ctypes.c_void_p], ctypes.c_void_p),
            (self.kernel, 'CreateFileW', [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p,
                                         w.DWORD, w.DWORD, w.HANDLE], w.HANDLE),
            (self.kernel, 'GetFileInformationByHandle', [w.HANDLE, ctypes.POINTER(_FileInfo)], w.BOOL),
            (self.kernel, 'GetFinalPathNameByHandleW', [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD], w.DWORD),
            (self.advapi, 'OpenProcessToken', [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)], w.BOOL),
            (self.advapi, 'GetTokenInformation', [w.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                w.DWORD, ctypes.POINTER(w.DWORD)], w.BOOL),
            (self.advapi, 'SetTokenInformation', [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD], w.BOOL),
            (self.advapi, 'EqualSid', [ctypes.c_void_p, ctypes.c_void_p], w.BOOL),
            (self.advapi, 'IsWellKnownSid', [ctypes.c_void_p, ctypes.c_int], w.BOOL),
            (self.advapi, 'GetSecurityInfo', [w.HANDLE, ctypes.c_int, w.DWORD,
                                            ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                                            ctypes.c_void_p, ctypes.c_void_p,
                                            ctypes.POINTER(ctypes.c_void_p)], w.DWORD),
            (self.advapi, 'SetSecurityInfo', [w.HANDLE, ctypes.c_int, w.DWORD, ctypes.c_void_p,
                                            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p], w.DWORD),
            (self.advapi, 'GetSecurityDescriptorControl', [ctypes.c_void_p, ctypes.POINTER(w.WORD),
                                                           ctypes.POINTER(w.DWORD)], w.BOOL),
        ):
            function = getattr(dll, name)
            function.argtypes = args
            function.restype = result

    @contextmanager
    def token(self, access):
        handle = w.HANDLE()
        if not self.advapi.OpenProcessToken(self.kernel.GetCurrentProcess(), access, ctypes.byref(handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield handle
        finally:
            self.kernel.CloseHandle(handle)

    def token_info(self, token, kind):
        size = w.DWORD()
        if (self.advapi.GetTokenInformation(token, kind, None, 0, ctypes.byref(size))
                or ctypes.get_last_error() != 122 or not 0 < size.value <= 65536):
            raise OSError('Unexpected Windows token information size')
        buffer = ctypes.create_string_buffer(size.value)
        if not self.advapi.GetTokenInformation(token, kind, buffer, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer

    @staticmethod
    def sid(buffer):
        # TOKEN_USER and TOKEN_OWNER both start with a PSID.
        return ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]

    def normalize_default_owner(self):
        with self.token(0x0008 | 0x0080) as token:  # QUERY | ADJUST_DEFAULT
            user = self.token_info(token, 1)
            owner = self.token_info(token, 4)
            if self.advapi.EqualSid(self.sid(user), self.sid(owner)):
                return False
            # TOKEN_OWNER: a single pointer into the live TOKEN_USER buffer.
            pointer = ctypes.c_void_p(self.sid(user))
            if not self.advapi.SetTokenInformation(token, 4, ctypes.byref(pointer), ctypes.sizeof(pointer)):
                raise ctypes.WinError(ctypes.get_last_error())
            verified = self.token_info(token, 4)
            if not self.advapi.EqualSid(self.sid(user), self.sid(verified)):
                raise OSError('Windows default owner did not change to token user')
            return True

    @contextmanager
    def open_cache(self, path, *, directory, write_owner=False):
        # Do not follow a final reparse point. The normalized handle path also
        # has to match the expected path, and files must have exactly one link.
        access = 0x00020000 | 0x80  # READ_CONTROL | FILE_READ_ATTRIBUTES
        if write_owner:
            access |= 0x00080000 | 0x00040000  # WRITE_OWNER | WRITE_DAC; never enable a privilege
        for delay in (*_SHARING_RETRY_DELAYS, None):
            handle = self.kernel.CreateFileW(str(path), access, 3, None, 3, 0x02200000, None)
            if handle != ctypes.c_void_p(-1).value:
                break
            code = ctypes.get_last_error()
            if code not in (32, 33):
                raise ctypes.WinError(code)
            if delay is None:
                raise CacheSharingError(13, 'Runtime cache sharing violation', None, code)
            time.sleep(delay)
        try:
            info = _FileInfo()
            if not self.kernel.GetFileInformationByHandle(handle, ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            if (info.attributes & 0x400 or bool(info.attributes & 0x10) != directory
                    or not directory and info.links != 1):
                raise PermissionError('Unsafe runtime cache entry')
            name = ctypes.create_unicode_buffer(32768)
            length = self.kernel.GetFinalPathNameByHandleW(handle, name, len(name), 0)
            if not 0 < length < len(name):
                raise OSError('Cannot verify runtime cache handle path')
            expected = str(path)
            # GetFinalPathNameByHandleW returns an extended DOS path.
            if expected.startswith('\\\\'):
                expected = '\\\\?\\UNC\\' + expected[2:]
            else:
                expected = '\\\\?\\' + expected
            if os.path.normcase(name.value) != os.path.normcase(expected):
                raise PermissionError('Runtime cache handle path changed')
            yield handle
        finally:
            self.kernel.CloseHandle(handle)

    def owner_kind(self, handle, user):
        owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        result = self.advapi.GetSecurityInfo(handle, 1, 1, ctypes.byref(owner), None, None, None,
                                             ctypes.byref(descriptor))
        try:
            if result:
                raise ctypes.WinError(result)
            if not owner.value:
                raise OSError('Missing runtime cache owner')
            if self.advapi.EqualSid(owner, self.sid(user)):
                return 'user'
            if self.advapi.IsWellKnownSid(owner, 26):  # WinBuiltinAdministratorsSid
                return 'administrators'
            return 'other'
        finally:
            if descriptor.value:
                self.kernel.LocalFree(descriptor)

    @contextmanager
    def inherited_acl(self, handle):
        """Keep the original inherited DACL alive for the owner update."""
        acl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        result = self.advapi.GetSecurityInfo(handle, 1, 4, None, None, ctypes.byref(acl), None,
                                             ctypes.byref(descriptor))
        try:
            if result:
                raise ctypes.WinError(result)
            control, revision = w.WORD(), w.DWORD()
            if not self.advapi.GetSecurityDescriptorControl(descriptor, ctypes.byref(control),
                                                            ctypes.byref(revision)):
                raise ctypes.WinError(ctypes.get_last_error())
            # Only ordinary inherited DACLs qualify. Never reset custom rules,
            # NULL DACLs, or protected ACLs. No directory ACL propagation.
            if not acl.value or control.value & 0x1000:
                raise PermissionError('Custom runtime cache ACL requires manual repair')
            header = ctypes.string_at(acl, 8)
            size = int.from_bytes(header[2:4], 'little')
            count = int.from_bytes(header[4:6], 'little')
            if size < 8 or not count:
                raise PermissionError('Invalid runtime cache ACL')
            data = ctypes.string_at(acl, size)
            offset = 8
            for _ in range(count):
                if offset + 4 > size:
                    raise PermissionError('Invalid runtime cache ACE')
                length = int.from_bytes(data[offset + 2:offset + 4], 'little')
                if length < 4 or offset + length > size or not data[offset + 1] & 0x10:
                    raise PermissionError('Non-inherited runtime cache ACE requires manual repair')
                offset += length
            yield acl, data
        finally:
            if descriptor.value:
                self.kernel.LocalFree(descriptor)

    def normalize_entry(self, path, user, *, directory=False):
        with self.open_cache(path, directory=directory) as handle:
            kind = self.owner_kind(handle, user)
        if kind == 'user':
            return False
        if directory:
            # Changing a directory security descriptor can propagate ACL
            # changes into descendants. Do not do so, even for cache parents.
            raise CacheDirectoryOwnerError('Unexpected runtime cache directory owner')
        if kind != 'administrators':
            raise PermissionError('Unexpected runtime cache owner')
        with self.open_cache(path, directory=False, write_owner=True) as handle:
            kind = self.owner_kind(handle, user)
            if kind == 'user':
                return False
            if kind != 'administrators':
                raise PermissionError('Runtime cache owner changed')
            with self.inherited_acl(handle) as (acl, original):
                # Windows can protect a previously inherited DACL when only
                # OWNER_SECURITY_INFORMATION is passed. Re-submit the exact
                # inherited DACL and keep inheritance enabled in the same
                # file-only operation; do not grant, remove or reset any ACE.
                result = self.advapi.SetSecurityInfo(handle, 1, 0x20000005,
                                                     self.sid(user), None, acl, None)
                if result:
                    raise ctypes.WinError(result)
            if self.owner_kind(handle, user) != 'user':
                raise OSError('Runtime cache owner verification failed')
            with self.inherited_acl(handle) as (_, verified):
                if verified != original:
                    raise PermissionError('Runtime cache ACL changed; manual repair required')
        return True


def normalize_process_owner():
    """Before any normal GUI startup writes, make new objects user-owned."""
    if sys.platform != 'win32':
        return False
    return _Security().normalize_default_owner()


def _cache_entries(root, worker_files):
    """Only fixed generated paths, including exact bytecode names; no tree walk."""
    files = set()
    for name in worker_files:
        relative = Path(name)
        if relative.anchor or '..' in relative.parts:
            raise PermissionError('Invalid packaged cache name')
        files.add(root / 'app' / relative)
    files.update(root / name for name in (
        'app/build-info.json', 'tools/uv.exe', 'runtime-ready.txt', 'runtime-ready.tmp'))
    for path in tuple(files):
        if path.suffix == '.py':
            # Do not follow sys.pycache_prefix or PYTHONPYCACHEPREFIX outside
            # our workspace. Only the current interpreter's fixed local names.
            for optimization in ('', '.opt-1', '.opt-2'):
                files.add(path.parent / '__pycache__' /
                          f'{path.stem}.{sys.implementation.cache_tag}{optimization}.pyc')
    directories = {root}
    for path in files:
        directories.update(parent for parent in path.parents if parent.is_relative_to(root))
    yield from ((path, True) for path in sorted(directories, key=lambda p: (len(p.parts), str(p))))
    yield from ((path, False) for path in sorted(files))


def normalize_cache_ownership(root, worker_files):
    """Repair only existing allowlisted cache files under the single-instance lock.

    A non-elevated token may be unable to inspect or change an administrator-
    owned legacy file. Refuse rather than taking ownership via extra privileges
    or silently weakening its ACL. An explicitly elevated launch may repair\n    eligible files; directories require separate manual repair.
    """
    if sys.platform != 'win32':
        return 0
    root = Path(os.path.abspath(root))
    security = _Security()
    repaired = 0
    missing = set()
    with security.token(0x0008) as token:
        user = security.token_info(token, 1)
        for path, directory in _cache_entries(root, worker_files):
            if any(parent in missing for parent in path.parents):
                continue
            try:
                before = path.lstat()
            except FileNotFoundError:
                if directory:
                    missing.add(path)
                continue
            if (getattr(before, 'st_file_attributes', 0) & 0x400
                    or stat.S_ISLNK(before.st_mode)
                    or (not stat.S_ISDIR(before.st_mode) if directory else not stat.S_ISREG(before.st_mode))):
                raise PermissionError('Unsafe runtime cache path')
            if path == root:
                # The workspace also holds private data: never change its owner.
                with security.open_cache(path, directory=True) as handle:
                    if security.owner_kind(handle, user) != 'user':
                        raise CacheDirectoryOwnerError('Unexpected workspace owner')
                continue
            repaired += security.normalize_entry(path, user, directory=directory)
    return repaired
