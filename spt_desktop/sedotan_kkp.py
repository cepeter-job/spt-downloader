"""Offline worker for the operator-supplied KKP Gabungan template."""

import argparse
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
from zipfile import BadZipFile
from zlib import error as ZipError

from openpyxl import load_workbook
from openpyxl.packaging.core import DocumentProperties
from openpyxl.utils.exceptions import InvalidFileException

from coretax_exporter import read_workbook_proof, workbook_groups
from coretax_resume_layout import summary_scope
from spt_desktop import MergeSedotanStatus
from spt_desktop.inventory_ranking import _selection_latest_period, _selection_model_key
from spt_desktop.output_windows import (DirectoryGuard, delete_verified, locked_file,
                                        move_no_replace)
from spt_desktop.paths import FAKTUR_OUTPUT_FOLDER, reject_windows_device_component
from spt_desktop.sedotan_kkp_mpn import (SCHEDULE_STARTS, InvalidMpnInput, checked_mpn_rows,
                                       integrate_mpn, read_mpn_source)
from spt_desktop.sedotan_kkp_package import check_package
from spt_desktop.sedotan_kkp_projection import _REVIEW_SHEETS, populate, source_layout_matches

_FAMILIES = {
    'PPh Badan': ('', 'SPT_Badan'),
    'PPh Pasal 21/26': ('SPT Masa 21', 'SPT_21'),
    'PPh Unifikasi': ('SPT Masa Unifikasi', 'SPT_Unifikasi'),
    'PPN': ('SPT Masa PPN', 'SPT_PPN'),
}
_UNREADABLE = (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError,
               RuntimeError, InvalidFileException, BadZipFile, ZipError, SyntaxError)


class ConsolidationGateError(ValueError):
    """A fixed-code coverage/source gate refused KKP consolidation."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


_PERIOD = re.compile(r'([0-9]{4})-(0[1-9]|1[0-2])')
_MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
           'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')
_MONTH_TEXT = {name.lower(): number for number, name in enumerate(_MONTHS, 1)}
_MIGRATION_MONTHS = re.compile(r'(0[1-9]|1[0-2])(0[1-9]|1[0-2])((?:19|20|21)[0-9]{2})')


def _period_from_masa(value):
    """Return one 'YYYY-MM' for an unambiguous single-month masa text.

    Ranges, annual years, migration spans and unknown text return None.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    literal = _PERIOD.fullmatch(text)
    if literal:
        return text
    match = _MIGRATION_MONTHS.fullmatch(text)
    if match and match[1] == match[2]:
        return f'{match[3]}-{match[1]}'
    parts = text.rsplit(' ', 1)
    if len(parts) == 2 and re.fullmatch(r'(?:19|20|21)[0-9]{2}', parts[1]):
        month = _MONTH_TEXT.get(parts[0].lower())
        if month is not None:
            return f'{parts[1]}-{month:02d}'
    return None


@dataclass
class Return:
    relative_path: Path
    meta: dict
    workbook: object
    rank: tuple


@dataclass(frozen=True)
class IndexEntry:
    family: str
    kind: str
    period: str
    model: str
    receipt: str
    submitted: str
    status: str

    def matches(self, meta):
        return (self.status == 'OK'
                and (self.kind, self.receipt, self.submitted) == tuple(
                    meta.get(key) for key in ('Jenis Surat Pemberitahuan Pajak',
                                              'Nomor Bukti Penerimaan', 'Tanggal Submit SPT')))


class _SourceBudgetExceeded(ValueError):
    pass


@dataclass
class _SourceBudget:
    remaining_bytes: int = 64 * 1024 * 1024
    remaining_cells: int = 500_000

    def consume(self, size, cells):
        if size > self.remaining_bytes or cells > self.remaining_cells:
            raise _SourceBudgetExceeded('Combined SPT workbooks exceed the KKP merge budget')
        self.remaining_bytes -= size
        self.remaining_cells -= cells


def _check_cancel(cancelled):
    if cancelled():
        raise InterruptedError('KKP merge cancelled')


