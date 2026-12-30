"""Progress/stop tests use only synthetic data and no intranet access."""
import importlib
import importlib.util
import json
from pathlib import Path
import pytest
import coretax_browser as capture


def events():
    assert importlib.util.find_spec('spt_desktop.events'), 'Desktop progress is not implemented'
    return importlib.import_module('spt_desktop.events')


def test_progress_is_count_based_monotone_and_only_complete_can_reach_100():
    messages = []
    progress = events().Progress('fixture-job', messages.append)
    progress.authenticated()
    progress.inventory(1, 2, 50)
    progress.details(1, 4, 1)
    progress.details(4, 4, 3)
    progress.exported()
    progress.publishing()
    progress.finished(False, Path('fixture-output'))
    values = [m['percent'] for m in messages]
    assert values == sorted(values)
    assert messages[-1]['status'] == 'PARTIAL'
    assert max(values) < 100
    assert messages[2]['processed'] == 1 and messages[2]['total'] == 4
    assert all(m['job_id'] == 'fixture-job' for m in messages)


def test_zero_inventory_and_verified_complete_publish_finish_at_100():
    messages = []
    p = events().Progress('fixture-job', messages.append)
    p.authenticated()
    p.inventory(0, 0, 0)
    p.details(0, 0, 0)
    p.exported()
    p.publishing()
    assert all(m['percent'] < 100 for m in messages)
    p.finished(True, Path('fixture-output'))
    assert messages[-1]['percent'] == 100
    assert messages[-1]['status'] == 'COMPLETE'


@pytest.mark.parametrize('name,args', [
    ('capture_table', (None, None, 1, 2)),
    ('capture_detail', (None,)),
    ('collect_inventory', (None, '0000000000000001', 2025, 'period', 'fixture-not-created')),
    ('collect_details', (None, {'records': []}, 'fixture-not-created')),
])
def test_cancel_before_capture_never_touches_browser_or_writes_checkpoint(name,args):
    assert hasattr(capture, 'CaptureCancelled'), 'Cooperative cancellation is missing'
    def cancel():
        raise capture.CaptureCancelled('synthetic stop')
    with pytest.raises(capture.CaptureCancelled):
        getattr(capture, name)(*args, check_cancel=cancel)


