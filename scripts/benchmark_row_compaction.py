"""Hosted synthetic benchmark for fragmented row compaction (#410/#567).

Compares the legacy repeated-run ``_remove_rows`` deletion path with the bulk
single-pass survivor remap for Corporate ``_compact_layout`` and Masa
``_compact_rows`` on identical synthetic sheets. Each sample runs in its own
process so native peak RSS and ordinary timings stay isolated. Traced samples
use ``tracemalloc`` and never replace untraced timings.
"""
import argparse
import ctypes
import ctypes.wintypes
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import tracemalloc

MIB = 1024 * 1024
COLUMNS = 9
REPETITIONS = 3
CHILD_TIMEOUT = 360
BUDGET_SECONDS = 2400
ENGINES = ('corporate', 'masa')
ALGORITHMS = ('legacy-runs', 'bulk-remap')
CASES = {
    'contiguous-100': ('contiguous', 100),
    'alternating-1000': ('alternating', 1000),
    'alternating-5000': ('alternating', 5000),
    'sparse-10000': ('sparse', 10000),
    'no-delete-10000': ('no-delete', 10000),
}
TRACED_CASES = ('contiguous-100', 'alternating-1000')


def _require(condition, description):
    if not condition:
        raise RuntimeError(description)


def _memory():
    """Return current RSS and lifetime peak RSS in bytes (native OS counters)."""
    if sys.platform == 'win32':
        class Counters(ctypes.Structure):
            _fields_ = [('cb', ctypes.wintypes.DWORD), ('faults', ctypes.wintypes.DWORD),
                        *[(name, ctypes.c_size_t) for name in (
                            'peak', 'current', 'peak_paged', 'paged',
                            'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile')]]

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.wintypes.HANDLE
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        query = psapi.GetProcessMemoryInfo
        query.argtypes = (ctypes.wintypes.HANDLE, ctypes.POINTER(Counters), ctypes.wintypes.DWORD)
        query.restype = ctypes.wintypes.BOOL
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.current, counters.peak
    if sys.platform == 'linux':
        import resource
        current = int(Path('/proc/self/statm').read_text(encoding='ascii').split()[1])
        return current * os.sysconf('SC_PAGE_SIZE'), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    raise RuntimeError('Unsupported benchmark OS')


def _deleted(pattern, rows):
    body = range(2, rows + 2)
    if pattern == 'contiguous':
        return set(body)
    if pattern == 'alternating':
        return {row for row in body if row % 2 == 0}
    if pattern == 'sparse':
        return {row for row in body if row % 10 != 2}
    return set()


def _expected_delete_calls(pattern, rows):
    ordered = sorted(_deleted(pattern, rows))
    runs = 0
    previous = None
    for row in ordered:
        if previous is None or row != previous + 1:
            runs += 1
        previous = row
    return runs


def _populate(sheet, rows, footer):
    for row in range(1, footer + 1):
        for column in range(1, COLUMNS + 1):
            cell = sheet.cell(row, column)
            cell.number_format = '0.00' if column == 3 else '@'
            if row == 1:
                cell.value = f'HEADER {column}'
            elif row == footer:
                cell.value = f'=SUM(C2:C{rows + 1})' if column == 3 else f'TOTAL {column}'
            else:
                cell.value = f'SYNTHETIC {row} {column}'


def _decorate(sheet, footer):
    for row in range(2, footer + 1):
        if row % 10 == 3:
            sheet.row_dimensions[row].height = 18.0
            sheet.row_dimensions[row].hidden = row % 20 == 3
        elif row % 10 == 2:
            sheet.row_dimensions[row].height = 24.0
    for row in range(2, footer - 1, 50):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        sheet.merge_cells(start_row=row + 1, start_column=1, end_row=row + 1, end_column=2)
    sheet.merge_cells(start_row=footer, start_column=1, end_row=footer, end_column=2)


