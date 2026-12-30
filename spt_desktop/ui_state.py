"""Pure presentation state. Only the controller can certify a job's result."""
from dataclasses import dataclass, replace
import re
from typing import Mapping, NotRequired, TypedDict, cast


CORPORATE_REVIEWED_GRID_LABELS = frozenset({'L4', 'L10-A', 'L11-A'})
MASA_GRID_LABELS = frozenset({'PPN', 'PPh Unifikasi', 'PPh Pasal 21/26'})
ATTACHMENT_LABELS = frozenset({'L3-B'}) | CORPORATE_REVIEWED_GRID_LABELS | MASA_GRID_LABELS
ATTACHMENT_MODES = frozenset({'direct_api', 'observed_json', 'dom', 'fallback'})
ATTACHMENT_KEYS = frozenset({'attachment', 'attachment_done', 'attachment_total',
                             'attachment_verified', 'attachment_mode'})
_SPT_COUNT_KEYS = frozenset({'processed', 'total', 'verified', 'scanned'})


@dataclass(frozen=True)
class Counters:
    processed: int | None = None
    total: int | None = None
    verified: int | None = None
    scanned: int | None = None


@dataclass(frozen=True)
class AttachmentProgress:
    label: str | None = None
    done: int | None = None
    total: int | None = None
    verified: int | None = None
    mode: str | None = None


@dataclass(frozen=True)
class ExportState:
    job_id: str | None = None
    view_state: str = 'idle'
    stage: str | None = None
    percent: int | None = 0
    npwp: str = ''
    year: str = ''
    inventory: Counters | None = None
    details: Counters | None = None
    attachment: AttachmentProgress | None = None
    selected_count: int | None = None
    terminal_status: str | None = None
    output: str | None = None
    consent: tuple[str, str] | None = None


_STAGE_STATES = {
    'authentication': 'authenticating', 'inventory': 'inventory',
    'details': 'capturing', 'mpn': 'capturing_mpn', 'faktur': 'capturing_faktur',
    'kkp_ews': 'capturing_kkp_ews', 'kkp_ews_upload': 'capturing_kkp_ews_upload',
    'export': 'exported', 'publish': 'publishing',
}
_TERMINAL_STATES = {
    'COMPLETE': 'complete', 'PARTIAL': 'partial', 'CANCELLED': 'cancelled',
    'BLOCKED': 'blocked', 'ERROR': 'error',
}
_STOPPING = frozenset({'stopping', 'cancellation_pending'})


class _ProgressChanges(TypedDict):
    view_state: str
    stage: str
    percent: int
    inventory: NotRequired[Counters | None]
    details: NotRequired[Counters | None]
    attachment: NotRequired[AttachmentProgress | None]


def scope_errors(npwp: str, year: str) -> dict[str, str]:
    """Identify the field to correct without changing the user's literal input."""
    errors = {}
    if not isinstance(npwp, str) or not re.fullmatch(r'[0-9]{16}', npwp):
        errors['npwp'] = 'form.npwp.error'
    if (not isinstance(year, str) or not re.fullmatch(r'[0-9]{4}', year)
            or not 1900 <= int(year) <= 2100):
        errors['year'] = 'form.year.error'
    return errors


def begin_export(job_id: str, npwp: str, year: str) -> ExportState:
    if not isinstance(job_id, str) or not job_id:
        raise ValueError('An accepted export must have a job ID')
    return ExportState(job_id=job_id, npwp=npwp, year=year,
                       view_state='preparing', percent=None)


def _counters(event: Mapping[str, object]) -> Counters | None:
    values = {name: event.get(name) for name in ('processed', 'total', 'verified', 'scanned')}
    if all(value is None for value in values.values()):
        return None
    if any(name in event and (type(value) is not int or value < 0)
           for name, value in values.items()):
        return None
    # All present values passed the runtime int guard; absent values are None.
    counts = cast(dict[str, int | None], values)
    # Check every known pair, including verified/total when processed is absent.
    for lower, upper in (('verified', 'processed'), ('processed', 'total'), ('verified', 'total')):
        left, right = counts[lower], counts[upper]
        if left is not None and right is not None and left > right:
            return None
    return Counters(**counts)


def _attachment_progress(event: Mapping[str, object]) -> tuple[bool, AttachmentProgress | None]:
    if not any(key in event for key in ATTACHMENT_KEYS):
        return True, None
    if 'attachment' not in event or 'attachment_done' not in event:
        return False, None
    if any(key in event for key in _SPT_COUNT_KEYS):
        return False, None
    label = event.get('attachment')
    if not isinstance(label, str) or label not in ATTACHMENT_LABELS:
        return False, None
    done = event.get('attachment_done')
    if type(done) is not int or done < 0:
        return False, None
    total = event.get('attachment_total')
    if total is not None and (type(total) is not int or total < done):
        return False, None
    verified = event.get('attachment_verified')
    if verified is not None and (type(verified) is not int or verified < 0
                                 or (total is not None and verified > total)
                                 or verified > done):
        return False, None
    mode = event.get('attachment_mode')
    if mode is not None and (not isinstance(mode, str) or mode not in ATTACHMENT_MODES):
        return False, None
    return True, AttachmentProgress(label=label, done=done, total=total, verified=verified, mode=mode)


