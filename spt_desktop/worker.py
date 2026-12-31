"""Worker scraper milik aplikasi; stdout hanya memuat protokol event terbatas."""
import argparse
import contextlib
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import coretax
from coretax_exporter import validate_scope
from coretax_json import validate_detail_source
from coretax_browser import (CaptureCancelled, CoretaxLanguageMismatch, PortalAccessBlocked,
                             SessionExpiring, TaxpayerSearchTimeout,
                             bind_mpn_taxpayer,
                             collect_inventory, collect_details, _atomic_checkpoint)
from coretax_resume import persist_selection
from coretax_run_json import RUN_JSON_MAX_BYTES, RunJsonTooLarge
from coretax_transport import system_ca_manager
from coretax_mpn_browser import collect_mpn
from .audit_program_load import run_audit_program_load
from .auth import AuthBlocked,authenticate_owned
from .events import Progress
from .event_messages import annotate_message
from .credentials import APPPORTAL_ORIGIN
from .faktur import (FakturBrowserFailure, FakturManualLogin, FakturRefused,
                     authenticate_faktur, capture_faktur, faktur_browser_step,
                     faktur_checkpoint_scope, open_faktur)
from .faktur_checkpoint import FakturCheckpointUnavailable, open_checkpoint
from . import diagnostics
from .interaction import START_FRAME_LIMIT, ConsentTimeout, Requests, replacement_consent, select_records
from .kkp_api import KkpApi, case_id_from_url, read_api_catalog, read_api_inventory, run_api_batch, run_api_deletion
from .kkp_browser import OPEN_BUTTON_REFUSALS, WorkingPaperPage
from .kkp_catalog import save_catalog
from .kkp_ews import run_kkp_ews, run_kkp_ews_upload
from .kkp_runtime_probe import monitor as kkp_runtime_monitor
from .kkp_plan import KkpDeletion, KkpInventory, KkpRefused, parse_input, preview_digest, select_kkp_deletion
from .my_cases import run_my_cases
from .output import DESKTOP_OUTPUT_POLICY, existing_outputs, publish_faktur, publish_workbooks
from .paths import FAKTUR_WORKBOOK_NAME, downloads_folder, held_storage_folder
from .profile_lifecycle import temporary_profile
from .job_maintenance import recent_catalog_facts, recent_direct_inventory
from .job_pruning import SEAL as _JOB_SEAL, SourceResumeFence, _PRUNE_LOCK, seal_completed_job
from .output_windows import DirectoryGuard, locked_file
from .profile_lifecycle import _identity as _folder_identity, _ordinary


def playwright_factory():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _record_run_json_too_large(job_id, error, status):
    """Fixed safe refusal; the atomic writer kept the prior durable bytes."""
    diagnostics.record('operation.failed', job_id=job_id, level='ERROR', error=error,
                       status=status, reason='run_json_too_large')


def _finish_run_json_too_large(job_id, progress, error):
    """Terminal refusal for a deterministic oversized checkpoint."""
    _record_run_json_too_large(job_id, error, 'ERROR')
    progress.finished(False, None, status='ERROR',
                      message='Checkpoint run.json melebihi batas 128 MiB yang didukung. '
                              'Checkpoint lokal tidak diperbarui; tidak ada hasil COMPLETE.',
                      message_code='terminal.run_json_too_large')


def _attachment_progress(progress, label, done, total, verified_count=None, *, mode=None):
    try:
        progress.attachment(label, done, total, verified_count, mode=mode)
    except (RuntimeError, ValueError):  # nosec B110 - Progress cannot alter capture or terminal state.
        pass


def _report_detail_fallback(progress, record, ordinal, total, verified, detail_source, reported):
    detail = record.get('detail_source')
    if (detail_source != 'json-first' or ordinal in reported or not isinstance(detail, dict)
            or detail.get('requested') != 'json-first' or detail.get('used') != 'dom'):
        return
    reported.add(ordinal)
    progress.detail_fallback(ordinal, total, verified, detail.get('source_reason'))


def _detail_source_options(detail_source, progress):
    if detail_source != 'json-first':
        return {}
    l3b_pilot = os.environ.get('SPT_L3B_ATTACHMENT_PILOT') == '1'
    return {'detail_source': detail_source, 'masa_api_first': 'all', 'l3b_api_first': l3b_pilot,
            'on_attachment_progress': (
                lambda label, done, total, verified_count=None, *, mode=None:
                _attachment_progress(progress, label, done, total, verified_count, mode=mode))}


def _inventory_options(root, folder, npwp, year, detail_source, check_cancel):
    """Desktop JSON acceleration options from this install's private history."""
    if detail_source != 'json-first':
        return {}
    # Sequential tail by default: bounded concurrency stays an explicit
    # opt-in until exact-head live parity evidence passes acceptance.
    return {
        'direct_pagination_auto': True,
        'direct_pagination_baseline': recent_direct_inventory(
            root, folder, npwp, year, 'period', check_cancel),
        'cached_catalog_facts': recent_catalog_facts(root, folder, year, check_cancel),
    }


_LEGACY_SELECTION_REFUSAL = 'Legacy desktop selection has no manifest; rebuild offline or start a new job'
_RESUME_JOB_RE = re.compile(r'[A-Za-z0-9_-]{1,64}')
_RESUME_IDENTITY_KEYS = frozenset({
    'folder', 'inventory_sha256', 'selection_sha256', 'npwp', 'year',
    'year_basis', 'detail_source', 'selected_ids_sha256'})
_RESUME_HEX_RE = re.compile(r'[0-9a-f]{64}')
_RESUME_PAYLOAD_MAX = 4096
_RESUME_REFUSAL = 'Resume source changed; refused'


def _resume_digest(*parts):
    digest = hashlib.sha256()
    for part in parts:
        digest.update(json.dumps(
            part, separators=(',', ':'), ensure_ascii=True).encode('utf-8'))
        digest.update(b'\0')
    return digest.hexdigest()


def _valid_resume_identity(identity):
    if not isinstance(identity, dict) or set(identity) != _RESUME_IDENTITY_KEYS:
        return False
    folder = identity.get('folder')
    if (not isinstance(folder, (list, tuple)) or len(folder) != 2
            or any(type(value) is not int or value < 0 for value in folder)
            or not any(folder)):
        return False
    if any(not isinstance(identity[key], str)
           or _RESUME_HEX_RE.fullmatch(identity[key]) is None
           for key in ('inventory_sha256', 'selection_sha256',
                       'selected_ids_sha256')):
        return False
    return (isinstance(identity.get('npwp'), str)
            and type(identity.get('year')) in (str, int)
            and identity.get('year_basis') in ('period', 'submission')
            and isinstance(identity.get('detail_source'), str))


def _parse_resume_job(value):
    """Decode the controller's bound resume payload; return (job_id, identity)."""
    if not isinstance(value, str) or len(value) > _RESUME_PAYLOAD_MAX:
        raise ValueError('Invalid resume job identifier')
    try:
        payload = json.loads(value)
    except (ValueError, TypeError):
        raise ValueError('Invalid resume job identifier') from None
    if (not isinstance(payload, dict) or set(payload) != {'job_id', 'identity'}
            or not isinstance(payload.get('job_id'), str)
            or _RESUME_JOB_RE.fullmatch(payload['job_id']) is None
            or not _valid_resume_identity(payload.get('identity'))):
        raise ValueError('Invalid resume job identifier')
    return payload['job_id'], payload['identity']


