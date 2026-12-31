"""Private locked index of verified SPT/MPN/Faktur scope evidence.

The manifest is an index, not the source of truth. Readers must reopen and
validate the named workbooks, CSV audit and resume evidence.
"""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import re
import uuid

from .json_policy import strict_object_pairs
from .output_windows import locked_file
from .profile_lifecycle import _lock, _open_record


COVERAGE_VERSION = 2
COVERAGE_MAX_BYTES = 1024 * 1024
TOOL_NAMES = ('spt', 'mpn', 'faktur')

_JOB_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
_DIGEST = re.compile(r'[0-9a-f]{64}')
_NPWP = re.compile(r'[0-9]{16}')
_YEAR = re.compile(r'[0-9]{4}')
_MAX_RECORDS = 256
_MAX_COUNT = 1_000_000


class ScopeCoverageError(ValueError):
    """The scope coverage manifest is missing required structure or custody."""


def _scope(npwp, year):
    if isinstance(npwp, bool) or not isinstance(npwp, str) or not _NPWP.fullmatch(npwp):
        raise ScopeCoverageError('Invalid scope NPWP')
    if isinstance(year, bool) or not isinstance(year, (str, int)):
        raise ScopeCoverageError('Invalid scope year')
    text = str(year)
    if not _YEAR.fullmatch(text) or not 1900 <= int(text) <= 2100:
        raise ScopeCoverageError('Invalid scope year')
    return npwp, text


def coverage_path(workspace, npwp, year):
    npwp, year = _scope(npwp, year)
    return Path(workspace) / f'scope-coverage-{npwp}-{year}.json'


def _artifact(value, allowed_paths):
    if not isinstance(value, dict) or set(value) != {'path', 'sha256', 'bytes'}:
        raise ScopeCoverageError('Invalid coverage artifact')
    path = value['path']
    digest = value['sha256']
    size = value['bytes']
    if not isinstance(path, str) or not path or len(path) > 260 or '\\' in path or '\x00' in path:
        raise ScopeCoverageError('Invalid coverage artifact path')
    posix = PurePosixPath(path)
    if posix.is_absolute() or '..' in posix.parts or path not in allowed_paths:
        raise ScopeCoverageError('Coverage artifact is outside the selected scope')
    if not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
        raise ScopeCoverageError('Invalid coverage artifact digest')
    if type(size) is not int or isinstance(size, bool) or size <= 0 or size > 10_000_000_000:
        raise ScopeCoverageError('Invalid coverage artifact byte count')
    return value


def _common_section(section):
    if not isinstance(section, dict):
        raise ScopeCoverageError('Coverage section must be an object')
    job_id = section.get('job_id')
    state = section.get('state')
    if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
        raise ScopeCoverageError('Invalid coverage job identifier')
    if state not in ('complete', 'partial'):
        raise ScopeCoverageError('Invalid coverage state')
    return job_id, state


def _validate_spt(section):
    if set(section) != {'job_id', 'state', 'inventory_complete', 'required'}:
        raise ScopeCoverageError('Invalid SPT coverage section')
    _, state = _common_section(section)
    complete_inventory = section['inventory_complete']
    required = section['required']
    if type(complete_inventory) is not bool or not isinstance(required, list):
        raise ScopeCoverageError('Invalid SPT inventory coverage')
    if len(required) > _MAX_RECORDS:
        raise ScopeCoverageError('SPT coverage exceeds its record bound')
    identifiers = set()
    for record in required:
        if not isinstance(record, dict) or set(record) != {'record_id', 'meta'}:
            raise ScopeCoverageError('Invalid latest SPT identity')
        record_id = record['record_id']
        meta = record['meta']
        if (not isinstance(record_id, str) or not 0 < len(record_id) <= 512
                or record_id in identifiers or not isinstance(meta, dict)):
            raise ScopeCoverageError('Invalid latest SPT identity')
        identifiers.add(record_id)
    if state == 'complete':
        if complete_inventory is not True or not required:
            raise ScopeCoverageError('Complete SPT coverage requires full inventory and latest returns')
    elif required:
        raise ScopeCoverageError('Partial SPT coverage cannot carry required returns')


def _validate_mpn(section, year):
    if set(section) != {'job_id', 'state', 'workbook', 'proof_status', 'row_count'}:
        raise ScopeCoverageError('Invalid MPN coverage section')
    _, state = _common_section(section)
    proof_status = section['proof_status']
    row_count = section['row_count']
    if proof_status not in ('COMPLETE', 'PARTIAL'):
        raise ScopeCoverageError('Invalid MPN proof status')
    if (state == 'complete') != (proof_status == 'COMPLETE'):
        raise ScopeCoverageError('MPN coverage state contradicts its proof')
    if type(row_count) is not int or isinstance(row_count, bool) or not 0 <= row_count <= _MAX_COUNT:
        raise ScopeCoverageError('Invalid MPN row count')
    _artifact(section['workbook'], {f'MPN_{year}.xlsx'})


