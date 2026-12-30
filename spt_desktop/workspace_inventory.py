"""Read-only desktop result evidence for one taxpayer and tax year."""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal
from xml.etree.ElementTree import ParseError  # nosec B405 - Exception type only; no XML is parsed here.
from zipfile import BadZipFile
import json
import sys

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from coretax_exporter import validate_scope
from coretax_mpn_export import read_mpn_proof
from .output_windows import locked_file
from .interaction import START_FRAME_LIMIT
from .paths import (FAKTUR_OUTPUT_FOLDER, KKP_EWS_OUTPUT_FOLDER, SPT_EXPORT_FOLDER,
                    downloads_folder, held_storage_folder)
from .sedotan_kkp_package import check_package
from .workspace_evidence import YEAR_ENTRY_LIMIT, hold_workspace_evidence


ResultStatus = Literal['missing', 'unverified', 'receipt', 'partial', 'complete']
_READ_FAILURES = (OSError, ValueError, KeyError, ParseError, BadZipFile, InvalidFileException)


@dataclass(frozen=True)
class WorkspaceInventory:
    folder: Path | None = field(default=None, repr=False)
    proof: str | None = field(default=None, repr=False)
    spt: ResultStatus = 'missing'
    mpn: ResultStatus = 'missing'
    faktur: ResultStatus = 'missing'
    kkp_ews: ResultStatus = 'missing'
    receipts: tuple[str, ...] = ()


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


def inspect_workspace(storage_folder, npwp, year) -> WorkspaceInventory:
    """Read local receipts; never infer annual coverage from published SPT."""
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
                scope = replace(scope, proof=proof)
    except FileNotFoundError:
        return WorkspaceInventory()
    except _READ_FAILURES:
        return invalid
    return scope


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
            inventory = inspect_workspace(storage, packet['npwp'], packet['year'])
    except (OSError, ValueError):
        return 1
    print(json.dumps({
        'folder': str(inventory.folder) if inventory.folder is not None else None,
        'proof': inventory.proof,
        'spt': inventory.spt, 'mpn': inventory.mpn, 'faktur': inventory.faktur, 'kkp_ews': inventory.kkp_ews,
        'receipts': inventory.receipts,
    }, ensure_ascii=False))
    return 0
