"""Pin the local files that can prove a workspace's result badges."""

from contextlib import ExitStack, contextmanager
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re

from .json_policy import strict_object_pairs
from .output_windows import DirectoryGuard, locked_file
from .paths import (FAKTUR_AUDIT_NAME, FAKTUR_OUTPUT_FOLDER,
                    FAKTUR_WORKBOOK_NAME, SPT_EXPORT_FOLDER)


YEAR_ENTRY_LIMIT = 256
_EVIDENCE_BYTES_LIMIT = 256 * 1024 * 1024
_JOB_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')


def _task_progress_key(npwp, year, tool):
    key = hashlib.sha256(f'{npwp}:{year}:{tool}'.encode()).hexdigest()
    return key


def task_progress_index(workspace, npwp, year, tool):
    key = _task_progress_key(npwp, year, tool)
    return Path(workspace) / 'task-progress' / f'latest-{key}.json'


def task_progress_generation_index(workspace, npwp, year, tool):
    key = _task_progress_key(npwp, year, tool)
    return Path(workspace) / 'task-progress' / f'generation-{key}.json'


def _progress_json(stack, path):
    stream = stack.enter_context(locked_file(path))
    raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError('Task progress exceeds its byte budget')
    value = json.loads(raw, object_pairs_hook=lambda pairs: strict_object_pairs(
        pairs, lambda: ValueError('Duplicate task progress key')))
    if not isinstance(value, dict):
        raise ValueError('Task progress is not a JSON object')
    return value


def _pointer_generation(index):
    generation = index.get('generation', 0)
    if generation is None:
        generation = 0
    if type(generation) is not int or generation < 0:
        raise ValueError('Invalid scoped task generation')
    return generation


def _counter_generation(stack, path):
    try:
        counter = _progress_json(stack, path)
    except FileNotFoundError:
        return 0
    if (counter.get('schema') != 1
            or type(counter.get('generation')) is not int
            or counter['generation'] < 1):
        raise ValueError('Invalid scoped task generation counter')
    return counter['generation']


def completed_download_monitor(workspace, npwp, year, tool):
    """Return the inventory job referenced by a complete monitor, or None if absent."""
    index_path = task_progress_index(workspace, npwp, year, tool)
    generation_path = task_progress_generation_index(workspace, npwp, year, tool)
    if index_path.with_suffix('.blocked').exists():
        raise ValueError('Scoped task monitor registration is incomplete')
    with ExitStack() as stack:
        counter_generation = _counter_generation(stack, generation_path)
        try:
            index = _progress_json(stack, index_path)
        except FileNotFoundError:
            if counter_generation:
                raise ValueError('Scoped task monitor registration is incomplete')
            return None
        identifiers = (index.get('job_id'), index.get('inventory_job'))
        if not all(isinstance(value, str) and _JOB_ID.fullmatch(value) for value in identifiers):
            raise ValueError('Invalid scoped task progress reference')
        identifier, inventory_job = identifiers
        pointer_generation = _pointer_generation(index)
        if counter_generation > pointer_generation:
            raise ValueError('Scoped task monitor registration is stale')
        try:
            snapshot = _progress_json(stack, index_path.with_name(f'{identifier}.json'))
        except FileNotFoundError:
            return None
        tool_names = ('spt', 'spt_resume') if tool == 'spt' else ('mpn',)
        if (type(snapshot.get('schema')) is not int or snapshot['schema'] != 1
                or snapshot.get('job_id') != identifier or snapshot.get('tool') not in tool_names
                or snapshot.get('status') != 'COMPLETE' or snapshot.get('percent') != 100):
            raise ValueError('Latest scoped download task is not complete')
        return inventory_job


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
    faktur_folder = folder / FAKTUR_OUTPUT_FOLDER
    files.extend((faktur_folder / FAKTUR_AUDIT_NAME,
                  faktur_folder / FAKTUR_WORKBOOK_NAME))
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
        faktur_folder = folder / FAKTUR_OUTPUT_FOLDER
        if _present(faktur_folder):
            info = faktur_folder.lstat()
            directories[faktur_folder] = (info.st_dev, info.st_ino)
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