def _file_state(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _held_checkpoint(path):
    """Open a checkpoint under native custody; return (record, value, digest).

    The returned record must be kept until the whole resume ends: on
    Windows the held handle denies write/delete sharing, so a concurrent
    manifest swap cannot replace the validated bytes during capture or
    publication. ``locked_file`` is a context manager; entering it here
    and deferring ``__exit__`` to ``_close_held`` keeps that custody.
    """
    from coretax_run_json import read_json_checkpoint

    holder = locked_file(path)
    stream = holder.__enter__()
    try:
        state = _file_state(os.fstat(stream.fileno()))
        if _file_state(path.lstat()) != state:
            raise ValueError('Output file changed while opening')
        value, raw = read_json_checkpoint(
            stream, filename=path.name, max_bytes=RUN_JSON_MAX_BYTES,
            other_too_large='Resume inventory or selection exceeds the supported size')
        after = os.fstat(stream.fileno())
        if (not isinstance(value, dict)
                or _file_state(after) != state
                or _file_state(path.lstat()) != state):
            raise ValueError('Invalid resume inventory or selection')
        digest = hashlib.sha256(raw).hexdigest()
        return (path, holder, stream, state, digest), value, digest
    except BaseException:
        holder.__exit__(None, None, None)
        raise


def _held_holder(record):
    return record[1] if isinstance(record, tuple) and len(record) == 5 else record


def _close_held(held, *, job_id=None):
    """Release held checkpoint custody best-effort; return all errors.

    Every handle is attempted even after an earlier release fails, and each
    failure is recorded content-free via diagnostics for later review.
    """
    if held is None:
        return ()
    errors = []
    for record in held:
        try:
            _held_holder(record).__exit__(None, None, None)
        except Exception as error:  # Best effort: never skip remaining handles.
            errors.append(error)
            diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                               error=error, reason='resume_custody_release')
    return tuple(errors)


def _release_resume_handles(guard, held, fence, *, job_id=None):
    """Release resume custody in reverse acquisition order; never raise."""
    errors = list(_close_held(held, job_id=job_id))
    actions = (guard.close if guard is not None else None,
               fence.release if fence is not None else None)
    for action in actions:
        if action is None:
            continue
        try:
            action()
        except Exception as error:  # Best effort: release must not undo terminal.
            errors.append(error)
            diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                               error=error, reason='resume_custody_release')
    return tuple(errors)


def _verify_held(held):
    """Recheck held manifest state and bytes before publication; refuse drift."""
    for record in held or ():
        if not (isinstance(record, tuple) and len(record) == 5):
            continue
        path, _holder, stream, state, digest = record
        try:
            opened = os.fstat(stream.fileno())
            current = path.lstat()
        except (OSError, ValueError) as error:
            raise ValueError(_RESUME_REFUSAL) from error
        if (not _ordinary(opened) or not _ordinary(current)
                or _file_state(opened) != state
                or _file_state(current) != state):
            raise ValueError(_RESUME_REFUSAL)
        try:
            stream.seek(0)
            check = hashlib.sha256()
            while True:
                piece = stream.read(1024 * 1024)
                if not piece:
                    break
                check.update(piece)
        except (OSError, ValueError) as error:
            raise ValueError(_RESUME_REFUSAL) from error
        if check.hexdigest() != digest:
            raise ValueError(_RESUME_REFUSAL)


def _same_record_identities(approved, expected):
    from coretax_resume import _IDENTITY_FIELDS

    records = approved.get('records') if isinstance(approved, dict) else None
    expected_records = expected.get('records') if isinstance(expected, dict) else None
    if not isinstance(records, list) or not isinstance(expected_records, list):
        return False
    if len(records) != len(expected_records):
        return False
    return all(
        isinstance(actual, dict)
        and all(actual.get(key) == original.get(key) for key in _IDENTITY_FIELDS)
        for actual, original in zip(records, expected_records))


def _certify_persisted_selection(folder, run, detail_source):
    """Certify the persisted selection against the approved run under custody.

    Inventory and selection are read while both handles and their folder
    guard are held; any mismatch in IDs, source mode, scope, inventory
    digest or record identities refuses without emitting an attestation.
    """
    from coretax_pdf import _directories
    from coretax_resume import _selected
    from coretax_run_json import read_json_checkpoint

    with DirectoryGuard() as guard:
        guard.include(_directories(folder))
        info = folder.lstat()
        if not _ordinary(info, directory=True):
            raise ValueError(_RESUME_REFUSAL)
        with locked_file(folder / 'inventory.json') as inventory_stream:
            with locked_file(folder / 'selection.json') as selection_stream:
                inventory, inventory_raw = read_json_checkpoint(
                    inventory_stream, filename='inventory.json',
                    max_bytes=RUN_JSON_MAX_BYTES,
                    other_too_large='Resume inventory or selection exceeds the supported size')
                saved, selection_raw = read_json_checkpoint(
                    selection_stream, filename='selection.json',
                    max_bytes=RUN_JSON_MAX_BYTES,
                    other_too_large='Resume inventory or selection exceeds the supported size')
                inventory_digest = hashlib.sha256(inventory_raw).hexdigest()
                selection_digest = hashlib.sha256(selection_raw).hexdigest()
                selection = run.get('selection') if isinstance(run, dict) else None
                if (not isinstance(inventory, dict) or not isinstance(saved, dict)
                        or not isinstance(selection, dict)
                        or 'cli_detail_scope' in saved
                        or saved.get('detail_source') != detail_source
                        or selection.get('selected_ids') != saved.get('selected_ids')):
                    raise ValueError(_RESUME_REFUSAL)
                try:
                    expected = _selected(inventory, saved, inventory_digest)
                except (ValueError, TypeError, KeyError):
                    raise ValueError(_RESUME_REFUSAL) from None
                if ((expected.get('npwp'), expected.get('year'),
                     expected.get('year_basis'))
                        != (run.get('npwp'), run.get('year'),
                            run.get('year_basis'))
                        or not _same_record_identities(run, expected)):
                    raise ValueError(_RESUME_REFUSAL)
                origin = {
                    'folder': list(_folder_identity(info)),
                    'inventory_sha256': inventory_digest,
                    'selection_sha256': selection_digest,
                    'npwp': expected.get('npwp'), 'year': expected.get('year'),
                    'year_basis': expected.get('year_basis'),
                    'detail_source': saved.get('detail_source'),
                    'selected_ids_sha256': _resume_digest(saved.get('selected_ids')),
                }
    if not _valid_resume_identity(origin):
        raise ValueError(_RESUME_REFUSAL)
    return origin


