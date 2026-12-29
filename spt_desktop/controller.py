"""A thin stdlib GUI controller owns workers and distrusts stale/partial events."""
import json
import os
from pathlib import Path
import queue
import re
import subprocess  # nosec B404 - Reviewed owned process/runtime lifecycle; no untrusted command text.
import threading
import time
import uuid
from .runtime import SetupCancelled,ensure_runtime,worker_source,worker_environment
from . import MergeSedotanStatus, diagnostics
from .event_messages import annotate_message, valid_message_code
from .windows import ProcessJob
from .paths import (FAKTUR_AUDIT_NAME, FAKTUR_EXPORT_FOLDER, FAKTUR_OUTPUT_FOLDER,
                    FAKTUR_WORKBOOK_NAME, SPT_EXPORT_FOLDER, StorageFolderError,
                    downloads_folder, held_storage_folder, kkp_ews_case_parts, publication_folder,
                    snapshot_storage_folder, valid_kkp_ews_output)
from .interaction import (REQUEST_OPERATIONS, START_FRAME_LIMIT, consume_my_cases_result,
                          read_message, select_records, write_reply)
from .ui_state import ATTACHMENT_KEYS, ATTACHMENT_LABELS, ATTACHMENT_MODES
from .kkp_plan import (
    MAX_GRID_ROWS, inventory_display_rows, parse_input, preview_digest, select_kkp_deletion, select_tax_objects,
)
from .audit_program import AuditDraftError, draft_from_record, load_packet_draft, validate_case_url
from .audit_program_catalog import (
    AuditCatalogError, commit_staged_catalog, discard_staged_catalog,
    load_catalog as load_audit_program_catalog,
)
from .profile_lifecycle import reap_profiles
from .job_pruning import DEFAULT_KEEP_JOBS, prune_published_jobs
from .job_maintenance import record_terminal_status
from coretax_detail_source import validate_detail_source


_AUDIT_PROGRAM_DIGEST = re.compile(r'[0-9a-f]{64}')
# Overall deadline: runtime preparation, collection, the terminal wait and
# the post-terminal exit/drain all share one bounded budget.
_RESUME_TIMEOUT = 120.0
# Poll slice so a cancellation request is observed between line waits.
_RESUME_POLL = 0.2
# Must match the worker's audit_program_resume.CHUNK_ROWS envelope contract;
# equality is locked by tests/test_shared_audit_contracts.py.
_RESUME_CHUNK_LIMIT = 20
# Must match the worker's audit_program_resume.MAX_ROWS cap; equality is
# locked by tests/test_shared_audit_contracts.py.
_RESUME_MAX_ROWS = 5000
# One protocol line plus one character: an over-long line arrives as
# fragments that fail protocol validation instead of being read whole.
_RESUME_LINE_LIMIT = 16384
_RESUME_TERMINAL = frozenset({'COMPLETE', 'PARTIAL', 'CANCELLED', 'BLOCKED', 'ERROR'})
_RESUME_YEAR_BASES = frozenset({'period', 'submission'})
# Advisory row schema: {tax, period?, amendment?} with strict types.
_RESUME_ROW_KEYS = frozenset({'tax', 'period', 'amendment'})
_RESUME_PERIOD = re.compile(r'[0-9]{4}-(0[1-9]|1[0-2])')
# ensure_runtime mutates the shared managed runtime directory; a normal job
# and a resume reader (or two readers) must never prepare it concurrently.
_RUNTIME_PREPARE_LOCK = threading.Lock()


def _acquire_runtime_prepare(cancelled):
    """Wait for the shared runtime lock, honoring cancellation.

    Returns True only when the lock is held AND ``cancelled`` still reports
    no cancellation: a Stop that arrives while waiting or just before the
    acquire completes refuses instead of succeeding, and the just-acquired
    lock is released so a refused caller never leaks it.
    """
    while not _RUNTIME_PREPARE_LOCK.acquire(timeout=0.2):
        if cancelled():
            return False
    if cancelled():
        _RUNTIME_PREPARE_LOCK.release()
        return False
    return True


def validate_job_scope(npwp,year):
    # Keep this small GUI-side contract independent of openpyxl/Playwright imports.
    if not isinstance(npwp,str) or not re.fullmatch(r'[0-9]{16}',npwp):
        raise ValueError('NPWP harus tepat 16 digit ASCII, tanpa spasi atau pemisah.')
    text=str(year)
    if not re.fullmatch(r'[0-9]{4}',text) or not 1900<=int(text)<=2100:
        raise ValueError('Tahun pajak harus 4 digit, antara 1900 dan 2100.')
    return npwp,int(text)


def _verify_resume_row(row):
    """Validate one advisory row's actual schema: {tax, period?, amendment?}."""
    if not isinstance(row, dict) or not row.keys() <= _RESUME_ROW_KEYS:
        return False
    tax = row.get('tax')
    if not isinstance(tax, str) or not tax.strip():
        return False
    period = row.get('period')
    if period is not None and (not isinstance(period, str)
                               or _RESUME_PERIOD.fullmatch(period) is None):
        return False
    amendment = row.get('amendment')
    return amendment is None or amendment is True


def _resume_reader_event(line, job_id):
    """Parse one bounded resume-reader protocol line; reject everything else."""
    if len(line) > _RESUME_LINE_LIMIT:
        return None
    try:
        event = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(event, dict) or event.get('job_id') != job_id:
        return None
    kind = event.get('type')
    if kind == 'resume_rows':
        rows = event.get('rows')
        if (event.get('stage') != 'audit_program'
                or event.get('year_basis') not in _RESUME_YEAR_BASES
                or type(event.get('total_rows')) is not int or event['total_rows'] < 0
                or type(event.get('chunk_count')) is not int or event['chunk_count'] < 0
                or type(event.get('index')) is not int or event['index'] < 0
                or not isinstance(rows, list) or len(rows) > _RESUME_CHUNK_LIMIT
                or any(not _verify_resume_row(row) for row in rows)):
            return None
        return event
    if kind == 'terminal' and event.get('status') in _RESUME_TERMINAL:
        return event
    return None


def _verify_resume_chunk(event, rows, progress):
    """Verify one chunk against the declared envelope; extend ``rows``.

    The first chunk fixes the declared total, chunk count and year basis;
    every chunk must carry the next expected index, repeat the same
    declaration, stay inside the chunk limit and the supported row cap, and
    the accumulated rows may never exceed the declared total.
    """
    if progress['chunk_count'] is None:
        progress['chunk_count'] = event['chunk_count']
        progress['total_rows'] = event['total_rows']
        progress['year_basis'] = event['year_basis']
    elif (progress['chunk_count'] != event['chunk_count']
            or progress['total_rows'] != event['total_rows']
            or progress['year_basis'] != event['year_basis']):
        raise ValueError('Worker pembaca resume mengubah deklarasi yang sudah dikirim.')
    if progress['total_rows'] > _RESUME_MAX_ROWS:
        raise ValueError('Jumlah baris resume melebihi batas yang didukung.')
    if (event['index'] != progress['next_index']
            or progress['next_index'] >= progress['chunk_count']
            or len(rows) + len(event['rows']) > progress['total_rows']):
        raise ValueError('Worker pembaca resume mengirim baris resume yang tidak lengkap atau ganda.')
    rows.extend(event['rows'])
    progress['next_index'] = event['index'] + 1


def _pump_resume_events(lines, job_id, rows, deadline, cancelled):
    """Collect verified resume_rows chunks until exactly one terminal event.

    Malformed, oversize, duplicate, out-of-order, missing or truncated
    chunks, a changed declaration, EOF without a terminal, the deadline and
    a cancellation request all fail closed with ValueError; only a terminal
    after the final chunk with the declared row count complete returns.
    Returns ``(terminal, year_basis)``: the terminal event plus the year
    basis proven identical across every verified chunk (the terminal itself
    carries no basis; the chunks are the only source).
    """
    progress = {'chunk_count': None, 'total_rows': None, 'next_index': 0,
                'year_basis': None}
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('Pembacaan resume melewati batas waktu.')
        if cancelled():
            raise ValueError('Pembacaan resume dihentikan.')
        try:
            line = lines.get(timeout=min(remaining, _RESUME_POLL))
        except queue.Empty:
            continue
        if line is None:
            raise ValueError('Worker pembaca resume berakhir tanpa hasil terminal.')
        event = _resume_reader_event(line, job_id)
        if event is None:
            raise ValueError('Worker pembaca resume mengirim paket protokol yang tidak valid.')
        if event['type'] == 'terminal':
            if (progress['next_index'] != progress['chunk_count']
                    or len(rows) != progress['total_rows']):
                raise ValueError('Worker pembaca resume tidak mengirim seluruh baris resume.')
            return event, progress['year_basis']
        _verify_resume_chunk(event, rows, progress)


def _drain_resume_tail(lines, deadline, cancelled):
    """Require EOF after the terminal; any later packet, valid or malformed,
    refuses instead of being ignored. Cancellation stops the drain instead
    of blocking until EOF."""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('Worker pembaca resume tidak berakhir setelah hasil terminal.')
        if cancelled():
            raise ValueError('Pembacaan resume dihentikan.')
        try:
            line = lines.get(timeout=min(remaining, _RESUME_POLL))
        except queue.Empty:
            continue
        if line is None:
            return
        raise ValueError('Worker pembaca resume mengirim paket setelah hasil terminal.')


