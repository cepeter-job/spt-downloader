"""Exercise the owned KKP worker and private consent channel without an intranet."""
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from support_kkp_api import CASE_URL as _CASE, FakeApi, server_row
from spt_desktop import diagnostics, worker
from spt_desktop.controller import JobController, parse_event
from spt_desktop.interaction import Requests
from spt_desktop.kkp_plan import KkpRefused, preview_digest


@pytest.mark.parametrize(('mode', 'status', 'exit_code', 'writes'), [
    ('verified', 'COMPLETE', 0, 2),
    ('unifikasi_all', 'COMPLETE', 0, 16),
    ('uncertain', 'PARTIAL', 2, 1),
    ('rejected', 'PARTIAL', 2, 1),
    ('stopped', 'PARTIAL', 2, 1),
    ('declined', 'BLOCKED', 3, 0),
    ('login_blocked', 'BLOCKED', 3, 0),
    ('open_button_missing', 'BLOCKED', 3, 0),
    ('session_expired', 'BLOCKED', 3, 0),
    ('inventory_changed', 'BLOCKED', 3, 0),
])
def test_kkp_worker_uses_private_consent_and_finishes_with_a_verified_terminal(
        tmp_path, monkeypatch, mode, status, exit_code, writes):
    packet = {'input': {'url': _CASE, 'start': '2025-01', 'end': '2025-02', 'taxes': ['ppn']},
              'account': 'synthetic-account'}
    profile = tmp_path / 'synthetic-profile'
    engine = object()
    prepared_page = object()
    calls, events = [], []
    previews = []
    stopped = False
    api = FakeApi(create_mode={'uncertain': 'wrong_row', 'rejected': 'rejected'}.get(mode, 'ok'))
    expected_codes = ['WP_VAT_TOT01']
    if mode == 'unifikasi_all':
        from support_kkp_api import reference, reference_item
        from spt_desktop.kkp_api import REFERENCE_TYPES, parse_reference
        from spt_desktop.kkp_catalog import load_catalog

        packet['input']['taxes'] = ['unifikasi']
        worksheet = 'Kertas Kerja Pemotongan Pajak'
        objects = load_catalog(tmp_path)['unifikasi'][worksheet]
        assert len(objects) == 8
        data = reference()
        expected_codes = [f'WP_WH_SYNTH{i:02}' for i in range(len(objects))]
        data[2]['Details'] = [
            reference_item(code, obj, {'WorkingPaperTypeCode': 'WP_WH', 'TaxReturnTypes': ['ICT_WTR']})
            for obj, code in zip(objects, expected_codes, strict=True)
        ]
        api.read_reference = lambda: parse_reference(data, REFERENCE_TYPES)

    def check_cancel():
        if stopped:
            raise worker.CaptureCancelled('synthetic operator stop')

    def on_event(event):
        if event['type'] != 'kkp_required':
            return
        request = controller.read_request(event)
        request_id = event['request_id']
        if request['step'] == 'confirm':
            previews.append(request)
            assert [row['period'] for row in request['rows']] == [
                month for month in ('Januari 2025', 'Februari 2025') for _ in expected_codes
            ]
            assert not api.creates
            with pytest.raises(ValueError, match='Invalid KKP confirmation'):
                controller.respond('kkp', request_id, {'confirm': True, 'digest': 'stale'})
            reply = {'confirm': mode != 'declined', 'digest': preview_digest(request)}
        elif request['step'] == 'tax_objects':
            with pytest.raises(KkpRefused, match='selection'):
                controller.respond('kkp', request_id, {'options': ['Synthetic object', 'Missing']})
            if mode == 'unifikasi_all':
                assert len(request['options']) == 8
                with pytest.raises(KkpRefused, match='selection'):
                    controller.respond('kkp', request_id, {'options': [request['options'][0]] * 2})
                reply = {'options': request['options']}
            else:
                reply = {'options': request['options'][:1]}
        else:
            with pytest.raises(ValueError, match='Invalid KKP option'):
                controller.respond('kkp', request_id, {'option': 'Missing'})
            reply = {'option': request['options'][0]}
        assert controller.respond('kkp', request_id, reply)
        assert not controller.respond('kkp', request_id, reply)

    class WorkerInput:
        def write(self, line):
            self.command = json.loads(line)

        def flush(self):
            assert self.command['job_id'] == controller.job_id
            assert requests.respond(self.command['command'], self.command['request_id'])

    controller = JobController(tmp_path, on_event)
    controller.active = True
    controller.operation = 'kkp'
    controller.job_id = 'synthetic-kkp'
    controller.process = SimpleNamespace(poll=lambda: None, stdin=WorkerInput())
    folder = tmp_path / 'jobs' / controller.job_id

    def emit(event):
        events.append(event)
        if event['type'] == 'kkp_required':
            controller._enqueue(event)
            controller._drain()

    requests = Requests(folder, controller.job_id, emit, check_cancel)

    def temporary_profile(root, purpose):
        assert (root, purpose) == (tmp_path, 'login-run')
        return nullcontext(profile)

    def authenticate(playwright, login_profile, browser, headless, emit_login, check, *, account):
        assert (playwright, login_profile, browser, headless, account) == (
            engine, profile, 'chrome', False, packet['account'])
        check()
        emit_login('progress', 'Synthetic SSO progress')
        emit_login('login_required', 'Synthetic manual prompt')
        if mode == 'login_blocked':
            raise worker.AuthBlocked('synthetic failure')
        return SimpleNamespace(close=lambda: calls.append('closed')), prepared_page

    class Portal:
        def __init__(self, page, url, check):
            assert (page, url) == (prepared_page, _CASE)
            check()
            calls.append('portal')
            if mode == 'open_button_missing':
                raise KkpRefused(mode)

    def bind_api(portal, check, case_id, **_kwargs):
        assert isinstance(portal, Portal) and check is check_cancel
        assert case_id == 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
        return api

    def stop_after_first_create(fake):
        nonlocal stopped
        stopped = mode == 'stopped'

    def drift_before_first_write(fake):
        if mode == 'inventory_changed' and fake.calls.count('list') == 2:
            fake.server.append(server_row('03032025'))

    def expired_session():
        raise KkpRefused('api_token')

    api.on_create = stop_after_first_create
    api.on_list = drift_before_first_write
    if mode == 'session_expired':
        api.read_case = expired_session

    monkeypatch.setattr(worker, 'temporary_profile', temporary_profile)
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(engine))
    monkeypatch.setattr(worker, 'authenticate_owned', authenticate)
    monkeypatch.setattr(worker, 'WorkingPaperPage', Portal)
    monkeypatch.setattr(worker, 'KkpApi', bind_api)

    with diagnostics.session(tmp_path, 'worker') as log:
        assert worker.run_kkp(packet, tmp_path, controller.job_id, 'chrome', False,
                              emit, check_cancel, requests) == exit_code
        assert log.flush()
    rows = [json.loads(line) for path in (tmp_path / 'logs').glob('diag-*.jsonl')
            for line in path.read_text(encoding='utf-8').splitlines()]
    assert _CASE not in json.dumps(rows)
    assert packet['account'] not in json.dumps(rows)
    assert next(row for row in rows if row['event'] == 'operation.started')['headless'] is False
    reasons = {'uncertain': 'result', 'rejected': 'create_rejected', 'declined': 'consent',
               'open_button_missing': 'open_button_missing', 'session_expired': 'api_token',
               'inventory_changed': 'inventory_changed'}
    if mode in reasons:
        failure = next(row for row in rows if row['event'] == 'operation.failed')
        assert failure['error']['type'] == 'KkpRefused'
        assert failure['kkp_refusal_reason'] == reasons[mode]
        frames = {(f['file'], f['function']) for f in failure['error']['frames']}
        assert ('spt_desktop/worker.py', 'run_kkp') in frames
        if mode in {'uncertain', 'rejected', 'declined', 'inventory_changed'}:
            assert ('spt_desktop/kkp_api.py', 'run_api_batch') in frames
        if mode in {'uncertain', 'rejected'}:
            assert {('spt_desktop/kkp_api.py', 'execute_api_batch'),
                    ('spt_desktop/kkp_api.py', 'create_and_verify')} <= frames
    assert len(api.creates) == writes
    assert [payload['BaseData']['TaxObjectType'] for payload in api.creates] == (
        expected_codes * 2 if mode == 'unifikasi_all' else expected_codes * writes
    )
    assert calls.count('closed') == (0 if mode == 'login_blocked' else 1)
    assert not folder.exists()
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == status
    assert bool(previews) is (mode not in {'login_blocked', 'open_button_missing', 'session_expired'})
    expected_message = {
        'stopped': 'dihentikan setelah Kertas Kerja diproses',
        'open_button_missing': 'Buat Kertas Kerja',
        'inventory_changed': 'Pembuatan Kertas Kerja belum dimulai',
        'session_expired': 'Sesi Coretax berakhir',
    }.get(mode)
    if expected_message is not None:
        assert expected_message in terminal['message']
    if mode == 'stopped':
        coded = worker.annotate_message(terminal, 'kkp')
        assert coded['message_code'] == 'kkp.stop_partial'
    assert terminal['processed'] == {'verified': 2, 'unifikasi_all': 16, 'stopped': 1}.get(mode, 0)
    assert terminal.get('kkp_create_row') == (writes or None)
    assert terminal.get('kkp_create_rejected', False) is (mode == 'rejected')
    assert parse_event(json.dumps(terminal), controller.job_id, operation='kkp') == terminal
    assert terminal.get('output') is None
    assert _CASE not in json.dumps(events)
    assert packet['account'] not in json.dumps(events)