def _resume_bound_identity(source, expected, guard):
    """Recompute the picker identity under the lifetime guard; compare exactly.

    ``guard`` is the single populated lifetime guard created by
    ``_resume_checkpoint``. Inventory/selection streams opened here stay
    open (returned in the custody tuple) for the whole resume on
    Windows, denying concurrent replacement of the validated bytes.
    """
    from coretax_pdf import _directories
    from spt_desktop.profile_lifecycle import _ordinary

    from .job_pruning import _read_run_metadata

    guard.include(_directories(source))
    info = source.lstat()
    if not _ordinary(info, directory=True):
        raise ValueError(_RESUME_REFUSAL)
    inventory_record, inventory, inventory_digest = _held_checkpoint(
        source / 'inventory.json')
    try:
        selection_record, saved, selection_digest = _held_checkpoint(
            source / 'selection.json')
    except BaseException:
        _close_held((inventory_record,))
        raise
    held = (inventory_record, selection_record)
    try:
        run_projection, _fp = _read_run_metadata(
            source / 'run.json', deadline=time.monotonic() + 120,
            context='resume_admission')
    except BaseException:
        _close_held(held)
        raise
    if not isinstance(run_projection, dict) or run_projection.get('complete') is not False:
        _close_held(held)
        raise ValueError(_RESUME_REFUSAL)
    if ((run_projection.get('npwp'), run_projection.get('year'),
         run_projection.get('year_basis'))
            != (inventory.get('npwp'), inventory.get('year'),
                inventory.get('year_basis'))):
        _close_held(held)
        raise ValueError(_RESUME_REFUSAL)
    if 'cli_detail_scope' in saved:
        _close_held(held)
        raise ValueError(_RESUME_REFUSAL)
    scope = saved.get('scope')
    actual = {
        'folder': list(_folder_identity(info)),
        'inventory_sha256': inventory_digest,
        'selection_sha256': selection_digest,
        'npwp': inventory.get('npwp'), 'year': inventory.get('year'),
        'year_basis': inventory.get('year_basis'),
        'detail_source': saved.get('detail_source'),
        'selected_ids_sha256': _resume_digest(saved.get('selected_ids')),
    }
    if actual != expected:
        _close_held(held)
        raise ValueError(_RESUME_REFUSAL)
    if scope != {'npwp': inventory.get('npwp'), 'year': inventory.get('year'),
                 'year_basis': inventory.get('year_basis')}:
        _close_held(held)
        raise ValueError(_RESUME_REFUSAL)
    return actual, inventory, inventory_digest, saved, held


def _admit_resume_run(source, identity, inventory, inventory_digest, saved):
    """Derive the run from the held snapshot; enforce admission rules.

    The run is built from the inventory/selection values already read
    under the lifetime guard (``_selected``), never by re-reading the
    folder, so a same-scope replacement between validation and load
    cannot alter the approved subset.
    """
    from coretax_resume import _selected

    if (source / _JOB_SEAL).exists() or (source / _JOB_SEAL).is_symlink():
        raise ValueError(_RESUME_REFUSAL)
    if any(child.name.startswith('publication-recovery-')
           for child in source.iterdir()):
        raise ValueError(_RESUME_REFUSAL)
    run = _selected(inventory, saved, inventory_digest)
    detail_source = saved.get('detail_source')
    if detail_source == 'json-only':
        raise ValueError('json-only is a Corporate CLI-only mode')
    if 'cli_detail_scope' in saved:
        raise ValueError(_RESUME_REFUSAL)
    if run.get('complete') is True:
        raise ValueError(_RESUME_REFUSAL)
    # Desktop policy is stamped by run_job on fresh jobs; a resumed folder
    # must already carry it (or no policy field while still pre-publication).
    policy = run.get('desktop_output_policy')
    if policy is not None and policy != DESKTOP_OUTPUT_POLICY:
        raise ValueError(_RESUME_REFUSAL)
    npwp, year = validate_scope(run['npwp'], run['year'])
    if (identity.get('npwp'), identity.get('year'),
            identity.get('year_basis'), identity.get('detail_source'),
            identity.get('selected_ids_sha256')) != (
            npwp, year, run.get('year_basis'), detail_source,
            _resume_digest(saved.get('selected_ids'))):
        raise ValueError(_RESUME_REFUSAL)
    # The held run must be the validated subset: same digest, same scope.
    if run.get('selection', {}).get('selected_ids') != saved.get('selected_ids'):
        raise ValueError(_RESUME_REFUSAL)
    return run, detail_source, npwp, year


def _resume_checkpoint(root, resume_job, identity):
    """Resolve, admit and pin the saved desktop job folder for its lifetime.

    Admission requires the exclusive cross-process source fence, the exact
    picker-bound identity, an incomplete unsealed desktop selection, no
    publication recovery, and a run.json projection whose scope matches.
    The caller keeps the returned guard, held manifests and fence through
    capture and publication; returning them avoids re-entering
    ``load_resume_inventory`` under a second, divergent guard.
    """
    source = root / 'jobs' / resume_job
    if not source.is_dir():
        raise ValueError('Resume source job folder is missing')
    if not (source / 'selection.json').is_file():
        raise ValueError(_LEGACY_SELECTION_REFUSAL)
    fence = SourceResumeFence(root, resume_job)
    try:
        fence.acquire()
    except (RuntimeError, OSError, ValueError) as error:
        raise ValueError(_RESUME_REFUSAL) from error
    guard = DirectoryGuard()
    held = ()
    prune_acquired = False
    try:
        _PRUNE_LOCK.acquire()
        prune_acquired = True
        _actual, inventory, inventory_digest, saved, held = _resume_bound_identity(
            source, identity, guard)
        run, detail_source, npwp, year = _admit_resume_run(
            source, identity, inventory, inventory_digest, saved)
        return source, run, npwp, year, detail_source, (guard, held, fence)
    except BaseException:
        _release_resume_handles(guard, held, fence)
        if prune_acquired:
            _PRUNE_LOCK.release()
        raise


def _prepare_export(root, job_id, npwp, year, detail_source, account, resume_job):
    """Validate export inputs and create the fresh folder or load a resume checkpoint.

    Returns ``(folder, run, npwp, year, detail_source, custody)`` where
    ``custody`` is a ``(guard, held_checkpoints, source_fence)`` triple the
    caller must release after publication. Fresh exports acquire the same
    per-source fence before creating the folder (guard/held are ``None``/``()``)
    so no resume or deletion can claim the checkpoint while capture is active;
    resume custody adds the lifetime directory guard and held manifests, which
    deny concurrent replacement or a second worker for the whole resume.
    """
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', job_id):
        raise ValueError('Invalid job identifier')
    if account is not None and (not isinstance(account,str) or (account and (not account.strip() or len(account)>256 or '\0' in account))):
        raise ValueError('Invalid login account')
    if resume_job is None:
        validate_detail_source(detail_source)
        if detail_source == 'json-only':
            raise ValueError('json-only is a Corporate CLI-only mode')
        npwp, year = validate_scope(npwp, year)
        folder = root / 'jobs' / job_id
        fence = SourceResumeFence(root, job_id)
        try:
            fence.acquire()
        except (RuntimeError, OSError, ValueError) as error:
            raise ValueError('Output job folder is already active') from error
        try:
            folder.mkdir(parents=True, exist_ok=False)
        except BaseException:
            _release_resume_handles(None, (), fence, job_id=job_id)
            raise
        return folder, None, npwp, year, detail_source, (None, (), fence)
    source_job, identity = _parse_resume_job(resume_job)
    source, run, npwp, year, detail_source, custody = _resume_checkpoint(
        root, source_job, identity)
    return source, run, npwp, year, detail_source, custody


def _collect_selected_inventory(page, requests, root, folder, npwp, year, detail_source, progress, check_cancel):
    """Collect a fresh inventory and persist the operator's selected subset.

    Returns ``(run, origin_identity)`` where ``origin_identity`` is the
    worker-certified selection identity (folder object, inventory and
    selection digests, scope, detail source, selected-IDs digest) the
    GUI retains to bind any later PARTIAL continuation prompt to the
    operator's original selection. ``None`` when nothing was selected.
    """
    inventory_options = _inventory_options(root, folder, npwp, year, detail_source, check_cancel)
    run = collect_inventory(page, npwp, year, 'period', folder,
        on_progress=lambda item: progress.inventory(item['completed'], item['total'], item['scanned']),
        check_cancel=check_cancel, **inventory_options)
    check_cancel()
    if requests is None:
        raise RuntimeError('A private selection channel is required before detail capture')
    _remember_spt_coverage(root, run, progress.job_id, check_cancel)
    if run['records']:
        inventory = {'records': [{'record_id': record['record_id'], 'meta': record['meta']}
                                  for record in run['records']]}
        reply = requests.request('selection', inventory, progress.percent)
        check_cancel()
        if not isinstance(reply, dict) or set(reply) != {'selected_ids'}:
            raise ValueError('Invalid selection response')
        run = select_records(run, reply['selected_ids'])
        persist_selection(run, folder, detail_source=detail_source)
        # Certify the persisted selection against the approved run under one
        # custody boundary so the GUI binds a later PARTIAL prompt to this
        # exact subset and a post-persist swap is refused, never certified.
        origin = _certify_persisted_selection(folder, run, detail_source)
        emit_resume_attest(progress, origin)
        return run, origin
    return run, None


