"""Offline worker for the operator-supplied KKP Gabungan template."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import uuid
from zipfile import BadZipFile
from zlib import error as ZipError

from openpyxl import load_workbook
from openpyxl.packaging.core import DocumentProperties
from openpyxl.utils.exceptions import InvalidFileException

from coretax_exporter import read_workbook_proof, workbook_groups
from coretax_resume_layout import summary_scope
from spt_desktop import MergeSedotanStatus
from spt_desktop.audit_program_resume import _period_from_masa
from spt_desktop.output_windows import DirectoryGuard, locked_file, move_no_replace
from spt_desktop.paths import reject_windows_device_component
from spt_desktop.sedotan_kkp_mpn import SCHEDULE_STARTS, InvalidMpnInput, integrate_mpn, read_mpn_source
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
    if model.casefold() == 'normal':
        return (0, '')
    match = re.fullmatch(r'(?:amendment |pembetulan (?:ke-)?)([0-9]+)', model, re.IGNORECASE)
    if match:
        digits = match[1].lstrip('0')
        if digits:
            return len(digits), digits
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
            check_package(stream)
            workbook = load_workbook(stream, read_only=True, keep_links=False)
            try:
                proof = summary_scope(workbook)
                if (proof['npwp'], proof['year'], proof['year_basis']) != (npwp, year, 'period'):
                    raise ValueError('Resume scope differs from the selected taxpayer and year')
                return _index_rows(workbook['Daftar SPT'])
            finally:
                workbook.close()
    except FileNotFoundError:
        return []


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


def _publish(workbook, output, held, cancelled, *, overwrite=False, expected_output_digest=None):
    from spt_desktop.output import _directories

    workbook.properties = DocumentProperties()
    workbook.calculation.fullCalcOnLoad = True
    with tempfile.TemporaryDirectory(prefix='.spt-merge-', dir=output.parent) as staging:
        staged = Path(staging) / 'result.xlsx'
        held.include(_directories(staged.parent))
        backup = None
        old_moved = False
        try:
            workbook.save(staged)
            _check_cancel(cancelled)
            with locked_file(staged) as stream:
                _verify_staged(stream, workbook)
            _check_cancel(cancelled)
            if output.exists():
                if not overwrite:
                    raise ValueError('Existing merge destination requires overwrite consent')
                if expected_output_digest is not None and _sha256_file(output) != expected_output_digest:
                    raise ValueError('Existing merge destination changed after overwrite consent')
                backup = output.parent / f'.spt-previous-sedotan-{uuid.uuid4().hex}'
                move_no_replace(output, backup)
                old_moved = True
            move_no_replace(staged, output)
            with locked_file(output) as stream:
                _verify_staged(stream, workbook)
        except BaseException:
            if old_moved:
                if output.exists():
                    try:
                        output.unlink()
                    except OSError:
                        pass
                if not output.exists() and backup is not None and backup.exists():
                    move_no_replace(backup, output)
            raise
        else:
            if backup is not None:
                try:
                    backup.unlink()
                except OSError:
                    pass
        finally:
            held.release(staged.parent)


def _populate_template(template, sources, npwp, year, output, held, cancelled, mpn_rows,
                       overwrite, expected_output_digest):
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
                 expected_output_digest=expected_output_digest)
    finally:
        workbook.close()


def _validate_paths(scope, template, output, *, overwrite=False, expected_output_digest=None):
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
    if output.exists():
        if not overwrite:
            raise ValueError('Source folder or new destination is unavailable')
        info = output.lstat()
        if (output.is_symlink() or not output.is_file()
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            raise ValueError('Existing merge destination cannot be replaced')
        name = output.name.casefold()
        protected = (
            name == 'resume.xlsx'
            or name == f'mpn_{year}.xlsx'
            or (name.startswith('spt_') and name.endswith('.xlsx'))
            or output.resolve() == template.resolve()
        )
        if protected:
            raise ValueError('Protected source workbook cannot be replaced')
        if expected_output_digest is not None and _sha256_file(output) != expected_output_digest:
            raise ValueError('Existing merge destination changed after overwrite consent')
    return npwp, year


def merge_sedotan(scope, template, output, *, cancelled=lambda: False,
                  overwrite=False, expected_output_digest=None):
    from spt_desktop.output import _directories, _safe_path

    _check_cancel(cancelled)
    scope, template, output = map(_safe_path, (scope, template, output))
    npwp, year = _validate_paths(scope, template, output, overwrite=overwrite,
                                 expected_output_digest=expected_output_digest)
    mpn_path = scope / f'MPN_{year}.xlsx'
    if output.parent == scope and output.name.casefold() == mpn_path.name.casefold():
        raise ValueError('The destination is reserved for the downloaded MPN workbook')
    directories = {}
    for folder in (scope, template.parent, output.parent, *(scope / name for name, _ in _FAMILIES.values())):
        directories.update(_directories(folder))
    with DirectoryGuard() as held:
        held.include(directories)
        try:
            mpn_rows = read_mpn_source(mpn_path, npwp, year)
        except _UNREADABLE as error:
            raise InvalidMpnInput('Downloaded MPN workbook could not be verified') from error
        _check_cancel(cancelled)
        sources = read_sources(scope, npwp, year, cancelled=cancelled)
        try:
            _populate_template(template, sources, npwp, year, output, held, cancelled, mpn_rows,
                              overwrite, expected_output_digest)
        finally:
            for record in sources.values():
                record.workbook.close()
    return MergeSedotanStatus.WITHOUT_MPN if mpn_rows is None else MergeSedotanStatus.WITH_MPN


def main(argv=None):
    parser = argparse.ArgumentParser(description='Merge downloaded SPT into KKP Gabungan')
    parser.add_argument('scope', type=Path)
    parser.add_argument('template', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--watch-parent', action='store_true')
    parser.add_argument('--overwrite', action='store_true')
    parser.add_argument('--expected-output-digest')
    args = parser.parse_args(argv)
    cancelled = threading.Event()
    if args.watch_parent:
        def watch():
            os.read(sys.stdin.fileno(), 1)
            cancelled.set()

        threading.Thread(target=watch, daemon=True).start()
    try:
        result = merge_sedotan(args.scope, args.template, args.output, cancelled=cancelled.is_set,
                              overwrite=args.overwrite,
                              expected_output_digest=args.expected_output_digest)
    except InvalidMpnInput:
        return MergeSedotanStatus.INVALID_MPN
    except _UNREADABLE:
        return MergeSedotanStatus.FAILED
    return result if args.watch_parent else 0


if __name__ == '__main__':
    raise SystemExit(main())
