"""Synthetic invoice worker lifecycle and desktop publication protocol."""

from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from coretax_exporter import export_workbook
from spt_desktop import controller, worker
from spt_desktop.output import FakturDestinationUnavailable, publish_faktur


NPWP = '0000000000000001'
SCOPE = {'npwp': NPWP, 'year': 2025, 'year_basis': 'period', 'taxpayer_name': 'SYNTHETIC'}
TAXPAYER_FOLDER = f'{NPWP} - SYNTHETIC'
JOB = 'a' * 32
AUDIT = 'Audit_Faktur.csv'
INVOICE = '2025-01-Penjual-Detail.csv'
INVOICE_BYTES = b'Kind;Amount\r\nfixture;1\r\n'


@pytest.fixture
def owned_browser(monkeypatch):
    state = SimpleNamespace(page=object(), existing_page=True, lifecycle=[])

    def launch(profile, *, channel, headless, accept_downloads, service_workers, locale, timezone_id):
        state.profile = Path(profile)
        assert state.profile.is_dir()
        assert (channel, headless, accept_downloads) == ('msedge', False, True)
        assert (service_workers, locale, timezone_id) == ('block', 'id-ID', 'Asia/Jakarta')

        def new_page():
            state.lifecycle.append('new_page')
            return state.page

        return SimpleNamespace(pages=[state.page] if state.existing_page else [], new_page=new_page,
                               close=lambda: state.lifecycle.append('browser_closed'))

    @contextmanager
    def driver():
        try:
            yield SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
        finally:
            state.lifecycle.append('driver_closed')

    monkeypatch.setattr(worker, 'playwright_factory', driver)
    return state


@pytest.mark.parametrize(('complete', 'code', 'status', 'percent'), [
    (True, 0, 'COMPLETE', 100),
    (False, 2, 'PARTIAL', 99),
])
def test_invoice_worker_publishes_verified_bytes_after_owned_cleanup(
        tmp_path, monkeypatch, owned_browser, complete, code, status, percent):
    root, downloads = tmp_path / 'workspace', tmp_path / 'Redirected Downloads'
    owned_browser.existing_page = complete
    report = b'Tahun,Masa,Status\r\n2025,01,' + (b'LENGKAP' if complete else b'PARTIAL') + b'\r\n'
    files = {AUDIT: report, INVOICE: INVOICE_BYTES}

    def open_portal(page, login_required, check_cancel):
        assert page is owned_browser.page
        check_cancel()
        login_required()

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        assert page is owned_browser.page
        assert destination == root / 'jobs' / JOB / 'faktur'
        assert (npwp, year) == (NPWP, 2025)
        check_cancel()
        for name, content in files.items():
            (destination / name).write_bytes(content)
        on_progress(24, 24)
        return complete, {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}, 'SYNTHETIC'

    def after_cleanup():
        assert owned_browser.lifecycle[-2:] == ['browser_closed', 'driver_closed']
        assert not owned_browser.profile.exists()
        return downloads

    monkeypatch.setattr(worker, 'open_faktur', open_portal)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', after_cleanup)
    events = []

    assert worker.run_faktur(NPWP, '2025', root, JOB, 'msedge', events.append, lambda: False) == code

    published = downloads / TAXPAYER_FOLDER / '2025' / 'Detail Faktur' / JOB
    assert {path.name: path.read_bytes() for path in published.iterdir()} == files
    assert owned_browser.lifecycle == ([] if complete else ['new_page']) + ['browser_closed', 'driver_closed']
    assert [(event['type'], event['stage']) for event in events] == [
        ('login_required', 'authentication'), ('progress', 'faktur'), ('progress', 'faktur'),
        ('progress', 'publish'), ('terminal', 'finished'),
    ]
    assert (events[-1]['status'], events[-1]['percent'], events[-1]['output']) == (status, percent, str(published))


