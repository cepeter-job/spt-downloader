"""Bounded pruning of *sealed*, successfully published desktop job workspaces.

A completed export's private capture is not the published output.  Old jobs
without a new-version seal, incomplete jobs and recovery material are retained.
Never infer deletion rights from age, folder name, or run['complete'] alone.
"""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import threading
import time

from . import diagnostics
from .output_windows import DirectoryGuard, _native_path, locked_file
from .profile_lifecycle import _identity, _ordinary
from .run_metadata import InvalidRunMetadata, RunMetadataBudget, parse_run_metadata
from coretax_run_json import RUN_JSON_MAX_BYTES, RUN_JSON_TOO_LARGE

DEFAULT_KEEP_JOBS = 30
MAX_KEEP_JOBS = 100
SEAL = '.spt-published-prune-v1.json'
_JOB = re.compile(r'[0-9a-f]{32}')
_RESUME_SOURCE = re.compile(r'[A-Za-z0-9_-]{1,64}')
_LEGACY_RESUME_LOCK = re.compile(r'\.spt-resume-[A-Za-z0-9_-]{1,64}\.lock')
_SOURCE_LOCK_SLOTS = 1024
_MAX_SCANNED_JOB_ENTRIES = 65536
_LIMIT = 16384
_MAX_SEAL_BYTES = 128 * 1024
# Issue #413: bounded streaming supports observed ~79 MiB metadata.
# Larger experimental caps remain benchmark-only; small markers are independent.
# Issue #509: share the exact 128 MiB bound with every run.json writer/reader.
_MAX_RUN_BYTES = RUN_JSON_MAX_BYTES
# Four-state result of the single authoritative verification path.  Absence is a
# classification *within* that path, never a parallel one, so it can never
# diverge from the deletion contract.  ``_OUTPUT_GONE`` is eligible: every
# seal, run and source-tree check passed and only the published output is
# already gone.  ``_ABSENT`` is now only a pre-seal job and never deletes.
_ELIGIBLE = 'eligible'
_OUTPUT_GONE = 'output_gone'
_ABSENT = 'absent'
_REFUSED = 'refused'
# Process-local housekeeping serialization only. The normal Windows GUI
# holds a per-workspace InstanceLock; independent CLI/external filesystem
# writers do not share this mutex and must be stopped before maintenance.
_PRUNE_LOCK = threading.Lock()


class _MetadataTooLarge(ValueError):
    """Bounded metadata read exceeded its byte budget."""