def _remember_spt_coverage(root, run, job_id, check_cancel):
    from .workspace_inventory import remember_consolidation_inventory

    try:
        remember_consolidation_inventory(root, run, job_id, check_cancel)
    except (OSError, ValueError, KeyError, TypeError) as error:
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                           error=error, reason='consolidation_inventory_failed')


def _remember_faktur_coverage_best_effort(root, final, npwp, year, job_id, check_cancel):
    from .workspace_inventory import remember_faktur_coverage

    try:
        remember_faktur_coverage(root, final, npwp, year, job_id, check_cancel)
    except (OSError, ValueError) as error:
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                           error=error, reason='faktur_coverage_failed')


def emit_resume_attest(progress, origin):
    """Emit the worker-certified origin identity to the GUI (bounded digits)."""
    progress.emit({'job_id': progress.job_id, 'type': 'resume_attest',
                   'stage': 'selection', 'percent': progress.percent,
                   'resume_identity': origin})


def _publish_export(run, folder, progress, requests, root, job_id, resume_job,
                    check_cancel, release_resume_custody, verify_resume_custody, storage_folder):
    """Publish a captured run: workbook save, overwrite consent, seal.

    Extracted from ``run_job`` so the orchestrator stays under the length
    ratchet; behavior and terminal semantics are unchanged.
    """
    check_cancel()
    verify_resume_custody()
    run['desktop_output_policy'] = DESKTOP_OUTPUT_POLICY
    coretax.save_output(run, folder)
    progress.exported()
    check_cancel()
    progress.publishing()
    with held_storage_folder(root, storage_folder, downloads_folder) as storage_root:
        previous = existing_outputs(run, storage_root)
        overwrite = False
        # The refreshed index is automatic; selected SPT/PDF bytes still need consent.
        overwrite_files = ([] if previous is None else
                           [name for name in previous['files'] if name != 'resume.xlsx'])
        if overwrite_files:
            reply = requests.request('overwrite', {'files': overwrite_files,
                                                   'folder': previous['target']}, progress.percent)
            check_cancel()
            if (not isinstance(reply, dict) or set(reply) != {'overwrite'}
                    or type(reply['overwrite']) is not bool):
                raise ValueError('Invalid overwrite response')
            if not reply['overwrite']:
                raise CaptureCancelled('Existing files were kept by user choice')
            overwrite = True
        final = publish_workbooks(run, folder, storage_root, job_id,
                                  check_cancel=check_cancel, overwrite=overwrite,
                                  expected_outputs=previous)
        if isinstance(run.get('mpn'), dict):
            try:
                from .workspace_inventory import remember_mpn_coverage
                remember_mpn_coverage(root, final, run['npwp'], run['year'], job_id, check_cancel)
            except (OSError, ValueError) as error:
                diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                                   error=error, reason='mpn_coverage_failed')
        if run['complete'] is True and resume_job is None:
            try:
                # A private, optional seal authorizes later bounded pruning.
                # Failure leaves the capture intact; it cannot invalidate an
                # already verified and published output. Record it so a
                # systemic seal failure stays visible without masking status.
                seal_completed_job(root, job_id, run, final, storage_root)
            except (OSError, ValueError, RuntimeError) as error:
                diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                                   error=error, reason='seal_failed')
        progress.finished(bool(run['complete']), final)
    release_resume_custody()
    return 0 if run['complete'] else 2