def _sha256_file(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


_REPLACE_JOURNAL = 'replace-journal.json'
_REPLACE_LOCK = '.spt-sedotan-replace.lock'
_STAGING_PREFIX = '.spt-merge-'
_STAGING_NAME = re.compile(r'\.spt-merge-[A-Za-z0-9_-]+')
_CONSENT_DIGEST = re.compile(r'[0-9a-f]{64}')
_JOURNAL_STATES = {'prepared', 'displaced', 'installed', 'committed'}
_JOURNAL_KEYS = {'schema', 'npwp', 'year', 'output', 'backup', 'staged',
                 'old_digest', 'new_digest', 'old_state', 'new_state', 'state'}


def _write_replace_journal(path, value):
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _read_replace_journal(path):
    with locked_file(path) as stream:
        value = json.loads(stream.read().decode('utf-8'))
    if not isinstance(value, dict) or value.get('schema') != 1:
        raise ValueError('Invalid Sedotan replacement journal')
    return value


@contextmanager
def _transaction_fence(parent):
    from spt_desktop.output import _directories, _identity, _safe_path

    parent = _safe_path(parent)
    directories = _directories(parent)
    with DirectoryGuard() as guard:
        guard.include(directories)
        lock_path = parent / _REPLACE_LOCK
        with lock_path.open('a+b') as lock:
            lock.seek(0)
            _safe_path(lock_path)
            if _identity(os.fstat(lock.fileno())) != _identity(lock_path.lstat()):
                raise ValueError('Sedotan replacement lock path identity changed')
            if sys.platform == 'win32':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            guard.include(_directories(parent))
            yield guard, directories


def _delete_owned(path, expected_state):
    from spt_desktop.output import _safe_path

    path = _safe_path(path)
    # output_windows.delete_verified raises ENOTSUP off Windows. Sedotan
    # replacement cleanup must fail closed there instead of pathname unlinking.
    delete_verified(path, tuple(expected_state))


def _validate_journal_location(parent, journal_path):
    from spt_desktop.output import _safe_path

    parent = _safe_path(parent)
    journal_path = _safe_path(journal_path)
    staging = journal_path.parent
    if (journal_path.name != _REPLACE_JOURNAL or staging.parent != parent
            or _STAGING_NAME.fullmatch(staging.name) is None
            or not staging.is_dir() or not journal_path.is_file()):
        raise ValueError('Invalid Sedotan replacement journal path')
    return staging, staging / 'previous.xlsx', staging / 'result.xlsx'


def _journal_state(value, digest):
    if (not isinstance(value, list) or len(value) != 5
            or any(type(item) is not int for item in value[:4])
            or any(item < 0 for item in value[:4]) or value[1] <= 0
            or not isinstance(value[4], str) or not _CONSENT_DIGEST.fullmatch(value[4])
            or value[4] != digest):
        raise ValueError('Invalid Sedotan replacement journal identity')
    return tuple(value)


def _journal_scope_matches(data, output, npwp, year, staging, backup, staged):
    from spt_desktop.output import _safe_path

    if (not isinstance(data, dict) or set(data) != _JOURNAL_KEYS
            or type(data.get('schema')) is not int or data['schema'] != 1):
        raise ValueError('Invalid Sedotan replacement journal')
    if (not isinstance(data.get('npwp'), str) or not re.fullmatch(r'[0-9]{16}', data['npwp'])
            or type(data.get('year')) is not int or not 1900 <= data['year'] <= 2100):
        raise ValueError('Invalid Sedotan replacement journal scope')
    if data['npwp'] != npwp or data['year'] != year:
        return False
    if not isinstance(data.get('output'), str) or _safe_path(data['output']) != output:
        return False
    if (data.get('backup') != str(backup) or data.get('staged') != str(staged)
            or data.get('state') not in _JOURNAL_STATES
            or not _CONSENT_DIGEST.fullmatch(data.get('old_digest', ''))
            or not _CONSENT_DIGEST.fullmatch(data.get('new_digest', ''))):
        raise ValueError('Sedotan replacement journal is not bound to its private staging children')
    _journal_state(data.get('old_state'), data['old_digest'])
    _journal_state(data.get('new_state'), data['new_digest'])
    return True


def _release_empty_staging(held, directories, staging):
    try:
        held.release(staging)
    except (OSError, ValueError):
        return False
    directories.pop(str(staging), None)
    try:
        staging.rmdir()
    except OSError:
        return False
    return True


@dataclass
class _RecoveryJob:
    output: Path
    held: object
    directories: dict
    staging: Path
    backup: Path
    staged: Path
    journal_path: Path
    old_state: tuple
    new_state: tuple
    state: str
    output_fp: object
    backup_fp: object
    staged_fp: object


def _recovery_delete_staged(job):
    if not job.staged.exists():
        return
    if job.staged_fp != job.new_state:
        raise ValueError('Sedotan staged recovery identity changed; recovery retained')
    _delete_owned(job.staged, job.new_state)


def _recovery_installed(job):
    from spt_desktop.output import _fingerprint

    if not (job.output_fp == job.new_state
            and (not job.backup.exists() or job.backup_fp == job.old_state)):
        return False
    # Hold deny-write/delete custody of the installed output through old
    # backup/journal cleanup; re-check identity after the lock is acquired.
    with locked_file(job.output):
        if _fingerprint(job.output) != job.new_state:
            raise ValueError('Sedotan installed output changed before recovery cleanup')
        _recovery_delete_staged(job)
        if job.backup.exists():
            _delete_owned(job.backup, job.old_state)
        _delete_owned(job.journal_path, _fingerprint(job.journal_path))
    _release_empty_staging(job.held, job.directories, job.staging)
    return True


@contextmanager
def _hold_restored_output(output, old_state):
    from spt_desktop.output import _fingerprint

    with locked_file(output):
        if _fingerprint(output) != old_state:
            raise ValueError('Recovered Sedotan output differs from its backup; recovery retained')
        yield


def _recovery_cleanup_restored(job):
    from spt_desktop.output import _fingerprint

    with _hold_restored_output(job.output, job.old_state):
        _recovery_delete_staged(job)
        _delete_owned(job.journal_path, _fingerprint(job.journal_path))
    _release_empty_staging(job.held, job.directories, job.staging)


def _recovery_restore(job):
    if not (job.output_fp is None and job.backup_fp == job.old_state
            and job.state in ('prepared', 'displaced', 'installed')):
        return False
    # Restore and verify the old output before discarding the staged replacement.
    # Deleting first could leave no recoverable workbook if backup custody changes.
    move_no_replace(job.backup, job.output)
    _recovery_cleanup_restored(job)
    raise InterruptedError('Interrupted Sedotan replacement was rolled back; re-run the merge')


def _recovery_restored(job):
    if not (job.output_fp == job.old_state and not job.backup.exists()
            and job.state in ('displaced', 'installed')):
        return False
    _recovery_cleanup_restored(job)
    raise InterruptedError('Interrupted Sedotan replacement was rolled back; re-run the merge')


def _recovery_prepared(job):
    if not (job.state == 'prepared' and job.output_fp == job.old_state
            and not job.backup.exists()):
        return False
    _recovery_cleanup_restored(job)
    return True


def _recover_replacements(parent, output, npwp, year, held, directories):
    from spt_desktop.output import _check_directories, _directories, _fingerprint, _safe_path

    parent = _safe_path(parent)
    output = _safe_path(output)
    for journal_path in sorted(parent.glob(f'{_STAGING_PREFIX}*/{_REPLACE_JOURNAL}')):
        journal_path = _safe_path(journal_path)
        staging, backup, staged = _validate_journal_location(parent, journal_path)
        data = _read_replace_journal(journal_path)
        if not _journal_scope_matches(data, output, npwp, year, staging, backup, staged):
            continue

        _check_directories(directories)
        staging_directories = _directories(staging)
        held.include(staging_directories)
        directories.update(staging_directories)

        old_state = tuple(data['old_state'])
        new_state = tuple(data['new_state'])
        output_fp = _fingerprint(output) if output.exists() else None
        backup_fp = _fingerprint(backup) if backup.exists() else None
        staged_fp = _fingerprint(staged) if staged.exists() else None
        job = _RecoveryJob(
            output, held, directories, staging, backup, staged, journal_path,
            old_state, new_state, data['state'], output_fp, backup_fp, staged_fp)

        if _recovery_installed(job):
            continue
        _recovery_restore(job)
        _recovery_restored(job)
        if _recovery_prepared(job):
            continue
        raise ValueError('Interrupted Sedotan replacement conflict; keep recovery files')


def _month(family, period, year):
    if family == 'PPh Badan':
        if period in (str(year), f'Januari - Desember {year}', f'0112{year}'):
            return 0
        return None
    normalized = _period_from_masa(period)
    if normalized is not None and normalized.startswith(f'{year}-'):
        return int(normalized[-2:])
    return None


def _rank(model):
    key = _selection_model_key(model) if isinstance(model, str) else (2,)
    if key[0] == 0:
        return (0, '')
    if key[0] == 1 and key[2] != '0':
        return key[1:]
    return None


def _read_return(path, scope, npwp, year, family, budget):
    from spt_desktop.output import _safe_path

    with ExitStack() as cleanup:
        with locked_file(_safe_path(path)) as stream:
            budget.consume(*check_package(stream))
            workbook = load_workbook(stream, keep_links=False)
        cleanup.callback(workbook.close)
        proof = read_workbook_proof(workbook)
        if (not proof or proof['npwp'] != npwp or proof['year'] != year
                or proof['year_basis'] != 'period' or len(proof['records']) != 1):
            return None
        record = proof['records'][0]
        meta = record['meta']
        relative = path.relative_to(scope)
        if (meta.get('Jenis Pajak') != family or relative.as_posix() not in workbook_groups(proof)
                or not record['capture_complete']):
            return None
        month = _month(family, meta.get('Masa Pajak'), year)
        rank = _rank(meta.get('Model SPT', ''))
        if month is None or rank is None or not source_layout_matches(workbook, family, npwp):
            return None
        cleanup.pop_all()
        return month, Return(relative, meta, workbook, rank)


def _filename_candidate(path, prefix, family, year):
    parts = path.stem.removeprefix(f'{prefix}_').rsplit('_', 1)
    if len(parts) != 2:
        return None
    period, model = parts
    month, rank = _month(family, period, year), _rank(model)
    return (month, rank) if month is not None and rank is not None else None


def _indexed_candidates(scope, npwp, year):
    index_path = scope / 'resume.xlsx'
    try:
        with locked_file(index_path) as stream:
            return _resume_index_rows(stream, npwp, year)
    except FileNotFoundError:
        return []


def _resume_index_rows(stream, npwp, year):
    check_package(stream)
    workbook = load_workbook(stream, read_only=True, keep_links=False)
    try:
        proof = summary_scope(workbook)
        if (proof['npwp'], proof['year'], proof['year_basis']) != (npwp, year, 'period'):
            raise ValueError('Resume scope differs from the selected taxpayer and year')
        return _index_rows(workbook['Daftar SPT'])
    finally:
        workbook.close()


def _consolidation_period(family, period, year):
    if family not in _FAMILIES or not isinstance(period, str):
        return None
    normalized = _selection_latest_period(family, period.strip(), str(year))
    if normalized is not None:
        if normalized[0] == year:
            return family, 0 if family == 'PPh Badan' else normalized[1]
        return None
    month = _month(family, period, year)
    return (family, month) if month is not None else None


def _index_entry_map(entries, year):
    index = defaultdict(list)
    for entry in entries:
        period = _consolidation_period(entry.family, entry.period, year)
        if period is not None:
            index[period].append((_rank(entry.model), entry))
    return index


def _validate_consolidation_index(index, meta, year):
    period = _consolidation_period(meta.get('Jenis Pajak'), meta.get('Masa Pajak'), year)
    required_rank = _rank(meta.get('Model SPT'))
    seen = set()
    for rank, entry in index.get(period, ()):
        if (rank is None or required_rank is None or rank in seen or rank > required_rank
                or (rank == required_rank and not entry.matches(meta))):
            raise ConsolidationGateError(
                'resume_index_mismatch',
                'Resume index contradicts the required latest SPT workbook')
        seen.add(rank)


def _index_rows(sheet):
    rows = sheet.iter_rows(min_row=5, min_col=2, max_col=9, values_only=True)
    return [IndexEntry(family, kind, period, model, receipt, submitted, status)
            for family, kind, period, model, _, receipt, submitted, status in rows
            if isinstance(family, str) and family in _FAMILIES]


def _candidate_files(scope, year):
    candidates = defaultdict(dict)
    for family, (name, prefix) in _FAMILIES.items():
        folder = scope / name
        for path in folder.glob(f'{prefix}_*.xlsx'):
            candidate = _filename_candidate(path, prefix, family, year)
            if candidate is not None:
                month, rank = candidate
                candidates[family, month][path] = rank
    return candidates


def read_sources(scope, npwp, year, *, cancelled=lambda: False):
    """Select the unique latest provable downloaded return per family and period."""
    candidates = _candidate_files(scope, year)
    index = defaultdict(list)
    unranked = set()
    for entry in _indexed_candidates(scope, npwp, year):
        month = _month(entry.family, entry.period, year)
        if month is None:
            continue
        rank = _rank(entry.model if isinstance(entry.model, str) else '')
        if rank is None:
            unranked.add((entry.family, month))
            continue
        family, period, model = entry.family, entry.period, entry.model
        paths = workbook_groups({'records': [{'meta': {'Jenis Pajak': family, 'Masa Pajak': period,
                                                       'Model SPT': model}}]})
        path = scope / next(iter(paths))
        candidates[family, month][path] = rank
        index[path].append(entry)
    for key in unranked:
        candidates.pop(key, None)
    return _verified_sources(candidates, index, scope, npwp, year, cancelled)


def _verified_sources(candidates, index, scope, npwp, year, cancelled):
    budget = _SourceBudget()
    with ExitStack() as cleanup:
        available = {}
        for key, paths in candidates.items():
            _check_cancel(cancelled)
            highest = max(paths.values())
            latest = [path for path, rank in paths.items() if rank == highest]
            if len(latest) != 1:
                continue
            match = _read_indexed_return(latest[0], index, scope, npwp, year, key, highest, budget)
            if match is not None:
                cleanup.callback(match.workbook.close)
                available[key] = match
        cleanup.pop_all()
    return available


def _read_indexed_return(path, index, scope, npwp, year, key, highest, budget):
    entries = index.get(path, ())
    if entries and (len(entries) != 1 or entries[0].status != 'OK'):
        return None
    try:
        result = _read_return(path, scope, npwp, year, key[0], budget)
    except _SourceBudgetExceeded:
        raise
    except _UNREADABLE:
        return None
    if result is None:
        return None
    month, record = result
    if month == key[1] and record.rank == highest and (not entries or entries[0].matches(record.meta)):
        return record
    record.workbook.close()
    return None


def _consolidation_workbook(folder, name, record):
    path = folder / name
    try:
        path.lstat()
    except FileNotFoundError:
        legacy = workbook_groups({'records': [record]}, legacy=True)
        return folder / next(iter(legacy))
    return path


def _read_consolidation_return(stack, path, expected_record, scope, budget, digest):
    stream = stack.enter_context(locked_file(path))
    budget.consume(*check_package(stream))
    workbook = load_workbook(stream, keep_links=False)
    stack.callback(workbook.close)
    proof = read_workbook_proof(workbook)
    if (not proof or [proof['npwp'], proof['year'], proof['year_basis']] != scope
            or len(proof['records']) != 1):
        raise ValueError('Consolidation workbook does not match the selected scope')
    record = proof['records'][0]
    if (not record['capture_complete'] or not record['sections']
            or record.get('record_id') != expected_record['record_id']
            or record['meta'] != expected_record['meta']
            or record.get('source_status', 'SPT Dilaporkan') != 'SPT Dilaporkan'):
        raise ValueError('A required latest SPT workbook is incomplete or has changed')
    stream.seek(0)
    digest.update(file_digest(stream, 'sha256').digest())
    return record, workbook


def _hold_required_returns(stack, guard, folder, records, scope, digest, cancelled, index):
    from spt_desktop.output import _directories

    sources, verified = {}, []
    budget = _SourceBudget()
    for name, group in workbook_groups({'records': records}).items():
        _check_cancel(cancelled)
        if len(group) != 1:
            raise ValueError('Required latest returns share one workbook path')
        path = _consolidation_workbook(folder, name, group[0])
        guard.include(_directories(path.parent))
        record, workbook = _read_consolidation_return(stack, path, group[0], scope, budget, digest)
        _validate_consolidation_index(index, record['meta'], scope[1])
        verified.append(record)
        meta = record['meta']
        family = meta['Jenis Pajak']
        if family not in _FAMILIES:
            continue
        month = _month(family, meta['Masa Pajak'], scope[1])
        rank = _rank(meta['Model SPT'])
        if (month is None or rank is None or (family, month) in sources
                or not source_layout_matches(workbook, family, scope[0])):
            raise ValueError('Latest SPT cannot be mapped uniquely to the consolidation template')
        sources[family, month] = Return(path.relative_to(folder), meta, workbook, rank)
    if not sources:
        raise ValueError('No supported SPT is available for consolidation')
    return sources, verified


def _coverage_tool(coverage, tool, missing_code):
    tools = coverage.get('tools') if isinstance(coverage, dict) else None
    section = tools.get(tool) if isinstance(tools, dict) else None
    if not isinstance(section, dict):
        raise ConsolidationGateError(missing_code, f'{tool.upper()} coverage is missing')
    return section


def _verify_mpn_gate(coverage, year, actual_digest, monitor_job, *, row_count, actual_bytes):
    section = _coverage_tool(coverage, 'mpn', 'mpn_coverage_missing')
    if section.get('state') != 'complete' or section.get('proof_status') != 'COMPLETE':
        raise ConsolidationGateError('mpn_proof_incomplete', 'MPN coverage is not complete')
    if monitor_job is not None and section.get('job_id') != monitor_job:
        raise ConsolidationGateError('mpn_monitor_incomplete', 'MPN coverage job does not match its monitor')
    artifact = section.get('workbook')
    if (not isinstance(artifact, dict) or artifact.get('path') != f'MPN_{year}.xlsx'
            or artifact.get('sha256') != actual_digest
            or artifact.get('bytes') != actual_bytes
            or section.get('row_count') != row_count):
        raise ConsolidationGateError('mpn_coverage_digest_mismatch',
                                     'MPN workbook proof or metadata changed after coverage was written')


def _verify_faktur_gate(coverage, receipt):
    section = _coverage_tool(coverage, 'faktur', 'faktur_coverage_missing')
    if not receipt.audit_complete:
        raise ConsolidationGateError('faktur_audit_incomplete', 'Faktur audit is not complete')
    if section.get('state') != 'complete' or section.get('audit_complete') is not True:
        raise ConsolidationGateError('faktur_coverage_missing', 'Faktur coverage is not complete')
    audit = section.get('audit')
    workbook = section.get('workbook')
    if (not isinstance(audit, dict) or audit.get('sha256') != receipt.audit_sha256
            or audit.get('bytes') != receipt.audit_bytes
            or not isinstance(workbook, dict)
            or workbook.get('sha256') != receipt.workbook_sha256
            or workbook.get('bytes') != receipt.workbook_bytes
            or section.get('month_role_rows') != receipt.month_role_rows
            or section.get('complete_rows') != receipt.complete_rows
            or section.get('empty_rows') != receipt.empty_rows
            or section.get('partial_rows') != receipt.partial_rows):
        raise ConsolidationGateError('faktur_coverage_digest_mismatch',
                                     'Faktur evidence changed after coverage was written')


def _consolidation_monitor_jobs(workspace, npwp, year):
    from spt_desktop.workspace_evidence import completed_download_monitor

    try:
        spt_job = completed_download_monitor(workspace, npwp, year, 'spt')
    except ValueError as error:
        raise ConsolidationGateError('spt_monitor_incomplete', str(error)) from error
    try:
        mpn_job = completed_download_monitor(workspace, npwp, year, 'mpn')
    except ValueError as error:
        raise ConsolidationGateError('mpn_monitor_incomplete', str(error)) from error
    return spt_job, mpn_job


def _read_gate_coverage(stack, workspace, npwp, year, inventory_job):
    from spt_desktop.workspace_inventory import read_consolidation_inventory

    try:
        records, raw, coverage = read_consolidation_inventory(
            stack, workspace, npwp, year)
    except FileNotFoundError as error:
        raise ConsolidationGateError('spt_coverage_missing', 'SPT coverage is missing') from error
    except ConsolidationGateError:
        raise
    except ValueError as error:
        raise ConsolidationGateError('spt_coverage_invalid', str(error)) from error
    section = coverage.get('tools', {}).get('spt')
    if inventory_job is not None and (
            not isinstance(section, dict) or inventory_job != section.get('job_id')):
        raise ConsolidationGateError(
            'spt_monitor_incomplete',
            'SPT coverage job does not match the completed monitor')
    return records, raw, coverage


def _hold_mpn_gate(stack, coverage, folder, npwp, year, mpn_job):
    mpn_path = folder / f'MPN_{year}.xlsx'
    try:
        mpn = stack.enter_context(locked_file(mpn_path))
    except FileNotFoundError as error:
        raise ConsolidationGateError('mpn_missing', 'MPN workbook is missing') from error
    mpn_bytes = os.fstat(mpn.fileno()).st_size
    mpn_digest = file_digest(mpn, 'sha256').hexdigest()
    mpn.seek(0)
    rows = checked_mpn_rows(mpn, npwp, year)
    mpn.seek(0)
    _verify_mpn_gate(
        coverage, year, mpn_digest, mpn_job,
        row_count=len(rows), actual_bytes=mpn_bytes)
    return rows, mpn_digest


def _hold_faktur_gate(stack, coverage, folder, npwp, year):
    from spt_desktop.faktur_receipt import hold_faktur_receipt

    faktur_folder = folder / FAKTUR_OUTPUT_FOLDER
    if not faktur_folder.is_dir():
        raise ConsolidationGateError('faktur_missing', 'Faktur output folder is missing')
    try:
        receipt = hold_faktur_receipt(stack, faktur_folder, npwp, year)
    except FileNotFoundError as error:
        raise ConsolidationGateError(
            'faktur_workbook_invalid', 'Faktur audit or workbook is missing') from error
    except ValueError as error:
        raise ConsolidationGateError('faktur_workbook_invalid', str(error)) from error
    _verify_faktur_gate(coverage, receipt)
    return receipt


@contextmanager
def hold_consolidation_sources(workspace, folder, npwp, year, *, expected=None, cancelled=lambda: False):
    """Verify exact inventory selection, resume index, MPN and Faktur under custody."""
    from spt_desktop.output import _directories

    with ExitStack() as stack:
        guard = stack.enter_context(DirectoryGuard())
        guard.include(_directories(folder))
        inventory_job, mpn_job = _consolidation_monitor_jobs(workspace, npwp, year)
        records, raw, coverage = _read_gate_coverage(
            stack, workspace, npwp, year, inventory_job)
        resume = stack.enter_context(locked_file(folder / 'resume.xlsx'))
        index = _index_entry_map(_resume_index_rows(resume, npwp, year), year)
        resume.seek(0)
        info = folder.stat()
        digest = sha256(json.dumps((str(folder), info.st_dev, info.st_ino)).encode())
        digest.update(sha256(raw).digest())
        digest.update(file_digest(resume, 'sha256').digest())
        scope = [npwp, year, 'period']
        try:
            sources, _verified = _hold_required_returns(
                stack, guard, folder, records, scope, digest, cancelled, index)
        except ConsolidationGateError:
            raise
        except ValueError as error:
            raise ConsolidationGateError('spt_required_return_changed', str(error)) from error
        _check_cancel(cancelled)
        rows, mpn_digest = _hold_mpn_gate(
            stack, coverage, folder, npwp, year, mpn_job)
        digest.update(bytes.fromhex(mpn_digest))
        faktur_receipt = _hold_faktur_gate(stack, coverage, folder, npwp, year)
        digest.update(bytes.fromhex(faktur_receipt.audit_sha256))
        if faktur_receipt.workbook_sha256 is not None:
            digest.update(bytes.fromhex(faktur_receipt.workbook_sha256))
        proof = digest.hexdigest()
        if expected is not None and expected != proof:
            raise ConsolidationGateError(
                'consolidation_evidence_changed',
                'Consolidation evidence changed since selection')
        yield proof, sources, rows


def _verify_staged(stream, expected):
    check_package(stream)
    workbook = load_workbook(stream, read_only=True, keep_links=False)
    try:
        if workbook.sheetnames != expected.sheetnames or workbook['Induk']['E4'].value != expected['Induk']['E4'].value:
            raise ValueError('Saved KKP workbook differs from the projected workbook')
        if 'MPN' in expected.sheetnames:
            _verify_schedule(workbook['MPN'], expected['MPN'], 1)
            if tuple(expected.sheetnames[:-1]) == _REVIEW_SHEETS:
                for name, start in SCHEDULE_STARTS.items():
                    _verify_schedule(workbook[name], expected[name], start)
    finally:
        workbook.close()


def _populated_cells(row):
    return tuple((cell.column, cell.value, cell.data_type) for cell in row if cell.value not in (None, ''))


def _verify_schedule(actual, expected, start):
    if (actual.max_row, actual.max_column) != (expected.max_row, expected.max_column):
        raise ValueError('Saved KKP MPN schedule dimensions differ from the projection')
    bounds = {'min_row': start, 'max_row': expected.max_row, 'max_col': expected.max_column}
    for saved, projected in zip(actual.iter_rows(**bounds), expected.iter_rows(**bounds), strict=True):
        if _populated_cells(saved) != _populated_cells(projected):
            raise ValueError('Saved KKP MPN schedule differs from the projection')


@dataclass
class _PublishPhase:
    verified: bool = False
    committed: bool = False

    def rollback_allowed(self, old_moved, installed):
        return (old_moved and installed and not self.verified
                and not self.committed)


def _require_publish_consent(output, overwrite, consent_state):
    from spt_desktop.output import _fingerprint

    if not overwrite:
        return
    if consent_state is None or not output.exists() or _fingerprint(output) != consent_state:
        raise ValueError('Existing merge destination changed after overwrite consent')


def _begin_output_replacement(*, output, staged, backup, journal_path, overwrite,
                             expected_output_digest, consent_state, new_state, npwp, year):
    from spt_desktop.output import _fingerprint

    if not overwrite:
        raise ValueError('Existing merge destination requires overwrite consent')
    if not _CONSENT_DIGEST.fullmatch(expected_output_digest or ''):
        raise ValueError('Existing merge destination requires a verified consent digest')
    old_state = _fingerprint(output)
    if (consent_state is None or old_state != consent_state
            or old_state[-1] != expected_output_digest):
        raise ValueError('Existing merge destination changed after overwrite consent')
    journal = {
        'schema': 1, 'npwp': npwp, 'year': year, 'output': str(output),
        'backup': str(backup), 'staged': str(staged),
        'old_digest': expected_output_digest, 'new_digest': new_state[-1],
        'old_state': list(old_state), 'new_state': list(new_state),
        'state': 'prepared',
    }
    _write_replace_journal(journal_path, journal)
    move_no_replace(output, backup)
    backup_state = _fingerprint(backup)
    if backup_state != old_state:
        raise ValueError('Previous output changed during replacement; backup retained')
    if output.exists():
        raise FileExistsError('Concurrent output occupied the replacement gap; recovery retained')
    journal['state'] = 'displaced'
    _write_replace_journal(journal_path, journal)
    return old_state, journal


def _verify_and_commit_output(output, workbook, journal, journal_path, backup, old_state,
                             new_state, phase):
    from spt_desktop.output import _fingerprint

    with locked_file(output) as stream:
        _verify_staged(stream, workbook)
        if _fingerprint(output) != new_state:
            raise ValueError('Published output identity changed during verification')
        phase.verified = True
        if journal is not None:
            journal['state'] = 'committed'
            _write_replace_journal(journal_path, journal)
            # The committed journal is durable before old-backup cleanup. Once this
            # flag is set, rollback must never delete the new output or old backup.
            phase.committed = True
            try:
                if backup.exists():
                    _delete_owned(backup, old_state)
                _delete_owned(journal_path, _fingerprint(journal_path))
            except (OSError, ValueError):
                # Output custody is still held. The verified workbook is committed;
                # retain locked or changed cleanup evidence for restart recovery.
                pass


def _assert_backup_custody(backup, old_state):
    from spt_desktop.output import _fingerprint

    if not backup.exists() or _fingerprint(backup) != old_state:
        raise ValueError('Verified Sedotan backup is unavailable; recovery retained')


def _move_installed_to_recovery_slot(output, staged, new_state):
    from spt_desktop.output import _fingerprint

    move_no_replace(output, staged)
    if not staged.is_file() or _fingerprint(staged) != new_state:
        raise ValueError('Sedotan replacement recovery slot identity changed; recovery retained')


def _reinstate_replacement(output, staged, new_state):
    from spt_desktop.output import _fingerprint

    if output.exists():
        return False
    try:
        move_no_replace(staged, output)
        return output.is_file() and _fingerprint(output) == new_state
    except (OSError, ValueError):
        return False


def _cleanup_rolled_back_output(output, journal_path, old_state, replacement_slot, replacement_state):
    from spt_desktop.output import _fingerprint

    with _hold_restored_output(output, old_state):
        if replacement_slot is not None:
            try:
                if _fingerprint(replacement_slot) != replacement_state:
                    raise ValueError('Retained Sedotan replacement identity changed; recovery retained')
                _delete_owned(replacement_slot, replacement_state)
            except (OSError, ValueError):
                # Old output is restored and verified. Keep the failed replacement
                # and its journal for restart recovery; do not delete the journal
                # while recovery evidence remains.
                return
        try:
            _delete_owned(journal_path, _fingerprint(journal_path))
        except (OSError, ValueError):
            # The restored output is usable; leave the journal for locked cleanup retry.
            pass


def _rollback_failed_install(output, backup, staged, journal_path, old_state, new_state):
    from spt_desktop.output import _fingerprint

    current = _fingerprint(output) if output.exists() else None
    if current is not None and current != new_state:
        raise ValueError('Concurrent output blocks Sedotan rollback; recovery retained')

    # Check backup custody before moving the only installed replacement. The
    # move is a rename to the journaled private staged slot, never a deletion.
    _assert_backup_custody(backup, old_state)
    moved_aside = False
    if current == new_state:
        _move_installed_to_recovery_slot(output, staged, new_state)
        moved_aside = True

    try:
        _assert_backup_custody(backup, old_state)
        move_no_replace(backup, output)
    except BaseException:
        if moved_aside and not output.exists():
            # The backup disappeared or changed before its move, so old output
            # restoration did not start. Put the exact replacement back at the
            # visible path; if that fails it remains in the journaled slot.
            _reinstate_replacement(output, staged, new_state)
        raise

    _cleanup_rolled_back_output(
        output, journal_path, old_state, staged if moved_aside else None, new_state)


def _finish_publish_staging(held, staging, cleanup, journal_path):
    held.release(staging)
    if cleanup:
        try:
            staging.rmdir()
        except OSError:
            # Keep a locked or partially moved child; recovery owns the journal.
            pass
    elif not journal_path.exists():
        shutil.rmtree(staging, ignore_errors=True)


def _publish(workbook, output, held, cancelled, *, overwrite=False, expected_output_digest=None,
              npwp=None, year=None, consent_state=None):
    from spt_desktop.output import _directories, _fingerprint

    _require_publish_consent(output, overwrite, consent_state)

    workbook.properties = DocumentProperties()
    workbook.calculation.fullCalcOnLoad = True
    staging = Path(tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=output.parent))
    staged = staging / 'result.xlsx'
    backup = staging / 'previous.xlsx'
    journal_path = staging / _REPLACE_JOURNAL
    held.include(_directories(staging))
    old_moved = False
    installed = False
    cleanup = False
    phase = _PublishPhase()
    new_state = None
    old_state = None
    journal = None
    try:
        workbook.save(staged)
        _check_cancel(cancelled)
        with locked_file(staged) as stream:
            _verify_staged(stream, workbook)
        _check_cancel(cancelled)
        new_state = _fingerprint(staged)
        if output.exists():
            old_state, journal = _begin_output_replacement(
                output=output, staged=staged, backup=backup, journal_path=journal_path,
                overwrite=overwrite, expected_output_digest=expected_output_digest,
                consent_state=consent_state, new_state=new_state, npwp=npwp, year=year)
            old_moved = True
        elif overwrite:
            raise ValueError('Existing merge destination changed after overwrite consent')
        move_no_replace(staged, output)
        output_state = _fingerprint(output)
        if output_state != new_state:
            raise ValueError('Published output identity changed during replacement')
        installed = True
        if journal is not None:
            journal['state'] = 'installed'
            _write_replace_journal(journal_path, journal)
        _verify_and_commit_output(output, workbook, journal, journal_path, backup,
                                 old_state, new_state, phase)
        cleanup = True
    except BaseException:
        if phase.rollback_allowed(old_moved, installed):
            _rollback_failed_install(output, backup, staged, journal_path, old_state, new_state)
            cleanup = True
        raise
    finally:
        _finish_publish_staging(held, staging, cleanup, journal_path)


