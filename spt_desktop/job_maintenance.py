"""Private, bounded job inventory and separately authorized incomplete-job removal.

Automatic pruning stays in job_pruning: it may remove only sealed COMPLETE jobs.
The manual path never interprets a terminal event as verified publication.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

from . import job_pruning as pruning
from .output_windows import DirectoryGuard, locked_file
from .profile_lifecycle import _identity, _remove_tree

TERMINAL = '.spt-terminal-v1.json'
_FAILURES = frozenset({'ERROR', 'BLOCKED', 'CANCELLED'})
# Bounded background resume scan (PR #661 P2): the display limit alone must
# not authorize unbounded I/O. One scan inspects at most this many candidate
# folders, reads at most this many checkpoint bytes, and runs this long;
# cancellation is checked before every candidate.
RESUME_SCAN_MAX_CANDIDATES = 256
RESUME_SCAN_MAX_BYTES = 96 * 1024 * 1024
RESUME_SCAN_SECONDS = 20.0
_RESUME_SCAN_CHUNK = 1024 * 1024


class _ActiveResume(RuntimeError):
    """Another worker or maintenance operation owns this resume source."""


def record_terminal_status(root, job_id, status):
    """Record only safe, non-COMPLETE terminal metadata for future inventory."""
    if (not pruning._JOB.fullmatch(job_id or '') or status not in
            ('PARTIAL', 'ERROR', 'BLOCKED', 'CANCELLED')):
        return False
    job = Path(root).absolute() / 'jobs' / job_id
    temporary = None
    created = False
    try:
        with DirectoryGuard() as guard:
            guard.include(pruning._checked_ancestors(job))
            if (job / pruning.SEAL).exists() or (job / TERMINAL).exists():
                return False
            temporary = job / (TERMINAL + '.' + uuid.uuid4().hex + '.tmp')
            with temporary.open('x', encoding='utf-8') as stream:
                created = True
                json.dump({'schema': 1, 'job_id': job_id, 'status': status}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(job / TERMINAL)
        return True
    except (OSError, ValueError):
        return False
    finally:
        if created:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                # The best-effort marker cleanup cannot change terminal status.
                # A leftover file remains in private storage for later review.
                pass


def _job_directories(root, *, check_cancel=None, deadline=None, max_entries=4096):
    """List job folders newest-first with bounded enumeration.

    ``os.scandir`` is consumed incrementally: enumeration stops (and
    raises) as soon as more than ``max_entries`` names are seen, and the
    caller-supplied cancellation/deadline polls run during listing so a
    huge history cannot materialize unboundedly before checks start.
    """
    jobs = Path(root).absolute() / 'jobs'
    if not jobs.is_dir():
        return [], False
    pruning._checked_ancestors(jobs)
    found = []
    recovery = False
    count = 0
    with os.scandir(jobs) as scan:
        for entry in scan:
            if check_cancel is not None:
                check_cancel()
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError('Job enumeration deadline exceeded')
            count += 1
            if count > max_entries:
                raise ValueError('Job inventory exceeds the safety bound')
            if entry.name.startswith('.spt-publish-'):
                recovery = True
            if pruning._JOB.fullmatch(entry.name):
                path = jobs / entry.name
                info = pruning._plain(path, directory=True)
                found.append((info.st_mtime_ns, entry.name, path))
    found.sort(reverse=True)
    return found, recovery


def _partition_pages(candidate, entry):
    """Count distinct saved list pages for one audit entry's partition."""
    keys = ('list_filter', 'list_catalog_sha256', 'list_catalog_binding_sha256')
    pages = {row.get('list_page') for row in candidate['records']
             if isinstance(row, dict) and row.get('list_url') == entry.get('note')
             and all(row.get(key) == entry.get(key) for key in keys)
             and type(row.get('list_page')) is int}
    return len(pages)


