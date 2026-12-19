"""Private, scope-bound custody of completed Faktur CSV pairs."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re

from coretax_browser import _atomic_checkpoint
from .job_pruning import _checked_ancestors
from .output_windows import DirectoryGuard, locked_file
from .profile_lifecycle import _lock, _open_record, _ordinary


_MAX_METADATA = 32 * 1024
_JOB = re.compile(r'[0-9a-f]{32}')
_DIGEST = re.compile(r'[0-9a-f]{64}')


@contextmanager
def open_checkpoint(source, scope, *, resume):
    """Serialize attempts for an exact scope, including publication."""
    source = Path(source).absolute()
    jobs = source.parent.parent
    binding = hashlib.sha256(json.dumps(scope, separators=(',', ':')).encode()).hexdigest()
    marker = jobs / f'.faktur-{binding}.json'
    lease = marker.with_suffix('.lock')
    with DirectoryGuard() as guard:
        guard.include(_checked_ancestors(source))
        try:
            fd = _open_record(lease, exclusive=True)
        except FileExistsError:
            fd = _open_record(lease)
        try:
            _lock(fd)
            previous = _read_marker(marker, binding) if resume else None
            yield FakturCheckpoint(marker, binding, source, previous)
        finally:
            # The OS also closes the lease when the worker is stopped forcibly.
            os.close(fd)


def _read_marker(marker, binding):
    try:
        with locked_file(marker) as stream:
            if not _ordinary(os.fstat(stream.fileno())):
                return None
            raw = stream.read(_MAX_METADATA + 1)
        if len(raw) > _MAX_METADATA:
            return None
        record = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(record, dict) or set(record) != {'scope', 'job', 'name', 'files'}
            or record['scope'] != binding or not isinstance(record['job'], str)
            or not _JOB.fullmatch(record['job']) or not isinstance(record['name'], str)
            or not isinstance(record['files'], dict) or len(record['files']) > 48):
        return None
    return record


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
                target.unlink()


class FakturCheckpoint:
    def __init__(self, marker, binding, source, previous):
        self.marker = marker
        self.source = source
        self.previous = previous
        self.record = {'scope': binding, 'job': source.parent.name, 'name': '', 'files': {}}

    def prepare(self, pairs, max_bytes, check_cancel):
        if self.previous is not None and self.previous['job'] != self.record['job']:
            prior = self.source.parent.parent / self.previous['job'] / self.source.name
            try:
                directories = _checked_ancestors(prior)
            except (OSError, ValueError):
                directories = None
            if directories is not None:
                with DirectoryGuard() as guard:
                    guard.include(directories)
                    for names in pairs:
                        check_cancel()
                        self.record['files'].update(_restore_pair(
                            prior, self.source, names, self.previous['files'], max_bytes, check_cancel))
                if self.record['files']:
                    self.record['name'] = self.previous['name']
        # Until the copies are ready, a stopped resume leaves the prior attempt usable.
        check_cancel()
        self._save()
        return self.record['name'], self.record['files'].copy()

    def record_pair(self, name, digests):
        self.record['name'] = name
        self.record['files'].update(digests)
        self._save()

    def _save(self):
        data = json.dumps(self.record, ensure_ascii=False, indent=2).encode('utf-8')
        if len(data) > _MAX_METADATA:
            raise ValueError('Faktur checkpoint exceeds its metadata bound')
        _atomic_checkpoint(self.marker, self.record)

    def finish(self):
        self.marker.unlink(missing_ok=True)
