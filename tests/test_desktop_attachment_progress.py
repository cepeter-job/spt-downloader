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
    with pytest.raises(ValueError):
        progress.attachment('L3-B', 1, 5, mode=['direct_api'])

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

    # Stopping state blocks later progress and clears the current attachment.
    stopping_state = mark_stopping(state)
    assert stopping_state.attachment is None
    assert reduce_export(stopping_state, event, controller_active=True) == stopping_state

    # Missing counts do not clear prior attachment progress.
    missing = make_event(attachment='L3-B')
    assert reduce_export(state, missing, controller_active=True).attachment == state.attachment


def test_l3b_producer_reports_bounded_progress_and_narrows_callback_errors():
    from coretax_json_capture import DetailJsonCapture

    seen = []
    stub = object.__new__(DetailJsonCapture)
    stub.on_attachment_progress = lambda label, done, total, verified, *, mode: seen.append(
        (label, done, total, verified, mode))
    DetailJsonCapture._report_l3b_progress(stub, 2, 5)
    assert seen == [('L3-B', 2, 5, None, 'direct_api')]
    DetailJsonCapture.report_attachment_fallback(stub)
    assert seen[-1] == ('L3-B', 0, None, None, 'fallback')
    DetailJsonCapture.report_attachment_dom_progress(stub, 2)
    assert seen[-1] == ('L3-B', 2, None, None, 'dom')

    def reject(*args, **kwargs):
        raise ValueError('terminal')

    stub.on_attachment_progress = reject
    DetailJsonCapture._report_l3b_progress(stub, 2, 5)

    def broken(*args, **kwargs):
        raise KeyError('programming error')

    stub.on_attachment_progress = broken
    with pytest.raises(KeyError):
        DetailJsonCapture._report_l3b_progress(stub, 2, 5)


def test_reviewed_grid_producer_uses_independent_labels_and_single_fallback():
    from coretax_json_capture import DetailJsonCapture

    seen = []
    stub = object.__new__(DetailJsonCapture)
    stub.l3b_api_first = True
    stub.on_attachment_progress = lambda *args, **kwargs: seen.append((args, kwargs))

    DetailJsonCapture.report_reviewed_grid_progress(stub, 'L4', 1, 3)
    DetailJsonCapture.report_reviewed_grid_progress(stub, 'L11-A', 2, 5)
    assert seen == [
        (('L4', 1, 3, None), {'mode': 'direct_api'}),
        (('L11-A', 2, 5, None), {'mode': 'direct_api'}),
    ]

    DetailJsonCapture.report_reviewed_grid_fallback(stub)
    DetailJsonCapture.report_reviewed_grid_fallback(stub)
    assert len(seen) == 3
    assert seen[2] == (('L11-A', 0, None, None), {'mode': 'fallback'})
    assert not getattr(stub, '_l3b_api_progress_reported', False)

    stub.l3b_api_first = False
    DetailJsonCapture.report_reviewed_grid_progress(stub, 'L10-A', 3, 3)
    assert len(seen) == 3


def test_masa_producer_reports_family_pages_and_single_fallback_reset():
    from coretax_json_capture import DetailJsonCapture

    seen = []
    stub = object.__new__(DetailJsonCapture)
    stub.masa_api_first = True
    stub.on_attachment_progress = lambda *args, **kwargs: seen.append((args, kwargs))

    DetailJsonCapture.report_masa_grid_progress(stub, 'ppn', 1, 3)
    DetailJsonCapture.report_masa_grid_progress(stub, 'pph21', 2, 5)
    assert seen == [
        (('PPN', 1, 3, None), {'mode': 'direct_api'}),
        (('PPh Pasal 21/26', 2, 5, None), {'mode': 'direct_api'}),
    ]

    DetailJsonCapture.report_masa_attachment_fallback(stub)
    DetailJsonCapture.report_masa_attachment_fallback(stub)
    assert len(seen) == 3
    assert seen[2] == (('PPh Pasal 21/26', 0, None, None), {'mode': 'fallback'})

    stub.masa_api_first = False
    DetailJsonCapture.report_masa_grid_progress(stub, 'ppn', 3, 3)
    assert len(seen) == 3