def _fixture(pattern, rows):
    import openpyxl
    from openpyxl.cell.cell import MergedCell

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = 'synthetic'
    footer = rows + 2
    _populate(sheet, rows, footer)
    _decorate(sheet, footer)
    deleted = _deleted(pattern, rows)
    for row in deleted:
        for column in range(1, COLUMNS + 1):
            cell = sheet.cell(row, column)
            if not isinstance(cell, MergedCell):
                cell.value = None
    return sheet, deleted, footer


def _counted(sheet):
    counts = {'delete_rows_calls': 0, 'rows_deleted': 0,
              'merge_cells_calls': 0, 'unmerge_cells_calls': 0}
    original_delete = sheet.delete_rows
    original_merge = sheet.merge_cells
    original_unmerge = sheet.unmerge_cells

    def delete_rows(idx, amount=1):
        counts['delete_rows_calls'] += 1
        counts['rows_deleted'] += amount
        return original_delete(idx, amount)

    def merge_cells(*args, **kwargs):
        counts['merge_cells_calls'] += 1
        return original_merge(*args, **kwargs)

    def unmerge_cells(*args, **kwargs):
        counts['unmerge_cells_calls'] += 1
        return original_unmerge(*args, **kwargs)

    sheet.delete_rows = delete_rows
    sheet.merge_cells = merge_cells
    sheet.unmerge_cells = unmerge_cells
    return counts


def _resolve_engine(engine):
    if engine == 'corporate':
        import coretax_badan_template as module
    else:
        import coretax_template_cells as module
    return module


def _run_engine(sheet, module, engine, algorithm, footer, deleted):
    import coretax_template_cells as cells

    original = None
    if algorithm == 'legacy-runs':
        original = cells._remove_deleted_runs

        def legacy_remove_deleted_runs(sheet, ordered):
            runs = []
            for row in ordered:
                if runs and runs[-1][0] + runs[-1][1] == row:
                    runs[-1][1] += 1
                else:
                    runs.append([row, 1])
            for first, count in reversed(runs):
                cells._remove_rows(sheet, first, count)

        cells._remove_deleted_runs = legacy_remove_deleted_runs
    try:
        if engine == 'corporate':
            module._compact_layout(sheet, 'l11-b', set(deleted), footer,
                                   {'0': f'C{footer}', '1': f'D{footer}'})
        else:
            module._compact_rows(sheet, set(deleted))
    finally:
        if original is not None:
            cells._remove_deleted_runs = original


def _verify_geometry(sheet, rows, footer, deleted, counts, expected_calls, algorithm):
    remaining = footer - len(deleted)
    footer_row = footer - len(deleted)
    _require(sheet.max_row == remaining, 'final-row-count')
    _require(sheet['A1'].value == 'HEADER 1' and sheet['A1'].data_type == 's',
             'header-survives')
    _require(sheet.cell(footer_row, 1).value == 'TOTAL 1'
             and sheet.cell(footer_row, 1).data_type == 's',
             'footer-survives')
    _require(sheet.cell(footer_row, 3).value == f'=SUM(C2:C{rows + 1})',
             'footer-formula-survives')
    bulk = algorithm == 'bulk-remap' and expected_calls > 1
    _require(counts['delete_rows_calls'] == (0 if bulk else expected_calls),
             'delete-call-count')
    _require(counts['rows_deleted'] == (0 if bulk else len(deleted)),
             'rows-deleted-count')