def _direct_baseline_qualifies(candidate):
    for entry in candidate['audit']:
        if not isinstance(entry, dict):
            continue
        pilot = entry.get('direct_pagination_pilot')
        if (isinstance(pilot, dict) and pilot.get('result') == 'matched'
                and type(pilot.get('compared_pages')) is int
                and pilot['compared_pages'] > 1):
            return True
        # Pilot-free seed: a complete multi-page json partition. The
        # browser verifier proves it live; a single page proves nothing
        # about later pages, so the saved rows must span several pages.
        if (entry.get('result') == 'RECONCILED' and entry.get('used_source') == 'json'
                and type(entry.get('total')) is int and entry['total'] > 0
                and type(entry.get('scanned')) is int
                and entry['scanned'] == entry['total']
                and _partition_pages(candidate, entry) > 1):
            return True
    return False


def recent_direct_inventory(root, current_job, npwp, year, basis, check_cancel=lambda: None):
    """Return the newest usable direct-tail baseline from the app's own short job history.

    A candidate qualifies when it carries a matched multi-page pilot, or
    a complete multi-page json partition whose rows carry body digests.
    Admission is final in the browser: the live verifier re-checks page
    one and every tail page, and any mismatch keeps browser pagination.
    """
    # Keep worker inventory dependencies out of the GUI job-maintenance startup path.
    from coretax_inventory import DIRECT_BASELINE_MAX_BYTES, read_direct_baseline

    check_cancel()
    try:
        recent, _ = _job_directories(root)
    except (OSError, ValueError):
        return None  # Unsafe or unavailable job history never blocks the new capture.
    remaining = DIRECT_BASELINE_MAX_BYTES
    for _, _, folder in recent[:9]:
        check_cancel()
        if folder == Path(current_job).absolute():
            continue
        try:
            path = folder / 'inventory.json'
            with DirectoryGuard() as guard:
                guard.include(pruning._checked_ancestors(folder))
                with locked_file(path) as handle:
                    size = os.fstat(handle.fileno()).st_size
                    if size > remaining:
                        continue
                    remaining -= size
                    candidate = read_direct_baseline(handle, npwp, year, basis)
        except (OSError, ValueError):
            # Deleted, shared or redirected evidence is ineligible for reuse.
            continue
        check_cancel()
        if candidate and _direct_baseline_qualifies(candidate):
            return candidate
    return None


def recent_catalog_facts(root, current_job, year, check_cancel=lambda: None):
    """Return the newest proven period filter facts from recent private jobs.

    Facts are the year filter conditions plus their catalog bindings,
    written by a run whose live catalog proved them. Missing, malformed
    or different-year facts return None; browser capture stays in charge.
    """
    from coretax_inventory import cached_year_filters, plan_year_filters_cached

    check_cancel()
    try:
        recent, _ = _job_directories(root)
    except (OSError, ValueError):
        return None
    for _, _, folder in recent[:9]:
        check_cancel()
        if folder == Path(current_job).absolute():
            continue
        try:
            path = folder / 'period-catalog-cache.json'
            with DirectoryGuard() as guard:
                guard.include(pruning._checked_ancestors(folder))
                with locked_file(path) as handle:
                    raw = handle.read(1024 * 1024 + 1)
        except (OSError, ValueError, UnicodeError):
            continue
        if len(raw) > 1024 * 1024:
            continue
        try:
            facts = json.loads(raw)
        except (UnicodeError, ValueError, RecursionError):
            continue  # Malformed optional evidence never aborts fresh inventory.
        check_cancel()
        if not isinstance(facts, dict) or facts.get('year') != year:
            continue
        # Re-prove shape through the same gates the planner uses.
        if cached_year_filters({'eligible': True, **facts}, year) is None:
            continue
        if not plan_year_filters_cached(facts, year).get('eligible'):
            continue
        return facts
    return None


def _resume_digest(*parts):
    digest = hashlib.sha256()
    for part in parts:
        digest.update(json.dumps(part, separators=(',', ':'), ensure_ascii=True).encode('utf-8'))
        digest.update(b'\0')
    return digest.hexdigest()