def test_corporate_grid_progress_annotates_reduces_and_rejects_mismatch():
    from spt_desktop.event_messages import annotate_message, message_presentation
    from spt_desktop.ui_copy import format_text

    emitted = []
    progress = Progress('job-a', emitted.append)
    progress.attachment('L4', 1, 3, mode='direct_api')
    progress.attachment('L10-A', 0, None, mode='fallback')

    coded = [annotate_message(event, 'export') for event in emitted]
    assert [event['message_code'] for event in coded] == [
        'progress.corporate_grid', 'progress.corporate_grid_unknown_total',
    ]
    for event in coded:
        assert parse_event(json.dumps(event) + '\n', 'job-a') == event

    state = begin_export('job-a', NPWP, '2025')
    state = reduce_export(state, coded[0], controller_active=True)
    assert (state.attachment.label, state.attachment.done, state.attachment.total,
            state.attachment.mode) == ('L4', 1, 3, 'direct_api')
    state = reduce_export(state, coded[1], controller_active=True)
    assert (state.attachment.label, state.attachment.done, state.attachment.total,
            state.attachment.mode) == ('L10-A', 0, None, 'fallback')

    key, values = message_presentation(coded[0], 'export')
    assert format_text(key, **values) == 'Lampiran L4: 1/3.'
    key, values = message_presentation(coded[1], 'export')
    assert format_text(key, **values) == 'Lampiran L10-A: 0 halaman; total belum diketahui.'
    assert format_text('view.metric.lampiran.progress', label='L4', done=1,
                       total='/3', mode='') == 'Lampiran L4: 1/3 halaman'

    cross_code = {**coded[0], 'message_code': 'progress.attachment'}
    assert parse_event(json.dumps(cross_code) + '\n', 'job-a') is None
    assert parse_event(json.dumps(make_event(attachment='L9', attachment_done=1)) + '\n',
                       'job-a') is None


def test_masa_grid_progress_annotates_reduces_and_uses_reviewed_copy():
    from spt_desktop.event_messages import annotate_message, message_presentation
    from spt_desktop.ui_copy import format_text

    emitted = []
    progress = Progress('job-a', emitted.append)
    progress.attachment('PPN', 1, 3, mode='direct_api')
    progress.attachment('PPh Pasal 21/26', 0, None, mode='fallback')

    coded = [annotate_message(event, 'export') for event in emitted]
    assert [event['message_code'] for event in coded] == [
        'progress.masa_grid', 'progress.masa_grid_unknown_total',
    ]
    for event in coded:
        assert parse_event(json.dumps(event) + '\n', 'job-a') == event

    bad_label = make_event(attachment='Masa PPN', attachment_done=1)
    assert parse_event(json.dumps(bad_label) + '\n', 'job-a') is None
    bad_total = make_event(attachment='PPN', attachment_done=2, attachment_total=1)
    assert parse_event(json.dumps(bad_total) + '\n', 'job-a') is None
    cross_code = {**coded[0], 'message_code': 'progress.attachment'}
    assert parse_event(json.dumps(cross_code) + '\n', 'job-a') is None

    state = begin_export('job-a', NPWP, '2025')
    state = reduce_export(state, coded[0], controller_active=True)
    assert (state.attachment.label, state.attachment.done, state.attachment.total,
            state.attachment.mode) == ('PPN', 1, 3, 'direct_api')

    state = reduce_export(state, coded[1], controller_active=True)
    assert (state.attachment.label, state.attachment.done, state.attachment.total,
            state.attachment.mode) == ('PPh Pasal 21/26', 0, None, 'fallback')

    key, values = message_presentation(coded[0], 'export')
    assert format_text(key, **values) == 'Grid Masa PPN: 1/3.'
    key, values = message_presentation(coded[1], 'export')
    assert format_text(key, **values) == (
        'Grid Masa PPh Pasal 21/26: 0 halaman; total belum diketahui.')