def _verify_resume_terminal(process, terminal, deadline, cancelled):
    """Require one COMPLETE terminal and a matching clean worker exit.

    The wait is bounded by the shared deadline and observes cancellation:
    a Stop during the wait refuses, and the collector's owned-tree close
    reaps the worker instead of waiting for it.
    """
    if terminal.get('status') != 'COMPLETE':
        raise ValueError('resume.xlsx tidak dapat dibaca oleh worker.')
    while process.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('Worker pembaca resume tidak berakhir setelah hasil terminal.')
        if cancelled():
            raise ValueError('Pembacaan resume dihentikan.')
        try:
            process.wait(timeout=min(remaining, _RESUME_POLL))
        except subprocess.TimeoutExpired:
            continue
    if process.returncode != 0:
        raise ValueError('Worker pembaca resume berakhir tanpa kode keluar yang terverifikasi.')


class ResumeRetirementError(RuntimeError):
    """Owned resume worker/stdout retirement could not be proven complete."""

    resume_retirement_failed = True


def _kill_resume_process(process):
    """Kill a timed-out owned process and wait for its exit."""
    error = None
    try:
        process.kill()
    except OSError as exc:
        error = exc
    try:
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if error is None:
            error = exc
    return error


def _wait_resume_process_exit(job, process):
    """Close the Job Object and bound wait/kill/wait for process exit."""
    error = None
    try:
        job.close()
    except OSError as exc:
        # ProcessJob.close can clear its handle before CloseHandle reports an
        # error. Keep the owned process/wait/reader cleanup path alive and let
        # the caller fail closed instead of skipping retirement entirely.
        error = exc
    try:
        if process.poll() is None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                kill_error = _kill_resume_process(process)
                if error is None:
                    error = kill_error
            except OSError as wait_exc:
                if error is None:
                    error = wait_exc
    except OSError as poll_exc:
        if error is None:
            error = poll_exc
    return error


def _retire_resume_reader(reader, lines, process):
    """Drain the bounded queue, join the reader, then close stdout.

    stdout is closed only after the reader thread is confirmed stopped: closing
    a TextIOWrapper while another thread is blocked in readline can block in
    the wrapper. Process termination/kill closes the pipe write end, so the
    bounded join has an EOF path; a still-live reader is a cleanup failure and
    leaves the stream with the owned reader/process rather than closing it out
    from under that thread.
    """
    deadline = time.monotonic() + 5
    while reader.is_alive() and time.monotonic() < deadline:
        try:
            lines.get_nowait()
        except queue.Empty:
            reader.join(timeout=0.05)
    reader.join(timeout=0.2)
    if reader.is_alive():
        return RuntimeError('resume stdout reader did not exit')
    error = None
    try:
        stdout = getattr(process, 'stdout', None)
        if stdout is not None:
            stdout.close()
    except (OSError, ValueError) as exc:
        error = exc
    return error


def _retire_resume_process(job, process, reader, lines):
    """Close the owned worker tree and confirm the reader thread retired.

    ``job.close()`` initiates termination of the owned Job Object; this
    then confirms the process actually exited and joins the stdout reader
    thread with bounded waits. It runs on the background read thread (never
    the Tk thread), so bounded waits do not block the UI. The bounded queue
    is drained while joining so the reader cannot remain blocked on a final
    put after the collector stopped consuming.
    """
    cleanup_error = _wait_resume_process_exit(job, process)
    reader_error = _retire_resume_reader(reader, lines, process)
    if cleanup_error is None:
        cleanup_error = reader_error
    try:
        process_running = process.poll() is None
    except OSError as exc:
        process_running = False
        if cleanup_error is None:
            cleanup_error = exc
    if process_running:
        cleanup_error = cleanup_error or subprocess.TimeoutExpired('worker', 5)
    if cleanup_error is not None:
        diagnostics.record('operation.failed', level='ERROR', error=cleanup_error,
                           operation='resume_reader', stage='retire')
    return cleanup_error is None


def _finish_resume_collection(job, process, reader, lines, stop):
    """Stop the reader, close stdin, retire the worker and fail closed on cleanup."""
    stop.set()
    try:
        process.stdin.close()
    except (OSError, ValueError):
        # The worker may already have closed stdin; retirement still reaps it.
        pass
    if not _retire_resume_process(job, process, reader, lines):
        raise ResumeRetirementError('Pembersihan worker resume tidak selesai.')


def _collect_resume_rows(job, process, job_id, deadline, cancelled, *, start_frame=None):
    """Authorize the worker, collect its row chunks, and close the owned tree.

    Ingress is bounded twice: each readline reads at most one protocol line
    plus one character, so an over-long line only arrives as fragments that
    fail protocol validation, and the hand-off queue is bounded so a hostile
    worker cannot exhaust memory ahead of the consumer. ``stop`` releases
    the reader thread when the collector fails closed.
    """
    lines = queue.Queue(maxsize=64)
    stop = threading.Event()

    def read_lines():
        try:
            while not stop.is_set():
                line = process.stdout.readline(_RESUME_LINE_LIMIT + 1)
                if not line:
                    break
                while not stop.is_set():
                    try:
                        lines.put(line, timeout=_RESUME_POLL)
                        break
                    except queue.Full:
                        continue
            while not stop.is_set():
                try:
                    lines.put(None, timeout=_RESUME_POLL)
                    break
                except queue.Full:
                    continue
        except (OSError, ValueError):
            # Best-effort reader: collector enforces terminal/EOF contract.
            pass

    reader = threading.Thread(target=read_lines, name='spt-resume-stdout', daemon=True)
    reader.start()
    rows = []
    try:
        process.stdin.write(start_frame or _encode_start_frame(
            _worker_start_item(job_id, None, None, cancelled=False)))
        process.stdin.flush()
        terminal, year_basis = _pump_resume_events(lines, job_id, rows, deadline, cancelled)
        _verify_resume_terminal(process, terminal, deadline, cancelled)
        _drain_resume_tail(lines, deadline, cancelled)
    finally:
        _finish_resume_collection(job, process, reader, lines, stop)
    diagnostics.record('operation.finished', job_id=job_id, operation='resume_reader',
                       status='COMPLETE', processed=len(rows))
    return rows, year_basis


def _run_resume_reader(root, npwp, year, timeout, cancelled):
    """Run one bounded read-only resume-reader worker and return its rows.

    This helper never touches the main job lifecycle: it spawns its own
    short-lived owned process (no browser, no Coretax access). The single
    deadline covers runtime preparation, collection, the terminal wait and
    the post-terminal exit; ``cancelled`` is honored across all of them and
    the remaining budget is part of the runtime preparation's cancellation
    predicate, so startup can neither overrun nor launch after the deadline.
    Shared runtime preparation is serialized against normal jobs and
    concurrent readers. Failures surface as OSError/ValueError for the
    editor's error handling.
    """
    deadline = time.monotonic() + timeout
    job_id = uuid.uuid4().hex
    diagnostics.record('operation.started', job_id=job_id, operation='resume_reader')

    def expired():
        return cancelled() or time.monotonic() >= deadline

    if not _acquire_runtime_prepare(expired):
        raise ValueError('Pembacaan resume melewati batas waktu.')
    try:
        python = ensure_runtime(root, lambda message: None, expired)
    finally:
        _RUNTIME_PREPARE_LOCK.release()
    # Startup must neither overrun the deadline nor launch after a Stop:
    # re-check the shared predicate before spawning the owned worker.
    if cancelled():
        raise ValueError('Pembacaan resume dihentikan.')
    if time.monotonic() >= deadline:
        raise ValueError('Pembacaan resume melewati batas waktu.')
    storage = snapshot_storage_folder(root, downloads_folder)
    start_frame = _encode_start_frame(_worker_start_item(job_id, None, storage, cancelled=False))
    arguments = [str(python), '-u', '-m', 'spt_desktop.worker', '--resume-reader',
                 '--resume-npwp', npwp, '--resume-year', str(year),
                 '--root', str(root), '--job-id', job_id, '--browser', 'msedge']
    with ProcessJob() as job:
        process = job.spawn(arguments, cwd=worker_source(root), env=worker_environment(),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                            errors='replace', bufsize=1)
        result = _collect_resume_rows(job, process, job_id, deadline, cancelled, start_frame=start_frame)
    publication_folder(root, storage, downloads_folder)
    return result


def read_workspace_results(root, npwp, year, cancelled):
    """Run one bounded offline reader without putting taxpayer scope in argv."""
    deadline = time.monotonic() + 45

    def expired():
        return cancelled() or time.monotonic() >= deadline

    if not _acquire_runtime_prepare(expired):
        return None
    try:
        python = ensure_runtime(root, lambda _message: None, expired)
    finally:
        _RUNTIME_PREPARE_LOCK.release()
    if expired():
        return None
    storage = snapshot_storage_folder(root, downloads_folder)
    argv = [str(python), '-u', '-m', 'spt_desktop.worker', '--workspace-reader',
            '--root', str(root), '--job-id', uuid.uuid4().hex]
    packet = _encode_start_frame({'npwp': npwp, 'year': year, 'storage_folder': storage})
    with ProcessJob() as job:
        child = job.spawn(argv, cwd=worker_source(root), env=worker_environment(),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding='utf-8', errors='replace')
        output = _collect_workspace_results(child, packet, expired)
        if output is None:
            return None
    if expired() or child.returncode != 0 or len(output) > 8192:
        return None
    publication_folder(root, storage, downloads_folder)
    result = json.loads(output)
    _validate_workspace_results(result)
    return result, storage