def run_job(npwp, year, root, job_id, browser, headless, emit, cancelled, *, requests=None,
            detail_source='dom', account=None, mpn_only=False, mpn_scoped_only=False,
            resume_job=None, storage_folder=None):
    """Run one owned read-only export and emit its bounded terminal protocol.
    Validate literal scope/job identity, obtain operator selection/overwrite
    consent, capture SPT or standalone MPN, verify outputs and publish under byte
    custody. Return 0 for COMPLETE, 2 PARTIAL, 4 cancellation, 3 blocked auth or
    1 failure. Diagnostics sanitize exceptions; no raw browser messages enter
    the GUI. A zero exit alone never substitutes for verified terminal output.
    With resume_job, continue the saved desktop job folder from its verified
    checkpoints instead of collecting a new inventory."""
    diagnostics.record('operation.started', job_id=job_id, operation='export')
    progress=Progress(job_id,emit)
    run=None
    folder=None
    resume_custody=None
    stop_observed = False
    def check_cancel():
        nonlocal stop_observed
        if cancelled():
            if not stop_observed:
                stop_observed = True
                diagnostics.record('worker.stop_observed', job_id=job_id)
            raise CaptureCancelled('Stop requested')
    def auth_event(kind,message):
        emit({'job_id':job_id,'type':kind,'stage':'authentication',
              'percent':progress.percent,'message':message})
    def release_resume_custody():
        # Release order: held manifests, folder guard, source fence, then
        # prune lock. Best effort only; release must not replace the
        # already-verified terminal outcome.
        nonlocal resume_custody
        if resume_custody is None:
            return
        guard, held, fence = resume_custody
        resume_custody = None
        try:
            _release_resume_handles(guard, held, fence, job_id=job_id)
        finally:
            if guard is not None:
                _PRUNE_LOCK.release()

    def verify_resume_custody():
        if resume_custody is not None:
            _verify_held(resume_custody[1])
    try:
        check_cancel()
        root=Path(root)
        folder,run,npwp,year,detail_source,resume_custody=_prepare_export(
            root,job_id,npwp,year,detail_source,account,resume_job)
        with contextlib.ExitStack() as profiles,system_ca_manager(playwright_factory()) as playwright:
            profile=root/'profile'
            auth_options={} if account is None else {'account':account}
            if account:
                # Each named-account download needs its own verified browser identity.
                profile=profiles.enter_context(temporary_profile(root,'login-run'))
            context,page=authenticate_owned(playwright,profile,browser,headless,auth_event,check_cancel,**auth_options)
            try:
                progress.authenticated()
                if mpn_only:
                    if requests is None:
                        raise RuntimeError('A private overwrite channel is required for MPN')
                    progress.mpn_scope()
                    scope = bind_mpn_taxpayer(page, npwp, year, check_cancel)
                    # Every prerequisite of this run is in the MPN scope. The
                    # collector sets complete=False before writing its checkpoint.
                    run = {**scope, 'records': [], 'complete': True,
                           'scope_description': 'Hanya pembayaran MPN pada tahun pajak pilihan.',
                           'started_at': datetime.now().astimezone().isoformat()}
                    mpn_options = {'scoped_only': True} if mpn_scoped_only else {}
                    run = collect_mpn(page, run, folder, detail_source=detail_source,
                                      on_progress=progress.mpn, check_cancel=check_cancel,
                                      direct_api=True, **mpn_options)
                    progress.mpn(run['mpn']['headers'], run['mpn']['headers'], len(run['mpn']['rows']))
                else:
                    if resume_job is None:
                        run, _origin = _collect_selected_inventory(
                            page, requests, root, folder, npwp, year, detail_source, progress, check_cancel)
                    started_at = run.get('started_at')
                    if not isinstance(started_at, str) or not started_at.strip():
                        run['started_at'] = datetime.now().astimezone().isoformat()
                    verified=0
                    reported_fallbacks=set()
                    def details_progress(data,ordinal):
                        nonlocal verified
                        # collect_details melapor sekali per urutan, termasuk checkpoint.
                        # Baca hanya detail terbaru agar total biaya progress tetap linear.
                        record=data['records'][ordinal-1]
                        verified+=bool(record.get('capture_complete'))
                        progress.details(ordinal,len(data['records']),verified)
                        _report_detail_fallback(progress,record,ordinal,len(data['records']),
                                                verified,detail_source,reported_fallbacks)
                    if run['records']:
                        progress.details(0,len(run['records']),0)
                    # Default DOM keeps its existing call contract; hybrid mode
                    # adds the reviewed direct Masa/PPh21 grid default.
                    source_options = _detail_source_options(detail_source, progress)
                    run=collect_details(page,run,folder,on_progress=details_progress,check_cancel=check_cancel,
                                        **source_options)
                    if not run['records']:progress.details(0,0,0)
                    check_cancel()
            finally:
                context.close()
        # Browser dan driver sudah ditutup sebelum ekspor workbook dimulai;
        # COMPLETE/PARTIAL baru dikirim setelah publikasi selesai.
        return _publish_export(run, folder, progress, requests, root, job_id,
                               resume_job, check_cancel, release_resume_custody,
                               verify_resume_custody, storage_folder)
    except CaptureCancelled as error:
        blocked = isinstance(error, (PortalAccessBlocked, SessionExpiring))
        expired = isinstance(error, SessionExpiring)
        status = 'BLOCKED' if blocked else 'CANCELLED'
        diagnostics.record('operation.failed' if blocked else 'operation.cancelled',
                           job_id=job_id, error=error, status=status,
                           level='WARNING' if blocked else 'INFO')
        if run is not None and folder is not None:
            run['complete']=False
            run.setdefault('errors',[]).append({
                'object': ('Session expiry' if expired
                           else 'Portal access' if blocked else 'Cancellation'),
                'message': ('Session token expired; capture is PARTIAL' if expired
                            else 'Portal access blocked; capture is PARTIAL'
                            if blocked else 'User stopped the job; capture is PARTIAL')})
            try:
                _atomic_checkpoint(folder/'run.json',run)
            except RunJsonTooLarge as checkpoint_error:
                _record_run_json_too_large(job_id, checkpoint_error, status)
            except Exception as checkpoint_error:
                # Preserve the last durable checkpoint and the Stop terminal
                # even when storage is full or the aggregate is locked.
                diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                                   error=checkpoint_error, status=status)
        progress.finished(False,None,status=status,
                          message=(SessionExpiring.public_message if expired else
                                   PortalAccessBlocked.public_message if blocked else
                                   'Dihentikan. Checkpoint lokal tetap tersedia; tidak ada hasil COMPLETE.'),
                          **({'message_code': 'session_expiring'} if expired else {}))
        return 3 if blocked else 4
    except ConsentTimeout as error:
        # No publication without affirmative consent. A 10-minute prompt
        # expiry is operator BLOCKED, not a failed Coretax DOM scrape.
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING',
                           error=error, kind=error.kind, stage=error.kind, status='BLOCKED')
        message = ('Konfirmasi penggantian berkas tidak diterima dalam 10 menit. '
                   'Berkas sebelumnya tidak diganti; checkpoint lokal tetap tersedia.'
                   if error.kind == 'overwrite' else
                   'Pemilihan SPT tidak diterima dalam 10 menit. '
                   'Tidak ada SPT yang dipilih otomatis.')
        progress.finished(False, None, status='BLOCKED', message=message)
        return 3
    except AuthBlocked as error:
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING', error=error, status='BLOCKED')
        progress.finished(False,None,status='BLOCKED',message=str(error))
        return 3
    except CoretaxLanguageMismatch as error:
        diagnostics.record('operation.failed', job_id=job_id, level='WARNING', error=error, status='BLOCKED')
        progress.finished(False,None,status='BLOCKED',message=error.public_message,
                          message_code='coretax_language_mismatch')
        return 3
    except TaxpayerSearchTimeout as error:
        diagnostics.record('operation.failed', job_id=job_id, level='ERROR', error=error, status='ERROR')
        progress.finished(False,None,status='ERROR',message=error.public_message)
        return 1
    except RunJsonTooLarge as error:
        _finish_run_json_too_large(job_id, progress, error)
        return 1
    except Exception as error:
        diagnostics.record('operation.failed', job_id=job_id, level='ERROR', error=error, status='ERROR')
        # Jangan kirim trace browser/kredensial atau data pajak ke log GUI.
        progress.finished(False,None,status='ERROR',message='Ekspor terhenti. Periksa koneksi, izin Downloads, dan checkpoint lokal; tidak ada hasil COMPLETE.')
        return 1
    finally:
        release_resume_custody()


@contextlib.contextmanager
def _faktur_browser(playwright, profile, browser, headless, check_cancel):
    check_cancel()
    context = None
    failed = False
    try:
        with faktur_browser_step('browser_launch'):
            context = playwright.chromium.launch_persistent_context(
                str(profile), channel=browser, headless=headless, accept_downloads=True,
                service_workers='block', locale='id-ID', timezone_id='Asia/Jakarta',
                args=['--disable-blink-features=AutomationControlled'])
            page = context.pages[0] if context.pages else context.new_page()
        yield context, page
    except BaseException:
        failed = True
        raise
    finally:
        if context is not None:
            try:
                with faktur_browser_step('browser_close'):
                    context.close()
            except FakturBrowserFailure:
                if not failed:
                    raise


