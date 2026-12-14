"""Exercise the owned KKP worker and private consent channel without an intranet."""
from collections import Counter
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from spt_desktop import diagnostics, worker
from spt_desktop.controller import JobController
from spt_desktop.interaction import Requests
from spt_desktop.kkp_plan import GridRow, KkpRefused, KkpRow, preview_digest


_CASE = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
         'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')


@pytest.mark.parametrize(('mode', 'status', 'exit_code', 'writes'), [
    ('verified', 'COMPLETE', 0, 2),
    ('uncertain', 'PARTIAL', 2, 1),
    ('stopped', 'CANCELLED', 4, 1),
    ('declined', 'BLOCKED', 3, 0),
    ('login_blocked', 'BLOCKED', 3, 0),
    ('open_button_missing', 'BLOCKED', 3, 0),
    ('route_changed', 'BLOCKED', 3, 0),
    ('inventory_changed', 'BLOCKED', 3, 0),
    ('replacement_option_failed', 'BLOCKED', 3, 0),
])
def test_kkp_worker_uses_private_consent_and_finishes_with_a_verified_terminal(
        tmp_path, monkeypatch, mode, status, exit_code, writes):
    packet = {'input': {'url': _CASE, 'start': '2025-01', 'end': '2025-02', 'taxes': ['ppn']},
              'account': 'synthetic-account'}
    profile = tmp_path / 'synthetic-profile'
    engine = object()
    prepared_page = SimpleNamespace(bring_to_front=lambda: None)
    verification_page = object()
    calls, events, attempts = [], [], []
    previews, verifier_attempts = [], []
    inventory = Counter()
    stopped = False

    def check_cancel():
        if stopped:
            raise worker.CaptureCancelled('synthetic operator stop')

    def on_event(event):
        if event['type'] != 'kkp_required':
            return
        request = controller.read_request(event)
        request_id = event['request_id']
        if request['step'] == 'confirm':
            assert verifier_attempts
            previews.append(request)
            assert [row['period'] for row in request['rows']] == ['Januari 2025', 'Februari 2025']
            assert attempts == []
            with pytest.raises(ValueError, match='Invalid KKP confirmation'):
                controller.respond('kkp', request_id, {'confirm': True, 'digest': 'stale'})
            reply = {'confirm': mode != 'declined', 'digest': preview_digest(request)}
        elif request['step'] == 'tax_objects':
            with pytest.raises(KkpRefused, match='selection'):
                controller.respond('kkp', request_id, {'options': ['Synthetic object', 'Missing']})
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
        return SimpleNamespace(new_page=lambda: verification_page,
                               close=lambda: calls.append('closed')), prepared_page

    class Portal:
        frame_url = 'synthetic-frame'
        identity = ['Synthetic taxpayer', '0000000000000000']

        def __init__(self, page, url, check, *, expected_frame=None):
            assert url == _CASE
            check()
            self.page = page
            self.dispatch_attempted = False
            if page is prepared_page:
                assert expected_frame is None
            else:
                assert page is verification_page and expected_frame == self.frame_url
            calls.append(page)
            if mode == 'open_button_missing':
                raise KkpRefused(mode)

        @classmethod
        def open_verifier(cls, page, url, check, *, expected_frame):
            assert not previews and not attempts
            verifier_attempts.append(page)
            if mode == 'route_changed':
                raise KkpRefused(mode)
            return cls(page, url, check, expected_frame=expected_frame)

        def open_verifier_tab(self):
            assert not previews and not attempts
            return verification_page

        def snapshot(self):
            if self.page is verification_page and (
                    (mode == 'inventory_changed' and calls.count(verification_page) >= 2)
                    or (mode == 'replacement_option_failed' and calls.count(verification_page) == 2)):
                return Counter({GridRow('other', ()): 1})
            return inventory.copy()

        def snapshot_with_reload(self, recovery):
            # The pre-preview primary reads may reload once; this stub never needs to.
            assert recovery == 'primary_reload' and self.page is prepared_page
            return self.snapshot()

        def verifier_snapshot(self):
            return self.snapshot()

        def prepare(self, job, choose):
            assert not verifier_attempts
            worksheet = choose('worksheet', 'SPT Masa PPN', ['Synthetic worksheet', 'Other worksheet'])
            tax_object, = choose('tax_objects', 'SPT Masa PPN', ['Synthetic object', 'Other object'])
            return [KkpRow('SPT Masa PPN', period, worksheet, tax_object) for _, period in job.periods()]

        def stage_preview(self, row):
            if mode == 'replacement_option_failed' and previews:
                raise KkpRefused('dropdown_option_click_failed')
            assert verifier_attempts and not attempts
            self.staged = row

        def execution_snapshot(self, read_latest):
            return read_latest() if self.staged is not None else self.snapshot()

        def refresh_preview_inventory(self):
            assert mode in {'inventory_changed', 'replacement_option_failed'} and not attempts
            self.staged = None
            return self.snapshot()

        def create(self, row, baseline, read_latest):
            nonlocal stopped
            assert read_latest() == baseline
            self.staged = None
            self.dispatch_attempted = True
            attempts.append(row)
            obj = 'Unmatched' if mode == 'uncertain' else row.tax_object
            inventory[GridRow(str(len(attempts)), ('', 'Pemeriksaan', *row.key[:-1], obj))] += 1
            assert read_latest() == inventory
            stopped = mode == 'stopped'
            return inventory.copy()

        def record_verified_dispatch(self):
            pass

    monkeypatch.setattr(worker, 'temporary_profile', temporary_profile)
    monkeypatch.setattr(worker, 'playwright_factory', lambda: nullcontext(engine))
    monkeypatch.setattr(worker, 'authenticate_owned', authenticate)
    monkeypatch.setattr(worker, 'WorkingPaperPage', Portal)

    with diagnostics.session(tmp_path, 'worker') as log:
        assert worker.run_kkp(packet, tmp_path, controller.job_id, 'chrome', False,
                              emit, check_cancel, requests) == exit_code
        assert log.flush()
    rows = [json.loads(line) for path in (tmp_path / 'logs').glob('diag-*.jsonl')
            for line in path.read_text(encoding='utf-8').splitlines()]
    assert _CASE not in json.dumps(rows)
    assert packet['account'] not in json.dumps(rows)
    assert next(row for row in rows if row['event'] == 'operation.started')['headless'] is False
    if mode in {'uncertain', 'declined'}:
        failure = next(row for row in rows if row['event'] == 'operation.failed')
        assert failure['error']['type'] == 'KkpRefused'
        assert failure['kkp_refusal_reason'] == ('result' if mode == 'uncertain' else 'consent')
        frames = {(f['file'], f['function']) for f in failure['error']['frames']}
        assert {('spt_desktop/worker.py', 'run_kkp'),
                ('spt_desktop/kkp_browser.py', 'run_confirmed_batch'),
                ('spt_desktop/kkp_plan.py', 'execute_batch')} <= frames
        if mode == 'uncertain':
            assert ('spt_desktop/kkp_plan.py', 'verify_created') in frames
    assert len(attempts) == writes
    assert calls.count('closed') == (0 if mode == 'login_blocked' else 1)
    assert not folder.exists()
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == status
    if mode in {'open_button_missing', 'route_changed', 'inventory_changed'}:
        failure = next(row for row in rows if row['event'] == 'operation.failed')
        assert failure['kkp_refusal_reason'] == mode
        assert bool(previews) is (mode == 'inventory_changed')
    assert len(verifier_attempts) == (0 if mode in {'login_blocked', 'open_button_missing'} else 1)
    if mode == 'open_button_missing':
        assert 'Buat Kertas Kerja' in terminal['message']
    if mode in {'route_changed', 'inventory_changed', 'replacement_option_failed'}:
        assert 'Pembuatan Kertas Kerja belum dimulai' in terminal['message']
    if mode == 'replacement_option_failed':
        assert next(row for row in rows if row['event'] == 'operation.failed')[
            'kkp_refusal_reason'] == 'dropdown_option_click_failed'
    assert terminal['processed'] == {'verified': 2, 'stopped': 1}.get(mode, 0)
    assert terminal.get('output') is None
    assert _CASE not in json.dumps(events)
    assert packet['account'] not in json.dumps(events)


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