def _resume_preflight_sizes(folder, byte_budget, check_cancel):
    """Charge checkpoint sizes before reading any of them.

    Returns ``(inventory, selection, run)`` sizes, or ``None`` when the
    candidate cannot fit the remaining byte budget. Sizes come from
    checked ``lstat`` before any content read, so a tiny budget refuses
    without decoding whole checkpoints; the caller charges attempted
    reads (including refusals) against the scan budget.
    """
    check_cancel()
    sizes = {}
    for name in ('inventory.json', 'selection.json', 'run.json'):
        sizes[name] = pruning._plain(folder / name).st_size
    total = sum(sizes.values())
    if total > byte_budget:
        return None
    return sizes


def _resume_scan_poll(deadline, check_cancel):
    check_cancel()
    if time.monotonic() >= deadline:
        raise TimeoutError('Resume scan deadline exceeded')


def _read_resume_checkpoint(handle, reserved, *, deadline, check_cancel):
    """Read one reserved checkpoint in bounded chunks with cancel polls.

    Reads never exceed the preflight reservation, poll cancellation and the
    deadline before and after every chunk, and poll again after decoding so
    a large manifest cannot outlive a stop request or scan deadline.
    """
    raw = bytearray()
    received = 0
    while True:
        _resume_scan_poll(deadline, check_cancel)
        piece = handle.read(min(_RESUME_SCAN_CHUNK, reserved + 1 - received))
        _resume_scan_poll(deadline, check_cancel)
        if not piece:
            break
        received += len(piece)
        if received > reserved:
            raise ValueError('Resume checkpoint exceeds the scan byte budget')
        raw.extend(piece)
    if received != reserved:
        raise ValueError('Resume checkpoint changed size after preflight')
    _resume_scan_poll(deadline, check_cancel)
    value = json.loads(bytes(raw))
    _resume_scan_poll(deadline, check_cancel)
    return value, bytes(raw)


def _resume_checkpoint_values(folder, *, deadline, byte_budget, check_cancel,
                              charge):
    """Read inventory/selection bytes and the run projection under custody.

    ``byte_budget`` is the remaining scan budget; preflight sizes are
    stored in ``charge[0]`` before any content is read so the caller can
    charge attempted reads even when a later check refuses the candidate.
    The deadline/cancel callback is polled within each chunked read and
    after decoding.
    """
    sizes = _resume_preflight_sizes(folder, byte_budget, check_cancel)
    if sizes is None:
        raise ValueError('Resume checkpoint exceeds the scan byte budget')
    charge[0] = sum(sizes.values())
    with DirectoryGuard() as guard:
        guard.include(pruning._checked_ancestors(folder))
        info = pruning._plain(folder, directory=True)
        if (folder / pruning.SEAL).exists():
            raise ValueError('Sealed job is not resumable')
        if any(child.name.startswith('publication-recovery-')
               for child in folder.iterdir()):
            raise ValueError('Job with publication recovery is not resumable')
        values, raws = {}, {}
        for name in ('inventory.json', 'selection.json'):
            _resume_scan_poll(deadline, check_cancel)
            reserved = sizes[name]
            with locked_file(folder / name) as handle:
                opened_size = os.fstat(handle.fileno()).st_size
                if opened_size != reserved:
                    raise ValueError('Resume checkpoint changed size after preflight')
                # Cap the actual read to the preflight reservation: a file
                # grown between preflight and open cannot exceed budget.
                value, raw = _read_resume_checkpoint(
                    handle, reserved, deadline=deadline,
                    check_cancel=check_cancel)
            if not isinstance(value, dict):
                raise ValueError('Invalid resume checkpoint')
            values[name], raws[name] = value, raw
        run_path = folder / 'run.json'
        return info, values, raws, run_path, sizes