def test_attachment_progress_routes_through_message_annotation_to_ui_copy():
    from spt_desktop.event_messages import annotate_message, message_presentation
    from spt_desktop.ui_copy import copy_text

    emitted = []
    progress = Progress('job-a', emitted.append)
    progress.attachment('L3-B', 1, 3, 1, mode='direct_api')
    progress.attachment('L3-B', 2, None, None, mode='fallback')
    coded = [annotate_message(event, 'export') for event in emitted]
    assert [event['message_code'] for event in coded] == [
        'progress.attachment', 'progress.attachment_unknown_total',
    ]
    for event in coded:
        assert parse_event(json.dumps(event) + '\n', 'job-a') == event
    key, values = message_presentation(coded[0], 'export')
    assert copy_text(key, **values) == 'Lampiran L3-B: 1/3.'
    key, values = message_presentation(coded[1], 'export')
    assert copy_text(key, **values) == 'Lampiran L3-B: 2 halaman; total belum diketahui.'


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


def test_reduce_export_fallback_reset_replaces_stale_direct_progress():
    state = begin_export('job-a', NPWP, '2025')
    direct = make_event(attachment='L3-B', attachment_done=3, attachment_total=3,
                        attachment_mode='direct_api')
    state = reduce_export(state, direct, controller_active=True)
    fallback = make_event(attachment='L3-B', attachment_done=0, attachment_mode='fallback')
    state = reduce_export(state, fallback, controller_active=True)
    assert state.attachment is not None
    assert (state.attachment.done, state.attachment.total, state.attachment.mode) == (0, None, 'fallback')


def test_reduce_export_preserves_spt_details_and_clears_attachment_at_boundaries():
    state = begin_export('job-a', NPWP, '2025')
    state = reduce_export(state, make_event(processed=0, total=2, verified=0),
                          controller_active=True)
    assert state.details is not None and state.details.total == 2

    attachment = make_event(attachment='L3-B', attachment_done=1, attachment_total=5,
                            attachment_verified=1, attachment_mode='direct_api')
    state = reduce_export(state, attachment, controller_active=True)
    assert state.details is not None and state.details.total == 2
    assert state.details.processed == 0
    assert state.attachment is not None and state.attachment.done == 1

    # Ordinary details progress keeps the last verified grid visible until
    # the next attachment event or a non-details/terminal boundary.
    ordinary = reduce_export(state, make_event(processed=1, total=2, verified=1),
                             controller_active=True)
    assert ordinary.attachment is not None and ordinary.attachment.done == 1
    assert ordinary.details is not None and ordinary.details.processed == 1

    # Non-details stages clear stale attachment state.
    for stage in ('mpn', 'export', 'publish'):
        cleared = reduce_export(state, make_event(stage=stage), controller_active=True)
        assert cleared.attachment is None, stage

    terminal = reduce_export(state, make_event(type='terminal', status='PARTIAL', percent=90),
                             controller_active=False)
    assert terminal.attachment is None


def test_parse_event_rejects_arbitrary_labels_orphans_and_wrong_envelope():
    bad_events = [
        make_event(attachment='Secret Taxpayer Name', attachment_done=1),
        make_event(attachment_done=1),
        make_event(attachment='L3-B', attachment_done=1, processed=1),
        make_event(attachment='L3-B', attachment_done=1, total=2),
    ]
    for event in bad_events:
        assert parse_event(json.dumps(event) + '\n', 'job-a') is None, event

    valid = make_event(attachment='L3-B', attachment_done=1)
    assert parse_event(json.dumps(valid) + '\n', 'job-a', operation='faktur') is None
    assert parse_event(json.dumps({**valid, 'stage': 'mpn'}) + '\n', 'job-a') is None
    assert parse_event(json.dumps({**valid, 'type': 'terminal'}) + '\n', 'job-a') is None