def _progress_changes(event: Mapping[str, object], stage: str, percent: int,
                      attachment: AttachmentProgress | None) -> _ProgressChanges:
    changes: _ProgressChanges = {'view_state': _STAGE_STATES[stage], 'stage': stage, 'percent': percent}
    if stage == 'inventory':
        changes['inventory'] = _counters(event)
    elif stage == 'details':
        if attachment is None:
            changes['details'] = _counters(event)
    if stage != 'details':
        changes['attachment'] = None
    elif attachment is not None:
        changes['attachment'] = attachment
    return changes


def _reduce_terminal(state: ExportState, event: Mapping[str, object], *,
                     controller_active: bool, operation: str | None) -> ExportState:
    status = event.get('status')
    percent = event.get('percent')
    if (controller_active or not isinstance(status, str) or status not in _TERMINAL_STATES
            or type(percent) is not int or not 0 <= percent <= 100
            or (status == 'COMPLETE') != (percent == 100)):
        return state
    if state.view_state in _STOPPING and status == 'COMPLETE':
        # Unggahan adalah operasi tulis: COMPLETE terverifikasi yang balapan
        # dengan Stop tetap ditampilkan. Pembatalan baca-saja dan penolakan
        # persetujuan tetap menolak COMPLETE pada state stopping lainnya.
        trusted_upload_stop = (
            operation == 'kkp_ews_upload' and state.view_state == 'stopping'
        )
        if not trusted_upload_stop:
            return state
    output = event.get('output')
    if output is not None and (not isinstance(output, str) or not output or len(output) > 4096):
        return state
    if (status == 'COMPLETE' and not output
            and (operation != 'kkp_ews_upload'
                 or event.get('message_code') != 'kkp_ews_upload.complete_path_unavailable')):
        return state
    view_state = _TERMINAL_STATES[status]
    if (status == 'COMPLETE' and state.details is not None
            and state.details.processed == state.details.total == state.details.verified == 0):
        view_state = 'empty_complete'
    return replace(state, view_state=view_state, terminal_status=status, percent=percent,
                   output=output if status in ('COMPLETE', 'PARTIAL') else None, consent=None,
                   attachment=None)


def reduce_export(state: ExportState, event: Mapping[str, object], *,
                  controller_active: bool, operation: str | None = None) -> ExportState:
    if not state.job_id or event.get('job_id') != state.job_id or state.terminal_status:
        return state
    kind = event.get('type')
    percent = event.get('percent')
    if kind == 'terminal':
        return _reduce_terminal(state, event, controller_active=controller_active,
                                operation=operation)
    if not controller_active or state.view_state in _STOPPING or state.consent is not None:
        return state
    if kind == 'setup':
        return replace(state, view_state='preparing', percent=None)
    if type(percent) is not int or not 0 <= percent < 100:
        return state
    if kind in ('selection_required', 'overwrite_required', 'upload_required', 'case_required'):
        request_id = event.get('request_id')
        if not isinstance(request_id, str) or not re.fullmatch(r'[0-9a-f]{32}', request_id):
            return state
        consent_kind = kind.removesuffix('_required')
        return replace(state, view_state='awaiting_' + consent_kind,
                       percent=percent, consent=(consent_kind, request_id))
    if kind == 'login_required':
        return replace(state, view_state='login_required', stage='authentication', percent=percent)
    stage = event.get('stage')
    if kind != 'progress' or not isinstance(stage, str) or stage not in _STAGE_STATES:
        return state
    valid, attachment = _attachment_progress(event)
    if not valid:
        return state
    changes = _progress_changes(event, stage, percent, attachment)
    return replace(state, **changes)


def mark_stopping(state: ExportState) -> ExportState:
    if not state.job_id or state.terminal_status or state.view_state == 'stopping':
        return state
    return replace(state, view_state='stopping', consent=None, attachment=None)


def record_reply(state: ExportState, *, job_id: str, kind: str, request_id: str,
                 selected_count: int | None = None, overwrite: bool | None = None,
                 upload: bool | None = None, case: str | None = None,
                 operation: str | None = None) -> ExportState:
    """Record a controller-accepted reply, never grant consent from presentation."""
    if (job_id != state.job_id or state.consent != (kind, request_id)
            or state.terminal_status or state.view_state in _STOPPING):
        return state
    if kind == 'selection' and type(selected_count) is int and selected_count > 0:
        return replace(state, view_state='selection_submitted',
                       selected_count=selected_count, consent=None,
                       details=Counters(processed=0, total=selected_count, verified=0))
    if kind == 'overwrite' and type(overwrite) is bool:
        return replace(state, view_state='publishing' if overwrite else 'cancellation_pending', consent=None)
    if kind == 'upload' and type(upload) is bool:
        return replace(state, view_state='capturing_kkp_ews_upload' if upload else 'cancellation_pending',
                       consent=None)
    if kind == 'case' and isinstance(case, str):
        if not case:
            return replace(state, view_state='cancellation_pending', consent=None)
        view_state = ('capturing_kkp_ews_upload' if operation == 'kkp_ews_upload'
                      else 'capturing_kkp_ews')
        return replace(state, view_state=view_state, consent=None)
    return state