def _resume_entry(job_id, folder, *, deadline, byte_budget, check_cancel,
                  charge):
    """Build one resumable-job summary; raise when the folder is ineligible.

    The returned ``source_identity`` binds the exact folder object
    (device/inode), inventory and selection bytes, scope, detail source
    and selected IDs shown to the operator; the worker revalidates it
    under custody before launching a browser.

    ``charge[0]`` holds the preflight byte total once sizes are known;
    the caller charges it even when this candidate is then refused.
    """
    info, values, raws, run_path, sizes = _resume_checkpoint_values(
        folder, deadline=deadline, byte_budget=byte_budget,
        check_cancel=check_cancel, charge=charge)
    # The run projection is streamed against the scan deadline and capped
    # to its preflight reservation, so a grown run.json cannot exceed the
    # charged budget; cancellation polls within the streaming reader too.
    check_cancel()
    if time.monotonic() >= deadline:
        raise TimeoutError('Resume scan deadline exceeded')
    run, _fingerprint = pruning._read_run_metadata(
        run_path, deadline=deadline, context='resume_scan',
        max_bytes=sizes['run.json'], check=check_cancel)
    if not isinstance(run, dict) or run.get('complete') is not False:
        raise ValueError('Completed or unknown job is not resumable')
    inventory, selection = values['inventory.json'], values['selection.json']
    inventory_digest = hashlib.sha256(raws['inventory.json']).hexdigest()
    selection_digest = hashlib.sha256(raws['selection.json']).hexdigest()
    if selection.get('inventory_sha256') != inventory_digest:
        raise ValueError('Resume inventory changed')
    if 'cli_detail_scope' in selection:
        raise ValueError('CLI-only selection is not a desktop resume source')
    npwp, year = inventory.get('npwp'), inventory.get('year')
    basis = inventory.get('year_basis')
    detail_source = selection.get('detail_source')
    selected_ids = selection.get('selected_ids')
    scope = selection.get('scope')
    if (not isinstance(npwp, str) or type(year) not in (str, int)
            or basis not in ('period', 'submission')
            or scope != {'npwp': npwp, 'year': year, 'year_basis': basis}
            or not isinstance(detail_source, str)
            or not isinstance(selected_ids, list)
            or any(not isinstance(item, str) for item in selected_ids)
            or (run.get('npwp'), run.get('year'), run.get('year_basis'))
            != (npwp, year, basis)):
        raise ValueError('Invalid resume checkpoint values')
    identity = {
        'folder': list(_identity(info)),
        'inventory_sha256': inventory_digest,
        'selection_sha256': selection_digest,
        'npwp': npwp, 'year': year, 'year_basis': basis,
        'detail_source': detail_source,
        'selected_ids_sha256': _resume_digest(selected_ids),
    }
    entry = {'job_id': job_id, 'npwp': npwp, 'year': str(year),
             'detail_source': detail_source,
             'selected_count': len(selected_ids),
             'checkpoint_time': os.path.getmtime(folder),
             'source_identity': identity}
    return entry, sum(sizes.values())


def _validate_resume_scan_budgets(limit, max_candidates, max_bytes, timeout):
    if type(limit) is not int or limit < 0:
        raise ValueError('Invalid resume scan limit')
    if type(max_candidates) is not int or max_candidates < 0:
        raise ValueError('Invalid resume scan candidate budget')
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError('Invalid resume scan byte budget')
    if not isinstance(timeout, (int, float)) or timeout < 0:
        raise ValueError('Invalid resume scan timeout')