def test_kkp_controller_preserves_create_marker_after_stop_without_worker_terminal(tmp_path):
    received = []
    controller = JobController(tmp_path, received.append)
    controller.active = True
    controller.operation = 'kkp'
    controller.job_id = 'stopping-job'
    controller.stop()
    progress = {'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp',
                'percent': 25, 'processed': 1, 'total': 3, 'kkp_create_row': 2}
    assert parse_event(json.dumps({**progress, 'kkp_create_row': True}), controller.job_id, 'kkp') is None
    assert parse_event(json.dumps(progress), controller.job_id, 'export') is None
    controller._enqueue(parse_event(json.dumps(progress), controller.job_id, 'kkp'))
    controller._finish(1)
    terminal, = received
    assert terminal['status'] == 'CANCELLED'
    assert terminal['kkp_create_row'] == 2 and not controller.active


def _kkp_confirm_packet(rows=2):
    return {'step': 'confirm', 'tin_suffix': '0000', 'process': 'Pemeriksaan',
            'plan_digest': 'a' * 64, 'rows': [
                {'tax': 'PPN', 'period': f'Januari 202{5 + index}', 'worksheet': f'Synthetic {index}',
                 'tax_object': 'One', 'period_code': f'202{501 + index}', 'currency': 'IDR',
                 'exists': False}
                for index in range(rows)
            ]}