def _child(args):
    import openpyxl

    pattern, rows = CASES[args.case]
    sheet, deleted, footer = _fixture(pattern, rows)
    module = _resolve_engine(args.engine)
    counts = _counted(sheet)
    expected_calls = _expected_delete_calls(pattern, rows)
    baseline, prior_peak = _memory()
    if args.trace:
        tracemalloc.start()
    started = time.perf_counter()
    try:
        _run_engine(sheet, module, args.engine, args.algorithm, footer, deleted)
        elapsed = time.perf_counter() - started
        _, peak = _memory()
        python_peak = tracemalloc.get_traced_memory()[1] if args.trace else None
    finally:
        if args.trace:
            tracemalloc.stop()
    _verify_geometry(sheet, rows, footer, deleted, counts, expected_calls, args.algorithm)
    remaining = footer - len(deleted)
    return {'status': 'ok', 'case': args.case, 'engine': args.engine,
            'algorithm': args.algorithm, 'traced': args.trace,
            'rows': rows, 'deleted_rows': len(deleted), 'final_rows': remaining,
            **counts, 'openpyxl': openpyxl.__version__, 'seconds': elapsed,
            'baseline_rss_bytes': baseline, 'prior_peak_rss_bytes': prior_peak,
            'peak_rss_bytes': peak, 'new_high_water_bytes': max(0, peak - prior_peak),
            'peak_minus_baseline_bytes': max(0, peak - baseline),
            'python_peak_bytes': python_peak}


def _run_sample(case, engine, algorithm, traced, repetition, timeout):
    command = [sys.executable, '-m', 'scripts.benchmark_row_compaction',
               '--child', '--case', case, '--engine', engine, '--algorithm', algorithm]
    if traced:
        command.append('--trace')
    row = {'case': case, 'engine': engine, 'algorithm': algorithm,
           'traced': traced, 'repetition': repetition}
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=timeout, check=False)
        if completed.returncode:
            row.update(status='child_failed', returncode=completed.returncode)
        else:
            result = json.loads(completed.stdout)
            _require(isinstance(result, dict) and result.get('case') == case
                     and result.get('engine') == engine
                     and result.get('algorithm') == algorithm
                     and result.get('traced') is traced,
                     'child-result')
            row.update(result)
    except subprocess.TimeoutExpired:
        row.update(status='timeout')
    except (ValueError, RuntimeError, OSError):
        row.update(status='invalid_result')
    print('COMPACTION_SAMPLE ' + json.dumps(row, sort_keys=True), flush=True)
    return row


def _summaries(rows):
    for case in CASES:
        for engine in ENGINES:
            for algorithm in ALGORITHMS:
                group = [row for row in rows if row['case'] == case
                         and row['engine'] == engine
                         and row.get('algorithm') == algorithm and not row['traced']]
                ok = [row for row in group if row['status'] == 'ok']
                summary = {'case': case, 'engine': engine, 'algorithm': algorithm,
                           'ok': len(ok), 'attempted': len(group)}
                for metric in ('seconds', 'delete_rows_calls', 'rows_deleted',
                               'merge_cells_calls', 'unmerge_cells_calls',
                               'peak_rss_bytes', 'peak_minus_baseline_bytes',
                               'baseline_rss_bytes', 'new_high_water_bytes', 'final_rows'):
                    values = [row[metric] for row in ok if row.get(metric) is not None]
                    if values:
                        summary[metric + '_median'] = statistics.median(values)
                        summary[metric + '_max'] = max(values)
                traced = [row for row in rows if row['case'] == case
                          and row['engine'] == engine
                          and row.get('algorithm') == algorithm
                          and row['traced'] and row['status'] == 'ok']
                if traced:
                    summary['python_peak_bytes_traced'] = traced[0]['python_peak_bytes']
                    summary['traced_seconds'] = traced[0]['seconds']
                yield summary


