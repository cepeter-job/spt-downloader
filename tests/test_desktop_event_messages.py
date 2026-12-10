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