def _validate_faktur(section, year):
    if set(section) != {
            'job_id', 'state', 'audit', 'workbook', 'audit_complete',
            'month_role_rows', 'complete_rows', 'empty_rows', 'partial_rows'}:
        raise ScopeCoverageError('Invalid Faktur coverage section')
    _, state = _common_section(section)
    audit_path = f'Detail Faktur/Audit_Faktur.csv'
    workbook_path = f'Detail Faktur/Faktur Gabungan.xlsx'
    _artifact(section['audit'], {audit_path})
    workbook = section['workbook']
    if workbook is not None:
        _artifact(workbook, {workbook_path})
    audit_complete = section['audit_complete']
    month_role_rows = section['month_role_rows']
    complete_rows = section['complete_rows']
    empty_rows = section['empty_rows']
    partial_rows = section['partial_rows']
    counts = (month_role_rows, complete_rows, empty_rows, partial_rows)
    if (type(audit_complete) is not bool
            or any(type(value) is not int or isinstance(value, bool) or not 0 <= value <= 24
                   for value in counts)):
        raise ScopeCoverageError('Invalid Faktur audit counts')
    if month_role_rows != 24 or complete_rows + empty_rows + partial_rows != 24:
        raise ScopeCoverageError('Faktur audit matrix must contain exactly 24 month/role rows')
    if audit_complete != (partial_rows == 0):
        raise ScopeCoverageError('Faktur audit completion contradicts its row counts')
    if state == 'complete' and (not audit_complete or workbook is None or partial_rows != 0):
        raise ScopeCoverageError('Complete Faktur coverage requires audit and workbook')
    if state == 'partial' and audit_complete and workbook is not None:
        raise ScopeCoverageError('Complete Faktur evidence cannot be marked partial')


def validate_section(tool, section, npwp, year):
    _, year = _scope(npwp, year)
    if tool == 'spt':
        _validate_spt(section)
    elif tool == 'mpn':
        _validate_mpn(section, year)
    elif tool == 'faktur':
        _validate_faktur(section, year)
    else:
        raise ScopeCoverageError('Unknown coverage tool')


def _validate_packet(packet, npwp, year):
    npwp, year = _scope(npwp, year)
    if not isinstance(packet, dict) or set(packet) != {'version', 'scope', 'tools'}:
        raise ScopeCoverageError('Invalid scope coverage manifest')
    if type(packet['version']) is not int or packet['version'] != COVERAGE_VERSION:
        raise ScopeCoverageError('Unsupported scope coverage version')
    if packet['scope'] != [npwp, year, 'period']:
        raise ScopeCoverageError('Scope coverage scope mismatch')
    tools = packet['tools']
    if not isinstance(tools, dict) or not tools:
        raise ScopeCoverageError('Scope coverage has no tool sections')
    if any(tool not in TOOL_NAMES for tool in tools):
        raise ScopeCoverageError('Unknown scope coverage tool')
    for tool, section in tools.items():
        validate_section(tool, section, npwp, year)
    return packet


def _parse(raw, npwp, year):
    try:
        packet = json.loads(raw, object_pairs_hook=lambda pairs: strict_object_pairs(
            pairs, lambda: ScopeCoverageError('Duplicate scope coverage key')))
    except ScopeCoverageError:
        raise
    except (ValueError, TypeError) as error:
        raise ScopeCoverageError('Invalid scope coverage JSON') from error
    return _validate_packet(packet, npwp, year)


def _read_bounded(path):
    with locked_file(path) as stream:
        raw = stream.read(COVERAGE_MAX_BYTES + 1)
    if len(raw) > COVERAGE_MAX_BYTES:
        raise ScopeCoverageError('Scope coverage exceeds its byte budget')
    return raw


def read_scope_coverage(workspace, npwp, year):
    path = coverage_path(workspace, npwp, year)
    try:
        raw = _read_bounded(path)
    except FileNotFoundError:
        return None
    return _parse(raw, npwp, year)


def read_scope_coverage_locked(stack: ExitStack, workspace, npwp, year):
    path = coverage_path(workspace, npwp, year)
    stream = stack.enter_context(locked_file(path))
    raw = stream.read(COVERAGE_MAX_BYTES + 1)
    if len(raw) > COVERAGE_MAX_BYTES:
        raise ScopeCoverageError('Scope coverage exceeds its byte budget')
    return _parse(raw, npwp, year), raw


def _atomic_write(path, packet):
    data = json.dumps(packet, ensure_ascii=False, indent=2).encode('utf-8')
    if len(data) > COVERAGE_MAX_BYTES:
        raise ScopeCoverageError('Scope coverage exceeds its byte budget')
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


@contextmanager
def _update_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + '.lock')
    descriptor = None
    try:
        try:
            descriptor = _open_record(lock_path, exclusive=True)
        except FileExistsError:
            descriptor = _open_record(lock_path)
        _lock(descriptor)
        yield
    finally:
        if descriptor is not None:
            try:
                _lock(descriptor, unlock=True)
            except OSError:
                pass
            os.close(descriptor)


def update_tool_section(workspace, npwp, year, tool, section):
    npwp, year = _scope(npwp, year)
    if tool not in TOOL_NAMES:
        raise ScopeCoverageError('Unknown coverage tool')
    validate_section(tool, section, npwp, year)
    path = coverage_path(workspace, npwp, year)
    with _update_lock(path):
        if path.exists():
            packet = _parse(_read_bounded(path), npwp, year)
        else:
            packet = {
                'version': COVERAGE_VERSION,
                'scope': [npwp, year, 'period'],
                'tools': {},
            }
        packet['tools'][tool] = section
        _validate_packet(packet, npwp, year)
        _atomic_write(path, packet)
    return packet
