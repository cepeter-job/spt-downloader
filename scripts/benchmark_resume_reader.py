"""Hosted, synthetic-only benchmark: openpyxl vs python-calamine index reads.

Menjawab pertanyaan "apakah calamine mempercepat pembacaan indeks/verifikasi
resume.xlsx" pada skala 48 SPT dan lebih besar, tanpa mengubah produksi.
Pembacaan hyperlink (verifikasi tautan Daftar SPT) tetap openpyxl karena
calamine tidak mengekspos hyperlink; lengan tersebut diukur sebagai pembanding.
"""
import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RECORDS = (48, 480)
REPETITIONS = 3
CHILD_TIMEOUT = 300
DETAIL_SHEETS = ('SPT Badan', 'SPT PPh 21', 'SPT PPh 15', 'SPT PPh 19', 'SPT PPh 22',
                 'SPT PPh 23', 'SPT PPh 26', 'SPT PPh 4 ayat 2', 'SPT PPh Unifikasi', 'SPT PPN')
MODES = ('openpyxl_index', 'calamine_index', 'openpyxl_links')


def _require(condition, description):
    if not condition:
        raise RuntimeError(description)


def _write_fixture(path, records):
    """Synthetic resume-like workbook: Ringkasan, Daftar SPT with links, detail sheets."""
    from openpyxl import Workbook
    from openpyxl.worksheet.hyperlink import Hyperlink

    book = Workbook()
    summary = book.active
    summary.title = 'Ringkasan'
    summary['A1'] = 'SYNTHETIC'
    listing = book.create_sheet('Daftar SPT')
    for column, header in enumerate(('File', 'Jenis SPT', 'Masa Pajak', 'Status'), 1):
        listing.cell(4, column, header)
    for ordinal in range(1, records + 1):
        sheet = DETAIL_SHEETS[ordinal % len(DETAIL_SHEETS)]
        row = 4 + ordinal
        listing.cell(row, 1, f'{sheet}.xlsx')
        listing.cell(row, 2, sheet)
        listing.cell(row, 3, f'Masa {ordinal}')
        listing.cell(row, 4, 'TERBIT')
        cell = listing.cell(row, 1)
        cell.hyperlink = Hyperlink(ref=cell.coordinate, target=f'{sheet}.xlsx',
                                   location=f"'{sheet}'!A1")
        detail = book.create_sheet(f'{sheet} #{ordinal}')
        detail['A1'] = f'SYNTHETIC {ordinal}'
        for index in range(2, 40):
            detail.cell(index, 1, f'row-{ordinal}-{index}')
            detail.cell(index, 2, index)
    book.save(path)
    return records


def _openpyxl_index(path):
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        names = tuple(book.sheetnames)
        rows = tuple(book['Daftar SPT'].iter_rows(values_only=True))
    finally:
        book.close()
    return names, rows


def _calamine_index(path):
    from python_calamine import CalamineWorkbook

    book = CalamineWorkbook.from_path(path)
    names = tuple(book.sheet_names)
    rows = tuple(book.get_sheet_by_name('Daftar SPT').to_python(skip_empty_area=False))
    return names, rows


def _normalize(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _child(args):
    with tempfile.TemporaryDirectory(prefix='spt-resume-reader-', dir=os.environ['RUNNER_TEMP']) as scratch:
        path = Path(scratch) / 'resume.xlsx'
        records = _write_fixture(path, args.records)
        reference_names, reference_rows = _openpyxl_index(path)
        _require(len(reference_names) == 2 + records and len(reference_rows) == records + 4,
                 'openpyxl-fixture-shape')
        if args.mode == 'calamine_index':
            names, rows = _calamine_index(path)
            _require(names == reference_names, 'calamine-sheet-names')
            _require(tuple(tuple(_normalize(value) for value in row) for row in rows)
                     == tuple(tuple(_normalize(value) for value in row) for row in reference_rows),
                     'calamine-value-agreement')
        started = time.perf_counter()
        if args.mode == 'openpyxl_index':
            _openpyxl_index(path)
        elif args.mode == 'calamine_index':
            _calamine_index(path)
        else:
            from openpyxl import load_workbook

            book = load_workbook(path)
            try:
                listing = book['Daftar SPT']
                links = []
                for ordinal in range(1, records + 1):
                    link = listing.cell(4 + ordinal, 1).hyperlink
                    _require(link is not None and isinstance(link.location, str), 'hyperlink')
                    links.append((link.target, link.location))
            finally:
                book.close()
        elapsed = time.perf_counter() - started
        return {'status': 'ok', 'records': args.records, 'mode': args.mode, 'seconds': elapsed}


def _run_sample(records, mode, repetition):
    command = [sys.executable, '-m', 'scripts.benchmark_resume_reader',
               '--child', '--records', str(records), '--mode', mode]
    row = {'records': records, 'mode': mode, 'repetition': repetition}
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=CHILD_TIMEOUT, check=False)
        if completed.returncode:
            row.update(status='child_failed', returncode=completed.returncode)
        else:
            row.update(json.loads(completed.stdout))
    except subprocess.TimeoutExpired:
        row.update(status='timeout')
    except (ValueError, RuntimeError, OSError):
        row.update(status='invalid_result')
    print('BENCHMARK_SAMPLE ' + json.dumps(row, sort_keys=True), flush=True)
    return row