def _validate_workspace_results(result):
    unknown = ('missing', 'unverified')
    if (not isinstance(result, dict)
            or set(result) != {'folder', 'proof', 'spt', 'mpn', 'faktur', 'kkp_ews'}
            or result['spt'] not in (*unknown, 'receipt')
            or result['mpn'] not in (*unknown, 'partial', 'complete')
            or any(result[key] not in unknown for key in ('faktur', 'kkp_ews'))):
        raise ValueError('Invalid workspace inventory response')
    if result['folder'] is None and result['proof'] is None:
        return
    if (not isinstance(result['folder'], str) or not isinstance(result['proof'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', result['proof'])
            or 'unverified' in (result['spt'], result['mpn'])
            or (result['spt'], result['mpn']) == ('missing', 'missing')):
        raise ValueError('Invalid workspace inventory response')


def _collect_workspace_results(child, packet, expired):
    while not expired():
        try:
            output, _ = child.communicate(packet, timeout=0.2)
            return output
        except subprocess.TimeoutExpired:
            packet = None
    return None


def _audit_program_case(operation, start_payload):
    if operation != 'audit_program' or not isinstance(start_payload, dict):
        return None
    url = start_payload.get('url')
    if not isinstance(url, str):
        return None
    return (url, url.rsplit('/', 1)[-1].lower())


def _audit_program_mode_error(sync_catalog, save, upload, digest, overlay):
    if type(sync_catalog) is not bool:
        raise ValueError('Mode sinkronisasi tidak valid.')
    if type(save) is not bool:
        raise ValueError('Mode posting tidak valid.')
    if type(upload) is not bool:
        raise ValueError('Mode unggahan tidak valid.')
    if sum((sync_catalog, save, upload)) > 1:
        raise ValueError('Mode audit program tidak valid.')
    if (digest is not None or overlay is not None) and not (save or upload):
        raise ValueError('Mode audit program tidak valid.')


def _audit_program_save_guard(digest, overlay):
    if (not isinstance(digest, str) or _AUDIT_PROGRAM_DIGEST.fullmatch(digest) is None
            or not isinstance(overlay, dict)):
        raise ValueError('Basis posting Program Pemeriksaan tidak valid.')


def _audit_program_upload_input(file, document_number):
    if (not isinstance(file, str) or not file or len(file) > 4096
            or '\0' in file or not os.path.isabs(file) or '..' in Path(file).parts):
        raise ValueError('Berkas lampiran tidak valid.')
    suffix = Path(file).suffix.lower()
    if suffix not in ('.pdf', '.doc', '.docx'):
        raise ValueError('Berkas lampiran tidak valid.')
    if (not isinstance(document_number, str) or not document_number.strip()
            or len(document_number) > 512 or '\0' in document_number
            or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in document_number)):
        raise ValueError('Nomor/Nama Dokumen lampiran tidak valid.')


def _audit_program_start_payload(url, account, *, headless, sync_catalog, save,
                                 upload=False, file=None, document_number=None,
                                 digest=None, overlay=None):
    try:
        validate_case_url(url)
    except AuditDraftError as error:
        raise ValueError('Tautan Alur Kasus Coretax tidak valid.') from error
    if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
        raise ValueError('Akun login tidak valid.')
    if type(headless) is not bool:
        raise ValueError('Mode browser tidak valid.')
    _audit_program_mode_error(sync_catalog, save, upload, digest, overlay)
    payload = {'url': url, 'account': account}
    if sync_catalog:
        payload['mode'] = 'sync_catalog'
    elif save:
        _audit_program_save_guard(digest, overlay)
        payload['mode'] = 'save'
        payload['digest'] = digest
        payload['overlay'] = overlay
    elif upload:
        _audit_program_save_guard(digest, overlay)
        _audit_program_upload_input(file, document_number)
        payload.update({'mode': 'upload', 'digest': digest, 'overlay': overlay,
                        'file': file, 'document_number': document_number})
    return payload


def _valid_attachment_event(event, operation, kind):
    if not any(key in event for key in ATTACHMENT_KEYS):
        return True
    if operation != 'export' or kind != 'progress' or event.get('stage') != 'details':
        return False
    if 'attachment' not in event or 'attachment_done' not in event:
        return False
    if any(key in event for key in ('processed', 'total', 'verified', 'scanned')):
        return False
    if not isinstance(event['attachment'], str) or event['attachment'] not in ATTACHMENT_LABELS:
        return False
    if 'attachment_mode' in event and (not isinstance(event['attachment_mode'], str)
                                       or event['attachment_mode'] not in ATTACHMENT_MODES):
        return False
    if any(type(event[k]) is not int or event[k] < 0 for k in ('attachment_done', 'attachment_total', 'attachment_verified') if k in event):
        return False
    if 'attachment_total' in event and event['attachment_done'] > event['attachment_total']:
        return False
    if 'attachment_verified' in event and event['attachment_verified'] > event['attachment_done']:
        return False
    return True


def _upload_counts(event):
    if event.get('type') == 'progress' and event.get('stage') != 'kkp_ews_upload':
        return None
    if event.get('type') not in ('progress', 'terminal'):
        return None
    verified, total = event.get('verified'), event.get('total')
    if (type(verified) is int and type(total) is int
            and 0 <= verified <= total and total > 0):
        return verified, total
    return None


def _record_upload_event(controller, event):
    if controller.operation != 'kkp_ews_upload':
        return
    counts = _upload_counts(event)
    if counts is not None:
        controller._kkp_ews_upload_counts = counts


def _interrupted_upload_event(controller):
    counts = controller._kkp_ews_upload_counts
    if counts is None or controller._kkp_ews_folder is None:
        return None
    verified, total = counts
    message = (
        f'Unggahan KKP EWS dihentikan; status unggahan belum dapat dipastikan '
        f'({verified}/{total} terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    return annotate_message({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'PARTIAL', 'percent': min(controller._percent, 99),
        'output': str(controller._kkp_ews_folder), 'message': message,
        'verified': verified, 'total': total,
    }, controller.operation, local=True)


def _audit_save_uncertain_event(controller):
    return annotate_message({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'PARTIAL', 'percent': min(controller._percent, 99), 'output': None,
        'message': ('Hasil posting Program Pemeriksaan belum dapat dipastikan. '
                    'Periksa formulir di Coretax sebelum mengulang.'),
    }, controller.operation, local=True)


def _preserved_audit_save_terminal(controller, event, exit_mismatch=False):
    if (controller.operation != 'audit_program' or not controller._audit_program_save
            or not controller._audit_program_save_consent):
        return event, False, False
    status = event.get('status') if isinstance(event, dict) else None
    if status == 'COMPLETE' and not exit_mismatch:
        return event, True, False
    if status == 'PARTIAL':
        return event, True, True
    # Setelah consent afirmatif, ERROR generik pun tidak membuktikan tidak ada
    # dispatch (misalnya cleanup gagal setelah request terkirim). Hanya BLOCKED
    # yang merupakan penolakan pra-dispatch atau penolakan Coretax eksplisit.
    if (status in ('CANCELLED', 'ERROR') or event is None or exit_mismatch
            or controller._cancel.is_set()):
        return _audit_save_uncertain_event(controller), True, True
    return event, False, False


def _audit_upload_uncertain_event(controller):
    return annotate_message({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'PARTIAL', 'percent': min(controller._percent, 99), 'output': None,
        'message': ('Hasil unggah Lampiran belum dapat dipastikan. Periksa formulir '
                    'di Coretax; jangan unggah ulang berkas sebelum statusnya dipastikan.'),
    }, controller.operation, local=True)


def _preserved_audit_upload_terminal(controller, event, exit_mismatch=False):
    if (controller.operation != 'audit_program' or not controller._audit_program_upload
            or not controller._audit_program_upload_consent):
        return event, False, False
    status = event.get('status') if isinstance(event, dict) else None
    if status == 'COMPLETE' and not exit_mismatch:
        return event, True, False
    if status == 'PARTIAL':
        return event, True, True
    if (status in ('CANCELLED', 'ERROR') or event is None or exit_mismatch
            or controller._cancel.is_set()):
        return _audit_upload_uncertain_event(controller), True, True
    return event, False, False


def _preserved_kkp_terminal(controller, event, exit_mismatch=False):
    """Keep a reconciled or uncertain KKP result when Stop arrives late."""
    if controller.operation != 'kkp':
        return event, False, False
    status = event.get('status') if isinstance(event, dict) else None
    if status == 'COMPLETE' and not exit_mismatch:
        return event, True, False
    if status == 'PARTIAL':
        return event, True, True
    if controller._kkp_write_consent:
        # A worker-emitted CANCELLED proves pre-dispatch cancellation. A lost
        # terminal, a mismatched exit or a generic error after affirmative
        # write consent cannot prove no mutation was dispatched.
        if status == 'CANCELLED' and not exit_mismatch:
            return event, True, False
        return _kkp_uncertain_event(controller, event), True, True
    return event, False, False


def _kkp_uncertain_event(controller, event=None):
    # Preserve only counts/markers already observed or validated; never invent
    # verification or rejection for a write whose outcome is unknown.
    source = event if isinstance(event, dict) else {}
    processed = source.get('processed')
    total = source.get('total')
    if not (type(processed) is int and type(total) is int
            and 0 <= processed <= total and total > 0):
        processed, total = controller._kkp_processed, controller._kkp_total
    row = source.get('kkp_create_row')
    if not (type(row) is int and 1 <= row <= total if total else False):
        row = controller._kkp_create_row
    fields = {}
    if processed is not None and total:
        fields['processed'] = processed
        fields['total'] = total
    if row:
        fields['kkp_create_row'] = row
    return annotate_message({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'PARTIAL', 'percent': min(controller._percent, 99), 'output': None,
        'message': 'Batch Kertas Kerja dihentikan setelah persetujuan. Periksa Coretax sebelum menjalankan ulang.',
        **fields,
    }, controller.operation, local=True)


