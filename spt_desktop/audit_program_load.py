"""Load, save (post), upload Lampiran, or sync one Audit Program form.

Read modes authenticate with the application-owned browser, bind the exact
case-routing page and form-render iframe, read the current form record through
the reviewed read routes, and deliver one validated draft to the GUI through the
private interaction channel. Save mode requests explicit confirmation with the
verified scope, sends at most one reviewed Simpan call for the confirmed draft,
then reads the form back to verify the reviewed fields. Upload mode pins and
revalidates the operator-selected local file, confirms its verified scope and
hash privately, sends at most one reviewed multipart upload, persists the new
Lampirans row through one complete Simpan call, and requires a matching
read-back. Both write modes refuse before dispatch when the fresh record no
longer matches the stale-write digest captured at live load.
"""
from collections import Counter
from dataclasses import dataclass
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from coretax_browser import CaptureCancelled
from coretax_transport import system_ca_manager
from . import diagnostics
from .audit_program import (
    AuditDraftError, catalog_digest, draft_from_record, draft_to_record,
    resolve_borrow_document, valid_lampiran_deletions, validate_case_url,
)
from .audit_program_api import (
    AuditProgramApi, AuditProgramRefused, DATA_KEYS, UPLOAD_EMPTY_GUID, UPLOAD_MAX_BYTES,
    UPLOAD_SUFFIXES, _ATTACHMENT_ROW_ALLOWED_KEYS, attachment_row,
    upload_row_name_matches, valid_upload_fields,
)
from .audit_program_browser import AuditProgramPage
from .audit_program_catalog import (
    AuditCatalogError, catalog_entries, discard_staged_catalog, load_catalog,
    stage_catalog,
)
from .audit_program_payload import (
    _OVERLAY_KEYS, _detail_records, build_attachment_save_payload, build_save_payload,
    draft_from_view_payload, lampiran_row_fingerprint, overlay_digest, overlay_diff,
    overlay_snapshot, preserved_data_fields, validate_lampiran_deletion_targets,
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


def _valid_upload_text(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 512
            and not any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value))


def _valid_upload_path(value):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or '\x00' in value or not os.path.isabs(value) or '..' in Path(value).parts):
        return False
    name = Path(value).name
    return bool(name) and Path(name).suffix.lower() in UPLOAD_SUFFIXES


def _valid_payload(payload):
    if not isinstance(payload, dict) or not _valid_account(payload.get('account')):
        return False
    keys = set(payload)
    if keys == {'url', 'account'}:
        return True
    if keys == {'url', 'account', 'mode'}:
        return payload['mode'] == 'sync_catalog'
    if keys == {'url', 'account', 'mode', 'digest', 'overlay', 'file', 'document_number'}:
        return (payload['mode'] == 'upload'
                and _valid_guard(payload['digest'], payload['overlay'])
                and _valid_upload_path(payload['file'])
                and _valid_upload_text(payload['document_number']))
    if keys == {'url', 'account', 'mode', 'digest', 'overlay', 'file', 'document_number',
                'upload_fields'}:
        return (payload['mode'] == 'upload'
                and _valid_guard(payload['digest'], payload['overlay'])
                and _valid_upload_path(payload['file'])
                and _valid_upload_text(payload['document_number'])
                and valid_upload_fields(payload['upload_fields']))
    return (keys == {'url', 'account', 'mode', 'digest', 'overlay'}
            and payload['mode'] == 'save'
            and _valid_guard(payload['digest'], payload['overlay']))



@dataclass(frozen=True)
class _UploadPin:
    path: Path
    filename: str
    size: int
    sha256: str
    fingerprint: tuple
    directories: tuple


_REPARSE_ATTRIBUTE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


def _upload_state(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _upload_regular(info):
    return (stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and not getattr(info, 'st_file_attributes', 0) & _REPARSE_ATTRIBUTE
            and bool(info.st_ino))


def _upload_target(path):
    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    if (not isinstance(path, str) or not path or len(path) > 4096 or '\x00' in path
            or not os.path.isabs(path) or '..' in Path(path).parts):
        raise AuditProgramRefused('upload_file')
    try:
        from .output import _safe_path

        target = _safe_path(Path(path))
    except (OSError, ValueError) as error:
        raise AuditProgramRefused('upload_file') from error
    if (not target.name or target.suffix.lower() not in UPLOAD_SUFFIXES
            or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in target.name)):
        raise AuditProgramRefused('upload_type')
    return target


