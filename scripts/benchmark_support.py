"""Shared process, environment, and measurement code for hosted synthetic benchmarks."""
import ctypes
import ctypes.wintypes
import json
import os
from pathlib import Path
import platform
import subprocess
import sys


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


def run_size_sample(module, timeout, size, mode, traced, repetition):
    command = [sys.executable, '-m', module,
               '--child', '--size', str(size), '--mode', mode]
    if traced:
        command.append('--trace')
    row = {'size_mib': size, 'mode': mode, 'traced': traced, 'repetition': repetition}
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=timeout, check=False)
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


def benchmark_commit():
    from spt_desktop.runtime import PYTHON_PROFILES

    _require(platform.python_version() == PYTHON_PROFILES['production']
             and sys._is_gil_enabled(), 'python-profile')
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True,
                            capture_output=True, text=True, timeout=10).stdout.strip()
    _require(commit == os.environ['BENCHMARK_SHA'], 'commit')
    return commit


def benchmark_output(output):
    _require(output is not None and output.resolve().is_relative_to(
        Path(os.environ['RUNNER_TEMP']).resolve()), 'output')
    return output


def add_traced_metrics(summary, traced):
    if traced:
        summary['python_peak_bytes_traced'] = traced[0]['python_peak_bytes']
        summary['traced_seconds'] = traced[0]['seconds']


def size_benchmark_main(parser, *, sizes, modes, child, parent):
    parser.add_argument('--output', type=Path)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--size', type=int, choices=sizes)
    parser.add_argument('--mode', choices=modes)
    parser.add_argument('--trace', action='store_true')
    args = parser.parse_args()
    _require(os.environ.get('GITHUB_ACTIONS') == 'true' and 'RUNNER_TEMP' in os.environ,
             'GitHub-hosted synthetic benchmark only')
    if args.child:
        _require(args.size is not None and args.mode is not None, 'child-arguments')
        try:
            result = child(args)
        except (OSError, ValueError, RuntimeError, RecursionError, MemoryError) as error:
            result = {'status': 'refused', 'size_mib': args.size, 'mode': args.mode,
                      'traced': args.trace, 'error_type': type(error).__name__}
        print(json.dumps(result, sort_keys=True), flush=True)
        return 0
    return parent(args)