def _kkp_delete_packet(rows=2):
    return {'step': 'delete', 'tin_suffix': '0000', 'rows': [
        {'tax': 'PPN', 'period': f'Januari 202{5 + index}', 'worksheet': f'Synthetic {index}',
         'tax_object': 'One', 'owner_suffix': f'{index + 1}' * 8}
        for index in range(rows)
    ]}


def _drive_kkp_consent(tmp_path, controller, kind, packet, request_id='b' * 32):
    from spt_desktop.interaction import _write_message
    from spt_desktop.kkp_plan import preview_digest
    folder = tmp_path / 'jobs' / controller.job_id
    folder.mkdir(parents=True, exist_ok=True)
    _write_message(folder, controller.job_id, request_id, packet)
    controller._pending_request = (controller.job_id, kind, request_id)
    reply = {'confirm': True, 'digest': preview_digest(packet)}
    if packet['step'] == 'delete':
        reply['delete_indices'] = list(range(len(packet['rows'])))
    assert controller.respond(kind, request_id, reply) is True


def _kkp_controller(tmp_path, received, job_id='consent-stop-job'):
    controller = JobController(tmp_path, received.append)
    controller.active = True
    controller.operation = 'kkp'
    controller.job_id = job_id
    stdin = SimpleNamespace(write=lambda text: None, flush=lambda: None, close=lambda: None)
    controller.process = SimpleNamespace(poll=lambda: None, returncode=None, stdin=stdin,
                                         stdout=None, stderr=None)
    return controller


