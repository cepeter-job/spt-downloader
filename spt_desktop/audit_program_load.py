"""Load, save (post), or sync one Audit Program form through the owned browser.

Read modes authenticate with the application-owned browser, bind the exact
case-routing page and form-render iframe, read the current form record through
the reviewed read routes, and deliver one validated draft to the GUI through the
private interaction channel. Save mode requests explicit confirmation with the
verified scope, sends at most one reviewed Simpan call for the confirmed draft,
then reads the form back to verify the reviewed fields. The save refuses before
any confirmation or write when the fresh form record no longer matches the
stale-write digest captured at live load.
"""
import re

from coretax_browser import CaptureCancelled
from coretax_transport import system_ca_manager
from . import diagnostics
from .audit_program import (
    AuditDraftError, draft_from_record, draft_to_record, validate_case_url,
)
from .audit_program_api import AuditProgramApi, AuditProgramRefused
from .audit_program_browser import AuditProgramPage
from .audit_program_catalog import (
    AuditCatalogError, catalog_entries, discard_staged_catalog, load_catalog,
    stage_catalog,
)
from .audit_program_payload import (
    _OVERLAY_KEYS, _technique_codes, build_save_payload, draft_from_view_payload,
    overlay_digest, overlay_diff, overlay_snapshot, preserved_data_fields,
)
from .auth import AuthBlocked, authenticate_owned
from .interaction import ConsentTimeout
from .kkp_plan import preview_digest
from .profile_lifecycle import temporary_profile


def _valid_account(account):
    return (isinstance(account, str) and len(account) <= 256 and '\0' not in account
            and (not account or bool(account.strip())))


_DIGEST = re.compile(r'[0-9a-f]{64}')


def _valid_guard(digest, overlay):
    return (isinstance(digest, str) and _DIGEST.fullmatch(digest) is not None
            and isinstance(overlay, dict) and frozenset(overlay) == _OVERLAY_KEYS)


def _valid_payload(payload):
    if not isinstance(payload, dict) or not _valid_account(payload.get('account')):
        return False
    keys = set(payload)
    if keys == {'url', 'account'}:
        return True
    if keys == {'url', 'account', 'mode'}:
        return payload['mode'] == 'sync_catalog'
    return (keys == {'url', 'account', 'mode', 'digest', 'overlay'}
            and payload['mode'] == 'save'
            and _valid_guard(payload['digest'], payload['overlay']))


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
            # Tolerant read-side serialization: duplicate live rows travel to
            # the editor flagged for repair; posting refuses them separately.
            packet = {'step': 'loaded',
                      'draft': draft_to_record(draft, require_positions=False,
                                               require_papers=False, catalog=catalog,
                                               allow_duplicates=True),
                      'digest': overlay_digest(view_payload),
                      'overlay': overlay_snapshot(view_payload)}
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


def _is_save(payload):
    return isinstance(payload, dict) and payload.get('mode') == 'save'


def _auth_event(send):
    def event(kind, _message):
        if kind == 'login_required':
            send(kind, 'Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.')
    return event


def _messages(sync, save=False):
    if sync:
        return {
            'complete': 'Daftar referensi Program Pemeriksaan berhasil diperbarui dari Coretax.',
            'blocked': 'Daftar referensi Program Pemeriksaan belum dapat diperbarui dari Coretax.',
            'cancelled': 'Pembaruan daftar referensi Program Pemeriksaan dihentikan.',
            'error': 'Pembaruan daftar referensi Program Pemeriksaan gagal.',
        }
    if save:
        return {
            'loading': 'Mengirim Program Pemeriksaan ke Coretax…',
            'complete': 'Program Pemeriksaan berhasil diposting ke Coretax.',
            'partial': 'Hasil posting Program Pemeriksaan belum dapat dipastikan. Periksa formulir di Coretax sebelum mengulang.',
            'blocked': 'Posting Program Pemeriksaan belum berhasil. Tidak ada perubahan terkonfirmasi di Coretax.',
            'stale': 'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.',
            'duplicate_blocked': 'Posting berisi pos yang sama untuk kertas kerja, Jenis SPT, dan Pos SPT yang sama. Hapus atau perbaiki pos ganda di editor sebelum posting.',
            'mapping_blocked': 'Jenis SPT atau pilihan referensi tidak dikenal. Jalankan Sync Data Coretax untuk memperbarui daftar referensi.',
            'cancelled': 'Posting Program Pemeriksaan dihentikan.',
            'error': 'Posting Program Pemeriksaan gagal.',
        }
    return {
        'complete': 'Data Program Pemeriksaan berhasil dimuat dari Coretax.',
        'blocked': 'Data Program Pemeriksaan belum dapat dimuat dari Coretax.',
        'mapping_blocked': 'Jenis SPT atau pilihan referensi tidak dikenal. Jalankan Sync Data Coretax untuk memperbarui daftar referensi.',
        'cancelled': 'Pemuatan data Program Pemeriksaan dihentikan.',
        'error': 'Pemuatan data Program Pemeriksaan gagal.',
    }


