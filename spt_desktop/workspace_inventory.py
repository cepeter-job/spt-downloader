"""Read-only desktop result evidence for one taxpayer and tax year."""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal
from xml.etree.ElementTree import ParseError  # nosec B405 - Exception type only; no XML is parsed here.
from zipfile import BadZipFile
import json
import re
import sys

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from coretax_exporter import validate_scope, workbook_proof
from coretax_mpn_export import read_mpn_proof
from .output_windows import locked_file
from .interaction import START_FRAME_LIMIT
from .json_policy import strict_object_pairs
from .paths import (FAKTUR_OUTPUT_FOLDER, KKP_EWS_OUTPUT_FOLDER, SPT_EXPORT_FOLDER,
                    downloads_folder, held_storage_folder)
from .sedotan_kkp_package import check_package
from .inventory_ranking import _selection_latest_iids, _selection_latest_period
from .workspace_evidence import YEAR_ENTRY_LIMIT, hold_workspace_evidence


ResultStatus = Literal['missing', 'unverified', 'receipt', 'partial', 'complete']
_READ_FAILURES = (OSError, ValueError, KeyError, ParseError, BadZipFile, InvalidFileException)
_COVERAGE_MAX_BYTES = 1024 * 1024
_COVERAGE_MAX_RECORDS = 256


@dataclass(frozen=True)
class WorkspaceInventory:
    folder: Path | None = field(default=None, repr=False)
    proof: str | None = field(default=None, repr=False)
    spt: ResultStatus = 'missing'
    mpn: ResultStatus = 'missing'
    faktur: ResultStatus = 'missing'
    kkp_ews: ResultStatus = 'missing'
    receipts: tuple[str, ...] = ()
    consolidation: str | None = field(default=None, repr=False)


def _coverage_path(workspace, npwp, year):
    npwp, year = validate_scope(npwp, year)
    return Path(workspace) / f'spt-coverage-{npwp}-{year}.json'


def remember_consolidation_inventory(workspace, run, job_id, check_cancel):
    """Record latest returns, or an empty invalidation for an incomplete list."""
    from coretax_browser import _atomic_checkpoint

    if run.get('year_basis') != 'period':
        return
    npwp, year = validate_scope(run['npwp'], run['year'])
    path = _coverage_path(workspace, npwp, year)
    required = _latest_required_returns(run, year) if run.get('inventory_complete') is True else []
    packet = {'version': 1, 'scope': [npwp, year, 'period'], 'job_id': job_id, 'required': required}
    if len(json.dumps(packet, ensure_ascii=False, indent=2).encode('utf-8')) > _COVERAGE_MAX_BYTES:
        packet['required'] = []
    check_cancel()
    _atomic_checkpoint(path, packet)


def _latest_required_returns(run, year):
    records = run['records']
    latest, unresolved = _selection_latest_iids(records, str(year))
    if unresolved or len(latest) > _COVERAGE_MAX_RECORDS:
        return []
    required, periods = [], set()
    for ordinal, record in enumerate(records):
        if f'record-{ordinal}' not in latest:
            continue
        meta = record['meta']
        tax = meta['Jenis Pajak']
        period = _selection_latest_period(tax, meta['Masa Pajak'], str(year))
        if period is None or period[0] != year or (tax.casefold(), period) in periods:
            return []
        periods.add((tax.casefold(), period))
        proof = workbook_proof(dict(run, records=[record], complete=False), presentation=False)['records'][0]
        required.append({'record_id': proof['record_id'], 'meta': proof['meta']})
    return required