def resumable_jobs(root, *, limit=20, check_cancel=lambda: None,
                   max_candidates=RESUME_SCAN_MAX_CANDIDATES,
                   max_bytes=RESUME_SCAN_MAX_BYTES,
                   timeout=RESUME_SCAN_SECONDS):
    """List private job folders whose saved checkpoints can continue detail capture.

    Newest first. A candidate qualifies only with inventory.json and
    selection.json, a readable incomplete run.json, no publication seal or
    recovery, a desktop-scope selection manifest whose inventory hash
    matches, and a run projection agreeing on scope. Missing or malformed
    evidence skips the candidate; this scan never raises for one job.
    Aggregate work is bounded by candidate, byte and time budgets, and
    ``check_cancel`` is polled between candidates so a background scan can
    be abandoned promptly.
    """
    _validate_resume_scan_budgets(limit, max_candidates, max_bytes, timeout)
    if limit == 0 or max_candidates == 0 or max_bytes == 0:
        return []
    # Deadline starts before enumeration so listing time counts too.
    deadline = time.monotonic() + float(timeout)
    try:
        recent, _ = _job_directories(root, check_cancel=check_cancel,
                                     deadline=deadline)
    except (OSError, ValueError, TimeoutError):
        return []
    check_cancel()
    spent = 0
    found = []
    inspected = 0
    for _, job_id, folder in recent:
        if len(found) >= limit or inspected >= max_candidates:
            break
        if time.monotonic() >= deadline:
            break
        check_cancel()
        inspected += 1
        charge = [0]
        try:
            entry, size = _resume_entry(
                job_id, folder, deadline=deadline,
                byte_budget=max_bytes - spent, check_cancel=check_cancel,
                charge=charge)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
            # Deeply nested JSON manifests can raise RecursionError from
            # json.loads; refuse that candidate instead of aborting the scan.
            # Refused candidates still charge every byte actually read.
            pruning.diagnostics.record('operation.failed', level='DEBUG',
                                       error=error, reason='resume_scan_refused')
            spent += charge[0]
            continue
        spent += charge[0] if charge[0] else size
        if spent > max_bytes:
            break
        found.append(entry)
    return found


def _terminal_status(job, deadline, *, evidence=None):
    path = job / TERMINAL
    try:
        pruning._plain(path)
    except FileNotFoundError:
        if evidence is not None:
            evidence[TERMINAL] = None
        return None
    data, fingerprint = pruning._read_json_fingerprinted(path, max_bytes=2048,
                                                         deadline=deadline)
    if evidence is not None:
        evidence[TERMINAL] = fingerprint
    if (not isinstance(data, dict) or set(data) != {'schema', 'job_id', 'status'}
            or data['schema'] != 1 or data['job_id'] != job.name
            or data['status'] not in ('PARTIAL', 'ERROR', 'BLOCKED', 'CANCELLED')):
        raise ValueError('Invalid terminal job marker')
    return data['status']


def _classification(job, deadline, *, evidence=None):
    """Unknown evidence is protected, not assumed to be a failed job."""
    terminal = _terminal_status(job, deadline, evidence=evidence)
    path = job / 'run.json'
    try:
        pruning._plain(path)
    except FileNotFoundError:
        run, fingerprint = None, None
    else:
        run, fingerprint = pruning._read_run_metadata(path, deadline=deadline, context='storage_inventory')
    if evidence is not None:
        evidence['run.json'] = fingerprint
    if run is not None and not isinstance(run, dict):
        raise ValueError('Invalid run record')
    if run is not None and run.get('complete') is True:
        return 'COMPLETE'
    if run is not None and run.get('complete') is False:
        return 'FAILED' if terminal in _FAILURES else 'PARTIAL'
    if run is None and terminal in _FAILURES:
        return 'FAILED'
    return 'PROTECTED'


def _has_recovery(job):
    return any(child.name.startswith('publication-recovery-') for child in job.iterdir())


def _snapshot_digest(job, inventory):
    """Bind an approval to actual native objects, not just matching file bytes."""
    info = pruning._plain(job, directory=True)
    digest = hashlib.sha256()
    digest.update(json.dumps(
        [info.st_dev, info.st_ino, info.st_mtime_ns],
        separators=(',', ':')).encode('ascii'))
    for name, fingerprint in sorted(inventory.items()):
        digest.update(json.dumps(
            [name, fingerprint], separators=(',', ':'), ensure_ascii=True
        ).encode('utf-8'))
    return digest.hexdigest()


