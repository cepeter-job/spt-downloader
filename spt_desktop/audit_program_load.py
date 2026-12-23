"""Load one Audit Program form record through the owned Coretax browser.

The worker authenticates with the application-owned browser, binds the exact
case-routing page and form-render iframe, reads the current form record through
the reviewed read routes, and delivers one validated draft to the GUI through
the private interaction channel. No Coretax write is sent.
"""
from coretax_browser import CaptureCancelled
from coretax_transport import system_ca_manager
from . import diagnostics
from .audit_program import AuditDraftError, draft_to_record, validate_case_url
from .audit_program_api import AuditProgramApi, AuditProgramRefused
from .audit_program_browser import AuditProgramPage
from .audit_program_catalog import (
    AuditCatalogError, catalog_entries, discard_staged_catalog, load_catalog,
    stage_catalog,
)
from .audit_program_payload import draft_from_view_payload
from .auth import AuthBlocked, authenticate_owned
from .interaction import ConsentTimeout
from .kkp_plan import preview_digest
from .profile_lifecycle import temporary_profile


def _valid_account(account):
    return (isinstance(account, str) and len(account) <= 256 and '\0' not in account
            and (not account or bool(account.strip())))


def _valid_payload(payload):
    if not isinstance(payload, dict) or not _valid_account(payload.get('account')):
        return False
    keys = set(payload)
    if keys == {'url', 'account'}:
        return True
    return keys == {'url', 'account', 'mode'} and payload['mode'] == 'sync_catalog'


def _receipt_ok(reply, packet):
    return (isinstance(reply, dict) and reply.get('received') is True
            and reply.get('digest') == preview_digest(packet))


def _read_live_draft(payload, root, browser, headless, auth_event, check_cancel,
                     requests, playwright_factory, send):
    try:
        url = validate_case_url(payload['url'])
    except AuditDraftError as error:
        raise AuditProgramRefused('case') from error
    account = payload['account']
    with (temporary_profile(root, 'login-run') as profile,
          system_ca_manager(playwright_factory()) as playwright):
        context, page = authenticate_owned(playwright, profile, browser, headless,
                                           auth_event, check_cancel, account=account)
        try:
            send('progress', 'Memuat data Program Pemeriksaan dari Coretax.')
            portal = AuditProgramPage(page, url, check_cancel)
            api = AuditProgramApi(portal, check_cancel, portal.case_id)
            sub_process_id, _ = portal.frame_ids()
            workflow_step_id, _ = api.routing_binding(sub_process_id)
            view_payload = api.view(sub_process_id, workflow_step_id)
            catalog = load_catalog(root)
            draft = draft_from_view_payload(view_payload, url, catalog=catalog)
            packet = {'step': 'loaded',
                      'draft': draft_to_record(draft, require_positions=False,
                                               require_papers=False, catalog=catalog)}
            reply = requests.request('audit_program', packet, 5)
            if reply == {'received': False}:
                return None
            if not _receipt_ok(reply, packet):
                raise AuditProgramRefused('receipt')
            check_cancel()
            return draft
        finally:
            context.close()


def _read_live_catalog(payload, root, job_id, browser, headless, auth_event, check_cancel,
                       playwright_factory, send):
    try:
        url = validate_case_url(payload['url'])
    except AuditDraftError as error:
        raise AuditProgramRefused('case') from error
    account = payload['account']
    with (temporary_profile(root, 'login-run') as profile,
          system_ca_manager(playwright_factory()) as playwright):
        context, page = authenticate_owned(playwright, profile, browser, headless,
                                           auth_event, check_cancel, account=account)
        try:
            send('progress', 'Memperbarui daftar referensi Program Pemeriksaan dari Coretax.')
            portal = AuditProgramPage(page, url, check_cancel)
            api = AuditProgramApi(portal, check_cancel, portal.case_id)
            groups = api.read_reference()
            try:
                entries = catalog_entries(groups)
                stage_catalog(root, job_id, entries)
            except AuditCatalogError as error:
                raise AuditProgramRefused('catalog') from error
            check_cancel()
            return True
        finally:
            context.close()


def _remove_requests_folder(requests):
    try:
        requests.folder.rmdir()
    except OSError:
        # Cleanup is best effort; the load result is already fixed.
        pass


def _is_sync(payload):
    return isinstance(payload, dict) and payload.get('mode') == 'sync_catalog'


def _auth_event(send):
    def event(kind, _message):
        if kind == 'login_required':
            send(kind, 'Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.')
    return event


def _messages(sync):
    if sync:
        return {
            'complete': 'Daftar referensi Program Pemeriksaan berhasil diperbarui dari Coretax.',
            'blocked': 'Daftar referensi Program Pemeriksaan belum dapat diperbarui dari Coretax.',
            'cancelled': 'Pembaruan daftar referensi Program Pemeriksaan dihentikan.',
        }
    return {
        'complete': 'Data Program Pemeriksaan berhasil dimuat dari Coretax.',
        'blocked': 'Data Program Pemeriksaan belum dapat dimuat dari Coretax.',
        'cancelled': 'Pemuatan data Program Pemeriksaan dihentikan.',
    }


def run_audit_program_load(payload, root, job_id, browser, headless, emit, check_cancel,
                           requests, *, playwright_factory):
    """Load one live Audit Program draft or refresh its reference catalog."""
    percent = 0
    sync = _is_sync(payload)
    messages = _messages(sync)

    def send(kind, message, **fields):
        emit({'job_id': job_id, 'type': kind, 'stage': 'audit_program',
              'percent': percent, 'message': message, **fields})

    auth_event = _auth_event(send)
    completed = False

    def finish(status, message, code):
        diagnostics.record('operation.finished', job_id=job_id, operation='audit_program',
                           status=status)
        send('terminal', message, status=status)
        return code

    try:
        check_cancel()
        if not _valid_payload(payload):
            raise AuditProgramRefused('input')
        diagnostics.record('operation.started', job_id=job_id, operation='audit_program',
                           headless=headless)
        percent = 5
        if sync:
            _read_live_catalog(payload, root, job_id, browser, headless, auth_event,
                               check_cancel, playwright_factory, send)
            percent = 100
            code = finish('COMPLETE', messages['complete'], 0)
            completed = True
            return code
        draft = _read_live_draft(payload, root, browser, headless, auth_event, check_cancel,
                                 requests, playwright_factory, send)
        if draft is None:
            return finish('CANCELLED', messages['cancelled'], 4)
        percent = 100
        code = finish('COMPLETE', messages['complete'], 0)
        completed = True
        return code
    except CaptureCancelled:
        return finish('CANCELLED', messages['cancelled'], 4)
    except (AuthBlocked, ConsentTimeout):
        return finish('BLOCKED', messages['blocked'], 3)
    except Exception as error:
        reason = error.reason if isinstance(error, AuditProgramRefused) else None
        diagnostics.record('operation.failed', job_id=job_id, operation='audit_program',
                           error=error, level='ERROR', audit_program_refusal_reason=reason)
        return finish('BLOCKED', messages['blocked'], 3)
    finally:
        if sync and not completed:
            discard_staged_catalog(root, job_id)
        _remove_requests_folder(requests)