def _open_source_lock_fd(path):
    """Open the lock file; Windows uses a deny-all-sharing native handle."""
    if sys.platform != 'win32':
        return os.open(path, os.O_CREAT | os.O_RDWR
                       | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    import ctypes
    import ctypes.wintypes as wintypes
    import msvcrt

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateFileW(
        _native_path(path), 0xC0000000, 0, None, 4, 0x00200000 | 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        error = ctypes.get_last_error()
        if error in (5, 32, 33):
            raise RuntimeError('Resume source is busy')
        raise ctypes.WinError(error)
    try:
        return msvcrt.open_osfhandle(
            handle, os.O_RDWR | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        kernel.CloseHandle(handle)
        raise


def _source_lock_slot(job_id):
    key = job_id.casefold() if sys.platform == 'win32' else job_id
    digest = hashlib.sha256(key.encode('utf-8')).digest()
    return int.from_bytes(digest[:2], 'big') % _SOURCE_LOCK_SLOTS


class SourceResumeFence:
    """Exclusive filesystem-backed fence for one job's desktop ownership.

    Every platform hashes the validated job identifier into one of a fixed
    number of stable slot files under ``.spt-source-locks/`` outside the
    enumerated ``jobs/`` tree. Windows holds a slot with a deny-all-sharing
    native handle (across processes and logon sessions on the same
    filesystem); portable platforms hold a non-blocking ``flock``. Slot
    collisions fail closed as busy rather than sharing ownership. Access
    refusal is fail-closed, the kernel releases the handle on process death,
    and the slot pool cannot accumulate per-job tombstones. Fresh exports,
    resumes, pruning and manual incomplete-job deletion share this fence.
    """

    def __init__(self, root, job_id):
        if (not isinstance(job_id, str)
                or _RESUME_SOURCE.fullmatch(job_id) is None):
            raise ValueError('Invalid resume source identifier')
        self._root = Path(root).resolve()
        self._job_id = job_id
        self._fd = None

    def acquire(self):
        if self._fd is not None:
            raise RuntimeError('Resume source fence already held')
        lock_dir = self._root / '.spt-source-locks'
        lock_dir.mkdir(parents=True, exist_ok=True)
        _checked_ancestors(lock_dir)
        lock_path = lock_dir / (
            '.spt-resume-' + f'{_source_lock_slot(self._job_id):04d}' + '.lock')
        before = None
        if lock_path.exists() or lock_path.is_symlink():
            before = lock_path.lstat()
            if not _ordinary(before):
                raise RuntimeError('Resume source fence is unavailable')
        fd = _open_source_lock_fd(lock_path)
        try:
            opened = os.fstat(fd)
            current = lock_path.lstat()
            if (not _ordinary(opened) or not _ordinary(current)
                    or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
                    or (before is not None
                        and (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino))):
                raise RuntimeError('Resume source fence is unavailable')
            if sys.platform != 'win32':
                import fcntl
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    raise RuntimeError('Resume source is busy') from None
            self._fd = fd
            return self
        except BaseException:
            os.close(fd)
            raise

    def release(self):
        fd, self._fd = self._fd, None
        if fd is None:
            return
        if sys.platform != 'win32':
            import fcntl
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
            return
        os.close(fd)

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *args):
        self.release()


@contextmanager
def _fenced_job(root, job_id):
    """Refuse a deletion/prune target while another owner holds its fence."""
    fence = SourceResumeFence(root, job_id)
    try:
        fence.acquire()
    except (RuntimeError, OSError, ValueError):
        raise ValueError('Resume source is active') from None
    try:
        yield fence
    finally:
        try:
            fence.release()
        except (OSError, ValueError, RuntimeError) as error:
            diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                               error=error, reason='resume_custody_release')


def validate_keep_jobs(value):
    """0 disables automatic pruning; positive counts retain newest N runs."""
    if type(value) is not int or not 0 <= value <= MAX_KEEP_JOBS:
        raise ValueError('Retensi job harus bilangan bulat 0 sampai 100 (0 = nonaktif).')
    return value


def _windows():
    return sys.platform == 'win32'


def _plain(path, *, directory=False):
    info = path.lstat()
    if not _ordinary(info, directory=directory):
        raise ValueError('Job pruning refuses redirected, shared or unknown entries')
    return info


def _checked_ancestors(path):
    """Reject junctions/reparse points throughout the owned workspace chain."""
    wanted = {}
    for parent in reversed((path, *path.parents)):
        info = _plain(parent, directory=True)
        wanted[parent] = _identity(info)
    return wanted


def _check_deadline(deadline):
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError('Job verification budget exceeded')


def _hash_file(path, *, deadline=None):
    _check_deadline(deadline)
    initial = _plain(path)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        if _identity(opened) != _identity(initial) or opened.st_size != initial.st_size:
            raise ValueError('Job file changed during verification')
        while True:
            _check_deadline(deadline)
            piece = stream.read(1024 * 1024)
            _check_deadline(deadline)
            if not piece:
                break
            digest.update(piece)
        after = os.fstat(stream.fileno())
    current = _plain(path)
    if ((after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            != (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)
            or (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
            != (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)):
        raise ValueError('Job file changed during verification')
    _check_deadline(deadline)
    return initial.st_size, digest.hexdigest()


def _read_json_fingerprinted(path, *, max_bytes=_MAX_SEAL_BYTES, deadline=None):
    """Parse exactly the bytes bound to the deletion inventory.

    Use one checked reader for content and fingerprint. A directory lease only
    pins ancestry: it cannot prevent a child seal or run.json replacement.
    The original identity, timestamp, size and digest are checked again after
    published-output verification and by the native deletion path.
    """
    _check_deadline(deadline)
    initial = _plain(path)
    if initial.st_size > max_bytes:
        raise _MetadataTooLarge('Job pruning metadata exceeds its bound')
    with locked_file(path) as stream:
        opened = os.fstat(stream.fileno())
        if ((opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
                != (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)):
            raise ValueError('Job metadata changed while opening')
        raw = bytearray()
        digest = hashlib.sha256()
        received = 0
        while True:
            _check_deadline(deadline)
            part = stream.read(min(1024 * 1024, max_bytes + 1 - received))
            _check_deadline(deadline)
            if not part:
                break
            received += len(part)
            if received > max_bytes:
                raise _MetadataTooLarge('Job pruning metadata exceeds its bound')
            raw.extend(part)
            digest.update(part)
        after = os.fstat(stream.fileno())
        if (len(raw) != initial.st_size or
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
                != (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)):
            raise ValueError('Job metadata changed during reading')
    current = _plain(path)
    if ((current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
            != (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)):
        raise ValueError('Job metadata changed during reading')
    _check_deadline(deadline)
    if len(raw) > max_bytes:
        raise _MetadataTooLarge('Job pruning metadata exceeds its bound')
    fingerprint = ('F', initial.st_dev, initial.st_ino,
                   initial.st_size, initial.st_mtime_ns,
                   digest.hexdigest())
    parsed = json.loads(raw)
    _check_deadline(deadline)
    return parsed, fingerprint


def _stream_run_metadata(path, *, deadline, max_bytes=None, check=None):
    """Validate and hash the same original bytes under checked native custody.

    ``max_bytes`` caps the streamed bytes to the caller's reservation (the
    shared 128 MiB bound still applies); ``check`` is an extra cancellation
    poll invoked alongside the deadline inside the streaming reader.
    """
    _check_deadline(deadline)
    limit = _MAX_RUN_BYTES if max_bytes is None else min(int(max_bytes), _MAX_RUN_BYTES)
    initial = _plain(path)
    if initial.st_size > limit:
        raise _MetadataTooLarge(RUN_JSON_TOO_LARGE)
    state = (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns)
    digest = hashlib.sha256()
    received = 0
    with locked_file(path) as stream:
        opened = os.fstat(stream.fileno())
        if (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns) != state:
            raise ValueError('Job metadata changed while opening')

        def poll():
            _check_deadline(deadline)
            if check is not None:
                check()

        def read(size):
            nonlocal received
            poll()
            part = stream.read(min(size, limit + 1 - received))
            poll()
            received += len(part)
            if received > limit:
                raise _MetadataTooLarge(RUN_JSON_TOO_LARGE)
            digest.update(part)
            return part

        projection = parse_run_metadata(read, poll)
        after = os.fstat(stream.fileno())
        if (received != initial.st_size or
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != state):
            raise ValueError('Job metadata changed during reading')
    current = _plain(path)
    if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != state:
        raise ValueError('Job metadata changed during reading')
    _check_deadline(deadline)
    return projection, ('F', *state, digest.hexdigest())


def _read_run_metadata(path, *, deadline, context=None, max_bytes=None, check=None):
    """Shared streaming policy; a refusal is never evidence of absence."""
    try:
        return _stream_run_metadata(path, deadline=deadline, max_bytes=max_bytes,
                                    check=check)
    except _MetadataTooLarge:
        diagnostics.record('jobs.run_metadata_refused',
                           reason='run_metadata_too_large', job_metadata_context=context, level='WARNING')
        raise
    except RunMetadataBudget:
        diagnostics.record('jobs.run_metadata_refused',
                           reason='run_metadata_budget', job_metadata_context=context, level='WARNING')
        raise
    except (InvalidRunMetadata, json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        diagnostics.record('jobs.run_metadata_refused',
                           reason='run_metadata_malformed', job_metadata_context=context, level='WARNING')
        raise
    except TimeoutError:
        diagnostics.record('jobs.run_metadata_refused',
                           reason='deadline', job_metadata_context=context, level='WARNING')
        raise


def _matches_fingerprint(path, fingerprint, *, deadline):
    """Refuse even a same-content replacement with a different file identity."""
    size, digest = _hash_file(path, deadline=deadline)
    current = _plain(path)
    return ('F', current.st_dev, current.st_ino,
            size, current.st_mtime_ns, digest) == fingerprint


def _hash_held_output(stream, *, deadline=None):
    """Hash the exact file held under Windows deny-write/delete custody.

    The caller retains the stream (and its guarded path ancestors) until the
    private job has been removed or the deletion has been refused.  A second
    by-path open would not carry this guarantee.
    """
    info = os.fstat(stream.fileno())
    if not _ordinary(info):
        raise ValueError('Published output is not an ordinary unique file')
    digest = hashlib.sha256()
    while True:
        _check_deadline(deadline)
        piece = stream.read(1024 * 1024)
        _check_deadline(deadline)
        if not piece:
            break
        digest.update(piece)
    after = os.fstat(stream.fileno())
    if ((after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            != (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)):
        raise ValueError('Published output changed under custody')
    _check_deadline(deadline)
    return [info.st_size, digest.hexdigest()]


def _tree_digest(job, *, deadline, include_bytes=False, inventory=None):
    """Hash bounded relative inventory and actual bytes; never follow links."""
    h = hashlib.sha256()
    count = 0
    total_bytes = 0
    stack = [job]
    while stack:
        _check_deadline(deadline)
        folder = stack.pop()
        _plain(folder, directory=True)
        with os.scandir(folder) as entries:
            children = sorted(entries, key=lambda item: item.name)
        for entry in children:
            if time.monotonic() >= deadline:
                raise TimeoutError('Job inventory verification exceeded the budget')
            path = folder / entry.name
            if path == job / SEAL:
                continue
            rel = path.relative_to(job).as_posix()
            info = path.lstat()
            count += 1
            if count > _LIMIT:
                raise ValueError('Job inventory exceeds the safety bound')
            if _ordinary(info, directory=True):
                if inventory is not None:
                    inventory[rel] = ('D', info.st_dev, info.st_ino)
                h.update(b'D\0' + rel.encode('utf-8') + b'\0')
                stack.append(path)
            elif _ordinary(info):
                size, digest = _hash_file(path, deadline=deadline)
                if inventory is not None:
                    verified = _plain(path)
                    inventory[rel] = ('F', verified.st_dev, verified.st_ino,
                                      size, verified.st_mtime_ns, digest)
                total_bytes += size
                h.update(b'F\0' + rel.encode('utf-8') + b'\0'
                         + str(size).encode('ascii') + b'\0' + digest.encode('ascii') + b'\0')
            else:
                raise ValueError('Job contains a redirected or shared entry')
    result = count, h.hexdigest()
    return (*result, total_bytes) if include_bytes else result


def _inside_downloads(final, downloads):
    """Physical output may live below a category/year folder, never elsewhere."""
    final, downloads = Path(final).absolute(), Path(downloads).absolute()
    if not final.is_relative_to(downloads) or final == downloads:
        raise ValueError('Published output must be within Downloads')
    _checked_ancestors(final)
    return final


def _seal_refused(reason):
    diagnostics.record('jobs.seal_failed', reason=reason, level='WARNING')
    return False


def seal_completed_job(root, job_id, run, final, downloads):
    """Issue a private deletion eligibility seal only after verified COMPLETE publication.

    Sealing is optional housekeeping: a refusal or an internal error records
    a fixed-reason ``jobs.seal_failed`` diagnostic (never job IDs, paths or
    messages) and returns False, so it can never replace the caller's
    verified export outcome.
    """
    try:
        return _seal_completed_job(root, job_id, run, final, downloads)
    except _MetadataTooLarge:
        return _seal_refused('run_metadata_too_large')
    except RunMetadataBudget:
        return _seal_refused('run_metadata_budget')
    except (InvalidRunMetadata, json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return _seal_refused('run_metadata_malformed')
    except TimeoutError:
        return _seal_refused('deadline')
    except Exception as error:  # nosec B110 - Optional seal failure is diagnosed here; it must not mask the verified export.
        diagnostics.record('jobs.seal_failed', reason='error', error=error, level='WARNING')
        return False


def _seal_completed_job(root, job_id, run, final, downloads):
    """Issue a private deletion eligibility seal only after verified COMPLETE publication."""
    if not _windows() or not _JOB.fullmatch(job_id) or run.get('complete') is not True:
        return _seal_refused('ineligible')
    root = Path(root).absolute()
    job = root / 'jobs' / job_id
    _checked_ancestors(job)
    deadline = time.monotonic() + 60
    saved, verified_run = _read_run_metadata(job / 'run.json', deadline=deadline, context='seal_verification')
    if not isinstance(saved, dict):
        return _seal_refused('run_not_object')
    if (saved.get('complete') is not True or any(
            k not in saved or k not in run or type(saved[k]) is not type(run[k])
            or saved[k] != run[k] for k in ('npwp', 'year', 'year_basis'))):
        return _seal_refused('run_mismatch')
    del saved
    if any(entry.name.startswith('publication-recovery-') for entry in job.iterdir()):
        return _seal_refused('recovery_present')
    # Reuse the exact, already-validated publication declarations rather than
    # guessing output names from the filesystem or copying any raw data to logs.
    from .output import _selected
    from .paths import downloads_folder
    if Path(downloads).absolute() != downloads_folder().absolute():
        return _seal_refused('downloads_mismatch')
    final = _inside_downloads(final, downloads)
    published, _ = _selected(run)
    if not published or len(published) > _LIMIT:
        return _seal_refused('no_published_files')
    import coretax
    files = {}
    for name in published:
        target = coretax.output_path(final, name)
        if not target.is_relative_to(final):
            return _seal_refused('target_escape')
        _checked_ancestors(target.parent)
        files[name] = _hash_file(target, deadline=deadline)
    if not (final / 'resume.xlsx').is_file():
        return _seal_refused('missing_resume')
    inventory = {}
    count, tree = _tree_digest(job, deadline=deadline, inventory=inventory)
    if (inventory.get('run.json') != verified_run
            or not _matches_fingerprint(job / 'run.json', verified_run, deadline=deadline)):
        return _seal_refused('changed')
    receipt = {'schema': 1, 'job_id': job_id,
               'run_sha256': verified_run[-1],
               'tree_entries': count, 'tree_sha256': tree,
               'output': str(final), 'files': files}
    # No secret-bearing path is logged; receipt stays in private job storage.
    temporary = job / (SEAL + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(receipt, stream, ensure_ascii=True, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(job / SEAL)
    finally:
        temporary.unlink(missing_ok=True)
    return True



def refresh_replaced_output_claims(source, job_id, final, downloads, before, after):
    """Refresh private cleanup seals after a verified publication transaction.

    Match only bytes actually displaced by this transaction. This is not a
    retrofit for receipts made stale before the transaction, and never prunes
    or changes publication files. A later prune still verifies the source,
    identity, retention policy and every published file under native custody.
    """
    if not _windows() or not _JOB.fullmatch(job_id):
        return
    source = Path(source).absolute()
    jobs = source.parent
    if source.name != job_id or jobs.name != 'jobs' or not before:
        return
    from .paths import downloads_folder
    if Path(downloads).absolute() != downloads_folder().absolute():
        return
    final = _inside_downloads(final, downloads)
    deadline = time.monotonic() + 15
    changed = {name: ([old[-3], old[-1]], [after[name][-3], after[name][-1]])
               for name, old in before.items() if name in after and old != after[name]}
    if not changed:
        return
    with DirectoryGuard() as output_guard, ExitStack() as outputs:
        verified = {}
        for name, (prior, current) in changed.items():
            path = _published_target(final, name)
            output_guard.include(_checked_ancestors(path.parent))
            stream = outputs.enter_context(locked_file(path))
            info = os.fstat(stream.fileno())
            if ((*_identity(info), info.st_size, info.st_mtime_ns, current[1]) != after[name]
                    or _hash_held_output(stream, deadline=deadline) != current):
                return
            verified[name] = prior, current

        with os.scandir(jobs) as entries:
            candidates = []
            for entry in entries:
                _check_deadline(deadline)
                if len(candidates) >= 4096:
                    raise ValueError('Job inventory exceeds the safety bound')
                candidates.append(entry.name)
        for name in candidates:
            _check_deadline(deadline)
            if name == job_id or not _JOB.fullmatch(name):
                continue
            job = jobs / name
            try:
                with DirectoryGuard() as source_guard:
                    source_guard.include(_checked_ancestors(job))
                    seal_path = job / SEAL
                    seal, fingerprint = _read_json_fingerprinted(seal_path, deadline=deadline)
                    if (not isinstance(seal, dict)
                            or set(seal) != {'schema', 'job_id', 'run_sha256', 'tree_entries',
                                             'tree_sha256', 'output', 'files'}
                            or type(seal['schema']) is not int or seal['schema'] != 1
                            or seal['job_id'] != name or seal['output'] != str(final)
                            or not isinstance(seal['files'], dict)
                            or not 0 < len(seal['files']) <= _LIMIT):
                        continue
                    replacements = {file: new for file, (old, new) in verified.items()
                                    if seal['files'].get(file) == old}
                    if not replacements:
                        continue
                    seal['files'].update(replacements)
                    _write_refreshed_seal(seal_path, seal, fingerprint, deadline)
            except (FileNotFoundError, ValueError, OSError, RecursionError):
                # A partial capture, unsafe path, or locked/changed receipt
                # still must not become eligible through another publication.
                continue


def _write_refreshed_seal(path, receipt, fingerprint, deadline):
    # The exclusive sidecar is part of the normal source inventory until retired,
    # preventing another process from treating an in-flight refresh as sealed.
    data = json.dumps(receipt, ensure_ascii=True, sort_keys=True).encode('ascii')
    if len(data) > _MAX_SEAL_BYTES:
        return
    temporary = path.with_name(SEAL + '.refresh.tmp')
    # Exclusive creation serializes cooperating refreshes of this seal.
    stream = temporary.open('xb')
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if _matches_fingerprint(path, fingerprint, deadline=deadline):
            temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _published_target(final, name):
    if (not isinstance(name, str) or not name or len(name) > 1024
            or '\\' in name or ':' in name):
        raise ValueError('Invalid published relative name')
    posix = PurePosixPath(name)
    if posix.is_absolute() or any(part in ('..', '.', '') for part in name.split('/')):
        raise ValueError('Published name escapes the output')
    target = final.joinpath(*posix.parts)
    if not target.is_relative_to(final):
        raise ValueError('Published name escapes the output')
    return target


def _valid_seal_shape(data, job):
    return not (not isinstance(data, dict)
                or set(data) != {'schema', 'job_id', 'run_sha256', 'tree_entries',
                                 'tree_sha256', 'output', 'files'}
                or data['schema'] != 1 or data['job_id'] != job.name
                or type(data['tree_entries']) is not int or not 0 <= data['tree_entries'] <= _LIMIT
                or not isinstance(data['files'], dict) or not data['files']
                or len(data['files']) > _LIMIT)


def _eligible(job, downloads, *, deadline, outputs, guard, preview_bytes=None, source_inventory=None,
            boundary_capture=None):
    """Single authoritative verification path.

    Returns ``_ELIGIBLE`` when every seal, source-tree and published-output
    check passes, ``_OUTPUT_GONE`` when the same seal, run and source-tree
    checks pass but the published output is already gone (the private job
    remains eligible; the output itself no longer exists to protect),
    ``_ABSENT`` only for a job that predates sealing, and ``_REFUSED`` for
    present-but-unverifiable evidence.

    Absence is decided here, inside the guarded path, from the same parsed and
    fingerprinted seal the deletion path uses, and only after the *full* seal
    contract (schema, job identity, run.json completeness, run hash, file
    claims and name safety, tree digest, output ancestry) checks out.  A
    malformed, oversized, redirected or replaced seal, a damaged source tree,
    an incomplete run, a traversal/escaping output path, or a redirected
    output ancestor is never absence: it returns ``_REFUSED`` and the caller
    refuses it loudly.  Operational errors (OSError, TimeoutError, or a seal
    that vanishes mid-inspection) propagate to the caller, which marks the run
    interrupted / the preview incomplete.  This path never authorizes a
    deletion on its own and never conceals a hash mismatch.
    """
    try:
        # Initial guarded inspection: only a seal that is missing *here* is a
        # pre-seal job.  A redirected/shared/unknown entry is a refusal.
        _plain(job / SEAL)
    except FileNotFoundError:
        return _ABSENT
    except ValueError:
        return _REFUSED
    # OSError (e.g. PermissionError) propagates to the caller, which marks the
    # run interrupted / the preview incomplete (fail-closed).
    try:
        data, verified_seal = _read_json_fingerprinted(job / SEAL, deadline=deadline)
    except FileNotFoundError:
        # The seal vanished after its initial inspection: an operational
        # failure, not a definitive refusal.  Propagate so the caller marks the
        # run interrupted / the preview incomplete (fail-closed).
        raise
    except ValueError:
        # Oversized, malformed, or changed while opening: definitive refusal.
        return _REFUSED
    # OSError / TimeoutError propagate to the caller's handler.
    if not _valid_seal_shape(data, job):
        return _REFUSED
    run, verified_run = _read_run_metadata(job / 'run.json', deadline=deadline, context='prune_eligibility')
    if not isinstance(run, dict):
        return _REFUSED
    if run.get('complete') is not True or verified_run[-1] != data['run_sha256']:
        return _REFUSED
    del run
    if any(p.name.startswith('publication-recovery-') for p in job.iterdir()):
        return _REFUSED
    output = data['output']
    if not isinstance(output, str) or not output:
        return _REFUSED
    # Reject parent-traversal components outright.  ``absolute()`` does not
    # normalise ``..`` and the containment check below is purely lexical, so a
    # path like ``Downloads/../missing`` would otherwise slip through.
    if any(part == '..' for part in Path(output).parts):
        return _REFUSED
    # Validate every declared file claim and name up front.  A malformed claim
    # or an escaping name is a refusal, never an absence, even when the output
    # is already gone.
    for name, claim in data['files'].items():
        if (not isinstance(claim, list) or len(claim) != 2
                or type(claim[0]) is not int or claim[0] < 0
                or not isinstance(claim[1], str)
                or not re.fullmatch(r'[0-9a-f]{64}', claim[1])):
            return _REFUSED
        _published_target(Path(output), name)
    # Share the present-output ancestry contract even when the output is gone:
    # absolute (never resolved) paths, a redirected-ancestor refusal, and the
    # configured Downloads root.  A missing descendant beneath a redirected
    # parent is therefore refused, not skipped.
    from .paths import downloads_folder
    if Path(downloads).absolute() != downloads_folder().absolute():
        return _REFUSED
    try:
        final = Path(output).absolute()
        root = Path(downloads).absolute()
    except (OSError, ValueError):
        return _REFUSED
    if not final.is_relative_to(root) or final == root:
        return _REFUSED
    try:
        final.lstat()
    except FileNotFoundError:
        output_gone = True
    # Other OSError (e.g. PermissionError) propagates as an operational failure
    # so the caller marks the run interrupted / the preview incomplete.
    else:
        # The output is still there, so this is not an absence case at all.
        output_gone = False
    if output_gone:
        # A wholly-removed output subtree (e.g. a deleted category/year folder)
        # is normal housekeeping, but the configured Downloads root and every
        # *existing* ancestor between it and the output must still be a real
        # directory: a redirected or non-directory component is a refusal.
        # Missing components are skipped (their descendants cannot be reparse
        # points); existing ones are checked and pinned under the caller's
        # guard (held through deletion) so they cannot be swapped for another
        # directory during hashing.  ValueError (redirected/non-dir, or a
        # pinned identity that changed) -> refusal; OSError (e.g. permission)
        # propagates to the caller.
        try:
            guard.include(_checked_ancestors(root))
            for parent in (final, *final.parents):
                if parent == root:
                    break
                try:
                    _plain(parent, directory=True)
                except FileNotFoundError:
                    continue
                guard.include(_checked_ancestors(parent))
        except ValueError:
            return _REFUSED
    tree = _tree_digest(job, deadline=deadline, include_bytes=preview_bytes is not None,
                        inventory=source_inventory)
    count, digest = tree[:2]
    if (count, digest) != (data['tree_entries'], data['tree_sha256']):
        return _REFUSED
    if output_gone:
        # The output is gone but the rest of the evidence verifies.  Revalidate
        # the seal and run fingerprints *after* hashing the source tree: a seal
        # or run.json replaced during inspection is a refusal, never eligible.
        # A fully verified seal still authorizes deleting the private job:
        # the published output was already removed by the operator, so there
        # is no published evidence left to protect and no hash left to check.
        if (not _matches_fingerprint(job / SEAL, verified_seal, deadline=deadline)
                or not _matches_fingerprint(job / 'run.json', verified_run, deadline=deadline)):
            return _REFUSED
        # Recheck absence *after* hashing and fingerprint verification, as
        # close to the deletion that follows this return as practical: an
        # output recreated during inspection is refused (fail closed), never
        # silently deleted unverified.  Residual limitation: a path that did
        # not exist cannot be pinned, so creation of that leaf after this
        # recheck but before deletion under the held guards is not excluded;
        # the pinned existing ancestors do prevent redirecting the path to a
        # different directory in the meantime.  Other OSError propagates.
        try:
            final.lstat()
        except FileNotFoundError:
            pass  # nosec B110 - Absence re-confirmed; continue to inventory/preview accounting below.
        else:
            return _REFUSED
        if source_inventory is not None:
            if source_inventory.get('run.json') != verified_run:
                return _REFUSED
            # Seal is deliberately absent from the publication tree digest.
            # Its inventory entry must come from the *parsed* original handle.
            source_inventory[SEAL] = verified_seal
        if preview_bytes is not None:
            # Only verified bytes contribute to the read-only estimate.
            preview_bytes.append(tree[2] + verified_seal[3])
        if boundary_capture is not None:
            # The deletion-boundary recheck must be bound to this exact
            # verified declaration, never to a later fresh seal read.
            boundary_capture['output'] = final
            boundary_capture['seal'] = verified_seal
        return _OUTPUT_GONE
    final = _inside_downloads(data['output'], downloads)
    # These exact output names were checked against the worker's validated
    # publication declarations when the private seal was created.  Keep the
    # desktop cleanup stdlib-only: importing the worker's openpyxl stack in
    # the frozen GUI would incorrectly make maintenance depend on its venv.
    if downloads.absolute() != downloads_folder().absolute():
        return _REFUSED
    for name, claim in data['files'].items():
        target = _published_target(final, name)
        # Pin the full ancestry, then retain this file's native read handle.
        # locked_file denies WRITE and DELETE sharing on Windows.  Acquiring
        # every declared file before any job mutation closes the verify/delete
        # TOCTOU window identified by the independent review.
        guard.include(_checked_ancestors(target.parent))
        stream = outputs.enter_context(locked_file(target))
        if _hash_held_output(stream, deadline=deadline) != claim:
            return _REFUSED
    # Match the original parsed and authenticated metadata, NOT the current
    # bytes after the potentially long published-output hash. Never authorize
    # deletion of a replacement seal, even if its JSON shape is valid.
    if (not _matches_fingerprint(job / SEAL, verified_seal, deadline=deadline)
            or not _matches_fingerprint(job / 'run.json', verified_run, deadline=deadline)):
        return _REFUSED
    if source_inventory is not None:
        if source_inventory.get('run.json') != verified_run:
            return _REFUSED
        # Seal is deliberately absent from the publication tree digest.
        # Its inventory entry must come from the *parsed* original handle.
        source_inventory[SEAL] = verified_seal
    if preview_bytes is not None:
        # Only verified bytes contribute to the read-only estimate.
        preview_bytes.append(tree[2] + verified_seal[3])
    return _ELIGIBLE


def _revalidate_missing_output(job, downloads, *, guard, expected_output,
                               expected_seal, deadline=None):
    """Refuse the verified deletion if the missing output (or its path) changed.

    Runs inside ``_remove_tree`` after its final inventory comparison and
    before the first source mutation, under the caller's held source/output
    guards.  Bound to the output Path and seal fingerprint captured by
    ``_eligible`` from the parsed seal that authorized deletion: a seal
    changed after verification (even to another missing path) is refused by
    fingerprint mismatch, never trusted as a fresh declaration.  Every
    currently existing ancestor of the captured path is revalidated and
    pinned (a newly created redirected ancestor is refused), and the output
    itself must still be missing.  Creation of the leaf after this check
    remains the documented residual race; nonexistent paths cannot be pinned.
    """
    root = Path(downloads).absolute()
    final = (Path(expected_output).absolute()
             if isinstance(expected_output, (str, Path)) else None)
    if (final is None or expected_seal is None or final == root
            or not final.is_relative_to(root)):
        raise ValueError('Published output verification is unavailable before deletion')
    _data, current_seal = _read_json_fingerprinted(job / SEAL, deadline=deadline)
    if current_seal != expected_seal:
        raise ValueError('Published output declaration changed before deletion')
    guard.include(_checked_ancestors(root))
    for parent in (final, *final.parents):
        if parent == root:
            break
        try:
            _plain(parent, directory=True)
        except FileNotFoundError:
            continue
        guard.include(_checked_ancestors(parent))
    try:
        final.lstat()
    except FileNotFoundError:
        return
    raise ValueError('Published output reappeared before deletion')


def _iter_job_entries(jobs, *, max_entries=4096,
                      max_scanned=_MAX_SCANNED_JOB_ENTRIES,
                      check_cancel=None, deadline=None,
                      max_message='Job inventory exceeds the safety bound'):
    """Yield accepted job entries with separate accepted/total scan bounds.

    Legacy per-job ``.spt-resume-*.lock`` tombstones are ignored without
    consuming the accepted job bound; raw entries are still capped separately
    so a hostile directory cannot make enumeration unbounded.
    """
    accepted = scanned = 0
    with os.scandir(jobs) as scan:
        for entry in scan:
            if check_cancel is not None:
                check_cancel()
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError('Job enumeration deadline exceeded')
            scanned += 1
            if scanned > max_scanned:
                raise ValueError(max_message)
            if _LEGACY_RESUME_LOCK.fullmatch(entry.name):
                continue
            accepted += 1
            if accepted > max_entries:
                raise ValueError(max_message)
            yield entry


def _candidates(root, keep, exclude):
    """Only IDs older than the protected newest N runs; do not authorize deletion."""
    root = Path(root).absolute()
    jobs = root / 'jobs'
    if not jobs.is_dir():
        return []
    _checked_ancestors(jobs)
    message = 'Pending recovery or overlarge job inventory blocks pruning'
    entries = list(_iter_job_entries(jobs, max_message=message))
    if any(e.name.startswith('.spt-publish-') for e in entries):
        raise ValueError(message)
    known = []
    for entry in entries:
        if not _JOB.fullmatch(entry.name):
            continue
        path = jobs / entry.name
        info = _plain(path, directory=True)
        known.append((info.st_mtime_ns, entry.name, path))
    # The protected newest N includes incomplete, failed and historical jobs.
    known.sort(reverse=True)
    return [path for _, name, path in known[keep:] if name != exclude]


def preview_published_jobs(root, downloads, keep=DEFAULT_KEEP_JOBS, *, exclude=None):
    """Read-only verified subset with an explicit partial-scan flag.

    Candidate IDs are *private process-local authorizations*, not display or
    diagnostic data. Deletion must intersect them with the newest-N policy
    again and revalidate every seal, directory and output under native guards.
    """
    validate_keep_jobs(keep)
    empty = {'eligible_jobs': 0, 'estimated_bytes': 0,
             'candidate_ids': (), 'scan_complete': True}
    if keep == 0 or not _windows():
        return empty
    with _PRUNE_LOCK:
        candidates = _candidates(root, keep, exclude)
        global_deadline = time.monotonic() + 120
        eligible, bytes_total, complete = [], 0, True
        for job in candidates:
            if time.monotonic() >= global_deadline:
                complete = False
                break
            try:
                deadline = min(time.monotonic() + 60, global_deadline)
                measurements = []
                # Pin before reading the seal, run.json or source tree.  The
                # same authoritative path classifies a verified missing output
                # as eligible, never a partial scan.
                with DirectoryGuard() as source_guard:
                    source_guard.include(_checked_ancestors(job))
                    with DirectoryGuard() as output_guard, ExitStack() as handles:
                        outcome = _eligible(job, Path(downloads), deadline=deadline,
                                            outputs=handles, guard=output_guard,
                                            preview_bytes=measurements)
                if outcome in (_ELIGIBLE, _OUTPUT_GONE):
                    eligible.append(job.name)
                    bytes_total += measurements[0]
            except (OSError, ValueError, TypeError, KeyError, RecursionError,
                    TimeoutError, UnicodeError):
                # Keep the safe verified subset, but never confirm a partial
                # preview; otherwise a locked/unknown job could be overlooked.
                complete = False
        if time.monotonic() >= global_deadline:
            complete = False
        return {'eligible_jobs': len(eligible), 'estimated_bytes': bytes_total,
                'candidate_ids': tuple(eligible), 'scan_complete': complete}


def prune_published_jobs(root, downloads, keep=DEFAULT_KEEP_JOBS, *,
                         exclude=None, allowed_ids=None, report=False):
    """Revalidate the newest-N policy and every file before any deletion.

    allowed_ids=None is automatic pruning. Manual pruning passes the exact IDs
    from a complete, explicitly confirmed read-only preview; never delete a
    newly eligible, previously skipped or newly discovered job.
    """
    validate_keep_jobs(keep)
    if type(report) is not bool:
        raise ValueError('Invalid pruning result reporting mode')
    if allowed_ids is not None:
        if (not isinstance(allowed_ids, (tuple, frozenset))
                or len(allowed_ids) > 4096
                or any(type(name) is not str or not _JOB.fullmatch(name)
                       for name in allowed_ids)):
            raise ValueError('Invalid approved prune candidate set')
        approved = frozenset(allowed_ids)
        if len(approved) != len(allowed_ids):
            raise ValueError('Duplicate approved prune candidates')
        if not approved:
            diagnostics.record('jobs.prune_attempt', removed=0, eligible=0,
                                output_gone=0, no_seal=0, reason='no_candidates')
            return {'removed': 0, 'incomplete': False} if report else 0
    else:
        approved = None
    if keep == 0 or not _windows():
        diagnostics.record('jobs.prune_attempt', removed=0, eligible=0,
                            output_gone=0, no_seal=0, reason='disabled')
        return {'removed': 0, 'incomplete': bool(approved)} if report else 0
    with _PRUNE_LOCK:
        try:
            candidates = _candidates(root, keep, exclude)
            removed = 0
            verified_count = 0
            output_gone_count = 0
            no_seal_count = 0
            incomplete = False
            interrupted = False
            refused = False
            global_deadline = time.monotonic() + 120
            for job in candidates:
                if approved is not None and job.name not in approved:
                    continue
                if time.monotonic() >= global_deadline:
                    incomplete = True
                    interrupted = True
                    break
                verified = {}
                try:
                    deadline = min(time.monotonic() + 60, global_deadline)
                    # The source ancestry is pinned *before* reading any seal.
                    # Keep it held through the entire irreversible deletion,
                    # alongside output handles denying write/delete sharing.
                    with _fenced_job(root, job.name), DirectoryGuard() as source_guard:
                        expected = _checked_ancestors(job)
                        source_guard.include(expected)
                        with DirectoryGuard() as output_guard, ExitStack() as outputs:
                            boundary_capture = {}
                            outcome = _eligible(job, Path(downloads), deadline=deadline,
                                                outputs=outputs, guard=output_guard,
                                                source_inventory=verified,
                                                boundary_capture=boundary_capture)
                            if outcome == _ABSENT:
                                # A pre-seal job has no deletion permit: normal
                                # housekeeping, not a failure, and never deleted.
                                no_seal_count += 1
                                continue
                            if outcome not in (_ELIGIBLE, _OUTPUT_GONE):
                                # The evidence is present but does not verify: a
                                # changed tree, a changed workbook, a replaced
                                # seal, a moved fingerprint. That is a genuine
                                # integrity refusal and must stay loud.
                                incomplete = True
                                refused = True
                                continue
                            before_first_delete = None
                            if outcome == _OUTPUT_GONE:
                                # Counted at verification, before removal: a
                                # failed removal still counts it (and reports
                                # verification_failed), never as a removal.
                                output_gone_count += 1

                                def before_first_delete(verified_job=job,
                                                        downloads_root=downloads,
                                                        guard=output_guard,
                                                        boundary=boundary_capture,
                                                        boundary_deadline=deadline):
                                    _revalidate_missing_output(
                                        verified_job, downloads_root, guard=guard,
                                        expected_output=boundary.get('output'),
                                        expected_seal=boundary.get('seal'),
                                        deadline=boundary_deadline)

                            verified_count += 1
                            from .profile_lifecycle import _remove_tree
                            # _remove_tree must refuse any entries not in the
                            # already-hashed inventory *before* deleting a byte.
                            # Files added after its own scan cannot be removed:
                            # only the approved snapshot drives unlink.
                            _remove_tree(job, expected[job], source_guard,
                                         expected, deadline, verified_inventory=verified,
                                         before_first_delete=before_first_delete)
                            removed += 1
                except (OSError, ValueError, TypeError, KeyError, RecursionError,
                        TimeoutError, UnicodeError):
                    # A deletion may have removed some approved files before
                    # an OS error; never claim fully successful housekeeping.
                    incomplete = True
                    interrupted = True
                    continue
            if approved is not None and removed != len(approved):
                # An approved candidate that vanished or was refused after the
                # preview is a failure, not a partial success: the operator
                # asked for it and it did not happen.
                incomplete = True
                refused = True
            # ``verification_failed`` covers every genuine failure: a deadline,
            # an OS error mid-deletion, or a candidate whose evidence is present
            # but does not verify. It keeps precedence over a partial success so
            # one good deletion cannot hide one bad refusal. A run that only met
            # pre-seal jobs is normal housekeeping and is reported as such;
            # verified output-gone jobs are eligible deletions, counted apart.
            if interrupted or refused:
                reason = 'verification_failed'
            elif removed:
                reason = 'removed'
            elif not candidates:
                reason = 'no_candidates'
            else:
                reason = 'no_eligible_candidates'
            diagnostics.record('jobs.prune_attempt', removed=removed,
                                eligible=verified_count, output_gone=output_gone_count,
                                no_seal=no_seal_count, reason=reason)
            return {'removed': removed, 'incomplete': bool(incomplete)} if report else removed
        except (OSError, ValueError, TypeError):
            diagnostics.record('jobs.prune_attempt', removed=0, eligible=0,
                                output_gone=0, no_seal=0, reason='verification_failed')
            return {'removed': 0, 'incomplete': True} if report else 0