def read_consolidation_inventory(stack, workspace, npwp, year, inventory_job):
    stream = stack.enter_context(locked_file(_coverage_path(workspace, npwp, year)))
    raw = stream.read(_COVERAGE_MAX_BYTES + 1)
    if len(raw) > _COVERAGE_MAX_BYTES:
        raise ValueError('SPT coverage exceeds its byte budget')
    packet = json.loads(raw, object_pairs_hook=lambda pairs: strict_object_pairs(
        pairs, lambda: ValueError('Duplicate SPT coverage key')))
    if (not isinstance(packet, dict) or set(packet) != {'version', 'scope', 'job_id', 'required'}
            or type(packet['version']) is not int or packet['version'] != 1
            or packet['scope'] != [npwp, year, 'period']
            or not isinstance(packet['job_id'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', packet['job_id'])
            or (inventory_job is not None and inventory_job != packet['job_id'])):
        raise ValueError('Invalid SPT coverage scope')
    return _coverage_records(packet['required']), raw


def _coverage_records(records):
    if not isinstance(records, list) or not 0 < len(records) <= _COVERAGE_MAX_RECORDS:
        raise ValueError('No bounded, complete SPT coverage is available')
    identifiers = set()
    for record in records:
        if (not isinstance(record, dict) or set(record) != {'record_id', 'meta'}
                or not isinstance(record['record_id'], str) or not 0 < len(record['record_id']) <= 512
                or record['record_id'] in identifiers or not isinstance(record['meta'], dict)):
            raise ValueError('Invalid latest SPT identity')
        identifiers.add(record['record_id'])
    return records


@contextmanager
def _checked_workbook(path):
    from .output import _safe_path

    with locked_file(_safe_path(path)) as stream:
        check_package(stream)
        stream.seek(0)
        yield stream


def _mpn_proof(path):
    with _checked_workbook(path) as stream:
        workbook = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
        try:
            return read_mpn_proof(workbook)
        finally:
            workbook.close()


def _read_period_receipt(path, npwp, year):
    from .output import _scope_receipt

    scope, name = _scope_receipt(path, npwp, year, reader=_checked_workbook)
    if scope['year_basis'] != 'period':
        raise ValueError('SPT receipt does not match the tax-period basis')
    return scope, name


def _spt_evidence(folder, npwp, year) -> tuple[ResultStatus, tuple[str, ...]]:
    from .output import _year_receipts

    try:
        receipts = _year_receipts(folder, npwp, year, read_receipt=_read_period_receipt,
                                  entry_limit=YEAR_ENTRY_LIMIT)
        if receipts:
            return 'receipt', tuple(path.relative_to(folder).as_posix() for path, _, _ in receipts)
        for child in folder.iterdir():
            if SPT_EXPORT_FOLDER.fullmatch(child.name):
                return 'unverified', ()
    except _READ_FAILURES:
        return 'unverified', ()
    return 'missing', ()


def _mpn_status(path, npwp, year) -> ResultStatus:
    try:
        path.lstat()
        proof = _mpn_proof(path)
    except FileNotFoundError:
        return 'missing'
    except _READ_FAILURES:
        return 'unverified'
    if proof and proof['scope'] == [npwp, year, 'period']:
        if proof['status'] == 'COMPLETE':
            return 'complete'
        if proof['status'] == 'PARTIAL':
            return 'partial'
    return 'unverified'


def _result_hint(folder) -> ResultStatus:
    try:
        folder.lstat()
    except FileNotFoundError:
        return 'missing'
    return 'unverified'


def inspect_workspace(storage_folder, npwp, year, *, workspace=None) -> WorkspaceInventory:
    """Read local receipts and verify newer scope evidence for consolidation."""
    from .output import _safe_path, taxpayer_directories

    npwp, year = validate_scope(npwp, year)
    invalid = WorkspaceInventory(spt='unverified', mpn='unverified', faktur='unverified', kkp_ews='unverified')
    try:
        storage = _safe_path(storage_folder)
        if not storage.is_dir():
            return invalid
        roots = taxpayer_directories(storage, npwp)
        if not roots:
            return WorkspaceInventory()
        if len(roots) != 1:
            return invalid
        folder = _safe_path(roots[0] / str(year))
        with hold_workspace_evidence(folder) as proof:
            scope = _inspect_year(folder, npwp, year)
            if scope.folder is not None:
                consolidation = _consolidation_proof(workspace, scope, npwp, year)
                scope = replace(scope, proof=proof, consolidation=consolidation)
    except FileNotFoundError:
        return WorkspaceInventory()
    except _READ_FAILURES:
        return invalid
    return scope


def _consolidation_proof(workspace, scope, npwp, year):
    from .sedotan_kkp import _UNREADABLE, hold_consolidation_sources

    if workspace is not None and scope.spt == 'receipt' and scope.mpn == 'complete':
        try:
            with hold_consolidation_sources(workspace, scope.folder, npwp, year) as (proof, _, _):
                return proof
        except (*_UNREADABLE, ParseError, RecursionError):
            pass
    return None


def _inspect_year(folder, npwp, year):
    spt, receipts = _spt_evidence(folder, npwp, year)
    mpn_file = f'MPN_{year}.xlsx'
    mpn = _mpn_status(folder / mpn_file, npwp, year)
    results = WorkspaceInventory(
        spt=spt, mpn=mpn, faktur=_result_hint(folder / FAKTUR_OUTPUT_FOLDER),
        kkp_ews=_result_hint(folder / KKP_EWS_OUTPUT_FOLDER))
    if 'unverified' in (spt, mpn):
        return results
    if mpn in ('complete', 'partial'):
        receipts += (mpn_file,)
    if receipts:
        return replace(results, folder=folder, receipts=receipts)
    return results


def read_workspace_inventory(root):
    """Return a bounded inventory over the owned reader pipe."""
    try:
        line = sys.stdin.readline(START_FRAME_LIMIT + 1)
        if not line.endswith('\n') or len(line.encode('utf-8')) > START_FRAME_LIMIT:
            return 1
        packet = json.loads(line)
        if not isinstance(packet, dict) or set(packet) != {'npwp', 'year', 'storage_folder'}:
            return 1
        if not isinstance(packet['storage_folder'], dict):
            return 1
        with held_storage_folder(root, packet['storage_folder'], downloads_folder) as storage:
            inventory = inspect_workspace(storage, packet['npwp'], packet['year'], workspace=root)
    except (OSError, ValueError):
        return 1
    print(json.dumps({
        'folder': str(inventory.folder) if inventory.folder is not None else None,
        'proof': inventory.proof,
        'spt': inventory.spt, 'mpn': inventory.mpn, 'faktur': inventory.faktur, 'kkp_ews': inventory.kkp_ews,
        'receipts': inventory.receipts,
        'consolidation': inventory.consolidation,
    }, ensure_ascii=False))
    return 0