def _kkp_progress(controller, **fields):
    event = {'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp',
             'percent': 30, 'message': 'Memverifikasi Kertas Kerja di Coretax…', **fields}
    parsed = parse_event(json.dumps(event), controller.job_id, 'kkp')
    assert parsed == event
    controller._enqueue(parsed)


def test_kkp_controller_preserves_verified_terminal_when_stop_arrives_late(tmp_path):
    received = []
    controller = JobController(tmp_path, received.append)
    controller.active = True
    controller.operation = 'kkp'
    controller.job_id = 'late-stop-job'
    stdin = SimpleNamespace(write=lambda text: None, flush=lambda: None, close=lambda: None)
    controller.process = SimpleNamespace(poll=lambda: None, returncode=None, stdin=stdin,
                                         stdout=None, stderr=None)
    controller._enqueue({'job_id': controller.job_id, 'type': 'terminal', 'status': 'PARTIAL',
                         'percent': 40, 'processed': 1, 'total': 2,
                         'message': 'Hasil penghapusan belum terverifikasi. Periksa daftar Kertas Kerja di Coretax.',
                         'kkp_create_row': 1})
    controller.stop()
    controller._finish(2)
    terminal, = received
    assert terminal['status'] == 'PARTIAL'
    assert terminal['processed'] == 1 and terminal['total'] == 2
    assert terminal['kkp_create_row'] == 1


@pytest.mark.parametrize(('kind', 'packet'), [
    ('kkp', _kkp_confirm_packet()), ('kkp', _kkp_delete_packet())])
def test_kkp_controller_reports_uncertain_after_consent_before_first_progress(
        tmp_path, kind, packet):
    received = []
    controller = _kkp_controller(tmp_path, received)
    _drive_kkp_consent(tmp_path, controller, kind, packet)
    assert controller._kkp_write_consent is True
    controller.stop()
    controller._finish(4)
    terminal, = received
    assert terminal['status'] == 'PARTIAL'
    assert terminal['message_code'] == 'kkp.controller.partial'
    assert 'setelah persetujuan' in terminal['message']
    from spt_desktop.event_display import event_display_message as _event_display_message
    from spt_desktop.ui_copy import copy_text
    assert _event_display_message(terminal, 'kkp') == copy_text('worker.kkp.partial_after_consent')
    assert 'processed' not in terminal and 'total' not in terminal
    assert 'kkp_create_row' not in terminal
    assert 'kkp_create_rejected' not in terminal


def test_kkp_controller_reports_uncertain_after_one_verified_creation(tmp_path):
    received = []
    controller = _kkp_controller(tmp_path, received)
    _drive_kkp_consent(tmp_path, controller, 'kkp', _kkp_confirm_packet())
    # Actual worker order: creating(index) then verified(index, total).
    _kkp_progress(controller, processed=0, total=2, kkp_create_row=1)
    _kkp_progress(controller, processed=1, total=2)
    controller.stop()
    controller._finish(4)
    terminal, = received
    assert terminal['status'] == 'PARTIAL'
    assert terminal['processed'] == 1 and terminal['total'] == 2
    assert terminal['kkp_create_row'] == 1
    assert 'kkp_create_rejected' not in terminal