def run_faktur(npwp, year, root, job_id, browser, emit, cancelled, *, headless=True, requests=None,
               storage_folder=None):
    diagnostics.record('operation.started', job_id=job_id, operation='faktur', headless=headless)
    progress = Progress(job_id, emit)

    def check_cancel():
        if cancelled():
            raise CaptureCancelled('Stop requested')

    def login_required():
        emit({'job_id': job_id, 'type': 'login_required', 'stage': 'authentication',
              'percent': progress.percent, 'message': 'Selesaikan login Appportal di browser aplikasi.'})

    checkpoint_resources = contextlib.ExitStack()
    try:
        npwp, year = validate_scope(npwp, year)
        if not re.fullmatch(r'[0-9a-f]{32}', job_id):
            raise ValueError('Invalid invoice job identifier')
        check_cancel()
        source = Path(root) / 'jobs' / job_id / 'faktur'
        source.mkdir(parents=True, exist_ok=False)
        with temporary_profile(root, 'login-run') as profile, system_ca_manager(playwright_factory()) as playwright:
            with _faktur_browser(playwright, profile, browser, headless, check_cancel) as (context, page):
                account = None
                try:
                    account = open_faktur(page, login_required, check_cancel, headless=headless)
                except FakturManualLogin:
                    with temporary_profile(root, 'login-run') as visible_profile, _faktur_browser(
                            playwright, visible_profile, browser, False, check_cancel) as (visible, login_page):
                        authenticate_faktur(login_page, login_required, check_cancel, manual_only=True)
                        check_cancel()
                        # Transfer only this owned Appportal session, in memory.
                        with faktur_browser_step('session_read'):
                            cookies = visible.cookies(APPPORTAL_ORIGIN + '/portal/index.php')
                    check_cancel()
                    with faktur_browser_step('session_restore'):
                        try:
                            context.clear_cookies()
                            context.add_cookies(cookies)
                        finally:
                            del cookies
                    open_faktur(page, login_required, check_cancel, headless=True, reuse_session=True)
                checkpoint = None
                options = {}
                if headless and account:
                    binding = faktur_checkpoint_scope(account, npwp, year)
                    check_cancel()
                    checkpoint = checkpoint_resources.enter_context(open_checkpoint(source, binding))
                    options['checkpoint'] = checkpoint
                progress.faktur(0, 24)
                with diagnostics.measure('faktur', operation='faktur', faktur_boundary='capture'):
                    complete, digests, taxpayer_name = capture_faktur(
                        page, source, npwp, year, progress.faktur, check_cancel, **options)
        check_cancel()
        progress.faktur_publishing()
        scope = {'npwp': npwp, 'year': year, 'year_basis': 'period', 'taxpayer_name': taxpayer_name}
        with diagnostics.measure('faktur', operation='faktur', faktur_boundary='publish'):
            downloads = checkpoint_resources.enter_context(held_storage_folder(root, storage_folder, downloads_folder))
            final, audit_only = publish_faktur(
                source, downloads, job_id, digests, check_cancel, scope=scope, complete=complete,
                confirm_replacement=(replacement_consent(requests, lambda: progress.percent)
                                     if requests is not None else None))
        _remember_faktur_coverage_best_effort(
            root, final, npwp, year, job_id, check_cancel)
        if audit_only:
            progress.finished(False, final, message='PARTIAL: Nama wajib pajak belum terverifikasi. Buka folder hasil untuk melihat audit.')
            return 2
        if not (final / FAKTUR_WORKBOOK_NAME).is_file():
            progress.finished(False, final, message='PARTIAL: CSV dan audit tersedia. Excel gabungan gagal dibuat.')
            return 2
        if complete and checkpoint is not None:
            checkpoint.retire()
        progress.finished(complete, final, message=('Unduhan detail faktur selesai.' if complete else
            'PARTIAL: periksa Audit_Faktur.csv untuk masa atau peran yang belum lengkap.'))
        return 0 if complete else 2
    except CaptureCancelled:
        progress.finished(False, None, status='CANCELLED', message='Unduhan detail faktur dihentikan.')
        return 4
    except AuthBlocked as error:
        progress.finished(False, None, status='BLOCKED', message=str(error))
        return 3
    except FakturBrowserFailure as error:
        diagnostics.record('operation.failed', job_id=job_id, operation='faktur', level='ERROR',
                           faktur_boundary=error.boundary, headless=headless, error=error, status='ERROR')
        progress.finished(False, None, status='ERROR', message=str(error))
        return 1
    except FakturRefused as error:
        diagnostics.record('operation.failed', job_id=job_id, operation='faktur', level='ERROR',
                           faktur_boundary='capture', error=error, status='ERROR')
        progress.finished(False, None, status='ERROR',
                          message='Appportal mengembalikan pencarian atau unduhan yang tidak dapat diverifikasi.')
        return 1
    except FakturCheckpointUnavailable:
        progress.finished(False, None, status='BLOCKED', message='Checkpoint faktur tidak dapat diperbarui.')
        return 3
    except Exception as error:
        diagnostics.record('operation.failed', job_id=job_id, level='ERROR', error=error, status='ERROR')
        progress.finished(False, None, status='ERROR',
                          message='Unduhan detail faktur gagal. Periksa akses Appportal dan folder penyimpanan.')
        return 1
    finally:
        checkpoint_resources.close()


def _kkp_stall_emitter(send):
    """Build a once-per-job callback for the passive KKP stall warning."""
    sent = False

    def emit_stall():
        nonlocal sent
        if sent:
            return
        sent = True
        send('progress', 'Waktu tunggu browser atau portal Coretax teramati lambat. Biarkan jendela browser aplikasi terlihat dan jangan mengubah data portal selama batch; gunakan Stop jika perlu. Peringatan ini tidak melewati verifikasi atau izin apa pun.')

    return emit_stall


def _kkp_stop_terminal(api):
    """Stop after a dispatched remote write leaves the change unverified."""
    if api is not None and api.dispatch_attempted:
        return ('PARTIAL',
                'Batch dihentikan setelah Kertas Kerja diproses. Periksa Coretax sebelum menjalankan ulang.', 2)
    return 'CANCELLED', 'Batch dihentikan. Periksa Coretax sebelum menjalankan ulang.', 4