@pytest.mark.parametrize(('failure', 'code', 'status'), [
    ('stop', 4, 'CANCELLED'),
    ('login', 3, 'BLOCKED'),
    ('exception', 1, 'ERROR'),
])
def test_invoice_worker_closes_owned_browser_and_withholds_output_on_failure(
        tmp_path, monkeypatch, owned_browser, failure, code, status):
    downloads = tmp_path / 'Downloads'
    stop = threading.Event()

    def open_portal(page, login_required, check_cancel):
        if failure == 'login':
            raise worker.AuthBlocked('Synthetic Appportal sign-in needed')

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        if failure == 'exception':
            raise RuntimeError('SYNTHETIC_SECRET_DO_NOT_LOG')
        (destination / AUDIT).write_bytes(b'synthetic audit\r\n')
        stop.set()
        return True, {}, 'SYNTHETIC'

    monkeypatch.setattr(worker, 'open_faktur', open_portal)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []

    assert worker.run_faktur(NPWP, 2025, tmp_path / 'workspace', JOB, 'msedge', events.append, stop.is_set) == code

    assert owned_browser.lifecycle == ['browser_closed', 'driver_closed']
    assert not owned_browser.profile.exists()
    assert not downloads.exists()
    assert not any(event['stage'] == 'publish' for event in events)
    terminal, = [event for event in events if event['type'] == 'terminal']
    assert (terminal['status'], terminal['output']) == (status, None)
    assert terminal['percent'] < 100
    assert 'SYNTHETIC_SECRET_DO_NOT_LOG' not in str(events)


def test_invoice_worker_keeps_audit_private_when_taxpayer_name_is_unavailable(tmp_path, monkeypatch, owned_browser):
    root, downloads = tmp_path / 'workspace', tmp_path / 'Downloads'
    audit = b'synthetic audit\r\n'

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        (destination / AUDIT).write_bytes(audit)
        return False, {AUDIT: hashlib.sha256(audit).hexdigest()}, ''

    monkeypatch.setattr(worker, 'open_faktur', lambda *_: None)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []
    assert worker.run_faktur(NPWP, 2025, root, JOB, 'msedge', events.append, lambda: False) == 2
    assert owned_browser.lifecycle == ['browser_closed', 'driver_closed']
    assert (events[-1]['status'], events[-1]['output']) == ('PARTIAL', None)
    assert (root / 'jobs' / JOB / 'faktur' / AUDIT).read_bytes() == audit
    assert not downloads.exists()


def test_authorized_worker_refuses_invoice_stop_before_any_workspace_write(tmp_path, monkeypatch, capsys):
    command = json.dumps({'job_id': JOB, 'command': 'stop'})
    monkeypatch.setattr(worker.sys, 'stdin', io.StringIO(command + '\n'))
    root = tmp_path / 'workspace'

    assert worker.main(['--npwp', NPWP, '--year', '2025', '--root', str(root),
                        '--job-id', JOB, '--faktur']) == 4

    terminal = json.loads(capsys.readouterr().out)
    assert (terminal['job_id'], terminal['status'], terminal['output']) == (JOB, 'CANCELLED', None)
    assert not root.exists()


def test_authorized_start_dispatches_invoice_runner(tmp_path, monkeypatch, capsys):
    authorized = iter([json.dumps({'job_id': JOB, 'command': 'start'}) + '\n'])
    release_stdin = threading.Event()

    def readline(limit):
        try:
            return next(authorized)
        except StopIteration:
            release_stdin.wait(5)
            return ''

    def run_invoice(npwp, year, root, job_id, browser, emit, cancelled):
        assert not cancelled()
        assert (npwp, year, root, job_id, browser) == (NPWP, '2025', tmp_path, JOB, 'chrome')
        worker.Progress(job_id, emit).finished(False, None, status='BLOCKED')
        return 3

    def unexpected_export(*args, **kwargs):
        pytest.fail('Invoice authorization dispatched the Coretax export worker')

    monkeypatch.setattr(worker.sys, 'stdin', SimpleNamespace(readline=readline))
    monkeypatch.setattr(worker, 'run_faktur', run_invoice)
    monkeypatch.setattr(worker, 'run_job', unexpected_export)

    try:
        assert worker.main(['--npwp', NPWP, '--year', '2025', '--root', str(tmp_path),
                            '--job-id', JOB, '--browser', 'chrome', '--faktur']) == 3
    finally:
        release_stdin.set()

    terminal = controller.parse_event(capsys.readouterr().out, JOB, operation='faktur')
    assert terminal is not None and terminal['status'] == 'BLOCKED'