@pytest.mark.parametrize('verified', [None, 1])
def test_kkp_controller_reports_uncertain_after_verified_deletion(tmp_path, verified):
    received = []
    controller = _kkp_controller(tmp_path, received)
    _drive_kkp_consent(tmp_path, controller, 'kkp', _kkp_delete_packet())
    if verified is not None:
        # Deletion emits progress counts and never a create marker.
        _kkp_progress(controller, processed=verified, total=2)
    controller.stop()
    controller._finish(4)
    terminal, = received
    assert terminal['status'] == 'PARTIAL'
    assert 'setelah persetujuan' in terminal['message']
    assert terminal.get('processed') == verified
    assert terminal.get('total') == (2 if verified is not None else None)
    assert 'kkp_create_row' not in terminal


@pytest.mark.parametrize(('status', 'exit_code', 'percent'), [
    ('COMPLETE', 2, 100), ('PARTIAL', 0, 68)])
def test_kkp_controller_confirmed_terminal_with_mismatched_exit(
        tmp_path, status, exit_code, percent):
    received = []
    controller = _kkp_controller(tmp_path, received, 'mismatch-job')
    _drive_kkp_consent(tmp_path, controller, 'kkp', _kkp_confirm_packet())
    _kkp_progress(controller, processed=1, total=2)
    event = {'job_id': controller.job_id, 'type': 'terminal', 'stage': 'kkp',
             'status': status, 'percent': percent, 'processed': 2, 'total': 2,
             'message': 'Synthetic terminal'}
    assert parse_event(json.dumps(event), controller.job_id, 'kkp') == event
    controller._enqueue(event)
    controller._finish(exit_code)
    terminal = received[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['processed'] == 2 and terminal['total'] == 2


def test_kkp_controller_keeps_matching_complete_after_consent(tmp_path):
    received = []
    controller = _kkp_controller(tmp_path, received, 'complete-job')
    _drive_kkp_consent(tmp_path, controller, 'kkp', _kkp_confirm_packet())
    _kkp_progress(controller, processed=1, total=2)
    event = {'job_id': controller.job_id, 'type': 'terminal', 'stage': 'kkp',
             'status': 'COMPLETE', 'percent': 100, 'processed': 2, 'total': 2,
             'message': 'Semua baris batch Kertas Kerja terverifikasi di Coretax.'}
    assert parse_event(json.dumps(event), controller.job_id, 'kkp') == event
    controller._enqueue(event)
    controller._finish(0)
    terminal = received[-1]
    assert terminal['status'] == 'COMPLETE'
    assert terminal['processed'] == 2 and terminal['total'] == 2


def test_kkp_controller_pre_consent_stop_stays_cancelled(tmp_path):
    received = []
    controller = _kkp_controller(tmp_path, received, 'pre-consent-job')
    controller.stop()
    controller._finish(4)
    terminal, = received
    assert terminal['status'] == 'CANCELLED'
    assert 'setelah persetujuan' not in terminal['message']


def test_kkp_unknown_refusal_reason_never_enters_diagnostics(tmp_path, monkeypatch):
    private = 'SYNTHETIC_PRIVATE_REFUSAL'

    def refuse(_payload):
        raise KkpRefused(private)

    monkeypatch.setattr(worker, 'parse_input', refuse)
    events = []
    folder = tmp_path / 'jobs' / 'synthetic'
    folder.mkdir(parents=True)
    requests = Requests(folder, 'synthetic', events.append, lambda: None)
    with diagnostics.session(tmp_path, 'worker') as log:
        assert worker.run_kkp({'input': {}, 'account': ''}, tmp_path, 'synthetic',
                              'chrome', False, events.append, lambda: None, requests) == 3
        assert log.flush()
    assert not folder.exists()
    assert events[-1]['type'] == 'terminal' and events[-1]['status'] == 'BLOCKED'
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    assert private not in data and private not in json.dumps(events)
    failure = next(row for line in data.splitlines() if (row := json.loads(line))['event'] == 'operation.failed')
    assert failure['error']['type'] == 'KkpRefused'
    assert 'kkp_refusal_reason' not in failure


@pytest.mark.parametrize(('reason', 'status', 'code'), [
    (None, 'CANCELLED', 'delete_declined'),
    ('delete_case_closed', 'BLOCKED', 'delete_case_closed'),
    ('delete_ews_approved', 'BLOCKED', 'delete_ews_approved'),
    ('delete_context_missing', 'BLOCKED', 'delete_context_missing'),
    ('delete_unacknowledged', 'PARTIAL', 'delete_unacknowledged'),
])
def test_kkp_worker_reports_the_specific_delete_terminal(tmp_path, monkeypatch, reason, status, code):
    events = []
    page = object()
    browser = SimpleNamespace(close=lambda: None)
    api = SimpleNamespace(dispatch_attempted=reason == 'delete_unacknowledged')
    folder = tmp_path / 'job'
    folder.mkdir()
    packet = {'step': 'delete', 'rows': [{}]}
    reply = {'confirm': False, 'delete_indices': [0], 'digest': preview_digest(packet)}
    requests = SimpleNamespace(folder=folder, request=lambda *_: reply)

    def bind_portal(opened, url, _check, *, deletion=False):
        assert opened is page and url == _CASE and deletion

    def delete(_api, ask, _check, *, on_verified):
        assert _api is api
        if reason:
            raise KkpRefused(reason)
        assert ask(packet) == reply
        return 0

    monkeypatch.setattr(worker, 'temporary_profile', lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, 'playwright_factory', nullcontext)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *_, **__: (browser, page))
    monkeypatch.setattr(worker, 'WorkingPaperPage', bind_portal)
    monkeypatch.setattr(worker, 'KkpApi', lambda *args, **kwargs: api)
    monkeypatch.setattr(worker, 'run_api_deletion', delete)
    job = {'input': {'url': _CASE, 'delete_existing': True}, 'account': ''}
    exit_code = worker.run_kkp(job, tmp_path, 'synthetic', 'msedge', False, events.append, lambda: None, requests)
    assert exit_code == {'CANCELLED': 4, 'BLOCKED': 3, 'PARTIAL': 2}[status]
    terminal = worker.annotate_message(events[-1], 'kkp')
    assert terminal['status'] == status and terminal['message_code'] == f'kkp.{code}'
    assert terminal['processed'] == 0 and not folder.exists()