def _pin_upload_file(path):
    from .output import _check_directories, _include_directories
    from .output_windows import locked_file

    target = _upload_target(path)
    directories = {}
    try:
        _include_directories(directories, target.parent)
        info = target.lstat()
        if not _upload_regular(info):
            raise AuditProgramRefused('upload_file')
        if not 0 < info.st_size <= UPLOAD_MAX_BYTES:
            raise AuditProgramRefused('upload_size')
        with locked_file(target) as stream:
            opened = os.fstat(stream.fileno())
            if (not _upload_regular(opened)
                    or _upload_state(opened) != _upload_state(info)
                    or not 0 < opened.st_size <= UPLOAD_MAX_BYTES):
                raise AuditProgramRefused('upload_file')
            data = stream.read(UPLOAD_MAX_BYTES + 1)
            if len(data) != opened.st_size:
                raise AuditProgramRefused('upload_file')
            digest = hashlib.sha256(data).hexdigest()
        if _upload_state(target.lstat()) != _upload_state(info):
            raise AuditProgramRefused('upload_file')
        _check_directories(directories)
    except AuditProgramRefused:
        raise
    except (OSError, ValueError) as error:
        raise AuditProgramRefused('upload_file') from error
    fingerprint = (*_upload_state(info), digest)
    return _UploadPin(target, target.name, info.st_size, digest, fingerprint,
                      tuple(sorted(directories.items())))


def _read_pinned_upload(pin):
    from .output import _check_directories
    from .output_windows import locked_file

    try:
        _check_directories(dict(pin.directories))
        info = pin.path.lstat()
        if not _upload_regular(info) or _upload_state(info) != pin.fingerprint[:4]:
            raise AuditProgramRefused('upload_changed')
        with locked_file(pin.path) as stream:
            opened = os.fstat(stream.fileno())
            if (not _upload_regular(opened)
                    or _upload_state(opened) != pin.fingerprint[:4]
                    or not 0 < opened.st_size <= UPLOAD_MAX_BYTES):
                raise AuditProgramRefused('upload_changed')
            data = stream.read(UPLOAD_MAX_BYTES + 1)
            if len(data) != opened.st_size:
                raise AuditProgramRefused('upload_changed')
            digest = hashlib.sha256(data).hexdigest()
        if _upload_state(pin.path.lstat()) != pin.fingerprint[:4]:
            raise AuditProgramRefused('upload_changed')
        _check_directories(dict(pin.directories))
    except AuditProgramRefused:
        raise
    except (OSError, ValueError) as error:
        raise AuditProgramRefused('upload_changed') from error
    if digest != pin.sha256:
        raise AuditProgramRefused('upload_changed')
    return data


def _receipt_ok(reply, packet):
    return (isinstance(reply, dict) and reply.get('received') is True
            and reply.get('digest') == preview_digest(packet))


def _live_lampiran_rows(view_payload):
    """Return uniquely correlated live Lampirans identities for staged deletion."""
    rows = view_payload['Data']['Lampirans']
    if type(rows) is not list:
        return []
    aggregates = Counter(
        row['SupportingDocumentAggregateIdentifier'].lower()
        for row in rows
        if isinstance(row, dict)
        and isinstance(row.get('SupportingDocumentAggregateIdentifier'), str))
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        identity = {
            'document_number': row.get('DocumentNumber'),
            'filename': row.get('SupportingDocumentName'),
            'aggregate_id': row.get('SupportingDocumentAggregateIdentifier'),
            'fingerprint': lampiran_row_fingerprint(row),
        }
        if not valid_lampiran_deletions([identity]):
            continue
        if aggregates[identity['aggregate_id'].lower()] != 1:
            continue
        result.append(identity)
    return result


def _read_live_draft(payload, root, browser, headless, auth_event, check_cancel,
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
                      'overlay': overlay_snapshot(view_payload),
                      'lampirans': _live_lampiran_rows(view_payload),
                      'catalog_digest': catalog_digest(catalog)}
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


def _is_upload(payload):
    return isinstance(payload, dict) and payload.get('mode') == 'upload'


def _auth_event(send):
    def event(kind, _message):
        if kind == 'login_required':
            send(kind, 'Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.')
    return event