def test_invoice_publication_rolls_back_stop_after_install(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    published = downloads / TAXPAYER_FOLDER / '2025' / 'Detail Faktur' / JOB

    def cancel_after_install():
        if published.is_dir():
            raise worker.CaptureCancelled('Synthetic stop after install')

    with pytest.raises(worker.CaptureCancelled, match='after install'):
        publish_faktur(source, downloads, JOB, {AUDIT: hashlib.sha256(report).hexdigest()}, cancel_after_install, scope=SCOPE)

    assert list(published.parent.iterdir()) == []
    assert (source / AUDIT).read_bytes() == report


def test_invoice_publication_never_replaces_existing_job(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'new synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    published = downloads / TAXPAYER_FOLDER / '2025' / 'Detail Faktur' / JOB
    published.mkdir(parents=True)
    (published / AUDIT).write_bytes(b'existing synthetic audit\r\n')

    with pytest.raises(OSError):
        publish_faktur(source, downloads, JOB, {AUDIT: hashlib.sha256(report).hexdigest()}, lambda: None, scope=SCOPE)

    assert list(published.parent.iterdir()) == [published]
    assert (published / AUDIT).read_bytes() == b'existing synthetic audit\r\n'


def test_invoice_publication_reuses_latest_scope_verified_spt_folder(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    year_folder = downloads / TAXPAYER_FOLDER / '2025'
    older = year_folder / '20251201-100000-000000-abcd'
    latest = year_folder / '20251202-100000-000000-efgh'
    run = dict(SCOPE, complete=True, records=[], errors=[], audit=[])
    for result in (older, latest):
        result.mkdir(parents=True)
        export_workbook(run, result / 'resume.xlsx', include_details=False)
    receipt = (latest / 'resume.xlsx').read_bytes()
    digests = {AUDIT: hashlib.sha256(report).hexdigest()}

    # The verified Coretax workbook supplies the destination even if Appportal
    # failed before rendering its taxpayer name.
    destination = publish_faktur(source, downloads, JOB, digests, lambda: None,
                                 scope=dict(SCOPE, taxpayer_name=''))
    assert destination == latest / 'Detail Faktur' / JOB
    assert (destination / AUDIT).read_bytes() == report
    assert (latest / 'resume.xlsx').read_bytes() == receipt
    assert not (older / 'Detail Faktur').exists()


def test_invoice_publication_refuses_wrong_spt_scope_or_unavailable_name(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    digests = {AUDIT: hashlib.sha256(report).hexdigest()}
    with pytest.raises(FakturDestinationUnavailable):
        publish_faktur(source, downloads, JOB, digests, lambda: None, scope=dict(SCOPE, taxpayer_name=''))
    latest = downloads / TAXPAYER_FOLDER / '2025' / '20251202-100000-000000-abcd'
    latest.mkdir(parents=True)
    wrong_scope = dict(SCOPE, npwp='0000000000000002', complete=True, records=[], errors=[], audit=[])
    export_workbook(wrong_scope, latest / 'resume.xlsx', include_details=False)

    with pytest.raises(ValueError, match='scope differs'):
        publish_faktur(source, downloads, JOB, digests, lambda: None, scope=SCOPE)
    assert not (latest / 'Detail Faktur').exists()
    assert (source / AUDIT).read_bytes() == report


def test_invoice_controller_starts_visible_job_with_literal_validated_scope(tmp_path, monkeypatch):
    instance = controller.JobController(tmp_path, lambda event: None)
    launches = []

    def start(arguments, browser, headless, operation):
        launches.append((arguments, browser, headless, operation))
        return JOB

    monkeypatch.setattr(instance, '_start_worker', start)
    with pytest.raises(ValueError, match='NPWP'):
        instance.start_faktur(NPWP + ' ', '2025', 'chrome')
    assert instance.start_faktur(NPWP, '2025', 'chrome') == JOB
    assert launches == [(['--npwp', NPWP, '--year', '2025', '--faktur'], 'chrome', False, 'faktur')]


@pytest.mark.parametrize(('location', 'audit_exists', 'exit_code', 'status'), [
    ('owned', True, 0, 'COMPLETE'),
    ('owned', False, 0, 'ERROR'),
    ('nested', True, 0, 'COMPLETE'),
    ('sibling', True, 0, 'ERROR'),
    ('wrong-npwp', True, 0, 'ERROR'),
    ('wrong-year', True, 0, 'ERROR'),
    ('outside', True, 0, 'ERROR'),
    ('owned', True, 2, 'ERROR'),
])
def test_invoice_controller_exposes_only_matching_published_job(
        tmp_path, monkeypatch, location, audit_exists, exit_code, status):
    downloads = tmp_path / 'Downloads'
    output = {
        'owned': downloads / TAXPAYER_FOLDER / '2025' / 'Detail Faktur' / JOB,
        'nested': downloads / TAXPAYER_FOLDER / '2025' / '20251202-100000-000000-abcd' / 'Detail Faktur' / JOB,
        'sibling': downloads / TAXPAYER_FOLDER / '2025' / 'Detail Faktur' / ('b' * 32),
        'wrong-npwp': downloads / '0000000000000002 - SYNTHETIC' / '2025' / 'Detail Faktur' / JOB,
        'wrong-year': downloads / TAXPAYER_FOLDER / '2024' / 'Detail Faktur' / JOB,
        'outside': tmp_path / 'unverified' / 'Detail Faktur' / JOB,
    }[location]
    output.mkdir(parents=True)
    if location == 'nested':
        (output.parents[1] / 'resume.xlsx').touch()
    if audit_exists:
        (output / AUDIT).write_bytes(b'synthetic audit\r\n')
    monkeypatch.setattr(controller, 'downloads_folder', lambda: downloads)
    events, closed = [], []
    instance = controller.JobController(tmp_path / 'workspace', events.append)
    instance.active, instance.job_id, instance.operation = True, JOB, 'faktur'
    instance._faktur_scope = (NPWP, 2025)
    instance.process = SimpleNamespace(poll=lambda: exit_code, returncode=exit_code,
                                       stdin=io.StringIO(), stdout=io.StringIO(), stderr=io.StringIO())
    instance._job = SimpleNamespace(close=lambda: closed.append(True))
    terminal = {'job_id': JOB, 'type': 'terminal', 'stage': 'finished', 'status': 'COMPLETE',
                'percent': 100, 'output': str(output)}
    parsed = controller.parse_event(json.dumps(terminal), JOB, operation='faktur')
    assert parsed == terminal
    instance._enqueue(parsed)

    assert not instance.poll()

    assert closed == [True]
    finished, = events
    assert finished['status'] == status
    assert finished['output'] == (str(output) if status == 'COMPLETE' else None)
    assert (finished['percent'] == 100) == (status == 'COMPLETE')


@pytest.mark.parametrize('kind', ['selection_required', 'overwrite_required'])
def test_invoice_protocol_refuses_coretax_consent(kind):
    event = json.dumps({'job_id': JOB, 'type': kind, 'percent': 20, 'request_id': 'b' * 32})
    assert controller.parse_event(event, JOB, operation='faktur') is None