@pytest.mark.parametrize('disk_error', [False, True])
def test_kkp_catalog_refresh_saves_only_dropdowns_without_consent_or_writes(tmp_path, monkeypatch, disk_error):
    from spt_desktop.kkp_catalog import load_catalog

    calls, events = [], []
    bundled = load_catalog(tmp_path)
    selected = {'unifikasi': {'Kertas Kerja Pemotongan Pajak': ['Pajak Penghasilan Pasal 26',
                                                                'Pajak Penghasilan Pasal 23']}}
    folder = tmp_path / 'jobs' / 'synthetic'
    folder.mkdir(parents=True)
    requests = SimpleNamespace(folder=folder,
                               request=lambda *_: pytest.fail('Catalog refresh requested consent'))
    browser = SimpleNamespace(close=lambda: calls.append('closed'))
    page = object()
    api = FakeApi()

    class CatalogOnlyPortal:
        def __init__(self, opened, url, _check):
            assert opened is page and url == _CASE

    def bind_api(_portal, _check, _case_id, **_kwargs):
        assert not (tmp_path / 'kkp-catalog.json').exists()
        return api

    monkeypatch.setattr(worker, 'temporary_profile', lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, 'playwright_factory', nullcontext)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *_, **_opts: (browser, page))
    monkeypatch.setattr(worker, 'WorkingPaperPage', CatalogOnlyPortal)
    monkeypatch.setattr(worker, 'KkpApi', bind_api)
    monkeypatch.setattr(worker, 'run_api_batch', lambda *_: pytest.fail('Catalog refresh started a batch'))
    if disk_error:
        def fail_save(_root, _entries):
            raise OSError('Synthetic catalog write failure')

        monkeypatch.setattr(worker, 'save_catalog', fail_save)
    packet = {'input': {'url': _CASE, 'start': '2025-01', 'end': '2025-02',
                        'taxes': ['unifikasi'], 'catalog_refresh': True}, 'account': 'synthetic'}

    assert worker.run_kkp(packet, tmp_path, 'synthetic', 'msedge', False, events.append,
                          lambda: None, requests) == (3 if disk_error else 0)
    assert load_catalog(tmp_path) == (bundled if disk_error else {**bundled, **selected})
    assert api.calls == ['reference'] and not api.creates and not api.dispatch_attempted
    assert calls == ['closed'] and not folder.exists()
    assert events[-1]['status'] == ('BLOCKED' if disk_error else 'COMPLETE')
    assert (events[-1]['percent'] == 100) is not disk_error