def _populate_template(template, sources, npwp, year, output, held, cancelled, mpn_rows,
                       overwrite, expected_output_digest, consent_state=None):
    with locked_file(template) as stream:
        check_package(stream, template=True)
        workbook = load_workbook(stream, keep_links=False, rich_text=True)
    try:
        populate(workbook, sources, npwp, year)
        _check_cancel(cancelled)
        if mpn_rows is not None:
            integrate_mpn(workbook, mpn_rows, npwp, year, cancelled,
                          review=tuple(workbook.sheetnames) == _REVIEW_SHEETS)
        _publish(workbook, output, held, cancelled, overwrite=overwrite,
                 expected_output_digest=expected_output_digest, npwp=npwp, year=year,
                 consent_state=consent_state)
    finally:
        workbook.close()


def _validate_request(scope, template, output):
    match = re.fullmatch(r'([0-9]{16}) - .+', scope.parent.name)
    year_match = re.fullmatch(r'(?:19|20|21)[0-9]{2}', scope.name)
    if (not match or not year_match or output.suffix.lower() != '.xlsx'
            or template.suffix.lower() != '.xlsx'):
        raise ValueError('Invalid taxpayer-year folder or workbook path')
    if not scope.is_dir() or not output.parent.is_dir() or not template.is_file():
        raise ValueError('Source folder or workbook path is unavailable')
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', output.name):
        raise ValueError('Invalid destination workbook filename')
    reject_windows_device_component(output.name)
    npwp, year = match[1], int(scope.name)
    name = output.name.casefold()
    protected_names = {'resume.xlsx', 'sedotan_spt.xlsx', 'sedotan_spt_mpn.xlsx'}
    protected = (
        name in protected_names
        or re.fullmatch(r'mpn_\d{4}\.xlsx', name) is not None
        or (name.startswith('spt_') and name.endswith('.xlsx'))
        or output.resolve() == template.resolve()
        or output.resolve() == (template.parent / 'sedotan_spt_mpn.xlsx').resolve()
    )
    if protected:
        raise ValueError('Protected source workbook cannot be replaced')
    return npwp, year