def _preserved_upload_terminal(controller, event, exit_mismatch=False):
    if controller.operation != 'kkp_ews_upload':
        return event, False, False
    if (event is not None and event.get('status') in ('COMPLETE', 'PARTIAL')
            and isinstance(event.get('output'), str) and event.get('output')):
        status = event.get('status')
        # Terminal PARTIAL pekerja sudah berisi hasil tulis konservatif. Jika
        # proses mati/gagal cleanup sebelum exit code yang cocok, jangan tukar
        # dengan ERROR generik yang menghapus hitungan dan peringatan eksplisit.
        if status == 'PARTIAL' or not exit_mismatch:
            return event, True, status == 'PARTIAL'
        # COMPLETE dengan exit code buruk tidak boleh disahkan. Pertahankan
        # tulisan yang sudah diakui sebagai PARTIAL uncertain, termasuk saat
        # Stop balapan dengan cleanup/force-close worker.
        interrupted = _interrupted_upload_event(controller)
        if interrupted is not None:
            return interrupted, True, True
    if event is not None and event.get('status') == 'ERROR':
        interrupted = _interrupted_upload_event(controller)
        if interrupted is not None:
            return interrupted, True, True
    # Hitungan unggahan hanya ada setelah fase unggah berjalan. Terminal yang
    # hilang berarti hasil tulis belum pasti, baik karena Stop maupun crash;
    # batal sebelum dispatch tanpa hitungan jatuh ke CANCELLED biasa.
    if event is None:
        interrupted = _interrupted_upload_event(controller)
        if interrupted is not None:
            return interrupted, True, True
    return event, False, False


def parse_event(line,job_id,operation='export'):
    # Stdout worker adalah kanal protokol; hanya event terbatas milik job
    # dan operasi aktif yang boleh diteruskan ke state GUI.
    if len(line)>16384:return None
    try:event=json.loads(line)
    except (ValueError,TypeError):return None
    if not isinstance(event,dict) or event.get('job_id')!=job_id:return None
    allowed={'job_id','type','stage','percent','message','processed','total','verified','scanned','status','output','request_id',
             'message_code','kkp_create_row','kkp_create_rejected','attachment','attachment_done','attachment_total',
             'attachment_verified','attachment_mode'}
    if set(event)-allowed:return None
    percent=event.get('percent')
    if type(percent) is not int or not 0<=percent<=100:return None
    kind=event.get('type')
    if not isinstance(kind, str):return None
    interaction_kind = kind.removesuffix('_required')
    interaction = kind.endswith('_required') and interaction_kind in REQUEST_OPERATIONS
    if not interaction and kind not in ('progress','login_required','terminal'):return None
    if interaction:
        if operation not in REQUEST_OPERATIONS[interaction_kind] or not isinstance(event.get('request_id'),str) or not re.fullmatch(r'[0-9a-f]{32}',event['request_id']):return None
    elif 'request_id' in event:return None
    if any(not isinstance(event[k],str) or len(event[k])>500 for k in ('message','stage') if k in event):return None
    if any(type(event[k]) is not int or event[k]<0 for k in ('processed','total','verified','scanned') if k in event):return None
    if operation not in ('export', 'faktur', 'kkp', 'kkp_ews', 'kkp_ews_upload', 'audit_program', 'my_cases') or not _valid_attachment_event(event, operation, kind):return None
    if 'kkp_create_row' in event:
        row=event['kkp_create_row']
        if (operation!='kkp' or event.get('stage')!='kkp' or kind not in ('terminal','progress')
                or type(row) is not int or not 1<=row<=event.get('total',0)<=MAX_GRID_ROWS
                or 'processed' not in event or row>event['processed']+1):return None
    if 'kkp_create_rejected' in event:
        if (event['kkp_create_rejected'] is not True or kind!='terminal' or event.get('status')!='PARTIAL'
                or 'kkp_create_row' not in event or event['kkp_create_row']!=event['processed']+1):return None
    if 'message_code' in event and not valid_message_code(event, operation):
        return None
    if kind=='terminal':
        status=event.get('status')
        if status not in ('COMPLETE','PARTIAL','CANCELLED','BLOCKED','ERROR'):return None
        if (status=='COMPLETE')!=(percent==100):return None
        output=event.get('output')
        if output is not None and (not isinstance(output,str) or len(output)>4096):return None
        if operation in ('kkp', 'audit_program', 'my_cases'):
            if output is not None:return None
        elif status=='COMPLETE' and not output:return None
    elif percent==100:return None
    return event


def _valid_faktur_output(output, downloads, job_id, scope):
    if scope is None or not output.is_relative_to(downloads):
        return False
    npwp, year = scope
    parts = output.relative_to(downloads).parts
    if (len(parts) == 3 and parts[0].startswith(f'{npwp} - ')
            and parts[1] == str(year) and parts[2] == FAKTUR_OUTPUT_FOLDER):
        return output.is_dir() and (output / FAKTUR_AUDIT_NAME).is_file()
    if (len(parts) != 5 or not parts[0].startswith(f'{npwp} - ')
            or parts[1] != str(year) or parts[-2:] != (FAKTUR_OUTPUT_FOLDER, job_id)):
        return False
    standalone = FAKTUR_EXPORT_FOLDER.fullmatch(parts[2])
    if standalone:
        if standalone[1] != job_id[:12]:
            return False
    elif not SPT_EXPORT_FOLDER.fullmatch(parts[2]) or not (output.parents[1] / 'resume.xlsx').is_file():
        return False
    return output.is_dir() and (output / FAKTUR_AUDIT_NAME).is_file()


def _worker_argv(python, arguments, root, job_id, browser, headless):
    """Build the owned worker command line; visible mode appends the flag."""
    argv=[str(python),'-u','-m','spt_desktop.worker',*arguments,
          '--root',str(root),'--job-id',job_id,'--browser',browser]
    if not headless:argv.append('--visible')
    return argv


def _reset_operation_state(controller, operation, start_payload):
    """Reset the per-operation job state for one new worker launch."""
    controller.operation = operation
    controller._kkp_inventory_only = (
        operation == 'kkp' and start_payload is not None
        and start_payload['input'].get('list_existing') is True)
    controller._audit_program_case = _audit_program_case(operation, start_payload)
    controller._audit_program_sync = (
        operation == 'audit_program' and isinstance(start_payload, dict)
        and start_payload.get('mode') == 'sync_catalog')
    controller._audit_program_save = (
        operation == 'audit_program' and isinstance(start_payload, dict)
        and start_payload.get('mode') == 'save')
    controller._audit_program_upload = (
        operation == 'audit_program' and isinstance(start_payload, dict)
        and start_payload.get('mode') == 'upload')
    controller._audit_program_save_consent = False
    controller._audit_program_upload_consent = False
    controller._kkp_write_consent = False
    controller._kkp_processed = None
    controller._kkp_total = None


def _worker_start_item(job_id, start_payload, storage_folder, *, cancelled):
    command = 'stop' if cancelled else 'start'
    item = {'command': command, 'job_id': job_id}
    if command == 'start':
        if start_payload is not None:
            item['payload'] = start_payload
        if storage_folder is not None:
            item['storage_folder'] = storage_folder
    return item


def _export_start_arguments(npwp, year, account, case_bound):
    if case_bound:
        return ['--workspace-scope'], {'start_payload': {'npwp': npwp, 'year': str(year), 'account': account}}
    arguments = ['--npwp', npwp, '--year', str(year)]
    if account:
        arguments.extend(['--account', account])
    return arguments, {}


def _with_workspace_scope(payload, workspace_scope):
    if workspace_scope is not None:
        npwp, year = validate_job_scope(*workspace_scope)
        return {**payload, 'workspace_scope': [npwp, str(year)]}
    return payload


class StartFrameError(ValueError):
    """The private worker start packet exceeds the supported size."""


def _encode_start_frame(item):
    frame = json.dumps(item, ensure_ascii=False, separators=(',', ':')) + '\n'
    if len(frame.encode('utf-8')) > START_FRAME_LIMIT:
        raise StartFrameError('Data untuk memulai pekerjaan terlalu panjang.')
    return frame


def _prepare_error(job_id, operation, error, *, cancelled):
    if cancelled:
        message = 'Persiapan dibatalkan.'
    elif isinstance(error, StorageFolderError):
        message = 'Folder penyimpanan tidak tersedia. Periksa Pengaturan.'
    elif isinstance(error, StartFrameError):
        message = 'Data untuk memulai pekerjaan terlalu panjang.'
    else:
        message = ('Persiapan gagal. Periksa koneksi/proxy, izin workspace, '
                   'dan kelengkapan resource aplikasi; coba lagi.')
    return annotate_message({
        'job_id': job_id, 'type': 'terminal', 'status': 'CANCELLED' if cancelled else 'ERROR',
        'percent': 0, 'output': None, 'message': message,
    }, operation, local=True)