@pytest.mark.parametrize('partial', [False, True])
def test_delete_worker_reports_verified_prefix_of_confirmed_selection(tmp_path, monkeypatch, partial):
    events = []
    folder = tmp_path / 'job'
    folder.mkdir()
    packet = {'step': 'delete', 'rows': [{}, {}, {}]}
    reply = {'confirm': True, 'delete_indices': [0, 2], 'digest': preview_digest(packet)}
    requests = SimpleNamespace(folder=folder, request=lambda *_: reply)
    api = SimpleNamespace(dispatch_attempted=True)
    browser = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'temporary_profile', lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, 'playwright_factory', nullcontext)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *_, **__: (browser, object()))
    monkeypatch.setattr(worker, 'WorkingPaperPage', lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, 'KkpApi', lambda *args, **kwargs: api)

    def delete(_api, ask, _check, *, on_verified):
        assert ask(packet) == reply
        on_verified(1, 2)
        if partial:
            raise KkpRefused('delete_rejected')
        on_verified(2, 2)
        return 2

    monkeypatch.setattr(worker, 'run_api_deletion', delete)
    job = {'input': {'url': _CASE, 'delete_existing': True}, 'account': ''}
    code = worker.run_kkp(job, tmp_path, 'synthetic', 'msedge', False, events.append, lambda: None, requests)
    assert code == (2 if partial else 0)
    terminal = worker.annotate_message(events[-1], 'kkp')
    assert terminal['processed'] == (1 if partial else 2)
    assert terminal['total'] == 2
    assert terminal['status'] == ('PARTIAL' if partial else 'COMPLETE')
    assert not folder.exists()