def _messages(sync, save=False, upload=False):
    if sync:
        return {
            'complete': 'Daftar referensi Program Pemeriksaan berhasil diperbarui dari Coretax.',
            'blocked': 'Daftar referensi Program Pemeriksaan belum dapat diperbarui dari Coretax.',
            'cancelled': 'Pembaruan daftar referensi Program Pemeriksaan dihentikan.',
            'error': 'Pembaruan daftar referensi Program Pemeriksaan gagal.',
        }
    if upload:
        return {
            'loading': 'Menyiapkan unggahan Lampiran ke Coretax…',
            'complete': 'Lampiran berhasil diunggah dan dicatat di Coretax.',
            'partial': ('Hasil unggah Lampiran belum dapat dipastikan. Periksa formulir '
                        'di Coretax; jangan unggah ulang berkas sebelum statusnya dipastikan.'),
            'blocked': 'Unggah Lampiran belum berhasil. Tidak ada perubahan terkonfirmasi di Coretax.',
            'stale': 'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum mengunggah Lampiran.',
            'cancelled': 'Unggah Lampiran dihentikan.',
            'error': 'Unggah Lampiran gagal.',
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
        'loading': 'Memuat data Program Pemeriksaan dari Coretax…',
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


def _document_key(document, catalog=None):
    return (resolve_borrow_document(document.document, catalog), document.remark)


def _reviewed_fields_match(actual, expected, catalog):
    try:
        details_match = (
            _detail_records(actual.detail_rows, catalog)
            == _detail_records(expected.detail_rows, catalog))
    except AuditProgramRefused:
        details_match = False
    return (actual.case_url == expected.case_url
            and actual.document_version == expected.document_version
            and actual.purpose == expected.purpose
            and actual.period_start == expected.period_start
            and actual.period_end == expected.period_end
            and sorted(actual.working_papers) == sorted(expected.working_papers)
            and sorted(_position_key(item) for item in actual.positions)
            == sorted(_position_key(item) for item in expected.positions)
            and sorted(_document_key(item, catalog) for item in actual.documents_to_borrow)
            == sorted(_document_key(item, catalog) for item in expected.documents_to_borrow)
            and details_match)


def _request_save_confirmation(requests, url, view_payload, diff):
    data = view_payload['Data']
    packet = {'step': 'confirm_save', 'case_url': url,
              'taxpayer': data['Taxpayer'], 'tin': data['Tin'],
              'diff': dict(diff)}
    reply = requests.request('audit_program_save', packet, 60, timeout=60)
    if reply == {'confirm': False}:
        return None
    if (not isinstance(reply, dict)
            or set(reply) not in ({'confirm', 'draft', 'catalog_digest'},
                                  {'confirm', 'draft', 'catalog_digest',
                                   'lampiran_deletions'})
            or reply.get('confirm') is not True
            or not isinstance(reply.get('catalog_digest'), str)
            or _DIGEST.fullmatch(reply['catalog_digest']) is None):
        raise AuditProgramRefused('consent')
    deletions = reply.get('lampiran_deletions', [])
    if not valid_lampiran_deletions(deletions):
        raise AuditProgramRefused('consent')
    return reply['draft'], deletions, reply['catalog_digest']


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
                          original_view, expected_lampirans=None):
    try:
        expected_identity = (original_view['Data']['Taxpayer'], original_view['Data']['Tin'])
        expected_preserved = preserved_data_fields(original_view)
        if expected_lampirans is not None:
            expected_preserved['Lampirans'] = copy.deepcopy(list(expected_lampirans))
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
                           original_view, expected_lampirans=None):
    if outcome == 'ok':
        return _verify_save_readback(
            api, sub_process_id, workflow_step_id, url, draft, catalog, original_view,
            expected_lampirans)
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
            confirmed = _request_save_confirmation(requests, url, view_payload, diff)
            if confirmed is None:
                return 'CANCELLED'
            record, removals, expected_catalog_digest = confirmed
            # Bind staged deletions to the pre-consent read and the complete
            # row fingerprint carried from initial live load before re-reading.
            validate_lampiran_deletion_targets(view_payload, removals)
            try:
                catalog = load_catalog(root)
            except AuditCatalogError as error:
                raise AuditProgramRefused('catalog') from error
            if catalog_digest(catalog) != expected_catalog_digest:
                raise AuditProgramRefused('catalog_drift')
            try:
                draft = draft_from_record(record, catalog=catalog)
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
            validate_lampiran_deletion_targets(fresh_view, removals)
            envelope = build_save_payload(
                fresh_view, workflow_step_id, component_id, draft, catalog=catalog,
                remove_attachments=removals)
            check_cancel()
            outcome = _save_outcome(api, envelope)
            expected_lampirans = (
                envelope['Data']['Lampirans'] if removals else None)
            return _classify_save_outcome(
                outcome, api, sub_process_id, workflow_step_id, url, draft, catalog,
                fresh_view, expected_lampirans)
        finally:
            context.close()


