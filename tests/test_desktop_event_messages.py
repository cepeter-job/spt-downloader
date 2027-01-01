"""Exercise every reviewed event message, without browser or taxpayer data."""
import json
from pathlib import Path

import pytest

from spt_desktop.event_messages import MESSAGES, MESSAGE_KEYS, UNKNOWN_KEY, annotate_message
from spt_desktop.ui_copy import COPY, copy_text, format_text
from spt_desktop.ui_text_schema import DISPLAY_PARAMETERS
from spt_desktop.event_display import event_display_message as _event_display_message
from spt_desktop.controller import parse_event
from scripts.compile_ui_copy import validate_referenced_ui_keys


@pytest.mark.parametrize('code', sorted(MESSAGES))
def test_event_message_catalog_contract(code, monkeypatch):
    spec = MESSAGES[code]
    operation = 'export' if spec.operation == '*' else spec.operation
    values = {field: '3.14.8' if field == 'version' else 2 for field in spec.fields}
    attachment_labels = {
        'worker.progress.attachment': 'L3-B',
        'worker.progress.attachment_unknown_total': 'L3-B',
        'worker.progress.corporate_grid': 'L4',
        'worker.progress.corporate_grid_unknown_total': 'L4',
        'worker.progress.masa_grid': 'PPN',
        'worker.progress.masa_grid_unknown_total': 'PPN',
    }
    if 'label' in spec.fields:
        values['label'] = attachment_labels[spec.key]
    event = {'job_id': 'synthetic-copy', 'type': spec.kind, 'percent': 5,
             'message': spec.fallback.format(**values)}
    if spec.stage not in (None, '*'):
        event['stage'] = spec.stage
    if spec.status is not None:
        event.update(status=spec.status, output='synthetic-output' if spec.output == 'present' else None)
        if spec.status == 'COMPLETE':
            event['percent'] = 100
    if spec.kind in ('selection_required', 'overwrite_required', 'upload_required', 'case_required',
                     'kkp_required', 'audit_program_required', 'audit_program_save_required',
                     'audit_program_upload_required'):
        event['request_id'] = 'a' * 32
    if spec.key in attachment_labels:
        event.update(attachment=attachment_labels[spec.key], attachment_mode='direct_api')
    event.update({key: value for key, value in values.items() if key not in ('version', 'label')})
    coded = annotate_message(event, operation, local=spec.local)
    assert coded['message_code'] == code
    assert coded['message'] == event['message']
    if not spec.local:
        assert parse_event(json.dumps(coded), event['job_id'], operation=operation) == coded
    assert _event_display_message(coded, operation) == (
        format_text(spec.key, **values) if spec.key in DISPLAY_PARAMETERS else copy_text(spec.key, **values))
    from spt_desktop import ui_copy
    revised = dict(COPY)
    revised[spec.key] = 'SYNTHETIC REVISED' + ''.join(' {' + field + '}' for field in spec.fields)
    monkeypatch.setattr(ui_copy, 'COPY', revised)
    assert _event_display_message(coded, operation) == revised[spec.key].format(**values)


@pytest.mark.parametrize(('code', 'fallback'), [
    ('audit_program.post_stale',
     'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.'),
    ('audit_program.upload_stale',
     'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum mengunggah Lampiran.'),
    ('audit_program.post_duplicate',
     'Posting berisi pos yang sama untuk kertas kerja, Jenis SPT, dan Pos SPT yang sama. '
     'Hapus atau perbaiki pos ganda di editor sebelum posting.'),
])
def test_audit_program_stale_refusals_have_actionable_copy(code, fallback):
    event = {'job_id': 'synthetic-copy', 'type': 'terminal', 'stage': 'audit_program',
             'status': 'BLOCKED', 'percent': 10, 'output': None, 'message': fallback}
    coded = annotate_message(event, 'audit_program')
    assert coded['message_code'] == code
    assert _event_display_message(coded, 'audit_program') == copy_text(MESSAGES[code].key)
    assert copy_text(MESSAGES[code].key) != copy_text(UNKNOWN_KEY)


def test_unmapped_message_does_not_display_raw_worker_prose():
    event = {'job_id': 'synthetic-copy', 'type': 'terminal', 'stage': 'finished',
             'status': 'ERROR', 'percent': 5, 'output': None, 'message': 'UNKNOWN_PRIVATE_MARKER'}
    coded = annotate_message(event, 'export')
    assert parse_event(json.dumps(coded), event['job_id']) == coded
    assert _event_display_message(coded, 'export') == copy_text(UNKNOWN_KEY)
    assert 'UNKNOWN_PRIVATE_MARKER' not in _event_display_message(coded, 'export')
    assert parse_event(json.dumps({**coded, 'message_code': 'worker.fake'}), event['job_id']) is None


