"""Read-only desktop result evidence for one taxpayer and tax year."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from hashlib import file_digest
from pathlib import Path
from typing import Literal
from xml.etree.ElementTree import ParseError  # nosec B405 - Exception type only; no XML is parsed here.
from zipfile import BadZipFile
import json
import os
import sys

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from coretax_exporter import validate_scope, workbook_proof
from coretax_mpn_export import read_mpn_proof
from . import scope_coverage
from .faktur_receipt import hold_faktur_receipt, verify_faktur_folder
from .output_windows import locked_file
from .interaction import START_FRAME_LIMIT
from .paths import (FAKTUR_AUDIT_NAME, FAKTUR_OUTPUT_FOLDER, FAKTUR_WORKBOOK_NAME,
                    KKP_EWS_MONITOR, KKP_EWS_OUTPUT_FOLDER, SPT_EXPORT_FOLDER,
                    downloads_folder, held_storage_folder, valid_kkp_ews_output)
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
    blockers: tuple[str, ...] = ()


def remember_consolidation_inventory(workspace, run, job_id, check_cancel):
    """Record latest returns in the unified v2 SPT coverage section."""
    if run.get('year_basis') != 'period':
        return
    npwp, year = validate_scope(run['npwp'], run['year'])
    required = _latest_required_returns(run, year) if run.get('inventory_complete') is True else []
    inventory_complete = run.get('inventory_complete') is True
    packet = {'version': 2, 'scope': [npwp, year, 'period'], 'required': required}
    if len(json.dumps(packet, ensure_ascii=False, indent=2).encode('utf-8')) > _COVERAGE_MAX_BYTES:
        required = []
    section = {
        'job_id': job_id,
        'state': 'complete' if inventory_complete and required else 'partial',
        'inventory_complete': inventory_complete,
        'required': required,
    }
    check_cancel()
    scope_coverage.update_tool_section(workspace, npwp, year, 'spt', section)


def remember_mpn_coverage(workspace, year_folder, npwp, year, job_id, check_cancel):
    """Bind the published MPN workbook and embedded proof into v2 coverage."""
    npwp, year = validate_scope(npwp, year)
    workbook_path = Path(year_folder) / f'MPN_{year}.xlsx'
    try:
        proof, workbook_digest, workbook_bytes = _mpn_proof_fingerprint(workbook_path)
    except _READ_FAILURES as error:
        raise ValueError('MPN coverage proof is invalid') from error
    if not proof or proof.get('scope') != [npwp, year, 'period'] or proof.get('status') not in (
            'COMPLETE', 'PARTIAL'):
        raise ValueError('MPN coverage proof is invalid')
    check_cancel()
    section = {
        'job_id': job_id,
        'state': 'complete' if proof['status'] == 'COMPLETE' else 'partial',
        'workbook': {
            'path': f'MPN_{year}.xlsx',
            'sha256': workbook_digest,
            'bytes': workbook_bytes,
        },
        'proof_status': proof['status'],
        'row_count': len(proof['rows']),
    }
    scope_coverage.update_tool_section(workspace, npwp, year, 'mpn', section)


def remember_faktur_coverage(workspace, faktur_folder, npwp, year, job_id, check_cancel):
    """Bind verified published Faktur audit/workbook bytes into v2 coverage."""
    npwp, year = validate_scope(npwp, year)
    with ExitStack() as stack:
        receipt = hold_faktur_receipt(stack, faktur_folder, npwp, year)
        check_cancel()
        workbook = None
        if receipt.workbook_sha256 is not None:
            workbook = {
                'path': f'{FAKTUR_OUTPUT_FOLDER}/{FAKTUR_WORKBOOK_NAME}',
                'sha256': receipt.workbook_sha256,
                'bytes': receipt.workbook_bytes,
            }
        section = {
            'job_id': job_id,
            'state': 'complete' if receipt.audit_complete and workbook is not None else 'partial',
            'audit': {
                'path': f'{FAKTUR_OUTPUT_FOLDER}/{FAKTUR_AUDIT_NAME}',
                'sha256': receipt.audit_sha256,
                'bytes': receipt.audit_bytes,
            },
            'workbook': workbook,
            'audit_complete': receipt.audit_complete,
            'month_role_rows': receipt.month_role_rows,
            'complete_rows': receipt.complete_rows,
            'empty_rows': receipt.empty_rows,
            'partial_rows': receipt.partial_rows,
        }
        scope_coverage.update_tool_section(workspace, npwp, year, 'faktur', section)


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


def read_consolidation_inventory(stack, workspace, npwp, year):
    packet, raw = scope_coverage.read_scope_coverage_locked(stack, workspace, npwp, year)
    section = packet.get('tools', {}).get('spt')
    if not isinstance(section, dict):
        raise FileNotFoundError('SPT coverage section is missing')
    return _coverage_records(section.get('required')), raw, packet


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
    proof, _digest, _size = _mpn_proof_fingerprint(path)
    return proof


def _mpn_proof_fingerprint(path):
    from .output import _safe_path

    with locked_file(_safe_path(path)) as stream:
        check_package(stream)
        stream.seek(0)
        workbook_digest = file_digest(stream, 'sha256').hexdigest()
        workbook_bytes = os.fstat(stream.fileno()).st_size
        stream.seek(0)
        workbook = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
        try:
            proof = read_mpn_proof(workbook)
        finally:
            workbook.close()
    return proof, workbook_digest, workbook_bytes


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


def _kkp_ews_status(folder, downloads) -> ResultStatus:
    path = folder / KKP_EWS_OUTPUT_FOLDER
    try:
        path.lstat()
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unverified'
    try:
        if not valid_kkp_ews_output(path, downloads, '0' * 32):
            return 'unverified'
        from .kkp_monitor import read_monitor
        read_monitor(path / KKP_EWS_MONITOR, lambda: False)
    except (OSError, ValueError, RuntimeError):
        return 'unverified'
    return 'complete'


def _faktur_section_matches(section, receipt):
    audit = section.get('audit') if isinstance(section, dict) else None
    workbook = section.get('workbook') if isinstance(section, dict) else None
    return (
        isinstance(section, dict)
        and section.get('state') == 'complete'
        and section.get('audit_complete') is True
        and section.get('month_role_rows') == receipt.month_role_rows
        and section.get('complete_rows') == receipt.complete_rows
        and section.get('empty_rows') == receipt.empty_rows
        and section.get('partial_rows') == receipt.partial_rows
        and isinstance(audit, dict)
        and audit.get('sha256') == receipt.audit_sha256
        and audit.get('bytes') == receipt.audit_bytes
        and isinstance(workbook, dict)
        and workbook.get('sha256') == receipt.workbook_sha256
        and workbook.get('bytes') == receipt.workbook_bytes
    )


def _faktur_evidence(folder, workspace, npwp, year):
    faktur_folder = folder / FAKTUR_OUTPUT_FOLDER
    if not faktur_folder.is_dir():
        return 'missing', (), 'faktur_missing'
    try:
        receipt = verify_faktur_folder(faktur_folder, npwp, year)
    except _READ_FAILURES:
        return 'unverified', (), 'faktur_workbook_invalid'
    receipts = [f'{FAKTUR_OUTPUT_FOLDER}/{FAKTUR_AUDIT_NAME}']
    if receipt.workbook_sha256 is not None:
        receipts.append(f'{FAKTUR_OUTPUT_FOLDER}/{FAKTUR_WORKBOOK_NAME}')
    if not receipt.audit_complete:
        return 'partial', tuple(receipts), 'faktur_audit_incomplete'
    try:
        packet = scope_coverage.read_scope_coverage(workspace, npwp, year) if workspace else None
        section = (packet or {}).get('tools', {}).get('faktur')
    except (OSError, ValueError):
        section = None
    if not isinstance(section, dict):
        return 'unverified', (), 'faktur_coverage_missing'
    if not _faktur_section_matches(section, receipt):
        return 'unverified', (), 'faktur_coverage_digest_mismatch'
    return 'complete', tuple(receipts), None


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
            scope = _inspect_year(folder, npwp, year, workspace, storage)
            if scope.folder is not None:
                consolidation, blockers = _consolidation_proof(workspace, scope, npwp, year)
                scope = replace(scope, proof=proof, consolidation=consolidation,
                                blockers=blockers)
    except FileNotFoundError:
        return WorkspaceInventory()
    except _READ_FAILURES:
        return invalid
    return scope


def _source_blockers(scope, faktur_blocker=None):
    blockers = []
    if scope.spt != 'receipt':
        blockers.append('spt_receipt_missing')
    if scope.mpn == 'missing':
        blockers.append('mpn_missing')
    elif scope.mpn != 'complete':
        blockers.append('mpn_proof_incomplete')
    if scope.faktur != 'complete':
        blockers.append(faktur_blocker or {
            'missing': 'faktur_missing',
            'partial': 'faktur_audit_incomplete',
        }.get(scope.faktur, 'faktur_coverage_missing'))
    return tuple(blockers)


def _consolidation_proof(workspace, scope, npwp, year):
    from .sedotan_kkp import ConsolidationGateError, _UNREADABLE, hold_consolidation_sources

    blockers = scope.blockers
    if blockers or workspace is None:
        return None, blockers
    try:
        with hold_consolidation_sources(workspace, scope.folder, npwp, year) as (proof, _, _):
            return proof, ()
    except ConsolidationGateError as error:
        return None, (error.code,)
    except (*_UNREADABLE, ParseError, RecursionError):
        return None, ('consolidation_unavailable',)


def _inspect_year(folder, npwp, year, workspace=None, downloads=None):
    spt, receipts = _spt_evidence(folder, npwp, year)
    mpn_file = f'MPN_{year}.xlsx'
    mpn = _mpn_status(folder / mpn_file, npwp, year)
    faktur, faktur_receipts, faktur_blocker = _faktur_evidence(
        folder, workspace, npwp, year)
    results = WorkspaceInventory(
        spt=spt, mpn=mpn, faktur=faktur,
        kkp_ews=_kkp_ews_status(folder, downloads))
    results = replace(results, blockers=_source_blockers(results, faktur_blocker))
    if 'unverified' in (spt, mpn):
        return results
    receipts = list(receipts)
    if mpn in ('complete', 'partial'):
        receipts.append(mpn_file)
    receipts.extend(faktur_receipts)
    if receipts or results.kkp_ews == 'complete':
        return replace(results, folder=folder, receipts=tuple(receipts))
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
        'blockers': inventory.blockers,
    }, ensure_ascii=False))
    return 0