def _valid_consent_state(value, digest):
    if (not isinstance(value, (list, tuple)) or len(value) != 5
            or any(type(item) is not int for item in value[:4])
            or any(item < 0 for item in value[:4]) or value[1] <= 0
            or not isinstance(value[4], str) or not _CONSENT_DIGEST.fullmatch(value[4])
            or value[4] != digest):
        raise ValueError('Existing merge destination requires a verified consent fingerprint')
    return tuple(value)


def _admit_destination(output, overwrite, expected_output_digest, expected_output_state):
    from spt_desktop.output import _fingerprint

    if not output.exists():
        if overwrite:
            if not _CONSENT_DIGEST.fullmatch(expected_output_digest or ''):
                raise ValueError('Existing merge destination requires a verified consent digest')
            raise ValueError('Existing merge destination changed after overwrite consent')
        return None
    if not overwrite:
        raise ValueError('Source folder or new destination is unavailable')
    info = output.lstat()
    if (output.is_symlink() or not output.is_file()
            or getattr(info, 'st_file_attributes', 0) & 0x400):
        raise ValueError('Existing merge destination cannot be replaced')
    if not _CONSENT_DIGEST.fullmatch(expected_output_digest or ''):
        raise ValueError('Existing merge destination requires a verified consent digest')
    pinned_state = _valid_consent_state(expected_output_state, expected_output_digest)
    consent_state = _fingerprint(output)
    if consent_state != pinned_state:
        raise ValueError('Existing merge destination changed after overwrite consent')
    return consent_state


