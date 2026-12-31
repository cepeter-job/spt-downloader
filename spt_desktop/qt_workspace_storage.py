"""Private case cache, folder hints, and download progress for the Qt workspace."""

from contextlib import contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import stat
import uuid

from . import diagnostics
from .interaction import validate_my_cases_result
from .json_policy import strict_object_pairs
from .output_windows import DirectoryGuard, locked_file
from .paths import held_storage_folder, kkp_ews_taxpayer, snapshot_storage_folder
from .workspace_evidence import task_progress_generation_index, task_progress_index


_CASE_CACHE = 'my-cases.json'
_CASE_CACHE_SCHEMA = 2
_CASE_CACHE_MAX_BYTES = 4 * 1024 * 1024
_FOLDER_SCAN_LIMIT = 16_384
_TERMINAL_WRITE_ATTEMPTS = 6


def _directory_chain(path):
    identities = {}
    for directory in (path, *path.parents):
        info = directory.lstat()
        identities[directory] = info.st_dev, info.st_ino
    return identities


@contextmanager
def _private_folder(workspace, subfolder=None, *, create=False):
    workspace = Path(workspace).absolute()
    folder = workspace if subfolder is None else workspace / subfolder
    with DirectoryGuard() as guard:
        if create:
            guard.include(_directory_chain(workspace.parent))
            workspace.mkdir(exist_ok=True)
            if subfolder is not None:
                guard.include(_directory_chain(workspace))
                folder.mkdir(exist_ok=True)
        guard.include(_directory_chain(folder))
        yield folder