def _request_upload_confirmation(requests, url, view_payload, pin, document_number,
                                 upload_fields=None):
    data = view_payload['Data']
    packet = {
        'step': 'confirm_upload', 'case_url': url,
        'taxpayer': data['Taxpayer'], 'tin': data['Tin'],
        'filename': pin.filename, 'size': pin.size, 'sha256': pin.sha256,
        'document_number': document_number,
    }
    if upload_fields is not None:
        packet['upload_fields'] = dict(upload_fields)
    reply = requests.request('audit_program_upload', packet, 40, timeout=60)
    if reply == {'confirm': False}:
        return False
    expected = {'confirm': True}
    if upload_fields is not None:
        expected['upload_fields'] = dict(upload_fields)
    if reply != expected:
        raise AuditProgramRefused('consent')
    return True


def _upload_row_key(row):
    return json.dumps(row, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def _same_route(route, workflow_step_id, component_id):
    return (isinstance(route, tuple) and len(route) == 2
            and route[0].lower() == workflow_step_id.lower()
            and route[1].lower() == component_id.lower())


def _new_upload_row_valid(row, document_number, filename, aggregate_id):
    return (isinstance(row, dict)
            and set(row) <= _ATTACHMENT_ROW_ALLOWED_KEYS
            and row.get('DocumentNumber') == document_number
            and row.get('SupportingDocumentName') == filename
            and row.get('SupportingDocumentAggregateIdentifier') == aggregate_id
            and ('SupportingDocument' not in row
                 or row.get('SupportingDocument') == filename))


def _upload_rows_matched(pre_rows, rows, document_number, filename, aggregate_id):
    if type(pre_rows) is not list or type(rows) is not list:
        return False
    if any(isinstance(row, dict) and row.get('SupportingDocumentName') == filename
           for row in pre_rows):
        return False
    ids = [row.get('SupportingDocumentAggregateIdentifier') for row in rows
           if isinstance(row, dict) and 'SupportingDocumentAggregateIdentifier' in row]
    if any(not isinstance(identifier, str) or not identifier for identifier in ids):
        return False
    if len(ids) != len(set(identifier.lower() for identifier in ids)):
        return False
    before = Counter(_upload_row_key(row) for row in pre_rows)
    after = Counter(_upload_row_key(row) for row in rows)
    if len(rows) != len(pre_rows) + 1 or any(
            after[key] < count for key, count in before.items()):
        return False
    extra = after - before
    if sum(extra.values()) != 1:
        return False
    key = next(iter(extra))
    new_row = next((row for row in rows if _upload_row_key(row) == key), None)
    return _new_upload_row_valid(new_row, document_number, filename, aggregate_id)


def _verify_upload_readback(api, sub_process_id, workflow_step_id, component_id,
                            fresh_view, document_number, filename, aggregate_id):
    try:
        readback = api.view(sub_process_id, workflow_step_id)
        route = api.routing_binding(sub_process_id)
        if (not _same_route(route, workflow_step_id, component_id)
                or readback['CaseAggregateIdentifier'].lower()
                != fresh_view['CaseAggregateIdentifier'].lower()
                or readback['CaseSubProcessIdentifier'].lower()
                != fresh_view['CaseSubProcessIdentifier'].lower()):
            return 'PARTIAL'
        if any(readback['Data'][key] != fresh_view['Data'][key]
               for key in DATA_KEYS if key != 'Lampirans'):
            return 'PARTIAL'
        if not _upload_rows_matched(
                fresh_view['Data']['Lampirans'], readback['Data']['Lampirans'],
                document_number, filename, aggregate_id):
            return 'PARTIAL'
        return 'COMPLETE'
    except (Exception, CaptureCancelled):
        return 'PARTIAL'


def _require_upload_route(route, workflow_step_id, component_id):
    if not _same_route(route, workflow_step_id, component_id):
        raise AuditProgramRefused('binding')


def _require_upload_identity(data):
    if (not isinstance(data['Taxpayer'], str) or not data['Taxpayer'].strip()
            or not isinstance(data['Tin'], str) or not data['Tin'].strip()):
        raise AuditProgramRefused('profile')


def _fresh_upload_view(api, sub_process_id, workflow_step_id, digest):
    view_payload = api.view(sub_process_id, workflow_step_id)
    if overlay_digest(view_payload) != digest:
        raise AuditProgramRefused('stale')
    return view_payload


def _same_upload_record(before, after):
    try:
        return (isinstance(after.get('CaseAggregateIdentifier'), str)
                and before['CaseAggregateIdentifier'].lower()
                == after['CaseAggregateIdentifier'].lower()
                and isinstance(after.get('CaseSubProcessIdentifier'), str)
                and before['CaseSubProcessIdentifier'].lower()
                == after['CaseSubProcessIdentifier'].lower()
                and before['FormId'] == after.get('FormId')
                and before['Portal'] == after.get('Portal')
                and before['Data'] == after.get('Data'))
    except (AttributeError, KeyError, TypeError):
        return False


def _upload_aggregate_collides(view_payload, record):
    aggregate = record.get('AggregateIdentifier') if isinstance(record, dict) else None
    rows = view_payload['Data']['Lampirans']
    if (not isinstance(aggregate, str) or not aggregate
            or type(rows) is not list):
        return True
    return any(
        isinstance(row, dict)
        and isinstance(row.get('SupportingDocumentAggregateIdentifier'), str)
        and row['SupportingDocumentAggregateIdentifier'].lower() == aggregate.lower()
        for row in rows)


def _existing_upload_rows_ambiguous(rows, filename):
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if upload_row_name_matches(row.get('SupportingDocumentName'), filename):
            return True
        if 'SupportingDocumentAggregateIdentifier' not in row:
            continue
        identifier = row['SupportingDocumentAggregateIdentifier']
        if not isinstance(identifier, str) or not identifier:
            return True
        key = identifier.lower()
        if key in seen:
            return True
        seen.add(key)
    return False


def _preflight_upload(view_payload, workflow_step_id, component_id, label, filename):
    # Preflight the complete save before any upload so a non-postable form or
    # invalid or ambiguous existing row cannot orphan a file.
    rows = view_payload['Data']['Lampirans']
    if type(rows) is list and _existing_upload_rows_ambiguous(rows, filename):
        raise AuditProgramRefused('upload_duplicate')
    build_attachment_save_payload(
        view_payload, workflow_step_id, component_id,
        attachment_row(label, filename, UPLOAD_EMPTY_GUID))


def _dispatch_upload(api, file_bytes, pin, label, upload_fields=None):
    try:
        kwargs = {'file_bytes': file_bytes, 'filename': pin.filename,
                  'document_number': label}
        if upload_fields is not None:
            kwargs['upload_fields'] = upload_fields
        outcome, record = api.upload(**kwargs)
    except AuditProgramRefused:
        raise
    except (Exception, CaptureCancelled):
        if getattr(api, 'upload_attempted', False):
            return 'PARTIAL', None
        raise
    if outcome in ('rejected', 'token', 'token_expired', 'origin'):
        return 'BLOCKED', None
    if outcome != 'ok' or not isinstance(record, dict):
        return 'PARTIAL', None
    return 'ack', record


def _save_uploaded_row(api, fresh_view, sub_process_id, workflow_step_id, component_id,
                       record, label, check_cancel):
    try:
        check_cancel()
        if _upload_aggregate_collides(fresh_view, record):
            return 'PARTIAL'
        row = attachment_row(label, record['FileName'], record['AggregateIdentifier'])
        # The upload can take up to five minutes. Re-read and rebind the record
        # immediately before Simpan; any intervening change is refused without
        # saving or retrying the upload, never silently rebased.
        post_view = api.view(sub_process_id, workflow_step_id)
        if not _same_upload_record(fresh_view, post_view):
            return 'PARTIAL'
        route = api.routing_binding(sub_process_id)
        if not _same_route(route, workflow_step_id, component_id):
            return 'PARTIAL'
        envelope = build_attachment_save_payload(
            post_view, workflow_step_id, component_id, row)
        check_cancel()
        try:
            save_outcome = api.save(envelope)
        except (Exception, CaptureCancelled):
            return 'PARTIAL'
        if save_outcome != 'ok':
            return 'PARTIAL'
        return _verify_upload_readback(
            api, sub_process_id, workflow_step_id, component_id, fresh_view,
            label, record['FileName'], record['AggregateIdentifier'])
    except (Exception, CaptureCancelled):
        return 'PARTIAL'


def _upload_live_file(payload, root, browser, headless, auth_event, check_cancel,
                      requests, playwright_factory, send, messages):
    try:
        url = validate_case_url(payload['url'])
    except AuditDraftError as error:
        raise AuditProgramRefused('case') from error
    account = payload['account']
    label = payload['document_number']
    upload_fields = payload.get('upload_fields')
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
            view_payload = _fresh_upload_view(
                api, sub_process_id, workflow_step_id, payload['digest'])
            _require_upload_identity(view_payload['Data'])
            pin = _pin_upload_file(payload['file'])
            _preflight_upload(view_payload, workflow_step_id, component_id,
                              label, pin.filename)
            check_cancel()
            if not _request_upload_confirmation(
                    requests, url, view_payload, pin, label, upload_fields):
                return 'CANCELLED'
            check_cancel()
            file_bytes = _read_pinned_upload(pin)
            check_cancel()
            fresh_view = _fresh_upload_view(
                api, sub_process_id, workflow_step_id, payload['digest'])
            _require_upload_route(
                api.routing_binding(sub_process_id), workflow_step_id, component_id)
            _preflight_upload(fresh_view, workflow_step_id, component_id,
                              label, pin.filename)
            check_cancel()
            state, record = _dispatch_upload(api, file_bytes, pin, label, upload_fields)
            if state != 'ack':
                return state
            return _save_uploaded_row(
                api, fresh_view, sub_process_id, workflow_step_id, component_id,
                record, label, check_cancel)
        finally:
            context.close()


def _upload_terminal(outcome, messages):
    if outcome == 'COMPLETE':
        return 'COMPLETE', messages['complete'], 0, 100
    if outcome == 'PARTIAL':
        return 'PARTIAL', messages['partial'], 2, 99
    if outcome == 'CANCELLED':
        return 'CANCELLED', messages['cancelled'], 4, 10
    return 'BLOCKED', messages['blocked'], 3, 10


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
    if error.reason == 'stale' and 'stale' in messages:
        return messages['stale']
    if save and error.reason == 'lampiran':
        return messages['stale']
    if save and error.reason == 'duplicate':
        return messages['duplicate_blocked']
    if error.reason in ('mapping', 'catalog_drift'):
        return messages.get('mapping_blocked', messages['blocked'])
    return messages['blocked']


def _write_mode_terminal(payload, root, browser, headless, auth_event, check_cancel,
                         requests, playwright_factory, send, messages, save):
    if save:
        outcome = _save_live_draft(
            payload, root, browser, headless, auth_event, check_cancel, requests,
            playwright_factory, send, messages)
        return _save_terminal(outcome, messages)
    outcome = _upload_live_file(
        payload, root, browser, headless, auth_event, check_cancel, requests,
        playwright_factory, send, messages)
    return _upload_terminal(outcome, messages)


def run_audit_program_load(payload, root, job_id, browser, headless, emit, check_cancel,
                           requests, *, playwright_factory):
    """Load, save, upload Lampiran, or refresh the Audit Program catalog."""
    percent = 0
    sync = _is_sync(payload)
    save = _is_save(payload)
    upload = _is_upload(payload)
    messages = _messages(sync, save, upload)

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
        if save or upload:
            percent = 10
            status, message, code, percent = _write_mode_terminal(
                payload, root, browser, headless, auth_event, check_cancel, requests,
                playwright_factory, send, messages, save)
            completed = status == 'COMPLETE'
            return finish(status, message, code)
        draft = _read_live_draft(payload, root, browser, headless, auth_event, check_cancel,
                                 requests, playwright_factory, send, messages)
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
        status, message, code = _failure_terminal(save, messages, upload)
        return finish(status, message, code)
    finally:
        if sync and not completed:
            discard_staged_catalog(root, job_id)
        _remove_requests_folder(requests)


def _failure_terminal(save, messages, upload=False):
    if save or upload:
        return 'ERROR', messages['error'], 1
    return 'BLOCKED', messages['blocked'], 3


def _interrupted_terminal(error, messages):
    if isinstance(error, CaptureCancelled):
        return 'CANCELLED', messages['cancelled'], 4
    return 'BLOCKED', messages['blocked'], 3