@contextmanager
def _merge_inputs(scope, npwp, year, mpn_path, cancelled, consolidation):
    if consolidation is not None:
        with _hold_selected_consolidation(consolidation, scope, npwp, year, cancelled) as inputs:
            yield inputs
        return
    try:
        mpn_rows = read_mpn_source(mpn_path, npwp, year)
    except _UNREADABLE as error:
        raise InvalidMpnInput('Downloaded MPN workbook could not be verified') from error
    _check_cancel(cancelled)
    sources = read_sources(scope, npwp, year, cancelled=cancelled)
    try:
        yield sources, mpn_rows
    finally:
        for record in sources.values():
            record.workbook.close()


@contextmanager
def _hold_selected_consolidation(consolidation, scope, npwp, year, cancelled):
    from spt_desktop.output import taxpayer_directories
    from spt_desktop.paths import downloads_folder, held_storage_folder, snapshot_storage_folder

    workspace, expected = consolidation
    snapshot = snapshot_storage_folder(workspace, downloads_folder)
    with held_storage_folder(workspace, snapshot, downloads_folder) as storage:
        if taxpayer_directories(storage, npwp) != [scope.parent]:
            raise ValueError('Consolidation folder differs from the selected storage scope')
        with hold_consolidation_sources(workspace, scope, npwp, year,
                                        expected=expected, cancelled=cancelled) as (_, sources, rows):
            yield sources, rows