def test_kkp_stall_warning_message_contract():
    code = "kkp.stall_warning"
    spec = MESSAGES[code]
    event = {
        "job_id": "synthetic-copy",
        "type": spec.kind,
        "stage": spec.stage,
        "percent": 5,
        "message": spec.fallback,
    }

    coded = annotate_message(event, "kkp")

    assert coded["message_code"] == code
    assert _event_display_message(coded, "kkp") == copy_text(spec.key) == spec.fallback
    assert parse_event(json.dumps(coded), event["job_id"], operation="kkp") == coded
    assert parse_event(json.dumps(coded), event["job_id"], operation="export") is None


def test_event_catalog_ids_are_required_by_compiler():
    root = Path(__file__).resolve().parent.parent
    assert MESSAGE_KEYS <= COPY.keys()
    strings = dict(COPY)
    del strings['worker.progress.faktur']
    with pytest.raises(ValueError, match='missing referenced IDs'):
        validate_referenced_ui_keys(strings, root)


def test_actual_progress_emitters_have_reviewed_codes():
    from spt_desktop.events import Progress

    emitted = []
    progress = Progress('synthetic-copy', emitted.append)
    progress.authenticated()
    progress.inventory(1, 4, 5)
    progress.details(2, 4, 1)
    progress.detail_fallback(2, 4, 1, 'capture_incomplete')
    progress.detail_fallback(2, 4, 1, 'unmapped-fallback-reason')
    progress.detail_fallback(2, 4, 1, [])
    progress.detail_fallback(2, 4, 1, {})
    progress.mpn_scope()
    progress.mpn(3, 4, 8)
    progress.exported()
    progress.publishing()
    progress.finished(True, 'synthetic-output')
    assert [annotate_message(event, 'export')['message_code'] for event in emitted] == [
        'progress.authenticated', 'progress.inventory', 'progress.details',
        'progress.detail_fallback.capture_incomplete', 'progress.detail_fallback',
        'progress.detail_fallback', 'progress.detail_fallback',
        'progress.mpn_scope', 'progress.mpn', 'progress.exported',
        'progress.publishing', 'terminal.complete',
    ]
    emitted.clear()
    progress = Progress('synthetic-copy', emitted.append)
    progress.attachment('L3-B', 1, 3, 1, mode='direct_api')
    progress.attachment('L3-B', 2, None, None, mode='fallback')
    assert [annotate_message(event, 'export')['message_code'] for event in emitted] == [
        'progress.attachment', 'progress.attachment_unknown_total',
    ]
    emitted.clear()
    progress = Progress('synthetic-copy', emitted.append)
    progress.attachment('L4', 1, 3, mode='direct_api')
    progress.attachment('L10-A', 0, None, mode='fallback')
    assert [annotate_message(event, 'export')['message_code'] for event in emitted] == [
        'progress.corporate_grid', 'progress.corporate_grid_unknown_total',
    ]
    emitted.clear()
    progress = Progress('synthetic-copy', emitted.append)
    progress.faktur(2, 24)
    progress.faktur_publishing()
    progress.finished(False, 'synthetic-output')
    assert [annotate_message(event, 'faktur')['message_code'] for event in emitted] == [
        'progress.faktur', 'progress.faktur_publish', 'terminal.partial',
    ]


def test_actual_search_and_browser_error_messages_are_all_mapped():
    from coretax_browser import TaxpayerSearchTimeout, PortalAccessBlocked, CoretaxLanguageMismatch
    from spt_desktop.faktur import FakturBrowserFailure, _BROWSER_FAILURES

    event = {'job_id': 'synthetic-copy', 'type': 'terminal', 'stage': 'finished',
             'status': 'ERROR', 'percent': 5, 'output': None}
    for reason in TaxpayerSearchTimeout._HINTS:
        for limited in (False, True):
            error = TaxpayerSearchTimeout(reason, limited=limited)
            coded = annotate_message({**event, 'message': error.public_message}, 'export')
            suffix = '.limited' if limited else ''
            assert coded['message_code'] == 'terminal.taxpayer_search.' + reason + suffix
    for boundary in _BROWSER_FAILURES:
        coded = annotate_message({**event, 'message': str(FakturBrowserFailure(boundary))}, 'faktur')
        assert coded['message_code'] == 'terminal.faktur_browser.' + boundary
    for error_type, code in ((PortalAccessBlocked, 'terminal.portal_blocked'),
                             (CoretaxLanguageMismatch, 'coretax_language_mismatch')):
        coded = annotate_message({**event, 'status': 'BLOCKED',
                                  'message': error_type.public_message}, 'export')
        assert coded['message_code'] == code


def test_wire_rejects_local_codes_and_invalid_dynamic_values():
    event = {'job_id': 'synthetic-copy', 'type': 'progress', 'stage': 'details',
             'percent': 10, 'processed': 1, 'total': 2, 'verified': 1,
             'message': 'fallback', 'message_code': 'progress.details'}
    assert parse_event(json.dumps(event), event['job_id']) == event
    for invalid in ({'processed': True}, {'total': -1}, {'verified': 10**13},
                    {'message_code': 'controller.output_invalid'}, {'stage': 'mpn'}):
        assert parse_event(json.dumps({**event, **invalid}), event['job_id']) is None
    missing = dict(event)
    del missing['verified']
    assert parse_event(json.dumps(missing), event['job_id']) is None
    assert parse_event(json.dumps(event), event['job_id'], operation='faktur') is None


