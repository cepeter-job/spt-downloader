"""Hosted, synthetic-only experiment for #413; not a production cap change."""
import argparse
from contextlib import ExitStack
import ctypes
import ctypes.wintypes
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
from unittest.mock import patch

MIB = 1024 * 1024
SIZES = (2, 16, 32, 80, 128, 256)
MODES = ('read', 'seal-resident', 'present', 'gone',
         'classify-complete', 'classify-partial', 'classify-failed')
REPETITIONS = 3
CANDIDATE_CAP = 256 * MIB
CHILD_TIMEOUT = 120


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


def _write_fixture(path, size, complete):
    """Exactly size MiB of nested synthetic evidence, generated in small blocks."""
    header = json.dumps({'complete': complete, 'npwp': 'SYNTHETIC',
                         'year': 2025, 'year_basis': 'period', 'records': []}).encode('ascii')
    prefix = header[:-1] + b', "projection_ledger": ['
    entry = json.dumps({
        'source_path': 'synthetic.detail.fields.amount',
        'destination': 'SYNTHETIC',
        'primary_sequence': 123, 'value': 123456,
        'retained': {'type': 'number', 'evidence': 'x' * 320},
    }).encode('ascii')
    suffix = b']}'
    count = (size * MIB - len(prefix) - len(suffix) + 1) // (len(entry) + 1)
    remaining = size * MIB - len(prefix) - len(suffix) - count * (len(entry) + 1) + 1
    with path.open('wb') as stream:
        stream.write(prefix)
        stream.write(entry)
        block = (b',' + entry) * 1024
        blocks, tail = divmod(count - 1, 1024)
        for _ in range(blocks):
            stream.write(block)
        stream.write((b',' + entry) * tail)
        stream.write(b' ' * remaining)
        stream.write(suffix)
    _require(path.stat().st_size == size * MIB, 'fixture-size')
    return count


def _fixture_seal(prune, folder, final):
    """Construct a synthetic v1 receipt without pre-parsing a large run.

    This is setup only; the timed operation uses the actual eligibility path.
    """
    count, tree = prune._tree_digest(folder, deadline=time.monotonic() + 60)
    receipt = {'schema': 1, 'job_id': folder.name,
               'run_sha256': prune._hash_file(folder / 'run.json')[1],
               'tree_entries': count, 'tree_sha256': tree,
               'output': str(final),
               'files': {'resume.xlsx': prune._hash_file(final / 'resume.xlsx')}}
    (folder / prune.SEAL).write_text(json.dumps(receipt), encoding='utf-8')


def _child(args):
    from spt_desktop import job_maintenance as maintenance
    from spt_desktop import job_pruning as prune
    from spt_desktop import paths

    # This cap is strictly process-local experimental state; production is untouched.
    prune._MAX_RUN_BYTES = CANDIDATE_CAP
    with tempfile.TemporaryDirectory(prefix='spt-413-', dir=os.environ['RUNNER_TEMP']) as scratch:
        root = Path(scratch)
        folder = root / 'jobs' / ('1' * 32)
        folder.mkdir(parents=True)
        run_path = folder / 'run.json'
        mode = args.mode
        complete = mode not in ('classify-partial', 'classify-failed')
        entries = _write_fixture(run_path, args.size, complete)
        (folder / 'source.txt').write_bytes(b'SYNTHETIC SOURCE')
        downloads = root / 'Downloads'
        final = downloads / 'published'
        final.mkdir(parents=True)
        (final / 'resume.xlsx').write_bytes(b'SYNTHETIC WORKBOOK')
        if not complete:
            terminal = 'ERROR' if mode == 'classify-failed' else 'PARTIAL'
            _require(maintenance.record_terminal_status(root, folder.name, terminal), 'terminal')
        if mode in ('present', 'gone'):
            _fixture_seal(prune, folder, final)
            newest = root / 'jobs' / ('2' * 32)
            newest.mkdir()
            os.utime(folder, (1_700_000_001, 1_700_000_001))
            os.utime(newest, (1_700_000_002, 1_700_000_002))
            if mode == 'gone':
                (final / 'resume.xlsx').unlink()
                final.rmdir()
        resident = None
        with ExitStack() as patches:
            # Linux exercises portable checks, not Windows native sharing.
            patches.enter_context(patch.object(prune, '_windows', return_value=True))
            patches.enter_context(patch.object(paths, 'downloads_folder', return_value=downloads))
            if mode == 'seal-resident':
                from spt_desktop import output
                # The caller already proved publication. Use only a synthetic
                # declaration, not a fake live export or real workbook.
                patches.enter_context(patch.object(output, '_selected',
                                                   return_value=(['resume.xlsx'], {})))
                with run_path.open(encoding='utf-8') as stream:
                    resident = json.load(stream)
                _require(len(resident['projection_ledger']) == entries, 'resident')
            elapsed_stream = 0.0
            original_parse = prune.parse_run_metadata

            def timed_stream(*positional, **keywords):
                nonlocal elapsed_stream
                started = time.perf_counter()
                try:
                    return original_parse(*positional, **keywords)
                finally:
                    elapsed_stream += time.perf_counter() - started

            patches.enter_context(patch.object(prune, 'parse_run_metadata', new=timed_stream))
            baseline, prior_peak = _memory()
            if args.trace:
                tracemalloc.start()
            started = time.perf_counter()
            try:
                deadline = time.monotonic() + 60
                if mode == 'read':
                    parsed, fingerprint = prune._read_run_metadata(run_path, deadline=deadline)
                    _require(parsed == {'complete': True, 'npwp': 'SYNTHETIC',
                                        'year': 2025, 'year_basis': 'period'}, 'read')
                elif mode == 'seal-resident':
                    _require(prune.seal_completed_job(root, folder.name, resident, final, downloads),
                             'seal-refused')
                elif mode in ('present', 'gone'):
                    preview = prune.preview_published_jobs(root, downloads, keep=1)
                    _require(preview['scan_complete']
                             and preview['candidate_ids'] == (folder.name,), 'preview')
                else:
                    expected = mode.removeprefix('classify-').upper()
                    _require(maintenance._classification(folder, deadline) == expected, 'classify')
                elapsed = time.perf_counter() - started
                _, peak = _memory()
                python_peak = tracemalloc.get_traced_memory()[1] if args.trace else None
            finally:
                if args.trace:
                    tracemalloc.stop()
            hash_seconds = None
            if mode == 'read':
                del parsed
                started = time.perf_counter()
                hashed = prune._hash_file(run_path, deadline=time.monotonic() + 60)
                hash_seconds = time.perf_counter() - started
                _require(hashed == (fingerprint[3], fingerprint[-1]), 'hash')
            _require(folder.is_dir(), 'source-preservation')
            return {'status': 'ok', 'size_mib': args.size, 'bytes': args.size * MIB,
                    'entries': entries, 'mode': mode, 'traced': args.trace,
                    'seconds': elapsed, 'stream_validate_hash_seconds': elapsed_stream,
                    'standalone_hash_seconds': hash_seconds,
                    'baseline_rss_bytes': baseline, 'prior_peak_rss_bytes': prior_peak,
                    'peak_rss_bytes': peak, 'new_high_water_bytes': max(0, peak - prior_peak),
                    'peak_minus_baseline_bytes': max(0, peak - baseline),
                    'python_peak_bytes': python_peak}


