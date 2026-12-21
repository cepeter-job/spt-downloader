"""Private, scope-bound custody of completed Faktur CSV pairs."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import time

from coretax_browser import _atomic_checkpoint
from . import diagnostics
from .job_pruning import _checked_ancestors
from .output_windows import DirectoryGuard, locked_file
from .profile_lifecycle import _lock, _open_record, _ordinary


_MAX_METADATA = 32 * 1024
_MANIFEST = 'faktur-checkpoint.json'
_RETIRED = 'faktur-checkpoint.retired'
_JOB = re.compile(r'[0-9a-f]{32}')
_DIGEST = re.compile(r'[0-9a-f]{64}')
_SHARING_RETRY_DELAYS = (0.1, 0.2, 0.4)
_SHARING_ERRORS = {32, 33}


class FakturCheckpointUnavailable(OSError):
    """The checkpoint could not be safely opened or persisted."""


@contextmanager
def open_checkpoint(source, scope):
    """Serialize attempts for an exact scope, including publication."""
    source = Path(source).absolute()
    binding = hashlib.sha256(json.dumps(scope, separators=(',', ':')).encode()).hexdigest()
    index = source.parents[2] / 'faktur-checkpoints'
    with DirectoryGuard() as guard:
        guard.include(_checked_ancestors(source))
        index.mkdir(exist_ok=True)
        guard.include(_checked_ancestors(index))
        marker = index / f'{binding}.json'
        lease = marker.with_suffix('.lock')
        try:
            fd = _open_record(lease, exclusive=True)
        except FileExistsError:
            fd = _open_record(lease)
        try:
            try:
                _lock(fd)
            except OSError as error:
                raise FakturCheckpointUnavailable('Unable to lock Faktur checkpoint') from error
            previous = _read_record(marker)
            yield FakturCheckpoint(marker, binding, source, previous)
        finally:
            # The OS also closes the lease when the worker is stopped forcibly.
            os.close(fd)


def _read_record(path):
    try:
        with locked_file(path) as stream:
            if not _ordinary(os.fstat(stream.fileno())):
                return None
            raw = stream.read(_MAX_METADATA + 1)
        if len(raw) > _MAX_METADATA:
            return None
        record = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def _persist_checkpoint(path, record, check_cancel):
    for delay in (*_SHARING_RETRY_DELAYS, None):
        check_cancel()
        try:
            _atomic_checkpoint(path, record)
            return
        except OSError as error:
            if delay is None or getattr(error, 'winerror', None) not in _SHARING_ERRORS:
                raise FakturCheckpointUnavailable('Unable to persist Faktur checkpoint') from error
            time.sleep(delay)


def _restore_pair(origin, destination, names, expected, max_bytes, check_cancel):
    """Copy the held original bytes only if both digests still match."""
    digests = {name: expected.get(name) for name in names}
    if not all(isinstance(value, str) and _DIGEST.fullmatch(value) for value in digests.values()):
        return {}
    created = []
    restored = False
    try:
        for name in names:
            target = destination / name
            with locked_file(origin / name) as original:
                info = os.fstat(original.fileno())
                if not _ordinary(info) or not 0 < info.st_size <= max_bytes:
                    return {}
                digest = hashlib.sha256()
                with target.open('xb') as copy:
                    created.append(target)
                    while True:
                        check_cancel()
                        chunk = original.read(1 << 20)
                        if not chunk:
                            break
                        copy.write(chunk)
                        digest.update(chunk)
                if digest.hexdigest() != digests[name]:
                    return {}
        restored = True
        return digests
    except (OSError, ValueError):
        return {}
    finally:
        if not restored:
            for target in created:
                target.unlink(missing_ok=True)


class FakturCheckpoint:
    def __init__(self, marker, binding, source, previous):
        self.marker = marker
        self.source = source
        self.manifest = source.parent / _MANIFEST
        self.previous = previous
        self.record = {'scope': binding, 'job': source.parent.name, 'name': '', 'files': {}}

    def prepare(self, pairs, max_bytes, check_cancel):
        self._restore_previous(pairs, max_bytes, check_cancel)
        # Until the copies are ready, a stopped resume leaves the prior attempt usable.
        check_cancel()
        self._save(check_cancel)
        _persist_checkpoint(self.marker, {'scope': self.record['scope'], 'job': self.record['job']}, check_cancel)
        return self.record['name'], self.record['files'].copy()

    def _restore_previous(self, pairs, max_bytes, check_cancel):
        scope = self.record['scope']
        if self.previous is None or self.previous.get('scope') != scope:
            return
        job = self.previous.get('job')
        if not isinstance(job, str) or not _JOB.fullmatch(job) or job == self.record['job']:
            return
        prior = self.source.parent.parent / job / self.source.name
        with DirectoryGuard() as guard:
            try:
                guard.include(_checked_ancestors(prior))
            except (OSError, ValueError):
                return
            try:
                (prior.parent / _RETIRED).lstat()
            except FileNotFoundError:
                pass
            except OSError:
                return
            else:
                return
            record = _read_record(prior.parent / _MANIFEST)
            if (record is None or record.get('scope') != scope or record.get('job') != job
                    or not isinstance(record.get('name'), str) or not isinstance(record.get('files'), dict)
                    or len(record['files']) > 48):
                return
            for names in pairs:
                check_cancel()
                self.record['files'].update(
                    _restore_pair(prior, self.source, names, record['files'], max_bytes, check_cancel))
            if self.record['files']:
                self.record['name'] = record['name']

    def record_pair(self, name, digests):
        self.record['name'] = name
        self.record['files'].update(digests)
        self._save()

    def _save(self, check_cancel=lambda: None):
        data = json.dumps(self.record, ensure_ascii=False, indent=2).encode('utf-8')
        if len(data) > _MAX_METADATA:
            raise ValueError('Faktur checkpoint exceeds its metadata bound')
        _persist_checkpoint(self.manifest, self.record, check_cancel)

    def retire(self):
        # Fence reuse independently of sharing locks on the existing index and manifest.
        fence_error = None
        try:
            (self.manifest.parent / _RETIRED).touch(exist_ok=False)
        except FileExistsError:
            pass
        except OSError as error:
            fence_error = error
        try:
            self.marker.unlink(missing_ok=True)
        except OSError:
            # A transient sharing violation on the index must not make a
            # completed result resumable or conceal a published workbook.
            try:
                _atomic_checkpoint(self.manifest, {'scope': self.record['scope'], 'job': self.record['job']})
            except OSError as error:
                diagnostics.record('faktur.checkpoint_retire_failed', level='WARNING', operation='faktur',
                                   error=fence_error or error)