@pytest.mark.parametrize('operation, code', [
    ('export', 'progress.details'),
    ('faktur', 'progress.faktur'),
])
def test_renderer_rechecks_active_operation(operation, code):
    spec = MESSAGES[code]
    event = {'type': spec.kind, 'stage': spec.stage, 'processed': 1, 'total': 2,
             'verified': 1, 'message_code': code, 'message': 'Fixed fallback'}
    values = {field: event[field] for field in spec.fields}
    assert _event_display_message(event, operation) == copy_text(spec.key, **values)
    other = 'faktur' if operation == 'export' else 'export'
    for invalid in (other, None, 'unknown'):
        assert _event_display_message(event, invalid) == copy_text(UNKNOWN_KEY)


@pytest.mark.parametrize('operation', ['export', 'faktur'])
@pytest.mark.parametrize('cancelled', [False, True])
def test_controller_setup_messages_and_terminal_codes(tmp_path, monkeypatch, operation, cancelled):
    from spt_desktop import controller

    events = []
    ctl = controller.JobController(tmp_path, events.append)
    ctl.keep_jobs = 0
    monkeypatch.setattr(controller, 'reap_profiles', lambda root: None)

    def prepare(root, on_status, is_cancelled):
        on_status('Memasang Python portable 3.14.8 x64 di workspace…')
        if cancelled:
            ctl.stop()
            assert is_cancelled()
        raise RuntimeError('Synthetic setup failure')

    monkeypatch.setattr(controller, 'ensure_runtime', prepare)
    start = ctl.start if operation == 'export' else ctl.start_faktur
    job_id = start('0000000000000001', '2025')
    ctl._prepare_thread.join(timeout=5)
    assert not ctl._prepare_thread.is_alive()
    # Inspect the queued producer events before Stop precedence suppresses
    # setup progress and replaces a cancelled setup terminal.
    setup, terminal = ctl._queue.queue
    assert setup['job_id'] == terminal['job_id'] == job_id
    assert setup['message_code'] == 'setup.python'
    assert setup['message_version'] == '3.14.8'
    assert _event_display_message(setup, ctl.operation) == format_text(
        'worker.setup.python', version='3.14.8')
    assert terminal['message_code'] == (
        'controller.setup_cancelled' if cancelled else 'controller.setup_failed')
    assert not ctl.poll()
    assert events[-1]['status'] == ('CANCELLED' if cancelled else 'ERROR')
    assert events[-1]['message_code'] == (
        'controller.cancelled' if cancelled else 'controller.setup_failed')
    if not cancelled:
        assert events[0]['message_code'] == 'setup.python'


@pytest.mark.parametrize('operation', ['export', 'faktur'])
@pytest.mark.parametrize('scenario, expected_code, expected_status', [
    ('cancelled', 'controller.cancelled', 'CANCELLED'),
    ('unverified_exit', 'controller.unverified_exit', 'ERROR'),
    ('output_invalid', 'controller.output_invalid', 'ERROR'),
])
def test_controller_reannotates_terminal_at_finish(
        tmp_path, monkeypatch, operation, scenario, expected_code, expected_status):
    from types import SimpleNamespace
    from spt_desktop import controller

    events = []
    ctl = controller.JobController(tmp_path / 'workspace', events.append)
    ctl.keep_jobs = 0
    ctl.operation = operation
    ctl.active = True
    ctl.job_id = 'synthetic-finish'
    ctl._percent = 80
    ctl._faktur_scope = ('0000000000000001', 2025)
    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    monkeypatch.setattr(controller, 'downloads_folder', lambda: downloads)
    exit_code = 1 if scenario == 'unverified_exit' else 0
    ctl.process = SimpleNamespace(returncode=exit_code, poll=lambda: exit_code,
                                  stdin=None, stdout=None, stderr=None)
    code = 'terminal.complete' if operation == 'export' else 'terminal.faktur_complete'
    packet = {'job_id': ctl.job_id, 'type': 'terminal', 'stage': 'finished',
              'status': 'COMPLETE', 'percent': 100,
              'output': str(downloads / 'missing-result'),
              'message_code': code, 'message': MESSAGES[code].fallback}
    parsed = parse_event(json.dumps(packet), ctl.job_id, operation=operation)
    assert parsed == packet
    ctl._enqueue(parsed)
    if scenario == 'cancelled':
        # Stop must precede worker exit; an exited worker keeps its terminal result.
        from io import StringIO

        ctl.process.stdin = StringIO()
        ctl.process.poll = lambda: None
        ctl.stop()
        ctl.process.poll = lambda: exit_code
    assert not ctl.poll()
    assert len(events) == 1
    terminal = events[0]
    assert terminal['status'] == expected_status
    assert terminal['message_code'] == expected_code
    assert terminal['output'] is None and terminal['percent'] < 100
    assert _event_display_message(terminal, ctl.operation) == copy_text(
        MESSAGES[expected_code].key)
