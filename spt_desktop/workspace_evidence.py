"""Pin the local files that can prove a workspace's result badges."""

from contextlib import ExitStack, contextmanager
import hashlib
from itertools import islice
import json
import os

from .output_windows import DirectoryGuard, locked_file
from .paths import SPT_EXPORT_FOLDER


YEAR_ENTRY_LIMIT = 256
_EVIDENCE_BYTES_LIMIT = 64 * 1024 * 1024


def _directory_ids(path):
    identities = {}
    for component in (path, *path.parents):
        info = component.lstat()
        identities[component] = (info.st_dev, info.st_ino)
    return identities


def _receipt_candidates(folder):
    entries = list(islice(folder.iterdir(), YEAR_ENTRY_LIMIT + 1))
    if len(entries) > YEAR_ENTRY_LIMIT:
        raise ValueError('Workspace year directory exceeds the evidence scan limit')
    return sorted(child for child in entries if SPT_EXPORT_FOLDER.fullmatch(child.name))


def _existing_receipts(folder, runs):
    files = [folder / 'resume.xlsx', folder / f'MPN_{folder.name}.xlsx']
    files.extend(run / 'resume.xlsx' for run in runs)
    return tuple(path for path in files if _present(path))


def _present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


@contextmanager
def hold_workspace_evidence(folder, *, expected=None):
    """Bind the taxpayer/year and exact receipt bytes while they are in use."""
    folder = folder.absolute()
    with ExitStack() as stack:
        guard = stack.enter_context(DirectoryGuard())
        directories = _directory_ids(folder)
        guard.include(directories)
        runs = _receipt_candidates(folder)
        for run in runs:
            info = run.lstat()
            directories[run] = (info.st_dev, info.st_ino)
        guard.include(directories)
        receipts = _existing_receipts(folder, runs)
        digest = hashlib.sha256()
        digest.update(json.dumps([(str(path), identity) for path, identity in directories.items()]).encode())
        remaining = _EVIDENCE_BYTES_LIMIT
        for path in receipts:
            stream = stack.enter_context(locked_file(path))
            info = os.fstat(stream.fileno())
            remaining -= info.st_size
            if remaining < 0:
                raise ValueError('Workspace receipts exceed the evidence byte limit')
            fingerprint = (info.st_dev, info.st_ino, info.st_size, hashlib.file_digest(stream, 'sha256').hexdigest())
            digest.update(json.dumps((str(path), fingerprint)).encode())
        _check_evidence_list(folder, runs, receipts)
        proof = digest.hexdigest()
        if expected is not None and expected != proof:
            raise ValueError('Workspace receipts changed')
        yield proof
        _check_evidence_list(folder, runs, receipts)
        guard.include(directories)


def _check_evidence_list(folder, runs, receipts):
    if _receipt_candidates(folder) != runs or _existing_receipts(folder, runs) != receipts:
        raise ValueError('Workspace receipt list changed during inspection')