def inspect_job_storage(root, keep=pruning.DEFAULT_KEEP_JOBS, *, active_id=None):
    """Read-only dashboard and authorization snapshot. Never follows links.

    protected overlaps status counts: every unfinished/unknown job and every
    retained newest-N job is protected *from automatic pruning*. A partial
    scan still returns the subset that passed every check; scan_complete stays
    False so the dashboard's lower-bound estimate remains honest. Automatic
    pruning is a separate path (controller._finish -> prune_published_jobs)
    and is not gated by this flag.
    """
    pruning.validate_keep_jobs(keep)
    result = {'total': 0, 'complete': 0, 'partial': 0, 'failed': 0,
              'protected': 0, 'retained': 0, 'oversized': 0,
              'estimated_bytes': 0, 'scan_complete': True,
              'removable': ()}
    if not pruning._windows():
        return result
    with pruning._PRUNE_LOCK:
        try:
            entries, recovery = _job_directories(root)
        except (OSError, ValueError):
            result['scan_complete'] = False
            return result
        result['total'] = len(entries)
        result['retained'] = min(keep, len(entries))
        authorized = []
        global_deadline = time.monotonic() + 120
        for index, (modified_ns, job_id, job) in enumerate(entries):
            if time.monotonic() >= global_deadline:
                result['scan_complete'] = False
                result['protected'] += len(entries) - index
                break
            try:
                deadline = min(time.monotonic() + 60, global_deadline)
                with DirectoryGuard() as guard:
                    guard.include(pruning._checked_ancestors(job))
                    evidence = {}
                    status = _classification(job, deadline, evidence=evidence)
                    inventory = {}
                    count, _, bytes_used = pruning._tree_digest(
                        job, deadline=deadline, include_bytes=True,
                        inventory=inventory)
                    if any(inventory.get(name) != fingerprint
                           for name, fingerprint in evidence.items()):
                        raise ValueError('Job classification evidence changed')
                    sealed = (job / pruning.SEAL).exists()
                    if sealed:
                        bytes_used += pruning._plain(job / pruning.SEAL).st_size
                    flagged = _has_recovery(job)
                result['estimated_bytes'] += bytes_used
                if status != 'PROTECTED':
                    result[status.lower()] += 1
                if (status != 'COMPLETE' or index < keep or flagged or recovery
                        or job_id == active_id or not sealed or keep == 0):
                    result['protected'] += 1
                if (status in ('PARTIAL', 'FAILED') and (job / TERMINAL).is_file()
                        and not flagged and not recovery and not sealed
                        and job_id != active_id):
                    authorized.append({'id': job_id, 'status': status,
                                       'bytes': bytes_used,
                                       'digest': _snapshot_digest(job, inventory),
                                       'modified_ns': modified_ns})
            except pruning._MetadataTooLarge:
                result['scan_complete'] = False
                result['protected'] += 1
                result['oversized'] += 1
            except (OSError, ValueError, TypeError, KeyError, RecursionError,
                    TimeoutError, UnicodeError):
                result['scan_complete'] = False
                result['protected'] += 1
        # Isolate unverifiable jobs instead of cancelling every manual
        # candidate. Each authorized entry passed its own full inspection,
        # and delete_incomplete_jobs revalidates the approved snapshot.
        result['removable'] = tuple(authorized)
        return result


def _valid_delete_approvals(approvals):
    return (
        isinstance(approvals, tuple) and len(approvals) <= 4096
        and all(
            isinstance(pair, tuple) and len(pair) == 2
            and type(pair[0]) is str and pruning._JOB.fullmatch(pair[0])
            and type(pair[1]) is str
            and re.fullmatch('[0-9a-f]{64}', pair[1])
            for pair in approvals)
        and len(set(approvals)) == len(approvals)
        and len({item[0] for item in approvals}) == len(approvals))


def _delete_result(removed, incomplete, reasons, report_reasons):
    result = {'removed': removed, 'incomplete': incomplete}
    if report_reasons:
        result['rejected'] = tuple(reasons)
    return result


