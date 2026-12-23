"""Bounded attachment-progress presentation and protocol tests."""
import json

import pytest

from spt_desktop.controller import parse_event
from spt_desktop.events import Progress
from spt_desktop.ui_state import begin_export, reduce_export, mark_stopping

NPWP = '0000000000000001'
REQUEST = 'a' * 32


def make_event(**values):
    return {'job_id': 'job-a', 'type': 'progress', 'stage': 'details', 'percent': 40, **values}


def test_progress_attachment_rejects_invalid_counts_and_never_certifies_complete():
    events = []
    progress = Progress('job-a', events.append)
    progress.attachment('L3-B', 1, 5, 1, mode='direct_api')
    assert events[-1]['attachment'] == 'L3-B'
    assert events[-1]['attachment_done'] == 1
    assert events[-1]['attachment_total'] == 5
    assert events[-1]['attachment_verified'] == 1
    assert events[-1]['percent'] < 100

    with pytest.raises(ValueError):
        progress.attachment('L3-B', 2, 1)
    with pytest.raises(ValueError):
        progress.attachment('L3-B', 1, 5, 2)
    with pytest.raises(ValueError):
        progress.attachment('L3-B', 1, 5, mode='unknown')

    progress.finished(False, None, status='PARTIAL')
    with pytest.raises(RuntimeError):
        progress.attachment('L3-B', 2, 5)


def test_parse_event_accepts_and_rejects_attachment_fields():
    valid = make_event(attachment='L3-B', attachment_done=1, attachment_total=5,
                       attachment_verified=1, attachment_mode='direct_api')
    assert parse_event(json.dumps(valid) + '\n', 'job-a') is not None

    invalid_total = make_event(attachment='L3-B', attachment_done=2, attachment_total=1)
    assert parse_event(json.dumps(invalid_total) + '\n', 'job-a') is None

    invalid_verified = make_event(attachment='L3-B', attachment_done=1, attachment_total=5,
                                 attachment_verified=2)
    assert parse_event(json.dumps(invalid_verified) + '\n', 'job-a') is None

    missing_done = make_event(attachment='L3-B', attachment_total=5)
    assert parse_event(json.dumps(missing_done) + '\n', 'job-a') is None

    bad_mode = make_event(attachment='L3-B', attachment_done=1, attachment_mode='network')
    assert parse_event(json.dumps(bad_mode) + '\n', 'job-a') is None

    unknown_key = make_event(attachment='L3-B', attachment_done=1, attachment_extra=2)
    assert parse_event(json.dumps(unknown_key) + '\n', 'job-a') is None


def test_reduce_export_attachment_progress_is_bounded_and_non_authoritative():
    state = begin_export('job-a', NPWP, '2025')
    event = make_event(attachment='L3-B', attachment_done=1, attachment_total=5,
                       attachment_verified=1, attachment_mode='direct_api')
    state = reduce_export(state, event, controller_active=True)
    assert state.attachment is not None
    assert state.attachment.label == 'L3-B'
    assert state.attachment.done == 1
    assert state.attachment.total == 5
    assert state.attachment.verified == 1
    assert state.attachment.mode == 'direct_api'
    assert state.terminal_status is None

    # Foreign job IDs do not replace state.
    foreign = make_event(job_id='other', attachment='L3-B', attachment_done=2,
                         attachment_total=5)
    assert reduce_export(state, foreign, controller_active=True) == state

    # Inconsistent counts are ignored.
    inconsistent = make_event(attachment='L3-B', attachment_done=2, attachment_total=1)
    assert reduce_export(state, inconsistent, controller_active=True) == state

    # Terminal state blocks later progress.
    complete = make_event(type='terminal', status='COMPLETE', percent=100, output='SYNTHETIC_OUTPUT')
    terminal_state = reduce_export(state, complete, controller_active=False)
    assert reduce_export(terminal_state, event, controller_active=True) == terminal_state

    # Stopping state blocks later progress.
    stopping_state = mark_stopping(state)
    assert reduce_export(stopping_state, event, controller_active=True) == stopping_state

    # Missing counts do not clear prior attachment progress.
    missing = make_event(attachment='L3-B')
    assert reduce_export(state, missing, controller_active=True).attachment == state.attachment


@pytest.mark.parametrize('values', [
    {'attachment': '', 'attachment_done': 1},
    {'attachment': 'x' * 65, 'attachment_done': 1},
    {'attachment': 'L3-B', 'attachment_done': -1},
    {'attachment': 'L3-B', 'attachment_done': True},
    {'attachment': 'L3-B', 'attachment_done': 1, 'attachment_verified': -1},
    {'attachment': 'L3-B', 'attachment_done': 1, 'attachment_verified': '1'},
    {'attachment': 'L3-B', 'attachment_done': 1, 'attachment_mode': 'network'},
])
def test_reduce_export_ignores_invalid_attachment_progress(values):
    state = begin_export('job-a', NPWP, '2025')
    assert reduce_export(state, make_event(**values), controller_active=True) == state