class _JobLaunchMixin:
    def start(self, npwp, year, browser='msedge', headless=True, *, detail_source='dom',
              account='', mpn_only=False, mpn_scoped_only=False, case_bound=False):
        if self.active:raise RuntimeError('Pekerjaan masih berjalan.')
        if mpn_scoped_only and not mpn_only:
            raise ValueError('Cakupan tahun terbatas hanya tersedia untuk Unduh MPN.')
        validate_detail_source(detail_source)
        if detail_source == 'json-only':
            raise ValueError('json-only is a Corporate CLI-only mode')
        npwp,year=validate_job_scope(npwp,year)
        if not isinstance(account,str) or (account and (not account.strip() or len(account)>256 or '\0' in account)):
            raise ValueError('Akun login tidak valid; simpan ulang Pengaturan.')
        arguments, launch = _export_start_arguments(npwp, year, account, case_bound)
        arguments.extend(['--detail-source', detail_source])
        if mpn_only:arguments.append('--mpn-only')
        if mpn_scoped_only:
            arguments.append('--mpn-scoped-only')
        return self._start_worker(arguments, browser, headless, 'export', **launch)

    def start_faktur(self, npwp, year, browser='msedge', headless=True, *, case_bound=False):
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        npwp, year = validate_job_scope(npwp, year)
        arguments, launch = _export_start_arguments(npwp, year, '', case_bound)
        job_id = self._start_worker([*arguments, '--faktur'], browser, headless, 'faktur', **launch)
        self._faktur_scope = (npwp, year)
        return job_id

    def start_kkp(self, config, browser='msedge', headless=True, *, account=''):
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        parse_input(config)
        if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
            raise ValueError('Akun login tidak valid.')
        payload = {'input': config, 'account': account}
        if len(json.dumps(payload)) > 8000:
            raise ValueError('Batch Kertas Kerja belum dapat dimulai.')
        return self._start_worker(['--kkp'], browser, headless, 'kkp', start_payload=payload)

    def start_kkp_ews(self, browser='msedge', headless=True, *, account='', unblock=False, workspace_scope=None):
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
            raise ValueError('Akun login tidak valid.')
        if type(headless) is not bool:
            raise ValueError('Mode browser tidak valid.')
        if type(unblock) is not bool:
            raise ValueError('Opsi unblock KKP tidak valid.')
        payload = _with_workspace_scope({'account': account, 'unblock': unblock}, workspace_scope)
        return self._start_worker(['--kkp-ews'], browser, headless, 'kkp_ews', start_payload=payload)

    def start_kkp_ews_upload(self, folder, browser='msedge', headless=True, *, account='', workspace_scope=None):
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
            raise ValueError('Akun login tidak valid.')
        if (not isinstance(folder, str) or not folder.strip() or len(folder) > 4096
                or '\0' in folder or not os.path.isabs(folder)):
            raise ValueError('Folder KKP EWS tidak valid.')
        if not Path(folder).is_dir():
            raise ValueError('Folder KKP EWS tidak ditemukan.')
        if type(headless) is not bool:
            raise ValueError('Mode browser tidak valid.')
        self._kkp_ews_folder = Path(folder).resolve()
        payload = _with_workspace_scope({'account': account, 'folder': folder}, workspace_scope)
        return self._start_worker(['--kkp-ews-upload'], browser, headless, 'kkp_ews_upload', start_payload=payload)

    def start_audit_program(self, url, browser='msedge', headless=True, *, account='',
                            sync_catalog=False, save=False, upload=False, file=None,
                            document_number=None, digest=None, overlay=None):
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        payload = _audit_program_start_payload(
            url, account, headless=headless, sync_catalog=sync_catalog, save=save,
            upload=upload, file=file, document_number=document_number,
            digest=digest, overlay=overlay)
        return self._start_worker(['--audit-program'], browser, headless, 'audit_program',
                                  start_payload=payload)

    def start_my_cases(self, browser='msedge', headless=True, *, account=''):
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        self._my_cases_result = None
        return self._start_worker(['--my-cases'], browser, headless, 'my_cases',
                                  start_payload={'account': account})

    def take_my_cases_result(self):
        result, self._my_cases_result = self._my_cases_result, None
        return result

    def _prepare_operation_state(self, operation, start_payload):
        _reset_operation_state(self, operation, start_payload)

    def _start_worker(self,arguments,browser,headless,operation,*,start_payload=None):
        if browser not in ('msedge','chrome'):raise ValueError('Browser tidak valid.')
        self._prepare_operation_state(operation, start_payload)
        self._storage_folder = None
        self.job_id=uuid.uuid4().hex
        self.active=True
        self._preparing=True
        self._terminal=None
        self._kkp_create_row=0
        self._stop_at=None
        self._percent=0
        self._kkp_ews_upload_counts=None
        self._readers=[]
        self._cancel.clear()
        self._profile_cleanup_thread=None
        self._pending_request=None
        self._seen_requests.clear()
        job_id=self.job_id
        diagnostics.record('operation.started', job_id=job_id, operation=operation, browser=browser, headless=headless)
        def status(message):
            self._enqueue(annotate_message({'job_id':job_id,'type':'setup','percent':0,'message':message},
                                           operation, local=True))
        def prepare():
            try:
                if operation in ('export', 'faktur', 'kkp_ews', 'kkp_ews_upload'):
                    self._storage_folder = snapshot_storage_folder(self.root, downloads_folder)
                start_frame = _encode_start_frame(
                    _worker_start_item(job_id, start_payload, self._storage_folder, cancelled=False))
                with diagnostics.job_context(job_id):
                    reap_profiles(self.root)
                    # Shared runtime preparation is serialized against the
                    # resume reader; the wait honors Stop.
                    if not _acquire_runtime_prepare(self._cancel.is_set):
                        raise SetupCancelled('Persiapan dibatalkan.')
                    try:
                        python=ensure_runtime(self.root,status,self._cancel.is_set)
                    finally:_RUNTIME_PREPARE_LOCK.release()
                if self._cancel.is_set():raise SetupCancelled('Persiapan dibatalkan.')
                # The trusted GUI owns an explicit env allowlist; never let
                # inherited Python/Node/Playwright startup hooks reach the worker.
                # Compare the GUI's exact opt-in with the sanitized
                # environment actually handed to the owned worker.
                gui_host_cpu_at_spawn = os.environ.get('SPT_DIAG_HOST_CPU') == '1'
                environment=worker_environment()
                worker_env_host_cpu = environment.get('SPT_DIAG_HOST_CPU') == '1'
                argv=_worker_argv(python, arguments, self.root, job_id, browser, headless)
                self._job=ProcessJob()
                self.process=self._job.spawn(argv,cwd=worker_source(self.root),env=environment,
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                    text=True,encoding='utf-8',errors='replace',bufsize=1)
                process=self.process
                diagnostics.record('worker.spawned', job_id=job_id, operation=operation,
                                   table_host_cpu_gui_at_spawn=gui_host_cpu_at_spawn,
                                   table_host_cpu_worker_env_enabled=worker_env_host_cpu)
                def read_events():
                    try:
                        while True:
                            line=process.stdout.readline(16385)
                            if not line:return
                            if len(line)>16384:
                                diagnostics.record('worker.protocol_rejected', job_id=job_id, level='DEBUG')
                                while line and not line.endswith('\n'):line=process.stdout.readline(16385)
                                continue
                            event=parse_event(line,job_id,operation=operation)
                            if event:self._enqueue(event)
                            else:diagnostics.record('worker.protocol_rejected', job_id=job_id, level='DEBUG')
                    except (OSError,ValueError):pass
                def drain_errors():
                    discarded=0
                    try:
                        while True:
                            chunk=process.stderr.read(4096)
                            if not chunk:break
                            discarded+=len(chunk)
                    except (OSError,ValueError):pass
                    finally:
                        if discarded:diagnostics.record('worker.stderr_discarded', job_id=job_id, count=discarded, level='DEBUG')
                for target in (read_events,drain_errors):
                    reader=threading.Thread(target=target,daemon=True)
                    self._readers.append(reader)
                    reader.start()
                # Stop dapat tiba selama persiapan runtime; izin mulai yang
                # terlambat tidak boleh menghidupkan kembali pekerjaan itu.
                command = 'stop' if self._cancel.is_set() else 'start'
                process.stdin.write(start_frame if command == 'start' else _encode_start_frame(
                    _worker_start_item(job_id, None, None, cancelled=True)))
                process.stdin.flush()
                diagnostics.record('worker.authorized', job_id=job_id, kind=command)
            except Exception as error:
                diagnostics.record('operation.failed', job_id=job_id, phase='runtime', level='ERROR', error=error)
                self._enqueue(_prepare_error(job_id, operation, error, cancelled=self._cancel.is_set()))
            finally:self._preparing=False
        self._prepare_thread=threading.Thread(target=prepare,daemon=True)
        self._prepare_thread.start()
        return job_id


def _kkp_reply_count(request, payload, inventory_only):
    step = request.get('step')
    if step == 'inventory':
        if (not inventory_only or payload != {'received': True, 'digest': preview_digest(request)}
                or payload.get('received') is not True):
            raise ValueError('Invalid inventory receipt')
        inventory_display_rows(request)
        return 0
    if step == 'confirm':
        if (set(payload) != {'confirm', 'digest'} or type(payload['confirm']) is not bool
                or payload['digest'] != preview_digest(request)):
            raise ValueError('Invalid KKP confirmation')
        # Count confirmed plan rows, including already-present rows.
        return len(request['rows']) if payload['confirm'] else 0
    if step == 'tax_objects':
        select_tax_objects(request, payload)
        return 0
    if step == 'delete':
        return len(select_kkp_deletion(request, payload))
    if (step not in ('worksheet', 'tax_object') or set(payload) != {'option'}
            or not isinstance(payload['option'], str) or payload['option'] not in request['options']):
        raise ValueError('Invalid KKP option')
    return 0