def _run_sample(size, mode, traced, repetition):
    command = [sys.executable, '-m', 'scripts.benchmark_run_metadata',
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
                     and result.get('mode') == mode and result.get('traced') is traced, 'child-result')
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
            summary = {'size_mib': size, 'mode': mode, 'ok': len(ok), 'attempted': len(group)}
            for metric in ('seconds', 'stream_validate_hash_seconds',
                           'standalone_hash_seconds', 'peak_rss_bytes', 'peak_minus_baseline_bytes',
                           'baseline_rss_bytes', 'new_high_water_bytes'):
                values = [row[metric] for row in ok if row[metric] is not None]
                if values:
                    summary[metric + '_median'] = statistics.median(values)
                    summary[metric + '_max'] = max(values)
            traced = [row for row in rows if row['size_mib'] == size and row['mode'] == mode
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
    sizes = tuple(int(value) for value in args.sizes.split(','))
    _require(sizes and len(set(sizes)) == len(sizes) and set(sizes) <= set(SIZES), 'sizes')
    output = args.output
    _require(output is not None and output.resolve().is_relative_to(
        Path(os.environ['RUNNER_TEMP']).resolve()), 'output')
    report = {'schema': 2, 'reader': 'streaming', 'commit': commit, 'run_id': os.environ['GITHUB_RUN_ID'],
              'run_attempt': os.environ['GITHUB_RUN_ATTEMPT'], 'os': sys.platform,
              'python': platform.python_version(), 'candidate_cap_bytes': CANDIDATE_CAP,
              'fixture': 'nested synthetic ledger with tiny synthetic published file',
              'repetitions': REPETITIONS, 'rows': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    for size in sizes:
        for mode in MODES:
            for repetition in range(1, REPETITIONS + 1):
                report['rows'].append(_run_sample(size, mode, False, repetition))
            if size <= 32 and mode in ('read', 'seal-resident'):
                # Pure-Python tracing changes execution costs substantially;
                # large stress cases use native RSS and ordinary timings.
                report['rows'].append(_run_sample(size, mode, True, 1))
            report['summaries'] = list(_summaries(report['rows']))
            output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    lines = ['## Run metadata benchmark', '',
             f"Commit: {commit}; OS: {sys.platform}; Python: {platform.python_version()}.",
             '', '| MiB | Operation | OK | Median s | Max s | Peak RSS MiB (max) | Peak − baseline MiB (max) | Traced Python MiB |',
             '|---:|---|---:|---:|---:|---:|---:|---:|']

    def display(row, key, divisor=1):
        return f'{row[key] / divisor:.2f}' if key in row else '—'

    for row in report['summaries']:
        print('BENCHMARK_SUMMARY ' + json.dumps(row, sort_keys=True), flush=True)
        lines.append('| ' + ' | '.join([
            str(row['size_mib']), row['mode'], f"{row['ok']}/{row['attempted']}",
            display(row, 'seconds_median'), display(row, 'seconds_max'),
            display(row, 'peak_rss_bytes_max', MIB),
            display(row, 'peak_minus_baseline_bytes_max', MIB),
            display(row, 'python_peak_bytes_traced', MIB)]) + ' |')
    lines += ['', 'Peak RSS is a lifetime process high-water mark; prior peak and baseline RSS are retained in JSON.',
              'Traced samples (2–32 MiB) are separate from normal timings; stream validation includes reads and hash updates.',
              'Linux is portable custody only; Windows uses native handles.',
              'Synthetic publication declarations and tiny outputs exclude real packet/PDF/workbook I/O; 256 MiB cap is experimental.']
    with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')
    return int(any(row['status'] != 'ok' for row in report['rows']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', default='2,16,32,80,128,256')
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