def test_kkp_worker_emits_one_annotated_stall_warning(tmp_path, monkeypatch):
    from spt_desktop.event_messages import message_presentation, valid_message_code

    events = []
    folder = tmp_path / 'job'
    folder.mkdir()
    packet = {'step': 'delete', 'rows': [{}]}
    reply = {'confirm': True, 'delete_indices': [0], 'digest': preview_digest(packet)}
    requests = SimpleNamespace(folder=folder, request=lambda *_: reply)
    api = SimpleNamespace(dispatch_attempted=False)
    captured = {}

    def bind_api(*args, **kwargs):
        captured['on_stall'] = kwargs['on_stall']
        return api

    browser = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(worker, 'temporary_profile', lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, 'playwright_factory', nullcontext)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *_, **__: (browser, object()))
    monkeypatch.setattr(worker, 'WorkingPaperPage', lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, 'KkpApi', bind_api)

    def delete(_api, ask, check, *, on_verified):
        notify = captured['on_stall']
        notify()
        notify()
        on_verified(1, 1)
        return 1

    monkeypatch.setattr(worker, 'run_api_deletion', delete)
    job = {'input': {'url': _CASE, 'delete_existing': True}, 'account': ''}

    code = worker.run_kkp(job, tmp_path, 'synthetic', 'msedge', False,
                         events.append, lambda: None, requests)

    assert code == 0
    raw_warnings = [e for e in events
                    if e.get('type') == 'progress' and 'lambat' in e.get('message', '')]
    assert len(raw_warnings) == 1
    raw = raw_warnings[0]
    assert set(raw) == {'job_id', 'type', 'stage', 'percent', 'message'}
    assert raw['stage'] == 'kkp' and raw['percent'] == 5

    coded = worker.annotate_message(raw, 'kkp')
    assert coded['message_code'] == 'kkp.stall_warning'
    assert message_presentation(coded, 'kkp') == ('worker.kkp.stall_warning', {})
    assert valid_message_code(coded, 'kkp') is True
    assert valid_message_code({**coded, 'message_code': 'kkp.stall_warning'}, 'export') is False
    assert events[-1]['type'] == 'terminal' and events[-1]['status'] == 'COMPLETE'


@pytest.mark.parametrize('scenario', ['empty', 'existing', 'bad_receipt', 'wrong_receipt_type'])
def test_kkp_inventory_worker_delivers_read_only_captions(tmp_path, monkeypatch, scenario):
    from support_kkp_api import FakeApi, case_payload, server_row

    events, packets, calls = [], [], []
    folder = tmp_path / 'job'
    folder.mkdir()
    rows = [] if scenario == 'empty' else [server_row('01012025')]
    api = FakeApi(rows=rows, case={**case_payload(), 'Closed': True})
    browser = SimpleNamespace(close=lambda: calls.append('closed'))

    def request(kind, packet, _percent):
        assert kind == 'kkp' and packet['step'] == 'inventory'
        assert calls == ['closed']
        packets.append(packet)
        return {'received': 1 if scenario == 'wrong_receipt_type' else True,
                'digest': 'wrong' if scenario == 'bad_receipt' else preview_digest(packet)}

    monkeypatch.setattr(worker, 'temporary_profile', lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, 'playwright_factory', nullcontext)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *_, **__: (browser, object()))
    monkeypatch.setattr(worker, 'WorkingPaperPage', lambda *args, **kwargs: None)
    monkeypatch.setattr(worker, 'KkpApi', lambda *args, **kwargs: api)
    monkeypatch.setattr(worker, 'run_api_batch', lambda *a, **k: pytest.fail('Inventory started create'))
    monkeypatch.setattr(worker, 'run_api_deletion', lambda *a, **k: pytest.fail('Inventory started delete'))
    requests = SimpleNamespace(folder=folder, request=request)
    job = {'input': {'url': _CASE, 'list_existing': True}, 'account': ''}
    success = scenario in ('empty', 'existing')
    assert worker.run_kkp(job, tmp_path, 'synthetic', 'msedge', True, events.append,
                          lambda: None, requests) == (0 if success else 3)
    assert len(packets) == 1 and len(packets[0]['rows']) == len(rows)
    assert api.calls == (['case', 'list', 'reference'] if rows else ['case', 'list'])
    assert not api.creates and not api.contexts and not api.dispatch_attempted
    terminal = worker.annotate_message(events[-1], 'kkp')
    assert terminal['status'] == ('COMPLETE' if success else 'BLOCKED')
    assert terminal['message_code'] == ('kkp.list_complete' if success else 'kkp.list_blocked')
    assert terminal['processed'] == (len(rows) if success else 0)
    assert not folder.exists()