def run_kkp(payload, root, job_id, browser, headless, emit, check_cancel, requests):
    """Run one KKP operation in its owned authenticated browser session."""
    percent = 0
    confirmed = False
    catalog_refresh = False
    deleting = False
    listing = False
    catalog_entries = None
    inventory_rows = None
    api = None
    processed = total_rows = 0
    create_row = 0

    def send(kind, message, **fields):
        emit({'job_id': job_id, 'type': kind, 'stage': 'kkp',
              'percent': percent, 'message': message, **fields})

    def auth_event(kind, _message):
        if kind == 'login_required':
            send(kind, 'Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.')

    def ask(packet):
        nonlocal confirmed, total_rows
        if packet['step'] == 'confirm':
            confirmed = False
            total_rows = len(packet['rows'])
        reply = requests.request('kkp', packet, percent)
        if packet['step'] == 'delete':
            total_rows = len(select_kkp_deletion(packet, reply))
        if (packet['step'] == 'confirm' and set(reply) == {'confirm', 'digest'}
                and reply['confirm'] is True and reply['digest'] == preview_digest(packet)):
            confirmed = True
        return reply

    def verified(done, total):
        nonlocal percent, processed, total_rows
        processed, total_rows = done, total
        percent = 15 + 84 * done // total
        send('progress', 'Memverifikasi Kertas Kerja di Coretax…', processed=done, total=total)

    def creating(index):
        nonlocal create_row
        create_row = index
        send('progress', 'Memverifikasi Kertas Kerja di Coretax…',
             processed=processed, total=total_rows, kkp_create_row=create_row)

    emit_stall = _kkp_stall_emitter(send)

    def finish(status, message, code, *, create_rejected=False):
        diagnostics.record('operation.finished', job_id=job_id, operation='kkp', status=status,
                           processed=processed, total=total_rows)
        fields = {'kkp_create_row': create_row} if create_row and api.dispatch_attempted else {}
        if create_rejected and fields:
            fields['kkp_create_rejected'] = True
        send('terminal', message, status=status, processed=processed, total=total_rows, **fields)
        return code

    try:
        check_cancel()
        if not isinstance(payload, dict) or set(payload) != {'input', 'account'}:
            raise KkpRefused('input')
        job = parse_input(payload['input'])
        deleting = isinstance(job, KkpDeletion)
        listing = isinstance(job, KkpInventory)
        catalog_refresh = not (deleting or listing) and job.catalog_refresh
        account = payload['account']
        if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
            raise KkpRefused('account')
        diagnostics.record('operation.started', job_id=job_id, operation='kkp', headless=headless)
        action = 'update' if catalog_refresh else 'read' if listing else 'delete' if deleting else 'write'
        with (kkp_runtime_monitor(job_id, action), temporary_profile(root, 'login-run') as profile,
              system_ca_manager(playwright_factory()) as playwright):
            # The batch needs an owned page throughout preflight and execution.
            context, page = authenticate_owned(playwright, profile, browser, headless,
                                               auth_event, check_cancel, account=account)
            try:
                percent = 5
                send('progress', 'Memuat pilihan Kertas Kerja dari Coretax…')
                # The owned page binds the exact case and working-paper iframe.
                # All reads and writes then use Coretax's own API in that iframe.
                portal = (WorkingPaperPage(page, job.url, check_cancel, deletion=True) if deleting or listing
                          else WorkingPaperPage(page, job.url, check_cancel))
                api = KkpApi(portal, check_cancel, case_id_from_url(job.url), on_stall=emit_stall)
                if catalog_refresh:
                    catalog_entries = read_api_catalog(api, job)
                elif listing:
                    inventory_rows = read_api_inventory(api)
                elif deleting:
                    processed = run_api_deletion(api, ask, check_cancel, on_verified=verified)
                else:
                    run_api_batch(api, job, ask, check_cancel, verified, on_create=creating)
            finally:
                context.close()
        check_cancel()
        message = 'Semua baris batch Kertas Kerja terverifikasi di Coretax.'
        if catalog_refresh:
            save_catalog(root, catalog_entries)
            message = 'Daftar Jenis KKP SPT berhasil diperbarui dari Coretax.'
        elif listing:
            packet = {'step': 'inventory', 'rows': inventory_rows}
            # Private delivery acknowledgement only; never grants write consent.
            reply = requests.request('kkp', packet, percent)
            if reply != {'received': True, 'digest': preview_digest(packet)} or reply.get('received') is not True:
                raise KkpRefused('api_shape')
            check_cancel()
            processed = total_rows = len(inventory_rows)
            message = 'Daftar KKP yang sudah ada berhasil dimuat dari Coretax.'
        elif deleting:
            if not processed:
                return finish('CANCELLED', 'Penghapusan dibatalkan oleh pengguna.', 4)
            message = 'Penghapusan seluruh Kertas Kerja terpilih terverifikasi di Coretax.'
        percent = 100
        return finish('COMPLETE', message, 0)
    except CaptureCancelled:
        # Stop after a remote write was dispatched leaves the change
        # unverified; only a pre-dispatch stop is a plain cancellation.
        return finish(*_kkp_stop_terminal(api))
    except (AuthBlocked, ConsentTimeout):
        return finish('BLOCKED', 'Login atau konfirmasi Kertas Kerja belum selesai.', 3)
    except Exception as error:
        reason = error.reason if isinstance(error, KkpRefused) else None
        diagnostics.record('operation.failed', job_id=job_id, operation='kkp', error=error, level='ERROR',
                           kkp_refusal_reason=reason, processed=processed, total=total_rows)
        if catalog_refresh:
            return finish('BLOCKED', 'Daftar Jenis KKP SPT belum dapat diperbarui dari Coretax.', 3)
        if listing:
            return finish('BLOCKED', 'Daftar KKP yang sudah ada belum dapat diverifikasi dari Coretax.', 3)
        if deleting:
            if reason == 'delete_rejected':
                return finish('PARTIAL', 'Coretax menolak penghapusan Kertas Kerja.', 2)
            if reason == 'delete_unacknowledged':
                return finish('PARTIAL', 'Baris Kertas Kerja sudah tidak ada di daftar Coretax. Respons penghapusan belum terkonfirmasi.', 2)
            if api is not None and api.dispatch_attempted:
                return finish('PARTIAL', 'Hasil penghapusan belum terverifikasi. Periksa daftar Kertas Kerja di Coretax.', 2)
            deletion_blocked = {
                'delete_empty': 'Kasus ini tidak memiliki draf Kertas Kerja yang dapat dihapus.',
                'delete_case_closed': 'Kertas Kerja tidak dapat dihapus karena kasus sudah ditutup.',
                'delete_ews_approved': 'Kertas Kerja tidak dapat dihapus karena sudah disetujui di EWS.',
                'delete_context_missing': 'Konteks Kertas Kerja belum tersedia atau tidak valid di Coretax.',
            }
            return finish('BLOCKED', deletion_blocked.get(
                reason, 'Penghapusan dibatalkan karena kasus atau daftar Kertas Kerja belum dapat diverifikasi.'), 3)
        if reason == 'retry_unverified':
            return finish('BLOCKED', 'Batch sebelumnya belum dapat dicocokkan. Periksa baris yang belum pasti di Coretax.', 3)
        if reason == 'inventory_changed' and (api is None or not api.dispatch_attempted):
            return finish(
                'BLOCKED', 'Daftar Kertas Kerja di Coretax belum cocok. Pembuatan Kertas Kerja belum dimulai.', 3)
        if reason == 'api_token' and (api is None or not api.dispatch_attempted):
            return finish('BLOCKED', 'Sesi Coretax berakhir. Login ulang lalu jalankan kembali batch ini.', 3)
        if confirmed and api is not None and not api.dispatch_attempted:
            return finish(
                'BLOCKED', 'Persiapan Kertas Kerja terhenti. Pembuatan Kertas Kerja belum dimulai.', 3)
        if not confirmed and reason == 'catalog_stale':
            return finish('BLOCKED', 'Pilihan katalog tidak tersedia di Coretax. Gunakan Update Jenis KKP SPT Coretax di KKP Generator.', 3)
        if not confirmed and reason in OPEN_BUTTON_REFUSALS:
            return finish('BLOCKED', 'Tombol Buat Kertas Kerja belum dapat diverifikasi pada kasus Coretax ini.', 3)
        return finish('PARTIAL' if confirmed else 'BLOCKED',
                      'Verifikasi berhenti. Periksa baris terakhir di Coretax sebelum menjalankan ulang.'
                      if confirmed else 'Halaman, pilihan, atau daftar Kertas Kerja belum dapat diverifikasi.',
                      2 if confirmed else 3, create_rejected=reason == 'create_rejected')
    finally:
        try:
            requests.folder.rmdir()
        except OSError:
            pass


def _check_workspace_arguments(parser, args):
    if args.workspace_scope and (args.npwp is not None or args.year is not None or args.account is not None
                                 or args.kkp or args.kkp_ews or args.kkp_ews_upload or args.audit_program
                                 or args.my_cases or args.workspace_reader):
        parser.error('--workspace-scope requires the private export start payload')


def _validate_resume_job(parser, args):
    """Resume is an export variant: bound payload, no MPN tool flags."""
    if args.resume_job is None:
        return True
    if (args.workspace_scope or args.workspace_reader or args.faktur or args.kkp
            or args.kkp_ews or args.kkp_ews_upload or args.audit_program or args.my_cases):
        parser.error('--resume-job requires an SPT continuation')
    try:
        _parse_resume_job(args.resume_job)
    except ValueError:
        return False
    if args.mpn_only or args.mpn_scoped_only:
        parser.error('--resume-job cannot be combined with --mpn-only or --mpn-scoped-only')
    return True


def main(argv=None):
    parser=argparse.ArgumentParser(description='Owned Coretax GUI worker')
    parser.add_argument('--npwp')
    parser.add_argument('--year')
    parser.add_argument('--account')
    parser.add_argument('--workspace-scope', action='store_true')
    parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--job-id',required=True)
    parser.add_argument('--browser',choices=['msedge','chrome'],default='msedge')
    parser.add_argument('--visible',action='store_true')
    tool = parser.add_mutually_exclusive_group()
    tool.add_argument('--mpn-only', action='store_true')
    tool.add_argument('--faktur', action='store_true')
    tool.add_argument('--kkp', action='store_true')
    tool.add_argument('--kkp-ews', action='store_true')
    tool.add_argument('--kkp-ews-upload', action='store_true')
    tool.add_argument('--audit-program', action='store_true')
    tool.add_argument('--my-cases', action='store_true')
    tool.add_argument('--workspace-reader', action='store_true')
    parser.add_argument('--mpn-scoped-only', action='store_true')
    parser.add_argument('--detail-source',choices=['dom','json-first'],default='dom')
    parser.add_argument('--resume-job')
    args=parser.parse_args(argv)
    if args.mpn_scoped_only and not args.mpn_only:
        parser.error('--mpn-scoped-only requires --mpn-only')
    _check_workspace_arguments(parser, args)
    if not _validate_resume_job(parser, args):
        return 1
    if args.account is not None and (len(args.account)>256 or '\0' in args.account or (args.account and not args.account.strip())):
        return 1
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',args.job_id):return 1
    if args.workspace_reader:
        from .workspace_inventory import read_workspace_inventory
        return read_workspace_inventory(args.root)
    if not (args.kkp or args.kkp_ews or args.kkp_ews_upload or args.audit_program or args.my_cases
            or args.workspace_scope or args.resume_job is not None):
        try:validate_scope(args.npwp,args.year)
        except ValueError:return 1
    return _authorized(args)