def _position_key(position):
    return (position.working_paper, position.return_type, position.position,
            position.objective, position.method, position.technique,
            position.procedure, position.assignee)


def _document_key(document):
    return (document.document, document.remark)


def _detail_key(detail, catalog):
    # Technique identity is the normalized stable-code list, never the joined
    # caption string: two different code lists can decode to the same text
    # when a catalog caption carries the '; ' separator.
    return (detail.purpose, tuple(_technique_codes(detail.technique, catalog)),
            detail.procedure)


def _reviewed_fields_match(actual, expected, catalog):
    return (actual.case_url == expected.case_url
            and actual.document_version == expected.document_version
            and actual.purpose == expected.purpose
            and actual.period_start == expected.period_start
            and actual.period_end == expected.period_end
            and sorted(actual.working_papers) == sorted(expected.working_papers)
            and sorted(_position_key(item) for item in actual.positions)
            == sorted(_position_key(item) for item in expected.positions)
            and sorted(_document_key(item) for item in actual.documents_to_borrow)
            == sorted(_document_key(item) for item in expected.documents_to_borrow)
            and sorted(_detail_key(item, catalog) for item in actual.detail_rows)
            == sorted(_detail_key(item, catalog) for item in expected.detail_rows))


def _request_save_confirmation(requests, url, view_payload, diff):
    data = view_payload['Data']
    packet = {'step': 'confirm_save', 'case_url': url,
              'taxpayer': data['Taxpayer'], 'tin': data['Tin'],
              'diff': dict(diff)}
    reply = requests.request('audit_program_save', packet, 60, timeout=60)
    if reply == {'confirm': False}:
        return None
    if (not isinstance(reply, dict) or set(reply) != {'confirm', 'draft'}
            or reply.get('confirm') is not True):
        raise AuditProgramRefused('consent')
    return reply['draft']


def _save_outcome(api, envelope):
    try:
        outcome = api.save(envelope)
    except AuditProgramRefused:
        raise
    except Exception:
        if getattr(api, 'dispatch_attempted', False):
            return 'PARTIAL'
        raise
    return outcome


def _verify_save_readback(api, sub_process_id, workflow_step_id, url, draft, catalog,
                          original_view):
    try:
        expected_identity = (original_view['Data']['Taxpayer'], original_view['Data']['Tin'])
        expected_preserved = preserved_data_fields(original_view)
        readback = api.view(sub_process_id, workflow_step_id)
        actual = draft_from_view_payload(readback, url, catalog=catalog)
        actual_identity = (readback['Data']['Taxpayer'], readback['Data']['Tin'])
        if actual_identity != expected_identity:
            return 'PARTIAL'
        if preserved_data_fields(readback) != expected_preserved:
            return 'PARTIAL'
    except Exception:
        return 'PARTIAL'
    return 'COMPLETE' if _reviewed_fields_match(actual, draft, catalog) else 'PARTIAL'


def _classify_save_outcome(outcome, api, sub_process_id, workflow_step_id, url, draft, catalog,
                           original_view):
    if outcome == 'ok':
        return _verify_save_readback(
            api, sub_process_id, workflow_step_id, url, draft, catalog, original_view)
    if outcome in ('rejected', 'token', 'token_expired', 'origin'):
        return 'BLOCKED'
    return 'PARTIAL'