@pytest.mark.parametrize('disk_error', [False, True])
def test_kkp_catalog_refresh_saves_only_dropdowns_without_consent_or_writes(tmp_path, monkeypatch, disk_error):
    from spt_desktop.kkp_catalog import load_catalog

    calls, events = [], []
    bundled = load_catalog(tmp_path)
    selected = {'unifikasi': {'Worksheet': ['Object']}}
    folder = tmp_path / 'jobs' / 'synthetic'
    folder.mkdir(parents=True)
    requests = SimpleNamespace(folder=folder,
                               request=lambda *_: pytest.fail('Catalog refresh requested consent'))
    browser = SimpleNamespace(
        close=lambda: calls.append('closed'),
        new_page=lambda: pytest.fail('Catalog refresh started batch verification'),
    )
    page = object()

    class CatalogOnlyPortal:
        def __init__(self, opened, url, _check):
            assert opened is page and url == _CASE

        def read_catalog(self, job):
            assert job.catalog_refresh and job.taxes == ('unifikasi',)
            assert not (tmp_path / 'kkp-catalog.json').exists()
            calls.append('read')
            return selected

    monkeypatch.setattr(worker, 'temporary_profile', lambda *_: nullcontext(tmp_path))
    monkeypatch.setattr(worker, 'playwright_factory', nullcontext)
    monkeypatch.setattr(worker, 'authenticate_owned', lambda *_, **_opts: (browser, page))
    monkeypatch.setattr(worker, 'WorkingPaperPage', CatalogOnlyPortal)
    monkeypatch.setattr(worker, 'run_confirmed_batch', lambda *_: pytest.fail('Catalog refresh started a batch'))
    if disk_error:
        def fail_save(_root, _entries):
            raise OSError('Synthetic catalog write failure')

        monkeypatch.setattr(worker, 'save_catalog', fail_save)
    packet = {'input': {'url': _CASE, 'start': '2025-01', 'end': '2025-02',
                        'taxes': ['unifikasi'], 'catalog_refresh': True}, 'account': 'synthetic'}

    assert worker.run_kkp(packet, tmp_path, 'synthetic', 'msedge', False, events.append,
                          lambda: None, requests) == (3 if disk_error else 0)
    assert load_catalog(tmp_path) == (bundled if disk_error else {**bundled, **selected})
    assert calls == ['read', 'closed'] and not folder.exists()
    assert events[-1]['status'] == ('BLOCKED' if disk_error else 'COMPLETE')
    assert (events[-1]['percent'] == 100) is not disk_error