def _operation_name(args):
    if getattr(args, 'my_cases', False):
        return 'my_cases'
    if getattr(args, 'audit_program', False):
        return 'audit_program'
    if getattr(args, 'kkp_ews_upload', False):
        return 'kkp_ews_upload'
    if getattr(args, 'kkp_ews', False):
        return 'kkp_ews'
    if getattr(args, 'kkp', False):
        return 'kkp'
    if args.faktur:
        return 'faktur'
    return 'export'


def _export_start_values(args, payload):
    if not getattr(args, 'workspace_scope', False):
        return args.npwp, args.year, args.account or ''
    if not isinstance(payload, dict) or set(payload) != {'npwp', 'year', 'account'}:
        raise ValueError('Invalid workspace authorization')
    account = payload['account']
    if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
        raise ValueError('Invalid workspace account')
    validate_scope(payload['npwp'], payload['year'])
    return payload['npwp'], str(payload['year']), account


def _run_scoped_export(args, start_payload, emit, cancelled, requests, storage_options):
    if getattr(args, 'workspace_scope', False) and cancelled.is_set():
        Progress(args.job_id, emit).finished(
            False, None, status='CANCELLED', message='Dihentikan. Checkpoint lokal dipertahankan.')
        return 4
    try:
        npwp, year, account = _export_start_values(args, start_payload)
    except ValueError:
        Progress(args.job_id, emit).finished(
            False, None, status='BLOCKED', message='Worker tidak menerima izin mulai dari GUI.')
        return 3
    if args.faktur:
        return run_faktur(npwp, year, args.root, args.job_id, args.browser, emit, cancelled.is_set,
                          headless=not args.visible, requests=requests, **storage_options)
    source_options = {'detail_source': args.detail_source} if args.detail_source == 'json-first' else {}
    source_options['account'] = account
    resume_job = getattr(args, 'resume_job', None)
    if resume_job is not None:
        source_options['resume_job'] = resume_job
    if args.mpn_only:
        source_options['mpn_only'] = True
    if args.mpn_scoped_only:
        source_options['mpn_scoped_only'] = True
    return run_job(npwp, year, args.root, args.job_id, args.browser, not args.visible,
                   emit, cancelled.is_set, requests=requests, **source_options, **storage_options)


def _run_operation(args, start_payload, emit, check_cancel, requests, cancelled, *, storage_folder=None):
    storage_options = {} if storage_folder is None else {'storage_folder': storage_folder}
    if getattr(args, 'my_cases', False):
        return run_my_cases(start_payload, args.root, args.job_id, args.browser, not args.visible,
                            emit, check_cancel, playwright_factory)
    if getattr(args, 'audit_program', False):
        return run_audit_program_load(start_payload, args.root, args.job_id, args.browser,
                                      not args.visible, emit, check_cancel, requests,
                                      playwright_factory=playwright_factory)
    if getattr(args, 'kkp_ews_upload', False):
        return run_kkp_ews_upload(start_payload, args.root, args.job_id, args.browser, emit,
                                  check_cancel, headless=not args.visible,
                                  playwright_factory=playwright_factory, requests=requests, **storage_options)
    if getattr(args, 'kkp_ews', False):
        return run_kkp_ews(start_payload, args.root, args.job_id, args.browser, emit, check_cancel,
                           headless=not args.visible, playwright_factory=playwright_factory,
                           requests=requests, **storage_options)
    if getattr(args, 'kkp', False):
        return run_kkp(start_payload, args.root, args.job_id, args.browser, not args.visible,
                       emit, check_cancel, requests)
    return _run_scoped_export(args, start_payload, emit, cancelled, requests, storage_options)


def _authorized(args):
    started,cancelled=threading.Event(),threading.Event()
    kkp = getattr(args, 'kkp', False)
    kkp_ews = getattr(args, 'kkp_ews', False)
    kkp_ews_upload = getattr(args, 'kkp_ews_upload', False)
    audit_program = getattr(args, 'audit_program', False)
    operation = _operation_name(args)
    consent_commands = (('kkp',) if kkp else ('case', 'overwrite', 'upload') if kkp_ews_upload
                        else ('case', 'overwrite') if kkp_ews
                        else ('audit_program', 'audit_program_save',
                              'audit_program_upload') if audit_program
                        else () if operation == 'my_cases'
                        else ('selection', 'overwrite'))
    start_payload = None
    storage_folder = None
    # Simpan stdout asli untuk JSON event; keluaran library dialihkan ke
    # stderr agar tidak mencemari protokol yang dibaca controller.
    output=sys.stdout
    def emit(item):
        packet = (annotate_message(item, operation)
                  if 'message' in item else item)
        output.write(json.dumps(packet,ensure_ascii=True)+'\n');output.flush()
    def check_cancel():
        if cancelled.is_set():raise CaptureCancelled('Stop requested')
    requests = Requests(
        args.root/'jobs'/args.job_id, args.job_id, emit, check_cancel)
    def listen():
        nonlocal start_payload, storage_folder
        while True:
            limit = 8192 if started.is_set() else START_FRAME_LIMIT
            line=sys.stdin.readline(limit + 1)
            if not line:
                cancelled.set();return
            if len(line.encode('utf-8')) > limit or not line.endswith('\n'):
                cancelled.set();return
            try:item=json.loads(line)
            except ValueError:continue
            if not isinstance(item,dict) or item.get('job_id')!=args.job_id:continue
            if item.get('command')=='start':
                if not started.is_set():
                    start_payload = item.get('payload')
                    storage_folder = item.get('storage_folder')
                started.set()
            elif item.get('command')=='stop':
                first_stop = not cancelled.is_set()
                cancelled.set()
                # Existing process-local logger is thread-safe. Do not create
                # a session or a file for a pre-authorization Stop.
                if first_stop:
                    diagnostics.record('worker.stop_received', job_id=args.job_id)
                started.set()
            elif (requests is not None and not cancelled.is_set()
                  and set(item)=={'job_id','command','request_id'}
                  and item['command'] in consent_commands):
                requests.respond(item['command'],item['request_id'])
    threading.Thread(target=listen,daemon=True).start()
    if not started.wait(30):
        diagnostics.record('operation.failed', status='BLOCKED', level='WARNING')
        Progress(args.job_id,emit).finished(False,None,status='BLOCKED',message='Worker tidak menerima izin mulai dari GUI.')
        return 3
    # Stop/EOF sebelum izin mulai tidak boleh membuat berkas, termasuk log diagnostik.
    diagnostic_session = (contextlib.nullcontext() if cancelled.is_set() else
        diagnostics.session(diagnostics.default_root(args.root), 'worker', job_id=args.job_id))
    with diagnostic_session, contextlib.redirect_stdout(sys.stderr):
        return _run_operation(args, start_payload, emit, check_cancel, requests, cancelled,
                              storage_folder=storage_folder)


if __name__=='__main__':
    raise SystemExit(main())
