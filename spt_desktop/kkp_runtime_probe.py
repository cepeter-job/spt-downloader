"""Bounded, read-only KKP runtime diagnostics. Never authorize or retry writes."""
from contextlib import contextmanager
from ctypes import Structure, POINTER, byref, sizeof, c_uint64, c_double, c_void_p, c_ulong, c_long
from ctypes import wintypes
import os
import sys
import threading
import time

from . import diagnostics, owned_process_cpu

INTERVAL_SECONDS = 2
MAX_SAMPLES = 1800
MAX_IDENTITIES = 256
CLEANUP_TIMEOUT_SECONDS = 3
ENABLE_ENV = 'SPT_DIAG_KKP_RUNTIME'


class Memory(Structure):
    _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [
        (name, c_uint64) for name in ('total', 'available', 'commit_limit', 'commit_available',
                                      'virtual_total', 'virtual_available', 'extended')]


class Value(Structure):
    _fields_ = [('status', wintypes.DWORD), ('value', c_double)]


class HostCounters:
    """Native Windows memory and English PDH counters; no subprocess or WMI."""
    def __init__(self):
        self.query = None
        self.counters = {}
        if sys.platform != 'win32':
            return
        from ctypes import WinDLL, c_size_t, c_wchar_p
        self.kernel = WinDLL('kernel32')
        self.kernel.GlobalMemoryStatusEx.argtypes = [POINTER(Memory)]
        self.kernel.GlobalMemoryStatusEx.restype = wintypes.BOOL
        self.pdh = WinDLL('pdh')
        self.pdh.PdhOpenQueryW.argtypes = [c_wchar_p, c_size_t, POINTER(c_void_p)]
        self.pdh.PdhOpenQueryW.restype = c_long
        self.pdh.PdhAddEnglishCounterW.argtypes = [c_void_p, c_wchar_p, c_size_t, POINTER(c_void_p)]
        self.pdh.PdhAddEnglishCounterW.restype = c_long
        self.pdh.PdhCollectQueryData.argtypes = [c_void_p]
        self.pdh.PdhCollectQueryData.restype = c_long
        self.pdh.PdhCloseQuery.argtypes = [c_void_p]
        self.pdh.PdhCloseQuery.restype = c_long
        self.pdh.PdhGetFormattedCounterValue.argtypes = [c_void_p, c_ulong, c_void_p, POINTER(Value)]
        self.pdh.PdhGetFormattedCounterValue.restype = c_long
        query = c_void_p()
        if self.pdh.PdhOpenQueryW(None, 0, byref(query)) == 0:
            self.query = query
            for key, path in (
                ('kkp_cpu_percent', r'\Processor(_Total)\% Processor Time'),
                ('kkp_page_reads_sec', r'\Memory\Page Reads/sec'),
                ('kkp_pages_input_sec', r'\Memory\Pages Input/sec'),
            ):
                counter = c_void_p()
                if self.pdh.PdhAddEnglishCounterW(query, path, 0, byref(counter)) == 0:
                    self.counters[key] = counter
            self.pdh.PdhCollectQueryData(query)

    def sample(self):
        if sys.platform != 'win32':
            return {}
        result = {}
        mem = Memory()
        mem.length = sizeof(mem)
        if self.kernel.GlobalMemoryStatusEx(byref(mem)):
            result.update(kkp_ram_total_bytes=int(mem.total), kkp_ram_free_bytes=int(mem.available),
                          kkp_commit_limit_bytes=int(mem.commit_limit),
                          kkp_commit_available_bytes=int(mem.commit_available))
        if self.query and self.pdh.PdhCollectQueryData(self.query) == 0:
            for key, counter in self.counters.items():
                value = Value()
                if (self.pdh.PdhGetFormattedCounterValue(counter, 0x200, None, byref(value)) == 0
                        and value.status in (0, 1) and value.value >= 0):
                    result[key] = value.value
        return result

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = None