def _case_request_cases(packet):
    cases = packet.get('cases') if isinstance(packet, dict) else None
    if (not isinstance(packet, dict) or set(packet) != {'cases'}
            or not isinstance(cases, list) or not 1 <= len(cases) <= 500):
        raise ValueError('Case selection request is invalid')
    for item in cases:
        if (not isinstance(item, dict)
                or set(item) != {'url', 'taxpayer_name', 'tax_year', 'case_number'}
                or any(not isinstance(item[key], str) or not item[key]
                       for key in ('url', 'taxpayer_name', 'tax_year'))
                or not isinstance(item['case_number'], str)
                or len(item['taxpayer_name']) > 256 or len(item['case_number']) > 64
                or not re.fullmatch(r'[0-9]{4}', item['tax_year'])):
            raise ValueError('Case selection request is invalid')
        kkp_ews_case_parts(item['url'])
    if len({item['url'] for item in cases}) != len(cases):
        raise ValueError('Case selection request is invalid')
    return cases


def _upload_request_files(packet):
    if (set(packet) != {'folder', 'scope', 'files', 'field'}
            or not isinstance(packet.get('folder'), str) or not packet['folder']
            or len(packet['folder']) > 4096
            or not isinstance(packet.get('scope'), str) or not packet['scope']
            or len(packet['scope']) > 4096
            or packet.get('field') not in ('firstFile', 'finalFile')
            or not isinstance(packet.get('files'), list) or not packet['files']
            or len(packet['files']) > 2000
            or any(not isinstance(item, str) or not item or len(item) > 512 for item in packet['files'])):
        raise ValueError('Upload request is invalid')


def _valid_audit_program_diff(diff):
    return (isinstance(diff, dict) and set(diff) == {'added', 'removed', 'changed'}
            and all(type(diff[key]) is int and diff[key] >= 0
                    for key in ('added', 'removed', 'changed')))


def _validate_audit_program_reply(payload, request):
    if payload == {'received': False}:
        return
    if (set(payload) == {'received', 'digest'} and payload.get('received') is True
            and payload.get('digest') == preview_digest(request)):
        return
    raise ValueError('Invalid audit program receipt')


def _validate_audit_program_save_reply(payload, request, root, expected_case):
    if payload == {'confirm': False}:
        return 0
    if (not isinstance(payload, dict) or set(payload) != {'confirm', 'draft'}
            or payload.get('confirm') is not True):
        raise ValueError('Invalid audit program save reply')
    try:
        draft = draft_from_record(payload['draft'], catalog=load_audit_program_catalog(root))
    except (AuditDraftError, AuditCatalogError, TypeError, ValueError) as error:
        raise ValueError('Invalid audit program save draft') from error
    if (expected_case is None or draft.case_url != request['case_url']
            or draft.case_url != expected_case[0]
            or draft.case_url.rsplit('/', 1)[-1].lower() != expected_case[1]):
        raise ValueError('Audit program save case does not match the active job')
    return len(draft.positions)


def _valid_audit_program_upload_text(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 512
            and not any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value))


def _valid_upload_request_packet(packet):
    return (isinstance(packet, dict)
            and set(packet) == {'folder', 'scope', 'files', 'field'}
            and isinstance(packet.get('folder'), str) and bool(packet['folder'])
            and len(packet['folder']) <= 4096
            and isinstance(packet.get('scope'), str) and bool(packet['scope'])
            and len(packet['scope']) <= 4096
            and packet.get('field') in ('firstFile', 'finalFile')
            and isinstance(packet.get('files'), list) and bool(packet['files'])
            and len(packet['files']) <= 2000
            and all(isinstance(item, str) and bool(item) and len(item) <= 512
                    for item in packet['files']))


def _valid_audit_program_upload_packet(packet, expected_case):
    if (not isinstance(packet, dict)
            or set(packet) != {'step', 'case_url', 'taxpayer', 'tin', 'filename',
                               'size', 'sha256', 'document_number'}
            or packet.get('step') != 'confirm_upload'
            or expected_case is None or packet.get('case_url') != expected_case[0]
            or not _valid_audit_program_upload_text(packet.get('taxpayer'))
            or not _valid_audit_program_upload_text(packet.get('tin'))
            or not _valid_audit_program_upload_text(packet.get('document_number'))):
        return False
    filename = packet.get('filename')
    if (not isinstance(filename, str) or not filename or len(filename) > 255
            or '/' in filename or '\\' in filename or '\x00' in filename
            or filename in ('.', '..')
            or Path(filename).suffix.lower() not in ('.pdf', '.doc', '.docx')
            or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in filename)):
        return False
    size = packet.get('size')
    sha256 = packet.get('sha256')
    return (type(size) is int and 0 < size <= 512 * 1024 * 1024
            and isinstance(sha256, str) and _AUDIT_PROGRAM_DIGEST.fullmatch(sha256) is not None)


def _validate_audit_program_upload_reply(payload, request, expected_case):
    if payload == {'confirm': False}:
        return 0
    if (not isinstance(payload, dict) or set(payload) != {'confirm'}
            or payload.get('confirm') is not True):
        raise ValueError('Invalid audit program upload reply')
    if (expected_case is None or request.get('case_url') != expected_case[0]
            or request['case_url'].rsplit('/', 1)[-1].lower() != expected_case[1]):
        raise ValueError('Audit program upload case does not match the active job')
    return 1


class _JobConsentMixin:
    def stop(self):
        if not self.active:
            return False
        process = self.process
        if process is not None and process.poll() is not None:
            # An exited worker can still be awaiting local process/profile cleanup.
            # Late Stop is refused; cancellation did not win.
            return False
        self._cancel.set()
        self._pending_request=None
        if self._stop_at is None:
            diagnostics.record('worker.stop', job_id=self.job_id)
            self._stop_at=time.monotonic()+15
        process=self.process
        if process and process.poll() is None:
            try:
                process.stdin.write(json.dumps({'command':'stop','job_id':self.job_id})+'\n')
                process.stdin.flush()
            except (OSError,ValueError):pass
        return True
    def _request_active(self,job_id,kind,request_id):
        return (self.active and self.operation in REQUEST_OPERATIONS.get(kind, ()) and job_id==self.job_id
                and not self._cancel.is_set() and self._terminal is None
                and self._pending_request==(job_id,kind,request_id)
                and self.process is not None and self.process.poll() is None)

    def _audit_program_packet(self, packet):
        draft = load_packet_draft(packet, catalog=load_audit_program_catalog(self.root))
        expected = self._audit_program_case
        if (expected is None or draft.case_url != expected[0]
                or draft.case_url.rsplit('/', 1)[-1].lower() != expected[1]):
            raise ValueError('Audit program packet case does not match the active job')
        return packet

    def _audit_program_save_request_valid(self, packet):
        expected = self._audit_program_case
        return (self._audit_program_save and isinstance(packet, dict)
                and set(packet) == {'step', 'case_url', 'taxpayer', 'tin', 'diff'}
                and packet.get('step') == 'confirm_save'
                and expected is not None and packet.get('case_url') == expected[0]
                and all(isinstance(packet[key], str) and packet[key].strip()
                        and len(packet[key]) <= 512 and '\0' not in packet[key]
                        for key in ('taxpayer', 'tin'))
                and _valid_audit_program_diff(packet.get('diff')))

    def _validate_kkp_request(self, packet):
        if self._kkp_inventory_only != (packet.get('step') == 'inventory'):
            raise ValueError('KKP request does not match the active operation')
        if self._kkp_inventory_only:
            inventory_display_rows(packet)

    def _validate_upload_request(self, packet):
        if _valid_upload_request_packet(packet):
            return
        raise ValueError('Upload request is invalid')

    def _validate_request_packet(self, kind, packet):
        if kind == 'case':
            _case_request_cases(packet)
        elif kind == 'kkp':
            self._validate_kkp_request(packet)
        elif kind == 'upload':
            self._validate_upload_request(packet)
        elif kind == 'audit_program':
            self._audit_program_packet(packet)
        elif kind == 'audit_program_save':
            if not self._audit_program_save_request_valid(packet):
                raise ValueError('Audit program save request is invalid')
        elif kind == 'audit_program_upload':
            if (not self._audit_program_upload
                    or not _valid_audit_program_upload_packet(packet, self._audit_program_case)):
                raise ValueError('Audit program upload request is invalid')

    def read_request(self,event):
        event_type = event.get('type', '')
        kind = (event_type.removesuffix('_required')
                if isinstance(event_type, str) and event_type.endswith('_required') else None)
        if not self._request_active(event.get('job_id'),kind,event.get('request_id')):
            raise ValueError('Consent request is not pending for the active job')
        packet = read_message(self.root/'jobs'/self.job_id,self.job_id,event['request_id'])
        self._validate_request_packet(kind, packet)
        return packet

    def _selection_reply_count(self, request, payload):
        if set(payload) != {'selected_ids'}:
            raise ValueError('Invalid selection response')
        select_records(request,payload['selected_ids'])
        return len(payload['selected_ids'])

    def _upload_reply_count(self, request, payload):
        if set(payload) != {'upload'} or type(payload['upload']) is not bool:
            raise ValueError('Invalid upload response')
        return len(request['files']) if payload['upload'] else 0

    def _case_reply_count(self, request, payload):
        if set(payload) != {'case'} or not isinstance(payload['case'], str):
            raise ValueError('Invalid case response')
        if payload['case'] and payload['case'] not in {item['url'] for item in request['cases']}:
            raise ValueError('Selected case is not in the request')
        return 1 if payload['case'] else 0

    def respond(self,kind,request_id,payload):
        job_id=self.job_id
        if not self._request_active(job_id,kind,request_id):return False
        request=self.read_request({'job_id':job_id,'type':kind+'_required','request_id':request_id})
        if not isinstance(payload,dict):raise ValueError('Invalid consent response')
        count = 0
        if kind=='selection':
            count = self._selection_reply_count(request, payload)
        elif kind=='kkp':
            count = _kkp_reply_count(request, payload, self._kkp_inventory_only)
        elif kind=='upload':
            count = self._upload_reply_count(request, payload)
        elif kind=='case':
            count = self._case_reply_count(request, payload)
        elif kind == 'audit_program':
            _validate_audit_program_reply(payload, request)
            count = 0
        elif kind == 'audit_program_save':
            count = _validate_audit_program_save_reply(
                payload, request, self.root, self._audit_program_case)
        elif kind == 'audit_program_upload':
            count = _validate_audit_program_upload_reply(
                payload, request, self._audit_program_case)
        elif set(payload)!={'overwrite'} or type(payload['overwrite']) is not bool:
            raise ValueError('Invalid overwrite response')
        if not self._request_active(job_id,kind,request_id):return False
        _write_consent_reply(self, kind, job_id, request_id, payload)
        if not self._request_active(job_id,kind,request_id):return False
        # Consume before signalling: repeated callbacks cannot authorize a second answer.
        self._pending_request=None
        # Tandai otorisasi sebelum menulis sinyal: write/flush yang gagal tidak
        # membuktikan worker tidak sempat menerima command afirmatif.
        if kind == 'audit_program_save' and payload.get('confirm') is True:
            self._audit_program_save_consent = True
        if kind == 'audit_program_upload' and payload.get('confirm') is True:
            self._audit_program_upload_consent = True
        if (kind == 'kkp' and request.get('step') in ('confirm', 'delete')
                and payload.get('confirm') is True):
            self._kkp_write_consent = True
        try:
            self.process.stdin.write(json.dumps({'job_id':job_id,'command':kind,
                                                 'request_id':request_id})+'\n')
            self.process.stdin.flush()
        except (OSError,ValueError):
            self.stop()
            return False
        if not (kind == 'kkp' and self._kkp_inventory_only):
            diagnostics.record('consent.replied', job_id=job_id, kind=kind,
                               accepted=payload.get('confirm', payload.get('overwrite',
                                                                         payload.get('upload',
                                                                                    payload.get('received', True)))),
                               count=count)
        return True