def merge_sedotan(scope, template, output, *, cancelled=lambda: False,
                  overwrite=False, expected_output_digest=None, expected_output_state=None,
                  consolidation=None):
    from spt_desktop.output import _directories, _safe_path

    _check_cancel(cancelled)
    scope, template, output = map(_safe_path, (scope, template, output))
    npwp, year = _validate_request(scope, template, output)
    with _transaction_fence(output.parent) as (held, directories):
        _recover_replacements(output.parent, output, npwp, year, held, directories)
        consent_state = _admit_destination(output, overwrite, expected_output_digest,
                                           expected_output_state)
        mpn_path = scope / f'MPN_{year}.xlsx'
        if output.parent == scope and output.name.casefold() == mpn_path.name.casefold():
            raise ValueError('The destination is reserved for the downloaded MPN workbook')
        for folder in (scope, template.parent, output.parent,
                       *(scope / name for name, _ in _FAMILIES.values())):
            directories.update(_directories(folder))
        held.include(directories)
        with _merge_inputs(scope, npwp, year, mpn_path, cancelled, consolidation) as (sources, mpn_rows):
            _populate_template(template, sources, npwp, year, output, held, cancelled, mpn_rows,
                               overwrite, expected_output_digest, consent_state=consent_state)
    return MergeSedotanStatus.WITHOUT_MPN if mpn_rows is None else MergeSedotanStatus.WITH_MPN