def test_worker_counts_verified_details_once_and_keeps_partial_below_100(monkeypatch, tmp_path):
    """Biaya progress harus linear, termasuk detail lengkap dari checkpoint."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    from spt_desktop import worker
    from support_runs import synthetic_submitted_sources
    from support_selected_capture import synthetic_mpn
    synthetic_mpn(worker, monkeypatch, {})

    reads = 0

    class Record(dict):
        def get(self, key, default=None):
            nonlocal reads
            if key == 'capture_complete':
                reads += 1
            return super().get(key, default)

    # Nilai True dapat berasal dari capture baru maupun checkpoint tervalidasi.
    outcomes = [True, False, True, True, False] * 40
    run = {'records': [Record(record_id=f'synthetic-{ordinal}',meta={},capture_complete=value)
                       for ordinal,value in enumerate(outcomes)],
           'npwp':'0000000000000001','year':2025,'year_basis':'period',
           'taxpayer_name':'SYNTHETIC WP','complete':False,
           'sources':synthetic_submitted_sources()}
    emitted = []
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))
    def inventory(page,npwp,year,basis,folder,**kwargs):
        (folder/'inventory.json').write_text(json.dumps(run),encoding='utf-8')
        return run

    monkeypatch.setattr(worker, 'collect_inventory', inventory)

    def deliver_details(page, data, folder, on_progress, check_cancel):
        for ordinal in range(1, len(data['records']) + 1):
            check_cancel()
            on_progress(data, ordinal)
        return data

    monkeypatch.setattr(worker, 'collect_details', deliver_details)
    def save_output(data, folder):
        assert data['desktop_output_policy'] == worker.DESKTOP_OUTPUT_POLICY

    monkeypatch.setattr(worker.coretax, 'save_output', save_output)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(worker, 'publish_workbooks', lambda *args, **kwargs: tmp_path / 'hasil-sintetis')
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    requests=SimpleNamespace(request=lambda kind,payload,percent:{
        'selected_ids':[record['record_id'] for record in payload['records']]})
    result = worker.run_job('0000000000000001', 2025, tmp_path, 'fixture-progress',
                            'msedge', True, emitted.append, lambda: False,requests=requests)

    details = [event for event in emitted if event['stage'] == 'details']
    assert (details[0]['processed'], details[0]['total'], details[0]['verified']) == (0, len(outcomes), 0)
    expected = 0
    for ordinal, (event, complete) in enumerate(zip(details[1:], outcomes), 1):
        expected += complete
        assert (event['processed'], event['total'], event['verified']) == (ordinal, len(outcomes), expected)
    assert len(details) == len(outcomes) + 1
    assert result == 2 and emitted[-1]['status'] == 'PARTIAL'
    assert max(event['percent'] for event in emitted) < 100
    assert reads <= 2 * len(outcomes), 'Progress memindai ulang seluruh prefix pada tiap detail'


def test_capture_stop_during_handle_disposal_cannot_return_complete(monkeypatch):
    stopped = False

    def dispose():
        nonlocal stopped
        stopped = True

    def fake_capture(*args, resources, **kwargs):
        resources.callback(dispose)
        return {'complete': True}

    def check_cancel():
        if stopped:
            raise capture.CaptureCancelled('synthetic disposal stop')

    monkeypatch.setattr(capture, '_capture_table', fake_capture)
    with pytest.raises(capture.CaptureCancelled, match='synthetic disposal stop'):
        capture.capture_table(None, None, 1, 2, check_cancel=check_cancel)


def test_worker_stop_receipt_is_logged_once_before_cooperative_check(monkeypatch, tmp_path):
    import threading
    from spt_desktop import worker, diagnostics as d
    from test_diagnostics import records

    ready = threading.Event()
    received = threading.Event()
    listener_done = threading.Event()
    original_record = d.record

    def record(event, **fields):
        result = original_record(event, **fields)
        if event == 'worker.stop_received':
            received.set()
        return result

    class Commands:
        def __init__(self):
            self.lines = iter([
                {'job_id': 'synthetic-stop', 'command': 'start'},
                {'job_id': 'foreign', 'command': 'stop'},
                {'job_id': 'synthetic-stop', 'command': 'stop'},
                {'job_id': 'synthetic-stop', 'command': 'stop'},
            ])
            self.first = True

        def readline(self, *_):
            if self.first:
                self.first = False
            else:
                assert ready.wait(5)
            item = next(self.lines, None)
            if item is None:
                listener_done.set()
                return ''
            return json.dumps(item) + '\n'

    def fake_run(*args, **kwargs):
        ready.set()
        assert received.wait(5)
        assert args[7]()
        assert listener_done.wait(5)
        return 4

    monkeypatch.setenv('SPT_LOG_LEVEL', 'INFO')
    monkeypatch.setattr(worker.sys, 'stdin', Commands())
    monkeypatch.setattr(d, 'record', record)
    monkeypatch.setattr(worker, 'run_job', fake_run)
    assert worker.main(['--root', str(tmp_path), '--job-id', 'synthetic-stop',
                        '--npwp', '0000000000000001', '--year', '2025']) == 4
    events = [row for row in records(tmp_path) if row['event'] == 'worker.stop_received']
    assert len(events) == 1
    assert 'foreign' not in json.dumps(events)



def test_export_stop_observed_before_browser_and_checkpoint(monkeypatch, tmp_path):
    from spt_desktop import worker, diagnostics as d
    from test_diagnostics import records

    def no_browser():
        pytest.fail('A cancelled job must not open a browser')

    monkeypatch.setattr(worker, 'playwright_factory', no_browser)
    emitted = []
    with d.session(tmp_path, 'worker', job_id='synthetic-stop') as log:
        assert worker.run_job('0000000000000001', 2025, tmp_path, 'synthetic-stop',
                              'msedge', True, emitted.append, lambda: True) == 4
        assert log.flush()
    events = records(tmp_path)
    assert sum(row['event'] == 'worker.stop_observed' for row in events) == 1
    assert not (tmp_path / 'jobs').exists()
    assert emitted[-1]['status'] == 'CANCELLED'


def test_session_language_mismatch_blocks_job_before_selection_or_export(monkeypatch, tmp_path):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from spt_desktop import worker

    emitted, closed = [], []
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: closed.append(True))
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))

    def inventory(*args, **kwargs):
        raise capture.CoretaxLanguageMismatch()

    monkeypatch.setattr(worker, 'collect_inventory', inventory)
    assert worker.run_job('0000000000000001', 2025, tmp_path, 'fixture-language',
                          'msedge', True, emitted.append, lambda: False) == 3
    assert closed == [True]
    assert emitted[-1]['status'] == 'BLOCKED'
    assert emitted[-1]['message'] == capture.CoretaxLanguageMismatch.public_message
    assert emitted[-1]['message_code'] == 'coretax_language_mismatch'
    assert emitted[-1]['percent'] < 100
    assert not (tmp_path / 'jobs' / 'fixture-language' / 'run.json').exists()


@pytest.mark.parametrize('pilot,expected', [('1', True), (None, False)])
def test_worker_l3b_attachment_progress_requires_explicit_pilot(monkeypatch, tmp_path, pilot, expected):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from spt_desktop import worker
    from support_runs import synthetic_submitted_sources
    from support_selected_capture import synthetic_mpn
    synthetic_mpn(worker, monkeypatch, {})
    monkeypatch.delenv('SPT_L3B_ATTACHMENT_PILOT', raising=False)
    if pilot is not None:
        monkeypatch.setenv('SPT_L3B_ATTACHMENT_PILOT', pilot)
    run = {'records': [{'record_id': 'synthetic-1', 'meta': {}, 'capture_complete': True}],
           'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
           'taxpayer_name': 'SYNTHETIC WP', 'complete': False,
           'sources': synthetic_submitted_sources()}
    emitted, captured = [], {}
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))
    monkeypatch.setattr(worker, 'recent_direct_inventory', lambda *args: None)
    monkeypatch.setattr(worker, 'recent_catalog_facts', lambda *args: None)

    def inventory(page, npwp, year, basis, folder, **kwargs):
        assert kwargs.get('direct_pagination_auto') is True
        assert 'direct_concurrency' not in kwargs
        assert 'cached_catalog_facts' in kwargs
        (folder / 'inventory.json').write_text(json.dumps(run), encoding='utf-8')
        return run

    monkeypatch.setattr(worker, 'collect_inventory', inventory)

    def details(page, data, folder, on_progress, check_cancel, **kwargs):
        captured.update(kwargs)
        if kwargs.get('l3b_api_first'):
            kwargs['on_attachment_progress']('L3-B', 1, 3, None, mode='direct_api')
        return data

    monkeypatch.setattr(worker, 'collect_details', details)
    monkeypatch.setattr(worker.coretax, 'save_output', lambda data, folder: None)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(worker, 'publish_workbooks', lambda *args, **kwargs: tmp_path / 'hasil-sintetis')
    monkeypatch.setattr(worker, 'existing_outputs', lambda *args: None)
    requests = SimpleNamespace(request=lambda kind, payload, percent: {'selected_ids': ['synthetic-1']})
    worker.run_job('0000000000000001', 2025, tmp_path, 'fixture-l3b', 'msedge', True,
                   emitted.append, lambda: False, requests=requests, detail_source='json-first')

    assert captured.get('l3b_api_first') is expected
    assert captured.get('masa_api_first') == 'all'
    attachment_events = [e for e in emitted if 'attachment' in e]
    if not expected:
        assert attachment_events == []
        return
    assert len(attachment_events) == 1
    event = attachment_events[0]
    assert (event['stage'], event['attachment'], event['attachment_done'],
            event['attachment_total'], event['attachment_mode']) == ('details', 'L3-B', 1, 3, 'direct_api')
    assert event['percent'] < 100
    # Late producer progress after terminal cannot emit another event.
    captured['on_attachment_progress']('L3-B', 2, 3, None, mode='direct_api')
    assert [e for e in emitted if 'attachment' in e] == [event]


def test_session_expiry_blocks_job_with_relogin_message_not_user_stop(monkeypatch, tmp_path):
    """SessionExpiring is a blocked/relogin outcome (exit 3), never user Stop (exit 4)."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    from spt_desktop import worker

    emitted, closed = [], []
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(object()))
    context = SimpleNamespace(close=lambda: closed.append(True))
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *args: (context, object()))

    def inventory(*args, **kwargs):
        raise capture.SessionExpiring()

    monkeypatch.setattr(worker, 'collect_inventory', inventory)
    assert worker.run_job('0000000000000001', 2025, tmp_path, 'fixture-expiry',
                          'msedge', True, emitted.append, lambda: False) == 3
    assert closed == [True]
    assert emitted[-1]['status'] == 'BLOCKED'
    assert emitted[-1]['message'] == capture.SessionExpiring.public_message
    assert emitted[-1]['message_code'] == 'session_expiring'
    assert not (tmp_path / 'jobs' / 'fixture-expiry' / 'run.json').exists()