def _parent(args):
    from spt_desktop.runtime import PYTHON_PROFILES

    _require(platform.python_version() == PYTHON_PROFILES['production']
             and sys._is_gil_enabled(), 'python-profile')
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True,
                            capture_output=True, text=True, timeout=10).stdout.strip()
    _require(commit == os.environ['BENCHMARK_SHA'], 'commit')
    cases = tuple(value for value in args.cases.split(',') if value)
    _require(cases and len(set(cases)) == len(cases) and set(cases) <= set(CASES), 'cases')
    output = args.output
    _require(output is not None and output.resolve().is_relative_to(
        Path(os.environ['RUNNER_TEMP']).resolve()), 'output')
    report = {'schema': 2, 'commit': commit, 'run_id': os.environ['GITHUB_RUN_ID'],
              'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'], 'os': sys.platform,
              'python': platform.python_version(),
              'fixture': 'synthetic sheet with header, body, merged cells, row dimensions and footer',
              'repetitions': REPETITIONS, 'cases': list(cases),
              'algorithms': list(ALGORITHMS), 'rows': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + BUDGET_SECONDS

    def persist():
        report['summaries'] = list(_summaries(report['rows']))
        output.write_text(json.dumps(report, indent=2), encoding='utf-8')

    for case in cases:
        for engine in ENGINES:
            for algorithm in ALGORITHMS:
                samples = [(False, repetition) for repetition in range(1, REPETITIONS + 1)]
                if case in TRACED_CASES:
                    samples.append((True, 1))
                for traced, repetition in samples:
                    remaining = deadline - time.monotonic()
                    if remaining < 1:
                        report['rows'].append({'case': case, 'engine': engine,
                                               'algorithm': algorithm,
                                               'traced': traced, 'repetition': repetition,
                                               'status': 'budget_exhausted'})
                        persist()
                        continue
                    report['rows'].append(_run_sample(
                        case, engine, algorithm, traced, repetition,
                        min(CHILD_TIMEOUT, remaining)))
                    persist()
    _write_summary(report)
    return int(any(row['status'] != 'ok' for row in report['rows']))


def _write_summary(report):
    commit = report['commit']
    lines = ['## Row compaction benchmark', '',
             f"Commit: {commit}; OS: {sys.platform}; Python: {platform.python_version()}.", '',
             '| Case | Engine | Algorithm | OK | Median s | Max s | Delete calls | Rows deleted | Peak RSS MiB | Peak − baseline MiB | Traced Python MiB |',
             '|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']

    def display(row, key, divisor=1):
        return f'{row[key] / divisor:.2f}' if key in row else '—'

    for row in report['summaries']:
        print('COMPACTION_SUMMARY ' + json.dumps(row, sort_keys=True), flush=True)
        lines.append('| ' + ' | '.join([
            row['case'], row['engine'], row['algorithm'], f"{row['ok']}/{row['attempted']}",
            display(row, 'seconds_median'), display(row, 'seconds_max'),
            display(row, 'delete_rows_calls_median'), display(row, 'rows_deleted_median'),
            display(row, 'peak_rss_bytes_max', MIB),
            display(row, 'peak_minus_baseline_bytes_max', MIB),
            display(row, 'python_peak_bytes_traced', MIB)]) + ' |')
    lines += ['', 'Peak RSS is a lifetime process high-water mark; prior peak and baseline RSS are retained in JSON.',
              'Delete calls count openpyxl delete_rows invocations; legacy-runs makes one call per contiguous run, bulk-remap makes none for fragmented runs.',
              'Traced samples are separate from ordinary timings; synthetic sheets exclude portal, capture and publication.']
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', default=','.join(CASES))
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--case', choices=tuple(CASES))
    parser.add_argument('--engine', choices=ENGINES)
    parser.add_argument('--algorithm', choices=ALGORITHMS, default=ALGORITHMS[-1])
    parser.add_argument('--trace', action='store_true')
    args = parser.parse_args()
    _require(os.environ.get('GITHUB_ACTIONS') == 'true' and 'RUNNER_TEMP' in os.environ,
             'GitHub-hosted synthetic benchmark only')
    if args.child:
        _require(args.case is not None and args.engine is not None, 'child-arguments')
        try:
            result = _child(args)
        except (OSError, ValueError, RuntimeError, RecursionError, MemoryError) as error:
            result = {'status': 'refused', 'case': args.case, 'engine': args.engine,
                      'traced': args.trace, 'error_type': type(error).__name__}
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0
    return _parent(args)


if __name__ == '__main__':
    raise SystemExit(main())
