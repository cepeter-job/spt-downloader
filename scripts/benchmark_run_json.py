"""Hosted synthetic benchmark for bounded run.json serialization (issue #567).

Compares the legacy full in-memory compact encoder with the streamed atomic
checkpoint writer on the same synthetic nested checkpoint. Each sample runs in
its own process so native peak RSS and ordinary timings stay isolated. Traced
samples use tracemalloc only at small size and never replace untraced timings.
No production bound is raised and no live data or live acceptance is involved.
"""
import argparse
import ctypes
import ctypes.wintypes
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from uuid import uuid4

MIB = 1024 * 1024
SIZES = (2, 16, 64, 128, 129)
MODES = ('legacy-in-memory', 'streamed-atomic')
REPETITIONS = 3
CHILD_TIMEOUT = 300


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


def _record(index):
    token = f'synthetic-{index:08d}'
    return {
        'record_id': token,
        'meta': {'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025',
                 'Model SPT': 'Normal', 'Pembetulan': 0, 'identity': 'é-漢字'},
        'sections': [
            {'title': 'Synthetic fields',
             'fields': [{'label': f'Field {number}',
                         'value': f'{token}-nilai-é-漢字-{number}'} for number in range(24)]},
            {'title': 'Synthetic table',
             'tables': [{'rows': [[f'{token}-r{row}c{column}-é'
                                   for column in range(6)] for row in range(12)]}]},
        ],
        'capture_complete': True,
    }


def _base(records):
    return {'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
            'inventory_complete': True, 'complete': True, 'records': records}


def _encoded_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def _fixture(size_mib):
    record_bytes = _encoded_size(_record(0))
    base_bytes = _encoded_size(_base([]))
    count = max(1, (size_mib * MIB - base_bytes + 1) // (record_bytes + 1))
    value = _base([_record(index) for index in range(count)])
    expected = base_bytes + count * (record_bytes + 1) - 1
    return value, count, expected


def _legacy_atomic(path, value, run_json, directories, guard_type):
    payload = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(payload) > run_json.RUN_JSON_MAX_BYTES:
        raise run_json.RunJsonTooLarge(run_json.RUN_JSON_TOO_LARGE)
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    created = None
    with guard_type() as guard:
        guard.include(directories(path.parent))
        try:
            with temporary.open('xb') as stream:
                info = os.fstat(stream.fileno())
                created = (info.st_dev, info.st_ino)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if created is not None and temporary.exists():
                current = temporary.lstat()
                if (current.st_dev, current.st_ino) == created:
                    temporary.unlink()


def _child(args):
    from coretax_browser import _atomic_checkpoint
    from coretax_pdf import _directories
    from spt_desktop.output_windows import DirectoryGuard
    import coretax_run_json

    with tempfile.TemporaryDirectory(prefix='spt-567-', dir=os.environ['RUNNER_TEMP']) as scratch:
        root = Path(scratch)
        path = root / 'run.json'
        prior = b'{"synthetic":"prior-checkpoint"}'
        path.write_bytes(prior)
        value, records, expected = _fixture(args.size)
        refused = expected > coretax_run_json.RUN_JSON_MAX_BYTES
        _require(refused == (args.size == 129), 'fixture-bound')
        baseline, prior_peak = _memory()
        if args.trace:
            tracemalloc.start()
        started = time.perf_counter()
        outcome = 'written'
        try:
            if args.mode == 'legacy-in-memory':
                _legacy_atomic(path, value, coretax_run_json, _directories, DirectoryGuard)
            else:
                _atomic_checkpoint(path, value)
        except coretax_run_json.RunJsonTooLarge:
            outcome = 'refused'
        elapsed = time.perf_counter() - started
        _, peak = _memory()
        python_peak = tracemalloc.get_traced_memory()[1] if args.trace else None
        if args.trace:
            tracemalloc.stop()
        _require(outcome == ('refused' if refused else 'written'), 'outcome')
        if refused:
            _require(path.read_bytes() == prior, 'prior-preservation')
        else:
            _require(path.stat().st_size == expected, 'written-size')
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').digest()
            _require(digest == coretax_run_json.run_json_sha256(value), 'written-digest')
        _require(not list(root.glob('run.json.*.tmp')), 'temporary-cleanup')
        return {'status': 'ok', 'size_mib': args.size, 'mode': args.mode,
                'traced': args.trace, 'records': records, 'expected_bytes': expected,
                'outcome': outcome, 'seconds': elapsed,
                'baseline_rss_bytes': baseline, 'prior_peak_rss_bytes': prior_peak,
                'peak_rss_bytes': peak, 'new_high_water_bytes': max(0, peak - prior_peak),
                'peak_minus_baseline_bytes': max(0, peak - baseline),
                'python_peak_bytes': python_peak}


def _run_sample(size, mode, traced, repetition):
    command = [sys.executable, '-m', 'scripts.benchmark_run_json',
               '--child', '--size', str(size), '--mode', mode]
    if traced:
        command.append('--trace')
    row = {'size_mib': size, 'mode': mode, 'traced': traced, 'repetition': repetition}
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=CHILD_TIMEOUT, check=False)
        if completed.returncode:
            row.update(status='child_failed', returncode=completed.returncode)
        else:
            result = json.loads(completed.stdout)
            _require(isinstance(result, dict) and result.get('size_mib') == size
                     and result.get('mode') == mode and result.get('traced') is traced,
                     'child-result')
            row.update(result)
    except subprocess.TimeoutExpired:
        row.update(status='timeout')
    except (ValueError, RuntimeError, OSError):
        row.update(status='invalid_result')
    print('BENCHMARK_SAMPLE ' + json.dumps(row, sort_keys=True), flush=True)
    return row