@contextmanager
def _source_resume_fence(root, job_id):
    """Hold the cross-process resume source fence for one deletion target."""
    fence = pruning.SourceResumeFence(root, job_id)
    try:
        fence.acquire()
    except (RuntimeError, OSError, ValueError):
        raise _ActiveResume(job_id) from None
    try:
        yield fence
    finally:
        try:
            fence.release()
        except (OSError, ValueError, RuntimeError) as error:
            pruning.diagnostics.record(
                'operation.failed', job_id=job_id, level='WARNING',
                error=error, reason='resume_custody_release')


def delete_incomplete_jobs(root, approvals, *, active_id=None,
                           report_reasons=False):
    """Delete only inspected, explicitly selected incomplete job snapshots.

    approvals: tuple of (32-hex job_id, 64-hex snapshot hash). This is not a
    generic arbitrary-directory cleaner. Output Downloads is never consulted.
    report_reasons adds a fixed-enum `rejected` tuple to the result; callers
    that omit it receive the original result shape unchanged.
    """
    if type(report_reasons) is not bool:
        raise ValueError('Invalid rejection reporting mode')
    reasons = []

    def reject(reason):
        if report_reasons:
            reasons.append(reason)
    if not _valid_delete_approvals(approvals):
        raise ValueError('Invalid manually approved job snapshots')
    if not pruning._windows() or not approvals:
        reject('disabled')
        return _delete_result(0, bool(approvals), reasons, report_reasons)
    removed, incomplete = 0, False
    with pruning._PRUNE_LOCK:
        try:
            entries, global_recovery = _job_directories(root)
            if global_recovery:
                reject('global_recovery')
                return _delete_result(0, True, reasons, report_reasons)
            known = {job_id: job for _, job_id, job in entries}
            deadline_global = time.monotonic() + 120
            for job_id, approved_digest in approvals:
                if time.monotonic() >= deadline_global:
                    incomplete = True
                    reject('deadline')
                    break
                if job_id == active_id or job_id not in known:
                    incomplete = True
                    reject('active' if job_id == active_id else 'unknown')
                    continue
                job = known[job_id]
                try:
                    deadline = min(time.monotonic() + 60, deadline_global)
                    with _source_resume_fence(root, job_id), DirectoryGuard() as guard:
                        expected = pruning._checked_ancestors(job)
                        guard.include(expected)
                        if (job / pruning.SEAL).exists() or _has_recovery(job):
                            incomplete = True
                            reject('seal_or_recovery')
                            continue
                        if _terminal_status(job, deadline) is None:
                            incomplete = True
                            reject('no_terminal')
                            continue
                        evidence = {}
                        status = _classification(job, deadline, evidence=evidence)
                        if evidence.get(TERMINAL) is None:
                            incomplete = True
                            reject('no_terminal')
                            continue
                        if status not in ('PARTIAL', 'FAILED'):
                            incomplete = True
                            reject('wrong_status')
                            continue
                        # Recovery may have begun since the selection screen.
                        _, recovery = _job_directories(root)
                        if recovery:
                            incomplete = True
                            reject('recovery')
                            continue
                        inventory = {}
                        pruning._tree_digest(
                            job, deadline=deadline, inventory=inventory)
                        if (any(inventory.get(name) != fingerprint
                                for name, fingerprint in evidence.items())
                                or _snapshot_digest(job, inventory) != approved_digest):
                            incomplete = True
                            reject('changed')
                            continue
                        _remove_tree(job, expected[job], guard, expected, deadline,
                                     verified_inventory=inventory)
                        removed += 1
                except _ActiveResume:
                    incomplete = True
                    reject('active_resume')
                except (OSError, ValueError, TypeError, KeyError, RecursionError,
                        TimeoutError, UnicodeError):
                    incomplete = True
                    reject('error')
        except (OSError, ValueError, TypeError):
            incomplete = True
            reject('error')
    failed = removed != len(approvals)
    return _delete_result(removed, bool(incomplete or failed), reasons,
                          report_reasons)
