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
from .audit_program_payload import draft_from_view_payload
from .auth import AuthBlocked, authenticate_owned
from .interaction import ConsentTimeout
from .kkp_plan import preview_digest
from .profile_lifecycle import temporary_profile


def _valid_account(account):
    return (isinstance(account, str) and len(account) <= 256 and '\0' not in account
            and (not account or bool(account.strip())))


def run_audit_program_load(payload, root, job_id, browser, headless, emit, check_cancel,
                           requests, *, playwright_factory):
    """Load one live Audit Program draft and deliver it to the GUI."""
    percent = 0

    def send(kind, message, **fields):
        emit({'job_id': job_id, 'type': kind, 'stage': 'audit_program',
              'percent': percent, 'message': message, **fields})

    def auth_event(kind, _message):
        if kind == 'login_required':
            send(kind, 'Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.')

    def finish(status, message, code):
        diagnostics.record('operation.finished', job_id=job_id, operation='audit_program',
                           status=status)
        send('terminal', message, status=status)
        return code

    try:
        check_cancel()
        if (not isinstance(payload, dict) or set(payload) != {'url', 'account'}
                or not _valid_account(payload['account'])):
            raise AuditProgramRefused('input')
        try:
            url = validate_case_url(payload['url'])
        except AuditDraftError as error:
            raise AuditProgramRefused('case') from error
        account = payload['account']
        diagnostics.record('operation.started', job_id=job_id, operation='audit_program',
                           headless=headless)
        with (temporary_profile(root, 'login-run') as profile,
              system_ca_manager(playwright_factory()) as playwright):
            context, page = authenticate_owned(playwright, profile, browser, headless,
                                               auth_event, check_cancel, account=account)
            try:
                percent = 5
                send('progress', 'Memuat data Program Pemeriksaan dari Coretax…')
                portal = AuditProgramPage(page, url, check_cancel)
                api = AuditProgramApi(portal, check_cancel, portal.case_id)
                sub_process_id, _ = portal.frame_ids()
                workflow_step_id, _ = api.routing_binding(sub_process_id)
                view_payload = api.view(sub_process_id, workflow_step_id)
                draft = draft_from_view_payload(view_payload, url)
                packet = {'step': 'loaded',
                          'draft': draft_to_record(draft, require_positions=False,
                                                   require_papers=False)}
                reply = requests.request('audit_program', packet, percent)
                if reply == {'received': False}:
                    return finish('CANCELLED', 'Pemuatan data Program Pemeriksaan dihentikan.', 4)
                if (not isinstance(reply, dict) or reply.get('received') is not True
                        or reply.get('digest') != preview_digest(packet)):
                    raise AuditProgramRefused('receipt')
                check_cancel()
            finally:
                context.close()
        percent = 100
        return finish('COMPLETE', 'Data Program Pemeriksaan berhasil dimuat dari Coretax.', 0)
    except CaptureCancelled:
        return finish('CANCELLED', 'Pemuatan data Program Pemeriksaan dihentikan.', 4)
    except (AuthBlocked, ConsentTimeout):
        return finish('BLOCKED', 'Data Program Pemeriksaan belum dapat dimuat dari Coretax.', 3)
    except Exception as error:
        reason = error.reason if isinstance(error, AuditProgramRefused) else None
        diagnostics.record('operation.failed', job_id=job_id, operation='audit_program',
                           error=error, level='ERROR', audit_program_refusal_reason=reason)
        return finish('BLOCKED', 'Data Program Pemeriksaan belum dapat dimuat dari Coretax.', 3)
    finally:
        try:
            requests.folder.rmdir()
        except OSError:
            pass