def _merge_cli_options(parser, args):
    if (args.workspace is None) != (args.coverage_proof is None):
        parser.error('--workspace and --coverage-proof must be supplied together')
    options = {}
    if args.workspace is not None:
        if not _CONSENT_DIGEST.fullmatch(args.coverage_proof):
            parser.error('--coverage-proof must be a verified fingerprint')
        options['consolidation'] = args.workspace, args.coverage_proof
    return options


def main(argv=None):
    parser = argparse.ArgumentParser(description='Merge downloaded SPT into KKP Gabungan')
    parser.add_argument('scope', type=Path)
    parser.add_argument('template', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--watch-parent', action='store_true')
    parser.add_argument('--overwrite', action='store_true')
    parser.add_argument('--expected-output-digest')
    parser.add_argument('--expected-output-state')
    parser.add_argument('--workspace', type=Path)
    parser.add_argument('--coverage-proof')
    args = parser.parse_args(argv)
    options = _merge_cli_options(parser, args)
    expected_state = None
    if args.overwrite:
        if not _CONSENT_DIGEST.fullmatch(args.expected_output_digest or ''):
            parser.error('--overwrite requires --expected-output-digest')
        if not args.expected_output_state:
            parser.error('--overwrite requires --expected-output-state')
        try:
            expected_state = json.loads(args.expected_output_state)
        except (json.JSONDecodeError, TypeError):
            parser.error('--expected-output-state must be valid JSON')
        if not isinstance(expected_state, list) or len(expected_state) != 5:
            parser.error('--expected-output-state is invalid')
    cancelled = threading.Event()
    if args.watch_parent:
        def watch():
            os.read(sys.stdin.fileno(), 1)
            cancelled.set()

        threading.Thread(target=watch, daemon=True).start()
    try:
        result = merge_sedotan(args.scope, args.template, args.output, cancelled=cancelled.is_set,
                              overwrite=args.overwrite,
                              expected_output_digest=args.expected_output_digest,
                              expected_output_state=expected_state, **options)
    except InvalidMpnInput:
        return MergeSedotanStatus.INVALID_MPN
    except (*_UNREADABLE, RecursionError):
        return MergeSedotanStatus.FAILED
    return result if args.watch_parent else 0


if __name__ == '__main__':
    raise SystemExit(main())