def _write_consent_reply(controller, kind, job_id, request_id, payload):
    storage = getattr(controller, '_storage_folder', None)
    if storage is not None and kind in ('overwrite', 'upload'):
        publication_folder(controller.root, storage, downloads_folder)
    write_reply(controller.root / 'jobs' / job_id, job_id, request_id, payload)


def _upload_without_local_folder(event):
    if event['status'] == 'COMPLETE':
        message = 'Unggahan KKP EWS selesai. Folder lokal tidak dapat diverifikasi.'
    else:
        message = ('Folder lokal tidak dapat diverifikasi. '
                   'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
        if counts := _upload_counts(event):
            verified, total = counts
            message = f'Status unggahan KKP EWS belum tuntas ({verified}/{total} terkonfirmasi). {message}'
    return annotate_message({**event, 'output': None, 'message': message, 'message_code': None},
                            'kkp_ews_upload', local=True)


def _validated_terminal_output(controller, event):
    if not event.get('output'):
        return event
    try:
        storage = getattr(controller, '_storage_folder', None)
        with held_storage_folder(controller.root, storage, downloads_folder) as folder:
            downloads = folder.resolve()
            path = Path(event['output'])
            output = path if controller.operation == 'kkp_ews' else path.resolve()
            if controller.operation == 'faktur':
                valid = (_valid_faktur_output(output, downloads, controller.job_id, controller._faktur_scope)
                         and (event['status'] != 'COMPLETE' or (output / FAKTUR_WORKBOOK_NAME).is_file()))
            elif controller.operation == 'kkp_ews':
                valid = valid_kkp_ews_output(output, downloads, controller.job_id)
            elif controller.operation == 'kkp_ews_upload':
                valid = (getattr(controller, '_kkp_ews_folder', None) is not None
                         and output.is_dir() and output == controller._kkp_ews_folder)
            else:
                valid = (output.is_dir() and output.is_relative_to(downloads)
                         and (output/'resume.xlsx').is_file())
    except (OSError, ValueError):
        valid = False
    if not valid:
        if controller.operation == 'kkp_ews_upload' and event['status'] in ('COMPLETE', 'PARTIAL'):
            return _upload_without_local_folder(event)
        return annotate_message({**event,'status':'ERROR','percent':min(99,controller._percent),'output':None,
               'message':'Folder hasil tidak dapat diverifikasi; tidak ada hasil COMPLETE.'}, controller.operation, local=True)
    return event


def _publish_audit_catalog(controller, event):
    if controller.operation != 'audit_program' or not controller._audit_program_sync:
        return event
    if event.get('status') != 'COMPLETE' or controller._cancel.is_set():
        discard_staged_catalog(controller.root, controller.job_id)
        return event
    try:
        commit_staged_catalog(controller.root, controller.job_id)
    except (OSError, AuditCatalogError):
        discard_staged_catalog(controller.root, controller.job_id)
        return annotate_message({
            'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
            'status': 'ERROR', 'percent': controller._percent, 'output': None,
            'message': ('Worker berhenti tanpa hasil pembaruan daftar referensi '
                        'Program Pemeriksaan terverifikasi.'),
        }, controller.operation, local=True)
    return event

def _consume_my_cases_terminal(controller, event):
    if controller.operation != 'my_cases':
        return event
    status = event['status']
    try:
        controller._my_cases_result = consume_my_cases_result(
            controller.root / 'jobs' / controller.job_id, controller.job_id, status)
    except (OSError, ValueError):
        controller._my_cases_result = None
        if status in ('COMPLETE', 'PARTIAL'):
            return annotate_message(
                {**event, 'status': 'ERROR', 'percent': min(99, controller._percent),
                 'message': 'Daftar kasus belum dapat dimuat. Coba lagi.',
                 'message_code': 'controller.my_cases_result_invalid'},
                controller.operation, local=True)
    return event


def _cancel_message(controller):
    if controller.operation == 'audit_program':
        if controller._audit_program_save:
            return 'Posting Program Pemeriksaan dihentikan.'
        if controller._audit_program_upload:
            return 'Unggah Lampiran dihentikan.'
        if controller._audit_program_sync:
            return 'Pembaruan daftar referensi Program Pemeriksaan dihentikan.'
        return 'Pemuatan data Program Pemeriksaan dihentikan.'
    return {
        'kkp': 'Batch dihentikan. Periksa Coretax sebelum menjalankan ulang.',
        'kkp_ews': 'Unduhan KKP EWS dihentikan.',
        'kkp_ews_upload': 'Unggahan KKP EWS dihentikan.',
    }.get(controller.operation, 'Dihentikan. Checkpoint lokal dipertahankan.')


def _worker_error_message(controller):
    if controller.operation == 'audit_program':
        if controller._audit_program_save:
            return 'Worker berakhir tanpa hasil posting Program Pemeriksaan terverifikasi.'
        if controller._audit_program_upload:
            return 'Worker berakhir tanpa hasil unggahan Lampiran terverifikasi.'
        if controller._audit_program_sync:
            return ('Worker berhenti tanpa hasil pembaruan daftar referensi '
                    'Program Pemeriksaan terverifikasi.')
        return 'Worker berhenti tanpa hasil pemuatan data Program Pemeriksaan terverifikasi.'
    return {
        'kkp': 'Worker berhenti tanpa konfirmasi hasil. Periksa Coretax sebelum menjalankan ulang.',
        'kkp_ews': 'Worker berakhir tanpa hasil KKP EWS terverifikasi.',
        'kkp_ews_upload': 'Worker berakhir tanpa hasil unggahan KKP EWS terverifikasi.',
    }.get(controller.operation,
          'Worker berakhir tanpa hasil terverifikasi; checkpoint lokal dipertahankan.')


def _decide_terminal(controller, event, exit_code):
    """Decide the terminal event for one finished job.

    Status must match the operation/exit-code contract; exit 0 alone does
    not prove success. Cancelled and unverified-worker outcomes are built
    here, preserved upload and audit-save outcomes keep their acknowledged
    results, and validated output / audit catalog publication run last.
    Sequencing (drain, process close, state reset) stays with the caller.
    """
    expected = {'COMPLETE': 0, 'PARTIAL': 2, 'BLOCKED': 3, 'CANCELLED': 4, 'ERROR': 1}
    exit_mismatch = (
        event is not None
        and controller.process is not None
        and expected.get(event.get('status')) != exit_code
    )
    event, preserve_upload, forced_upload_uncertain = _preserved_upload_terminal(
        controller, event, exit_mismatch)
    event, preserve_audit_save, forced_audit_uncertain = _preserved_audit_save_terminal(
        controller, event, exit_mismatch)
    event, preserve_audit_upload, forced_audit_upload_uncertain = (
        _preserved_audit_upload_terminal(controller, event, exit_mismatch))
    event, preserve_kkp, forced_kkp_uncertain = _preserved_kkp_terminal(
        controller, event, exit_mismatch)
    if (controller._cancel.is_set() and not preserve_upload and not preserve_audit_save
            and not preserve_audit_upload and not preserve_kkp):
        event = annotate_message(
            {'job_id': controller.job_id, 'type': 'terminal', 'status': 'CANCELLED',
             'percent': controller._percent, 'output': None,
             'message': _cancel_message(controller)}, controller.operation, local=True)
        if controller._kkp_create_row:
            event['kkp_create_row'] = controller._kkp_create_row
    elif ((event is None or (controller.process is not None
                             and expected.get(event['status']) != exit_code))
          and not forced_upload_uncertain and not forced_audit_uncertain
          and not forced_audit_upload_uncertain and not forced_kkp_uncertain):
        event = annotate_message(
            {'job_id': controller.job_id, 'type': 'terminal', 'status': 'ERROR',
             'percent': controller._percent, 'output': None,
             'message': _worker_error_message(controller)}, controller.operation, local=True)
        if controller._kkp_create_row:
            event['kkp_create_row'] = controller._kkp_create_row
    event = _validated_terminal_output(controller, event)
    event = _publish_audit_catalog(controller, event)
    return event


class _JobLifecycleMixin:
    def _record_kkp_event(self, event):
        if self.operation != 'kkp':
            return
        if 'kkp_create_row' in event:
            self._kkp_create_row = max(self._kkp_create_row, event['kkp_create_row'])
        processed, total = event.get('processed'), event.get('total')
        if type(processed) is int and type(total) is int and 0 <= processed <= total and total > 0:
            self._kkp_processed, self._kkp_total = processed, total

    def _enqueue(self, event):
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                # Queue emptied concurrently; retry the bounded enqueue.
                pass
            try:
                self._queue.put_nowait(event)
            except queue.Full:
                # Still full after one drop; this event is dropped.
                pass

    def _drain(self):
        for _ in range(128):
            try:event=self._queue.get_nowait()
            except queue.Empty:break
            if event.get('job_id')!=self.job_id:continue
            self._record_kkp_event(event)
            _record_upload_event(self, event)
            if event['type']=='terminal':
                # Tahan hasil terminal sampai exit dan pembersihan proses
                # dikonfirmasi oleh _finish, meskipun pesan sudah diterima.
                self._terminal=event
                self._pending_request=None
            else:
                if self._cancel.is_set() or self._terminal is not None:continue
                event_kind = event['type'].removesuffix('_required')
                if event['type'].endswith('_required') and event_kind in REQUEST_OPERATIONS:
                    if (not self.active or self.operation not in REQUEST_OPERATIONS[event_kind] or self.process is None
                            or self.process.poll() is not None):continue
                    request_id=event['request_id']
                    if request_id in self._seen_requests:continue
                    if self._pending_request is not None:
                        self.stop()
                        continue
                    if not (self.operation == 'kkp' and self._kkp_inventory_only):
                        diagnostics.record('consent.requested', job_id=self.job_id,
                                           kind=event['type'].removesuffix('_required'))
                    self._seen_requests.add(request_id)
                    self._pending_request=(self.job_id,event['type'].removesuffix('_required'),request_id)
                self._percent=max(self._percent,min(99,event.get('percent',0)))
                event={**event,'percent':self._percent}
                self.on_event(event)

    def _finish(self,exit_code):
        if self._job:
            self._job.close()
            self._job=None
        # Anak proses dapat mewarisi stdout/stderr. Tutup pohon milik aplikasi
        # sebelum menunggu EOF melalui poll; jangan tutup pipe yang masih
        # dimiliki thread pembaca.
        if any(reader.is_alive() for reader in self._readers):return
        # The owned tree has exited. Recover any temporary login profiles left
        # by forced termination before reporting terminal state. Filesystem work
        # runs off the UI thread; unverifiable/locked profiles retry next start.
        if self._profile_cleanup_thread is None and (self.root/'cache').is_dir():
            self._profile_cleanup_thread=threading.Thread(
                target=reap_profiles,args=(self.root,),daemon=True)
            self._profile_cleanup_thread.start()
        if self._profile_cleanup_thread is not None and self._profile_cleanup_thread.is_alive():return
        self._drain()
        if self.process:
            for stream in (self.process.stdin,self.process.stdout,self.process.stderr):
                if stream:
                    try:stream.close()
                    except OSError:pass
        event = _decide_terminal(self, self._terminal, exit_code)
        event = _consume_my_cases_terminal(self, event)
        self.process=None
        self._terminal=None
        self._kkp_create_row=0
        self._pending_request=None
        self._seen_requests.clear()
        self._kkp_inventory_only=False
        self._kkp_ews_folder=None
        self._kkp_ews_upload_counts=None
        self._audit_program_case=None
        self._audit_program_sync=False
        self._audit_program_save=False
        self._audit_program_upload=False
        self._audit_program_save_consent=False
        self._audit_program_upload_consent=False
        self._kkp_write_consent=False
        self._kkp_processed=None
        self._kkp_total=None
        self._readers=[]
        self._faktur_scope=None
        self.active=False
        # Persist only fixed terminal state for manual, opt-in cleanup. The
        # recorder neither creates jobs nor modifies a sealed COMPLETE tree.
        if self.operation not in ('kkp', 'kkp_ews', 'kkp_ews_upload', 'audit_program', 'my_cases'):
            record_terminal_status(self.root, self.job_id, event.get('status'))
        diagnostics.record('worker.finished', job_id=self.job_id, operation=self.operation,
                           status=event.get('status'), exit_code=exit_code)
        self.on_event(event)
        # All owned worker and reader handles are closed.  Prune only older
        # successfully sealed jobs, asynchronously so the UI stays responsive.
        # Never delete this run, and never change its terminal status.
        if self.keep_jobs and self.operation == 'export':
            root, keep, finished_job = self.root, self.keep_jobs, self.job_id

            def prune_after_terminal():
                try:
                    count = prune_published_jobs(
                        root, downloads_folder(), keep, exclude=finished_job)
                except (OSError, ValueError):
                    # Storage housekeeping cannot change the verified terminal result.
                    return
                if count:
                    diagnostics.record('jobs.pruned', count=count)

            threading.Thread(target=prune_after_terminal,
                             name='spt-job-prune', daemon=True).start()

    def poll(self):
        if not self.active:return False
        self._drain()
        process=self.process
        if (process and process.poll() is None and self._stop_at is not None
                and time.monotonic()>=self._stop_at and self._job):
            diagnostics.record('worker.forced_stop', job_id=self.job_id, level='WARNING')
            self._job.close()
            self._job=None
        if not self._preparing:
            if process is not None and process.poll() is not None:self._finish(process.returncode)
            elif process is None and self._terminal is not None:self._finish(None)
        return self.active

    def close(self):
        self.stop()
        if self._job:
            self._job.close()
            self._job=None
        if self._prepare_thread and self._prepare_thread.is_alive():self._prepare_thread.join(timeout=1)
        if self._job:
            self._job.close()
            self._job=None


class JobController(_JobLaunchMixin, _JobConsentMixin, _JobLifecycleMixin):
    def __init__(self,root,on_event):
        self.root=Path(root)
        self.on_event=on_event
        self.active=False
        self.operation='export'
        self._faktur_scope=None
        self._kkp_ews_folder=None
        self._kkp_ews_upload_counts=None
        self._my_cases_result=None
        self.job_id=None
        self.process=None
        self._job=None
        self._queue=queue.Queue(maxsize=128)
        self._cancel=threading.Event()
        self._preparing=False
        self._prepare_thread=None
        self._profile_cleanup_thread=None
        self.keep_jobs=DEFAULT_KEEP_JOBS
        self._readers=[]
        self._terminal=None
        self._kkp_create_row=0
        self._stop_at=None
        self._percent=0
        self._pending_request=None
        self._seen_requests=set()
        self._kkp_inventory_only=False
        self._audit_program_case=None
        self._audit_program_sync=False
        self._audit_program_save=False
        self._audit_program_upload=False
        self._audit_program_save_consent=False
        self._audit_program_upload_consent=False
        self._kkp_write_consent=False
        self._kkp_processed=None
        self._kkp_total=None

    def merge_sedotan(self, scope, template, output, *, cancelled):
        deadline = time.monotonic() + 600

        def expired():
            return cancelled() or time.monotonic() >= deadline

        if self.active or not _acquire_runtime_prepare(expired):
            return MergeSedotanStatus.FAILED
        try:
            python = ensure_runtime(self.root, lambda message: None, expired)
        finally:
            _RUNTIME_PREPARE_LOCK.release()
        if expired():
            return MergeSedotanStatus.FAILED
        arguments = [str(python), '-m', 'spt_desktop.sedotan_kkp', '--watch-parent', '--',
                     str(scope), str(template), str(output)]
        with ProcessJob() as job:
            process = job.spawn(arguments, cwd=worker_source(self.root), env=worker_environment(),
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with process.stdin:
                while not expired():
                    try:
                        return self._merge_sedotan_status(process.wait(timeout=0.2))
                    except subprocess.TimeoutExpired:
                        continue
            # EOF requests cancellation. Let the worker remove its staging files
            # before the owned Job Object enforces the final deadline.
            try:
                return self._merge_sedotan_status(process.wait(timeout=5))
            except subprocess.TimeoutExpired:
                return MergeSedotanStatus.FAILED

    @staticmethod
    def _merge_sedotan_status(exit_code):
        try:
            return MergeSedotanStatus(exit_code)
        except ValueError:
            return MergeSedotanStatus.FAILED

    def read_resume_rows(self, npwp, year, *, cancelled=lambda: False):
        """Run one bounded read-only resume-reader worker for the suggest action.

        The caller runs this off the Tk thread: it refuses while a job is
        active, never sets self.active or touches the main job lifecycle,
        honors ``cancelled`` across preparation and collection, and returns
        ``(rows, year_basis)``. Failures surface as OSError/ValueError.
        """
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        npwp, year = validate_job_scope(npwp, year)
        return _run_resume_reader(self.root, npwp, year, _RESUME_TIMEOUT, cancelled)
