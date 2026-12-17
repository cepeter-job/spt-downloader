"""Optional read-only CPU snapshots of worker descendants; never inspect browsers' data.

Windows Toolhelp gives only parent-child PIDs (not a trustworthy Node/Chromium
type label). No process names, paths, command lines, data or PIDs are logged.
This is diagnostic-only: it cannot authorize a capture result or infer an IPC
queue. A process that exits or spawns mid-call invalidates paired coverage.
"""
import os
import sys


MAX_OWNED_DESCENDANTS = 64


def _filetime_ticks(value):
    return (int(value.dwHighDateTime) << 32) | int(value.dwLowDateTime)


def supported():
    return sys.platform == 'win32'


def snapshot(*, memory=False):
    """Return {pid: (creation_100ns, cpu_100ns, depth)} or None.

    With memory=True, append working set, private bytes and Chromium flag.
    An empty observed tree is {} in this mode; unavailable remains None.

    Read only descendants of this *existing* worker PID. A failed query or
    process churn produces no fabricated complete CPU coverage.
    """
    if not supported():
        return None
    from ctypes import (Structure, WinDLL, POINTER, byref, c_size_t, c_void_p,
                        get_last_error, sizeof, wintypes)

    class ProcessEntry(Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', c_size_t),
                    ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', wintypes.LONG), ('dwFlags', wintypes.DWORD),
                    ('szExeFile', wintypes.WCHAR * 260)]

    class FileTime(Structure):
        _fields_ = [('dwLowDateTime', wintypes.DWORD),
                    ('dwHighDateTime', wintypes.DWORD)]

    class MemoryCounters(Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, c_size_t) for name in ('PeakWorkingSetSize', 'WorkingSetSize',
                'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage',
                'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage',
                'PagefileUsage', 'PeakPagefileUsage', 'PrivateUsage')]


    kernel = WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for name in ('Process32FirstW', 'Process32NextW'):
        func = getattr(kernel, name)
        func.argtypes = [wintypes.HANDLE, POINTER(ProcessEntry)]
        func.restype = wintypes.BOOL
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, POINTER(FileTime),
                                     POINTER(FileTime), POINTER(FileTime),
                                     POINTER(FileTime)]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    if memory:
        psapi = WinDLL('psapi', use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, POINTER(MemoryCounters), wintypes.DWORD]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

    handle = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not handle or handle == c_void_p(-1).value:
        return None
    parents = {}
    chromium = set()
    try:
        entry = ProcessEntry()
        entry.dwSize = sizeof(entry)
        ok = kernel.Process32FirstW(handle, byref(entry))
        if not ok:
            return None
        while ok:
            pid = int(entry.th32ProcessID)
            parents[pid] = int(entry.th32ParentProcessID)
            if memory and entry.szExeFile.casefold() in {
                'msedge.exe', 'chrome.exe', 'chromium.exe', 'chrome-headless-shell.exe', 'headless_shell.exe',
            }:
                chromium.add(pid)
            entry.dwSize = sizeof(entry)
            ok = kernel.Process32NextW(handle, byref(entry))
        if get_last_error() not in (0, 18):  # ERROR_NO_MORE_FILES
            return None
    finally:
        kernel.CloseHandle(handle)

    root = os.getpid()
    descendants = {}
    frontier = {root}
    for depth in range(1, MAX_OWNED_DESCENDANTS + 1):
        children = {pid for pid, parent in parents.items()
                    if parent in frontier and pid != root and pid not in descendants}
        if not children:
            break
        for pid in children:
            descendants[pid] = depth
        if len(descendants) > MAX_OWNED_DESCENDANTS:
            return None
        frontier = children

    if not descendants:
        return {} if memory else None
    result = {}
    for pid, depth in descendants.items():
        child = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not child:
            return None
        try:
            created, exited, system, user = (FileTime(), FileTime(), FileTime(), FileTime())
            if not kernel.GetProcessTimes(child, byref(created), byref(exited),
                                          byref(system), byref(user)):
                return None
            result[pid] = (_filetime_ticks(created),
                           _filetime_ticks(system) + _filetime_ticks(user), depth)
            if memory:
                counters = MemoryCounters()
                counters.cb = sizeof(counters)
                if not psapi.GetProcessMemoryInfo(child, byref(counters), sizeof(counters)):
                    return None
                result[pid] += (int(counters.WorkingSetSize), int(counters.PrivateUsage), pid in chromium)
        finally:
            kernel.CloseHandle(child)
    return result


def paired_cpu_delta(before, after):
    """CPU deltas in milliseconds for stable direct and nested descendants only."""
    if not before or not after:
        return None
    # Refuse to imply complete coverage for newly launched/exited or reused PIDs.
    if before.keys() != after.keys():
        return None
    direct = nested = 0
    for pid, (created, cpu, depth) in before.items():
        other_created, other_cpu, other_depth = after[pid]
        if created != other_created or depth != other_depth or other_cpu < cpu:
            return None
        if depth == 1:
            direct += other_cpu - cpu
        else:
            nested += other_cpu - cpu
    return direct / 10000, nested / 10000


def remaining_identities(identities):
    """Return alive/unknown counts for previously observed (PID, creation time) pairs."""
    if not supported():
        return None
    from ctypes import WinDLL, POINTER, byref, get_last_error, wintypes

    kernel = WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    alive = unknown = 0
    for pid, identity in identities:
        handle = kernel.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            unknown += get_last_error() != 87  # ERROR_INVALID_PARAMETER: PID no longer exists.
            continue
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(byref(t) for t in times)):
                unknown += 1
            elif _filetime_ticks(times[0]) == identity:
                state = kernel.WaitForSingleObject(handle, 0)
                alive += state == 258
                unknown += state not in (0, 258)
        finally:
            kernel.CloseHandle(handle)
    return alive, unknown
