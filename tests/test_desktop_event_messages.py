"""Exercise every reviewed event message, without browser or taxpayer data."""
import json
from pathlib import Path

import pytest

from spt_desktop.event_messages import MESSAGES, MESSAGE_KEYS, UNKNOWN_KEY, annotate_message
from spt_desktop.ui_copy import COPY, copy_text, format_text
from spt_desktop.ui_text_schema import DISPLAY_PARAMETERS
from spt_desktop.app import _event_display_message
from spt_desktop.controller import parse_event
from scripts.compile_ui_copy import validate_referenced_ui_keys


@pytest.mark.parametrize('code', sorted(MESSAGES))
def test_event_message_catalog_contract(code, monkeypatch):
    spec = MESSAGES[code]
    operation = 'export' if spec.operation == '*' else spec.operation
    values = {field: '3.14.8' if field == 'version' else 2 for field in spec.fields}
    event = {'job_id': 'synthetic-copy', 'type': spec.kind, 'percent': 5,
             'message': spec.fallback.format(**values)}
    if spec.stage not in (None, '*'):
        event['stage'] = spec.stage
    if spec.status is not None:
        event.update(status=spec.status, output='synthetic-output' if spec.output == 'present' else None)
        if spec.status == 'COMPLETE':
            event['percent'] = 100
    if spec.kind in ('selection_required', 'overwrite_required'):
        event['request_id'] = 'a' * 32
    event.update({key: value for key, value in values.items() if key != 'version'})
    coded = annotate_message(event, operation, local=spec.local)
    assert coded['message_code'] == code
    assert coded['message'] == event['message']
    if not spec.local:
        assert parse_event(json.dumps(coded), event['job_id'], operation=operation) == coded
    assert _event_display_message(coded) == (
        format_text(spec.key, **values) if spec.key in DISPLAY_PARAMETERS else copy_text(spec.key, **values))
    from spt_desktop import ui_copy
    revised = dict(COPY)
    revised[spec.key] = 'SYNTHETIC REVISED' + ''.join(' {' + field + '}' for field in spec.fields)
    monkeypatch.setattr(ui_copy, 'COPY', revised)
    assert _event_display_message(coded) == revised[spec.key].format(**values)


def test_unmapped_message_does_not_display_raw_worker_prose():
    event = {'job_id': 'synthetic-copy', 'type': 'terminal', 'stage': 'finished',
             'status': 'ERROR', 'percent': 5, 'output': None, 'message': 'UNKNOWN_PRIVATE_MARKER'}
    coded = annotate_message(event, 'export')
    assert parse_event(json.dumps(coded), event['job_id']) == coded
    assert _event_display_message(coded) == copy_text(UNKNOWN_KEY)
    assert 'UNKNOWN_PRIVATE_MARKER' not in _event_display_message(coded)
    assert parse_event(json.dumps({**coded, 'message_code': 'worker.fake'}), event['job_id']) is None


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
    progress.mpn_scope()
    progress.mpn(3, 4, 8)
    progress.exported()
    progress.publishing()
    progress.finished(True, 'synthetic-output')
    assert [annotate_message(event, 'export')['message_code'] for event in emitted] == [
        'progress.authenticated', 'progress.inventory', 'progress.details',
        'progress.mpn_scope', 'progress.mpn', 'progress.exported',
        'progress.publishing', 'terminal.complete',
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