def _summaries(rows):
    for size in sorted({row['size_mib'] for row in rows}):
        for mode in MODES:
            group = [row for row in rows if row['size_mib'] == size
                     and row['mode'] == mode and not row['traced']]
            ok = [row for row in group if row['status'] == 'ok']
            summary = {'size_mib': size, 'mode': mode, 'ok': len(ok),
                       'attempted': len(group)}
            if ok:
                summary['outcome'] = ok[0]['outcome']
            for metric in ('seconds', 'peak_rss_bytes', 'peak_minus_baseline_bytes',
                           'baseline_rss_bytes', 'new_high_water_bytes'):
                values = [row[metric] for row in ok if row[metric] is not None]
                if values:
                    summary[metric + '_median'] = statistics.median(values)
                    summary[metric + '_max'] = max(values)
            traced = [row for row in rows if row['size_mib'] == size
                      and row['mode'] == mode and row['traced'] and row['status'] == 'ok']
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
    sizes = tuple(int(value) for value in args.sizes.split(','))
    _require(sizes and len(set(sizes)) == len(sizes) and set(sizes) <= set(SIZES), 'sizes')
    output = args.output
    _require(output is not None and output.resolve().is_relative_to(
        Path(os.environ['RUNNER_TEMP']).resolve()), 'output')
    report = {'schema': 1, 'commit': commit, 'run_id': os.environ['GITHUB_RUN_ID'],
              'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'], 'os': sys.platform,
              'python': platform.python_version(),
              'bound_bytes': 128 * MIB, 'fixture': 'nested synthetic records with multibyte UTF-8',
              'repetitions': REPETITIONS, 'rows': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    for size in sizes:
        for mode in MODES:
            for repetition in range(1, REPETITIONS + 1):
                report['rows'].append(_run_sample(size, mode, False, repetition))
            if size == 2:
                report['rows'].append(_run_sample(size, mode, True, 1))
        report['summaries'] = list(_summaries(report['rows']))
        output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    lines = ['## Run JSON serialization benchmark', '',
             f"Commit: {commit}; OS: {sys.platform}; Python: {platform.python_version()}.",
             '', '| MiB | Mode | Outcome | OK | Median s | Peak RSS MiB (max) | Peak − baseline MiB (max) | Traced Python MiB |',
             '|---:|---|---|---:|---:|---:|---:|---:|']

    def display(row, key, divisor=1):
        return f'{row[key] / divisor:.2f}' if key in row else '—'

    for row in report['summaries']:
        print('BENCHMARK_SUMMARY ' + json.dumps(row, sort_keys=True), flush=True)
        lines.append('| ' + ' | '.join([
            str(row['size_mib']), row['mode'], row.get('outcome', '—'),
            f"{row['ok']}/{row['attempted']}",
            display(row, 'seconds_median'),
            display(row, 'peak_rss_bytes_max', MIB),
            display(row, 'peak_minus_baseline_bytes_max', MIB),
            display(row, 'python_peak_bytes_traced', MIB)]) + ' |')
    lines += ['', 'Peak RSS is a lifetime process high-water mark; prior peak and baseline RSS are retained in JSON.',
              'The 129 MiB target must refuse with the shared fixed error and preserve prior bytes.',
              'Traced 2 MiB samples are separate from untraced timings; synthetic records exclude live captures/workbooks.',
              'This measures synthetic memory behavior only and does not claim an OOM was observed.']
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')
    return int(any(row['status'] != 'ok' for row in report['rows']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', default='2,16,64,128,129')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--size', type=int, choices=SIZES)
    parser.add_argument('--mode', choices=MODES)
    parser.add_argument('--trace', action='store_true')
    args = parser.parse_args()
    _require(os.environ.get('GITHUB_ACTIONS') == 'true' and 'RUNNER_TEMP' in os.environ,
             'GitHub-hosted synthetic benchmark only')
    if args.child:
        _require(args.size is not None and args.mode is not None, 'child-arguments')
        try:
            result = _child(args)
        except (OSError, ValueError, RuntimeError, RecursionError, MemoryError) as error:
            result = {'status': 'refused', 'size_mib': args.size, 'mode': args.mode,
                      'traced': args.trace, 'error_type': type(error).__name__}
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0
    return _parent(args)


if __name__ == '__main__':
    raise SystemExit(main())