def _check_existing_file(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Invalid private workspace file')


def _replace_json(path, data):
    _check_existing_file(path)
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    stream = temporary.open('x', encoding='utf-8')
    try:
        with stream:
            json.dump(data, stream, ensure_ascii=False)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _registration_record(path):
    """Return a registration object, None when absent, or False when invalid."""
    try:
        with locked_file(path) as stream:
            raw = stream.read(4097)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return False
    if len(raw) > 4096:
        return False
    try:
        value = json.loads(raw)
    except ValueError:
        return False
    return value if isinstance(value, dict) else False


def _registration_owner(path):
    record = _registration_record(path)
    return _record_owner(record)


def _record_owner(record):
    if record is None:
        return None
    if record is False:
        return ''
    owner = record.get('job_id')
    return owner if isinstance(owner, str) and re.fullmatch(
        r'[A-Za-z0-9_-]{1,64}', owner) else ''


def _registration_generation(path):
    return _record_generation(_registration_record(path))


def _record_generation(record):
    if record is False or record is None:
        return 0
    generation = record.get('generation')
    return generation if type(generation) is int and generation >= 1 else 0


def _allocate_registration_generation(folder, counter_name, pointer_name, marker_name):
    counter = folder / counter_name
    current = max(
        _registration_generation(counter),
        _registration_generation(folder / pointer_name),
        _registration_generation(folder / marker_name),
    )
    generation = current + 1
    _replace_json(counter, {'schema': 1, 'generation': generation})
    return generation


def _legacy_retry_allowed(pointer, marker, job_id):
    marker_owner = _record_owner(marker)
    pointer_owner = _record_owner(pointer)
    if marker_owner not in (None, job_id):
        return False
    if pointer_owner not in (None, job_id) and marker_owner != job_id:
        return False
    return True


def _foreign_marker_allowed(marker, job_id, generation):
    if marker is None or marker.get('job_id') == job_id:
        return True
    marker_generation = _record_generation(marker)
    return 0 < marker_generation < generation


def _foreign_pointer_allowed(pointer, job_id, generation):
    if pointer is None or pointer.get('job_id') == job_id:
        return True
    return _record_generation(pointer) < generation


def _registration_retry_allowed(*, pointer, marker, counter, job_id, generation):
    if pointer is False or marker is False or counter is False:
        return False
    counter_generation = _record_generation(counter)
    if counter is not None and (
            counter.get('schema') != 1 or counter_generation < 1):
        return False
    pointer_generation = _record_generation(pointer)
    marker_generation = _record_generation(marker)
    generation_aware = (
        counter is not None or pointer_generation > 0 or marker_generation > 0)
    if not generation_aware:
        return _legacy_retry_allowed(pointer, marker, job_id)
    durable_generation = max(counter_generation, pointer_generation, marker_generation)
    if generation < durable_generation:
        return False
    return (_foreign_marker_allowed(marker, job_id, generation)
            and _foreign_pointer_allowed(pointer, job_id, generation))


def _named_account(account):
    return bool(account.strip()) and '\0' not in account and len(account) <= 256


def load_case_cache(workspace, account):
    if not _named_account(account):
        return None
    try:
        with locked_file(Path(workspace) / _CASE_CACHE) as stream:
            raw = stream.read(_CASE_CACHE_MAX_BYTES + 1)
        if len(raw) > _CASE_CACHE_MAX_BYTES:
            return None
        packet = json.loads(raw, object_pairs_hook=lambda pairs: strict_object_pairs(
            pairs, lambda: ValueError('Duplicate case cache key')))
        if (not isinstance(packet, dict) or set(packet) != {'schema', 'account', 'result'}
                or type(packet['schema']) is not int or packet['schema'] != _CASE_CACHE_SCHEMA
                or packet['account'] != account):
            return None
        result = packet['result']
        validate_my_cases_result(result)
        return result
    except (OSError, ValueError, RecursionError):
        return None


def save_case_cache(workspace, account, result):
    if not _named_account(account):
        return
    try:
        validate_my_cases_result(result)
        with _private_folder(workspace, create=True) as folder:
            _replace_json(folder / _CASE_CACHE, {'schema': _CASE_CACHE_SCHEMA, 'account': account, 'result': result})
    except (OSError, ValueError) as error:
        diagnostics.record('gui.poll_failed', level='WARNING', error=error)


def clear_case_cache(workspace):
    try:
        with _private_folder(workspace) as folder:
            _check_existing_file(folder / _CASE_CACHE)
            (folder / _CASE_CACHE).unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        diagnostics.record('gui.poll_failed', level='WARNING', error=error)


def scan_case_folders(workspace, npwps, default, cancelled):
    """Find unique taxpayer roots without reading or certifying their contents."""
    storage = snapshot_storage_folder(workspace, default)
    matches = {}
    with held_storage_folder(workspace, storage, default) as folder, os.scandir(folder) as entries:
        for index, entry in enumerate(entries):
            if cancelled() or index == _FOLDER_SCAN_LIMIT:
                return frozenset()
            npwp, separator, label = entry.name.partition(' - ')
            if not separator or npwp not in npwps:
                continue
            if npwp in matches or not label.strip():
                matches[npwp] = False
                continue
            try:
                kkp_ews_taxpayer(folder, entry.path)
            except (OSError, ValueError):
                matches[npwp] = False
            else:
                matches[npwp] = True
    return frozenset(npwp for npwp, found in matches.items() if found)


class TaskProgress:
    """One monitor per download; only the GUI's reconciled outcome is terminal."""

    def __init__(self, workspace, job_id, tool, *, scope=None, inventory_job=None):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', job_id):
            raise ValueError('Invalid progress job identifier')
        self.workspace = workspace
        self.job_id = job_id
        self.tool = tool
        self.started_at = datetime.now(UTC).isoformat()
        self._last = None
        self._terminal = None
        self._terminal_attempts = 0
        self._index_binding = None
        self._generation = 0
        self.update('RUNNING', 0)
        if scope is not None and tool in ('spt', 'spt_resume', 'mpn'):
            self._index_binding = (scope[0], scope[1], inventory_job or job_id)
            self._write_index(takeover=True)

    def _write_index(self, *, takeover=False):
        npwp, year, inventory_job = self._index_binding
        progress_tool = 'mpn' if self.tool == 'mpn' else 'spt'
        path = task_progress_index(self.workspace, npwp, year, progress_tool)
        counter_path = task_progress_generation_index(self.workspace, npwp, year, progress_tool)
        blocked = path.with_suffix('.blocked')
        try:
            with _private_folder(self.workspace, 'task-progress', create=True) as folder:
                pointer = folder / path.name
                marker = folder / blocked.name
                counter = folder / counter_path.name
                if takeover:
                    self._generation = _allocate_registration_generation(
                        folder, counter.name, path.name, blocked.name)
                else:
                    allowed = _registration_retry_allowed(
                        pointer=_registration_record(pointer),
                        marker=_registration_record(marker),
                        counter=_registration_record(counter),
                        job_id=self.job_id,
                        generation=self._generation,
                    )
                    if not allowed:
                        return False
                _replace_json(folder / path.name,
                              {'job_id': self.job_id, 'inventory_job': inventory_job,
                               'generation': self._generation})
                (folder / blocked.name).unlink(missing_ok=True)
            return True
        except (OSError, ValueError) as error:
            self._warn(error)
            try:
                with _private_folder(self.workspace, 'task-progress', create=True) as folder:
                    _replace_json(folder / blocked.name,
                                  {'schema': 1, 'job_id': self.job_id,
                                   'generation': self._generation})
            except (OSError, ValueError) as blocked_error:
                self._warn(blocked_error)
        return False

    def update(self, status, percent):
        previous = self._last
        percent = max(previous[1] if previous else 0, percent or 0)
        if previous == (status, percent):
            return
        try:
            self._write(self._snapshot(status, percent))
        except (OSError, ValueError) as error:
            self._warn(error)
        else:
            self._last = status, percent

    def finish(self, status, percent):
        self._terminal = self._snapshot(status, percent)
        return self.retry_terminal()

    def retry_terminal(self):
        """Return whether to retry on the next Qt timer tick."""
        self._terminal_attempts += 1
        try:
            self._write(self._terminal)
        except PermissionError as error:
            if self._terminal_attempts < _TERMINAL_WRITE_ATTEMPTS:
                return True
            self._warn(error)
        except (OSError, ValueError) as error:
            self._warn(error)
        if self._index_binding is not None:
            self._write_index()
        self._terminal = None
        return False

    def _snapshot(self, status, percent):
        return {
            'schema': 1, 'job_id': self.job_id, 'tool': self.tool,
            'status': status, 'percent': percent, 'started_at': self.started_at,
            'updated_at': datetime.now(UTC).isoformat(),
        }

    def _write(self, snapshot):
        with _private_folder(self.workspace, 'task-progress', create=True) as folder:
            _replace_json(folder / f'{self.job_id}.json', snapshot)

    def _warn(self, error):
        diagnostics.record('gui.poll_failed', job_id=self.job_id, level='WARNING', error=error)