def _parent(args):
    from spt_desktop.runtime import PYTHON_PROFILES

    _require(platform.python_version() == PYTHON_PROFILES['production'], 'python-profile')
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True,
                            capture_output=True, text=True, timeout=10).stdout.strip()
    _require(commit == os.environ['BENCHMARK_SHA'], 'commit')
    output = args.output
    _require(output is not None and output.resolve().is_relative_to(
        Path(os.environ['RUNNER_TEMP']).resolve()), 'output')
    report = {'schema': 1, 'commit': commit, 'run_id': os.environ['GITHUB_RUN_ID'],
              'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'], 'os': sys.platform,
              'python': platform.python_version(),
              'fixture': 'synthetic resume-like workbook with per-record detail sheets',
              'repetitions': REPETITIONS, 'rows': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    for records in RECORDS:
        for mode in MODES:
            for repetition in range(1, REPETITIONS + 1):
                report['rows'].append(_run_sample(records, mode, repetition))
            output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    lines = ['## Resume reader benchmark', '',
             f"Commit: {commit}; OS: {sys.platform}; Python: {platform.python_version()}."]
    ok = _append_group_summaries(report, lines)
    note = ('calamine_index cross-checks sheet names and every cell value against the '
            'openpyxl read-only result before timing. Hyperlink verification stays on '
            'openpyxl; calamine does not expose hyperlinks.')
    lines += ['', note, 'Synthetic fixture only; no live portal, taxpayer data or production change.']
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')
    return 0 if ok else 1


def _append_group_summaries(report, lines):
    """Append one table row per records/mode group; render missing statistics as n/a."""
    lines += ['', '| Records | Mode | OK | Median s | Max s |',
              '|---:|---|---:|---:|---:|']
    ok = True
    for records in RECORDS:
        for mode in MODES:
            group = [row for row in report['rows'] if row['records'] == records
                     and row['mode'] == mode]
            passed = [row for row in group if row['status'] == 'ok']
            ok = ok and len(passed) == len(group)
            seconds = sorted(row['seconds'] for row in passed)
            median = statistics.median(seconds) if seconds else None
            slowest = max(seconds) if seconds else None
            summary = {'records': records, 'mode': mode, 'ok': f'{len(passed)}/{len(group)}',
                       'median_s': median, 'max_s': slowest}
            print('BENCHMARK_SUMMARY ' + json.dumps(summary, sort_keys=True), flush=True)
            lines.append(f"| {records} | {mode} | {summary['ok']} | "
                         f"{'n/a' if median is None else format(median, '.3f')} | "
                         f"{'n/a' if slowest is None else format(slowest, '.3f')} |")
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--records', type=int, choices=RECORDS)
    parser.add_argument('--mode', choices=MODES)
    args = parser.parse_args()
    _require(os.environ.get('GITHUB_ACTIONS') == 'true' and 'RUNNER_TEMP' in os.environ,
             'GitHub-hosted synthetic benchmark only')
    if args.child:
        _require(args.records is not None and args.mode is not None, 'child-arguments')
        try:
            result = _child(args)
        except (OSError, ValueError, RuntimeError, MemoryError) as error:
            result = {'status': 'refused', 'records': args.records, 'mode': args.mode,
                      'error_type': type(error).__name__}
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0
    return _parent(args)


if __name__ == '__main__':
    raise SystemExit(main())