def _save_live_draft(payload, root, browser, headless, auth_event, check_cancel,
                     requests, playwright_factory, send, messages):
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
            send('progress', messages['loading'])
            portal = AuditProgramPage(page, url, check_cancel)
            api = AuditProgramApi(portal, check_cancel, portal.case_id)
            sub_process_id, _ = portal.frame_ids()
            workflow_step_id, component_id = api.routing_binding(sub_process_id)
            view_payload = api.view(sub_process_id, workflow_step_id)
            # Stale-write guard: the operator reviewed the record captured at
            # live load. If Coretax changed the guarded scope since then, the
            # overlay would silently delete the newer rows; refuse instead.
            if overlay_digest(view_payload) != payload['digest']:
                raise AuditProgramRefused('stale')
            diff = overlay_diff(payload['overlay'], overlay_snapshot(view_payload))
            reply = _request_save_confirmation(requests, url, view_payload, diff)
            if reply is None:
                return 'CANCELLED'
            try:
                catalog = load_catalog(root)
            except AuditCatalogError as error:
                raise AuditProgramRefused('catalog') from error
            try:
                draft = draft_from_record(reply, catalog=catalog)
            except AuditDraftError as error:
                # A duplicate consent draft never reaches Coretax; name the
                # reason so the operator is told to repair the rows instead of
                # seeing the generic consent refusal.
                raise AuditProgramRefused(
                    'duplicate' if str(error) == 'duplicate' else 'consent') from error
            # The consent dialog can stay open for up to a minute while
            # another writer edits Coretax. Re-read the bound record and
            # re-verify the stale-write digest immediately before building
            # and dispatching the payload; never retry after a mismatch.
            fresh_view = api.view(sub_process_id, workflow_step_id)
            if overlay_digest(fresh_view) != payload['digest']:
                raise AuditProgramRefused('stale')
            envelope = build_save_payload(
                fresh_view, workflow_step_id, component_id, draft, catalog=catalog)
            check_cancel()
            outcome = _save_outcome(api, envelope)
            return _classify_save_outcome(
                outcome, api, sub_process_id, workflow_step_id, url, draft, catalog,
                fresh_view)
        finally:
            context.close()


def _validate_audit_payload(payload):
    if not _valid_payload(payload):
        raise AuditProgramRefused('input')


def _save_terminal(outcome, messages):
    if outcome == 'COMPLETE':
        return 'COMPLETE', messages['complete'], 0, 100
    if outcome == 'PARTIAL':
        return 'PARTIAL', messages['partial'], 2, 99
    if outcome == 'CANCELLED':
        return 'CANCELLED', messages['cancelled'], 4, 10
    return 'BLOCKED', messages['blocked'], 3, 10


def _refused_message(save, error, messages):
    # An unmapped reference code means the local catalog is behind the
    # live one; point the operator at Sync Data Coretax instead of the
    # generic blocked copy.
    if save and error.reason == 'stale':
        return messages['stale']
    if save and error.reason == 'duplicate':
        return messages['duplicate_blocked']
    if error.reason == 'mapping':
        return messages.get('mapping_blocked', messages['blocked'])
    return messages['blocked']


def run_audit_program_load(payload, root, job_id, browser, headless, emit, check_cancel,
                           requests, *, playwright_factory):
    """Load, save (post), or refresh the Audit Program reference catalog."""
    percent = 0
    sync = _is_sync(payload)
    save = _is_save(payload)
    messages = _messages(sync, save)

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
        _validate_audit_payload(payload)
        diagnostics.record('operation.started', job_id=job_id, operation='audit_program',
                           headless=headless)
        percent = 5
        if sync:
            _read_live_catalog(payload, root, job_id, browser, headless, auth_event,
                               check_cancel, playwright_factory, send)
            percent = 100
            completed = True
            return finish('COMPLETE', messages['complete'], 0)
        if save:
            percent = 10
            outcome = _save_live_draft(
                payload, root, browser, headless, auth_event, check_cancel, requests,
                playwright_factory, send, messages)
            status, message, code, percent = _save_terminal(outcome, messages)
            completed = status == 'COMPLETE'
            return finish(status, message, code)
        draft = _read_live_draft(payload, root, browser, headless, auth_event, check_cancel,
                                 requests, playwright_factory, send)
        if draft is None:
            return finish('CANCELLED', messages['cancelled'], 4)
        percent = 100
        completed = True
        return finish('COMPLETE', messages['complete'], 0)
    except (CaptureCancelled, AuthBlocked, ConsentTimeout) as error:
        status, message, code = _interrupted_terminal(error, messages)
        return finish(status, message, code)
    except AuditProgramRefused as error:
        diagnostics.record('operation.failed', job_id=job_id, operation='audit_program',
                           error=error, level='ERROR', audit_program_refusal_reason=error.reason)
        return finish('BLOCKED', _refused_message(save, error, messages), 3)
    except Exception as error:
        diagnostics.record('operation.failed', job_id=job_id, operation='audit_program',
                           error=error, level='ERROR')
        status, message, code = _failure_terminal(save, messages)
        return finish(status, message, code)
    finally:
        if sync and not completed:
            discard_staged_catalog(root, job_id)
        _remove_requests_folder(requests)


def _failure_terminal(save, messages):
    if save:
        return 'ERROR', messages['error'], 1
    return 'BLOCKED', messages['blocked'], 3


def _interrupted_terminal(error, messages):
    if isinstance(error, CaptureCancelled):
        return 'CANCELLED', messages['cancelled'], 4
    return 'BLOCKED', messages['blocked'], 3
