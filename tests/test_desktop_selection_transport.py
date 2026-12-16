"""Private on-disk answers and public signals remain bound to one owned job."""
import io
import json
from types import SimpleNamespace

import pytest

from spt_desktop.controller import JobController
from spt_desktop.interaction import Requests, read_message


def test_controller_reads_only_its_request_and_never_sends_return_ids_on_stdin(tmp_path):
    assert hasattr(JobController, 'read_request') and hasattr(JobController, 'respond'), 'GUI consent transport is missing'
    events = []
    controller = JobController(tmp_path, events.append)
    controller.job_id = 'synthetic-job'
    controller.active = True
    controller.operation = 'export'
    controller.process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
    folder = tmp_path / 'jobs' / 'synthetic-job'
    requests = None

    def emit(event):
        controller._enqueue(event)
        controller._drain()
        assert events[-1]['request_id'] == event['request_id']
        payload = controller.read_request(event)
        assert payload == {'records': [{'record_id': 'synthetic-return', 'meta': {}}]}
        assert not controller.respond('selection', 'b' * 32, {'selected_ids': ['synthetic-return']})
        assert controller.respond('selection', event['request_id'], {'selected_ids': ['synthetic-return']})
        signal = json.loads(controller.process.stdin.getvalue())
        assert signal == {'job_id': 'synthetic-job', 'command': 'selection', 'request_id': event['request_id']}
        assert 'synthetic-return' not in controller.process.stdin.getvalue()
        assert requests.respond(signal['command'], signal['request_id'])
        assert not controller.respond('selection', event['request_id'], {'selected_ids': ['synthetic-return']})

    requests = Requests(folder, 'synthetic-job', emit, lambda: None)
    assert requests.request('selection', {'records': [{'record_id': 'synthetic-return', 'meta': {}}]}, 20) == {
        'selected_ids': ['synthetic-return']}


def test_controller_stop_and_foreign_job_cannot_authorize_a_pending_answer(tmp_path):
    assert hasattr(JobController, 'read_request') and hasattr(JobController, 'respond'), 'GUI consent transport is missing'
    controller = JobController(tmp_path, lambda event: None)
    controller.job_id = 'synthetic-job'
    controller.active = True
    controller.operation = 'export'
    controller.process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
    folder = tmp_path / 'jobs' / 'synthetic-job'
    requests = None

    def emit(event):
        controller._enqueue(event)
        controller._drain()
        with pytest.raises(ValueError):
            controller.read_request({**event, 'job_id': 'other-job'})
        controller.stop()
        assert not controller.respond('overwrite', event['request_id'], {'overwrite': True})
        assert json.loads(controller.process.stdin.getvalue()) == {'command': 'stop', 'job_id': 'synthetic-job'}
        with pytest.raises(FileNotFoundError):
            read_message(folder, 'synthetic-job', event['request_id'], reply=True)
        raise RuntimeError('synthetic test ends a blocked request without waiting')

    requests = Requests(folder, 'synthetic-job', emit, lambda: None)
    with pytest.raises(RuntimeError, match='synthetic test ends'):
        requests.request('overwrite', {'files': ['resume.xlsx']}, 99)


@pytest.mark.parametrize('confirmed', [True, False])
@pytest.mark.parametrize('indices', [[0], [0, 1]])
def test_kkp_delete_consent_counts_confirmed_rows(tmp_path, monkeypatch, confirmed, indices):
    from spt_desktop import controller as module
    from spt_desktop.kkp_plan import preview_digest

    ctl = JobController(tmp_path, lambda event: None)
    ctl.job_id = 'synthetic-job'
    ctl.active = True
    ctl.operation = 'kkp'
    ctl.process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
    packet = {'step': 'delete', 'rows': [{}, {}]}
    recorded = []
    monkeypatch.setattr(module.diagnostics, 'record', lambda event, **fields: recorded.append((event, fields)))
    monkeypatch.setattr(ctl, '_request_active', lambda *args: True)
    monkeypatch.setattr(ctl, 'read_request', lambda event: packet)
    monkeypatch.setattr(module, 'write_reply', lambda *args: None)
    assert ctl.respond('kkp', 'a' * 32, {
        'delete_indices': indices, 'digest': preview_digest(packet), 'confirm': confirmed})
    event, fields = recorded[-1]
    assert event == 'consent.replied'
    assert fields['count'] == len(indices) * int(confirmed)
    assert fields['accepted'] is confirmed


@pytest.mark.parametrize('confirmed', [True, False])
def test_kkp_generate_consent_counts_confirmed_plan_rows(tmp_path, monkeypatch, confirmed):
    from spt_desktop import controller as module
    from spt_desktop.kkp_plan import preview_digest

    ctl = JobController(tmp_path, lambda event: None)
    ctl.job_id = 'synthetic-job'
    ctl.active = True
    ctl.operation = 'kkp'
    ctl.process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
    packet = {'step': 'confirm', 'rows': [{'exists': True}, {'exists': False}]}
    recorded = []
    monkeypatch.setattr(module.diagnostics, 'record', lambda event, **fields: recorded.append((event, fields)))
    monkeypatch.setattr(ctl, '_request_active', lambda *args: True)
    monkeypatch.setattr(ctl, 'read_request', lambda event: packet)
    monkeypatch.setattr(module, 'write_reply', lambda *args: None)
    assert ctl.respond('kkp', 'a' * 32, {'digest': preview_digest(packet), 'confirm': confirmed})
    event, fields = recorded[-1]
    assert event == 'consent.replied'
    assert fields['count'] == 2 * int(confirmed)
    assert fields['accepted'] is confirmed


@pytest.mark.parametrize(('listing', 'step', 'accepted'), [
    (True, 'inventory', True), (False, 'inventory', False), (True, 'delete', False),
])
def test_kkp_inventory_receipt_is_bound_to_job_mode(tmp_path, listing, step, accepted):
    from spt_desktop.kkp_plan import preview_digest

    controller = JobController(tmp_path, lambda _event: None)
    controller.job_id = 'synthetic-job'
    controller.active = True
    controller.operation = 'kkp'
    controller._kkp_inventory_only = listing
    controller.process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
    packet = {'step': step, 'rows': []}
    requests = None

    def emit(event):
        controller._enqueue(event)
        controller._drain()
        if not accepted:
            with pytest.raises(ValueError, match='active operation'):
                controller.read_request(event)
            raise RuntimeError('Rejected wrong job mode')
        assert controller.read_request(event) == packet
        with pytest.raises(ValueError):
            controller.respond('kkp', event['request_id'], {'received': 1, 'digest': preview_digest(packet)})
        assert controller.respond('kkp', event['request_id'], {'received': True, 'digest': preview_digest(packet)})
        signal = json.loads(controller.process.stdin.getvalue())
        assert requests.respond(signal['command'], signal['request_id'])
        assert not controller.respond('kkp', event['request_id'], {'received': True, 'digest': preview_digest(packet)})

    requests = Requests(tmp_path / 'jobs' / controller.job_id, controller.job_id, emit, lambda: None)
    if accepted:
        assert requests.request('kkp', packet, 5) == {'received': True, 'digest': preview_digest(packet)}
    else:
        with pytest.raises(RuntimeError, match='Rejected wrong job mode'):
            requests.request('kkp', packet, 5)