def stall_fields(timings):
    """Conservative signal, not proof of CPU/RAM causation or server time."""
    if timings.get('kkp_resource_state') != 'matched':
        return {}
    elapsed = timings.get('kkp_eval_ms')
    resource = timings.get('kkp_resource_duration_ms')
    if elapsed is None or resource is None:
        return {}
    residual = max(0, elapsed - resource)
    return {'kkp_renderer_gap_ms': residual,
            'kkp_renderer_stall': residual >= 2000 and residual >= 0.75 * elapsed}


def _tree_fields(tree):
    if tree is None or len(tree) > owned_process_cpu.MAX_OWNED_DESCENDANTS:
        return {'kkp_tree_state': 'unavailable'}
    browser = [v for v in tree.values() if v[5]]
    return {'kkp_tree_state': 'observed', 'kkp_owned_processes': len(tree),
            'kkp_chromium_processes': len(browser),
            'kkp_chromium_working_set_bytes': sum(v[3] for v in browser),
            'kkp_chromium_private_bytes': sum(v[4] for v in browser)}


def _run(stop, job_id, action):
    host = None
    seen = set()
    incomplete = False
    try:
        host = HostCounters()
        for _ in range(MAX_SAMPLES):
            if stop.is_set():
                break
            started = time.monotonic()
            tree = owned_process_cpu.snapshot(memory=True)
            if tree is None or len(tree) > owned_process_cpu.MAX_OWNED_DESCENDANTS:
                incomplete = True
            else:
                seen.update((pid, value[0]) for pid, value in tree.items())
                if len(seen) > MAX_IDENTITIES:
                    incomplete = True
                    seen = set(sorted(seen)[:MAX_IDENTITIES])
            fields = {**host.sample(), **_tree_fields(tree)}
            if stop.is_set():
                break
            diagnostics.record('kkp.runtime_sample', job_id=job_id, operation='kkp', kkp_action=action,
                               duration_ms=(time.monotonic() - started) * 1000, **fields)
            if stop.wait(INTERVAL_SECONDS):
                break
        else:
            incomplete = True
            stop.wait()
        # Browser context and Playwright driver have been closed by the caller.
        tree = owned_process_cpu.snapshot(memory=True)
        result = owned_process_cpu.remaining_identities(seen)
        if tree is None or len(tree) > owned_process_cpu.MAX_OWNED_DESCENDANTS or result is None:
            state, fields = 'unavailable', {}
        else:
            alive, unknown = result
            fields = {**_tree_fields(tree), 'kkp_observed_remaining': alive, 'kkp_identity_unknown': unknown}
            state = ('remaining' if alive or tree else
                     'unavailable' if incomplete or unknown or not seen else 'clear_observed')
        diagnostics.record('kkp.runtime_cleanup', job_id=job_id, operation='kkp', kkp_action=action,
                           kkp_cleanup_state=state, **fields)
    except Exception:
        # Diagnostics cannot change a live operation's result, including Stop.
        diagnostics.record('kkp.runtime_cleanup', job_id=job_id, operation='kkp', kkp_action=action,
                           kkp_cleanup_state='unavailable')
    finally:
        if host is not None:
            try:
                host.close()
            except Exception:
                diagnostics.record('kkp.runtime_probe_unavailable', job_id=job_id, operation='kkp', kkp_action=action)


@contextmanager
def monitor(job_id, action):
    if (os.environ.get(ENABLE_ENV) != '1' or not diagnostics.active()
            or not owned_process_cpu.supported()):
        yield
        return
    try:
        stop = threading.Event()
        thread = threading.Thread(target=_run, args=(stop, job_id, action), daemon=True)
        thread.start()
    except Exception:
        diagnostics.record('kkp.runtime_probe_unavailable', job_id=job_id, operation='kkp', kkp_action=action)
        yield
        return
    try:
        yield
    finally:
        stop.set()
        # Never hold the worker terminal indefinitely on a slow diagnostic query.
        thread.join(timeout=CLEANUP_TIMEOUT_SECONDS)
        if thread.is_alive():
            diagnostics.record('kkp.runtime_probe_unavailable', job_id=job_id, operation='kkp', kkp_action=action)
