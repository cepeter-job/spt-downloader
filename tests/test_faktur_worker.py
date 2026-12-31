"""Synthetic invoice worker lifecycle and desktop publication protocol."""

from contextlib import contextmanager
from datetime import datetime
import csv
import hashlib
import io
import json
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from playwright.sync_api import Error as BrowserError

from coretax_browser import CaptureCancelled
from coretax_exporter import export_workbook
from spt_desktop import controller, faktur, faktur_checkpoint, worker, workspace_inventory
from spt_desktop import faktur_excel
from spt_desktop.faktur import FakturIncomplete, _validate_csv
from spt_desktop.faktur_checkpoint import open_checkpoint
from spt_desktop.diagnostics import session
from spt_desktop.output import publish_faktur
from spt_desktop.faktur_excel import write_faktur_workbook
from spt_desktop.paths import FAKTUR_WORKBOOK_NAME, UNVERIFIED_TAXPAYER_FOLDER_NAME


NPWP = '0000000000000001'
SCOPE = {'npwp': NPWP, 'year': 2025, 'year_basis': 'period', 'taxpayer_name': 'SYNTHETIC'}
TAXPAYER_FOLDER = f'{NPWP} - SYNTHETIC'
JOB = 'a' * 32
AUDIT = 'Audit_Faktur.csv'
INVOICE = '2025-01-Penjual-Detail.csv'
INVOICE_BYTES = b'NO_FAKTUR;NAMA_BARANG_JASA\r\n0000123;=1+1\r\n'


def standalone_folder(downloads, source, taxpayer=TAXPAYER_FOLDER):
    return downloads / taxpayer / '2025' / 'Detail Faktur'


@pytest.fixture
def owned_browser(monkeypatch):
    state = SimpleNamespace(page=object(), login_page=object(), existing_page=True, lifecycle=[],
                            launches=[], launch_error=None, close_error=None)

    def launch(profile, *, channel, headless, accept_downloads, service_workers, locale, timezone_id, args):
        state.profile = Path(profile)
        assert state.profile.is_dir()
        assert (channel, accept_downloads) == ('msedge', True)
        assert args == ['--disable-blink-features=AutomationControlled']
        state.launches.append((state.profile, headless))
        if state.launch_error:
            raise state.launch_error
        owned_page = state.page if len(state.launches) == 1 else state.login_page
        assert (service_workers, locale, timezone_id) == ('block', 'id-ID', 'Asia/Jakarta')

        def new_page():
            state.lifecycle.append('new_page')
            return owned_page

        def read_cookies(url):
            assert owned_page is state.login_page and url == worker.APPPORTAL_ORIGIN + '/portal/index.php'
            state.lifecycle.append('read_portal_session')
            return [{'name': 'synthetic_session', 'value': 'synthetic', 'url': url}]

        def add_cookies(cookies):
            assert owned_page is state.page and cookies[0]['name'] == 'synthetic_session'
            state.lifecycle.append('accepted_portal_session')

        def close():
            state.lifecycle.append('browser_closed')
            if state.close_error:
                raise state.close_error

        return SimpleNamespace(pages=[owned_page] if state.existing_page else [], new_page=new_page,
                               cookies=read_cookies, add_cookies=add_cookies,
                               clear_cookies=lambda: state.lifecycle.append('clear_portal_session'),
                               close=close)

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

    def open_portal(page, login_required, check_cancel, *, headless):
        assert page is owned_browser.page
        assert headless == complete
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
    coverage_calls = []
    monkeypatch.setattr(
        workspace_inventory, 'remember_faktur_coverage',
        lambda *args: coverage_calls.append(args))
    events = []

    assert worker.run_faktur(NPWP, '2025', root, JOB, 'msedge', events.append, lambda: False, headless=complete) == code

    published = standalone_folder(downloads, root / 'jobs' / JOB / 'faktur')
    assert [hidden for _, hidden in owned_browser.launches] == [complete]
    output_csvs = {AUDIT: report} if complete else files
    assert {path.name: path.read_bytes() for path in published.glob('*.csv')} == output_csvs
    private = root / 'jobs' / JOB / 'faktur'
    assert {path.name: path.read_bytes() for path in private.glob('*.csv')} == files
    with_excel = load_workbook(published / FAKTUR_WORKBOOK_NAME, read_only=True)
    try:
        assert with_excel.sheetnames == ['Faktur Pembelian', 'Faktur Penjualan']
        values = tuple(with_excel['Faktur Penjualan'].iter_rows(min_row=3, max_col=8))[0]
        assert [cell.value for cell in values[:4]] == ['2025', '01', 'Penjual', 'Faktur tidak ditemukan']
        assert values[-2].value == '0000123'
        assert (values[-1].value, values[-1].data_type) == ('=1+1', 's')
    finally:
        with_excel.close()
    assert owned_browser.lifecycle == ([] if complete else ['new_page']) + ['browser_closed', 'driver_closed']
    assert [(event['type'], event['stage']) for event in events] == [
        ('login_required', 'authentication'), ('progress', 'faktur'), ('progress', 'faktur'),
        ('progress', 'publish'), ('terminal', 'finished'),
    ]
    assert (events[-1]['status'], events[-1]['percent'], events[-1]['output']) == (status, percent, str(published))
    assert len(coverage_calls) == 1
    assert coverage_calls[0][4] == JOB


def test_faktur_worker_writes_manifest_after_verified_publication(
        tmp_path, monkeypatch, owned_browser):
    root = tmp_path / 'workspace'
    downloads = tmp_path / 'Downloads'
    audit_buffer = io.StringIO()
    writer = csv.writer(audit_buffer)
    writer.writerow(('NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
                     'Faktur', 'Detil Objek Faktur', 'Keterangan'))
    for month in range(1, 13):
        for role in ('Penjual', 'Pembeli'):
            writer.writerow((NPWP, 2025, f'{month:02d}', role, 'KOSONG', '', '', ''))
    audit_bytes = audit_buffer.getvalue().encode('utf-8-sig')
    audit_digest = hashlib.sha256(audit_bytes).hexdigest()

    def open_portal(page, login_required, check_cancel, *, headless):
        check_cancel()
        login_required()

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        check_cancel()
        (destination / AUDIT).write_bytes(audit_bytes)
        return True, {AUDIT: audit_digest}, 'SYNTHETIC'

    monkeypatch.setattr(worker, 'open_faktur', open_portal)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []

    assert worker.run_faktur(
        NPWP, '2025', root, JOB, 'msedge', events.append, lambda: False, headless=True) == 0

    published = standalone_folder(downloads, root / 'jobs' / JOB / 'faktur')
    manifest_path = root / f'scope-coverage-{NPWP}-2025.json'
    coverage = json.loads(manifest_path.read_text(encoding='utf-8'))
    section = coverage['tools']['faktur']
    assert section['state'] == 'complete'
    assert section['audit_complete'] is True
    assert section['month_role_rows'] == 24
    assert section['audit']['sha256'] == hashlib.sha256(
        (published / AUDIT).read_bytes()).hexdigest()
    assert section['workbook']['sha256'] == hashlib.sha256(
        (published / FAKTUR_WORKBOOK_NAME).read_bytes()).hexdigest()


@pytest.mark.parametrize(('mode', 'skipped'), [
    ('automatic', {('01', '1'), ('01', '2')}),
    ('published-partial', {('01', '1'), ('01', '2')}),
    ('legacy-files', set()),
    ('damaged', {('01', '2')}),
    ('missing', {('01', '1')}),
    ('different-account', set()),
    ('different-year', set()),
    ('different-taxpayer', set()),
    ('old-csv-validation', set()),
    ('no-account-proof', set()),
    ('visible-login', set()),
    ('invalid-checkpoint', set()),
    ('missing-job', set()),
    ('name-change', set()),
])
def test_faktur_resume_reuses_only_complete_verified_pairs(
        tmp_path, monkeypatch, owned_browser, mode, skipped):
    root = tmp_path / 'workspace'
    queried = []
    downloads = []
    state = {'interrupt': True, 'account': 'synthetic-account', 'name': 'SYNTHETIC'}

    def search(_page, _npwp, _year, month, role, _check_cancel):
        queried.append((month, role))
        if state['interrupt'] and (month, role) == ('03', '1'):
            if mode == 'published-partial':
                raise faktur.FakturSearchInterrupted('request')
            raise CaptureCancelled('synthetic interruption')
        if month == '01' or (month, role) == ('02', '2'):
            return state['name'], [None] * 8
        return state['name'], None

    def download(_page, _token, _caption, route, destination, check_cancel, *, npwp, year, month, role):
        check_cancel()
        downloads.append((month, role, route))
        if state['interrupt'] and (month, role, route) == ('02', '2', 'download_oracle_detil.php'):
            raise FakturIncomplete('synthetic missing detail')
        value = '100' if state['interrupt'] else '200'
        if route == 'download_oracle1.php':
            destination.write_text('TAX_INVOICE_NUMBER,AMOUNT\n001,' + value + '\n', encoding='utf-8')
        else:
            destination.write_text('NO_FAKTUR,NAMA_BARANG_JASA\n001,SYNTHETIC\n', encoding='utf-8')
        return _validate_csv(destination)

    monkeypatch.setattr(worker, 'open_faktur', lambda *_args, **_kwargs: state['account'])
    monkeypatch.setattr(worker, 'downloads_folder', lambda: tmp_path / 'Downloads')
    monkeypatch.setattr(faktur, '_search', search)
    monkeypatch.setattr(faktur, '_bind_control', lambda *_args: 'synthetic')
    monkeypatch.setattr(faktur, '_download', download)
    events = []
    first_status = 2 if mode == 'published-partial' else 4
    with monkeypatch.context() as previous_run:
        if mode == 'old-csv-validation':
            current_scope = worker.faktur_checkpoint_scope

            def old_csv_scope(account, npwp, year):
                _, *scope = current_scope(account, npwp, year)
                return ('faktur-v1', *scope)

            previous_run.setattr(worker, 'faktur_checkpoint_scope', old_csv_scope)
        assert worker.run_faktur(NPWP, 2025, root, JOB, 'msedge', events.append, lambda: False) == first_status
    assert queried == [('01', '1'), ('01', '2'), ('02', '1'), ('02', '2'), ('03', '1')]
    original = root / 'jobs' / JOB / 'faktur'
    if mode == 'damaged':
        (original / '2025-01-Penjual-Faktur.csv').write_bytes(b'tampered')
    if mode == 'missing':
        (original / '2025-01-Pembeli-Detail.csv').unlink()
    if mode == 'different-account':
        state['account'] = 'other-synthetic-account'
    if mode == 'no-account-proof':
        state['account'] = None
    if mode == 'legacy-files':
        (original.parent / 'faktur-checkpoint.json').unlink()
    if mode == 'invalid-checkpoint':
        (original.parent / 'faktur-checkpoint.json').write_bytes(b'invalid JSON')
    if mode == 'missing-job':
        original.parent.rename(tmp_path / 'removed-job')
    state['interrupt'] = False
    queried.clear()
    downloads.clear()

    next_job = 'b' * 32
    next_year = 2026 if mode == 'different-year' else 2025
    next_npwp = '0000000000000002' if mode == 'different-taxpayer' else NPWP
    confirmations = []

    class ApproveReplacement:
        def request(self, kind, payload, _percent):
            confirmations.append((kind, Path(payload['folder']).name))
            return {'overwrite': True}

    if mode == 'name-change':
        state['name'] = 'SYNTHETIC RENAMED'
        assert worker.run_faktur(NPWP, 2025, root, next_job, 'msedge', events.append, lambda: False) == 1
        assert queried == [('02', '1')]
        assert (original / '2025-01-Penjual-Faktur.csv').is_file()
        queried.clear()
        next_job = 'c' * 32

    assert worker.run_faktur(next_npwp, next_year, root, next_job, 'msedge', events.append, lambda: False,
                             headless=mode != 'visible-login', requests=ApproveReplacement()) == 0
    assert confirmations == ([('overwrite', 'Detail Faktur')] if mode == 'published-partial' else [])
    assert queried == [(f'{month:02d}', role) for month in range(1, 13) for role in ('1', '2')
                       if (f'{month:02d}', role) not in skipped]
    assert ('02', '2', 'download_oracle1.php') in downloads
    assert ('02', '2', 'download_oracle_detil.php') in downloads
    current = root / 'jobs' / next_job / 'faktur'
    for role, label in [('1', 'Penjual'), ('2', 'Pembeli')]:
        expected = '100' if ('01', role) in skipped else '200'
        path = current / f'{next_year}-01-{label}-Faktur.csv'
        assert path.read_text(encoding='utf-8').splitlines()[1] == f'001,{expected}'
    audit = (current / AUDIT).read_text(encoding='utf-8-sig').splitlines()
    assert len(audit) == 25
    assert f'{next_npwp},{next_year},02,Penjual,KOSONG,,,' in audit
    assert (f'{next_npwp},{next_year},02,Pembeli,LENGKAP,'
            f'{next_year}-02-Pembeli-Faktur.csv,{next_year}-02-Pembeli-Detail.csv,') in audit
    assert sum('Dilanjutkan dari checkpoint terverifikasi' in line for line in audit) == len(skipped)
    assert events[-1]['status'] == 'COMPLETE'
    previous_scope_retained = mode in {
        'different-account', 'different-year', 'different-taxpayer', 'old-csv-validation',
        'no-account-proof', 'visible-login',
    }
    assert len(list((root / 'faktur-checkpoints').glob('*.json'))) == int(previous_scope_retained)


def test_faktur_completed_checkpoint_stays_retired_if_index_cannot_be_removed(tmp_path, monkeypatch):
    source = tmp_path / 'jobs' / JOB / 'faktur'
    source.mkdir(parents=True)
    scope = ('synthetic-scope', NPWP, 2025)
    pair = ('2025-01-Penjual-Faktur.csv', INVOICE)
    files = {name: hashlib.sha256(INVOICE_BYTES).hexdigest() for name in pair}
    with open_checkpoint(source, scope) as checkpoint:
        checkpoint.prepare([pair], 1024, lambda: None)
        for name in pair:
            (source / name).write_bytes(INVOICE_BYTES)
        checkpoint.record_pair('SYNTHETIC', files)

        marker, = (tmp_path / 'faktur-checkpoints').glob('*.json')
        unlink = Path.unlink

        def deny_index_removal(path, *args, **kwargs):
            if path == marker:
                raise PermissionError('synthetic sharing violation')
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, 'unlink', deny_index_removal)
        checkpoint.retire()

    assert marker.is_file()
    resumed = tmp_path / 'jobs' / ('b' * 32) / 'faktur'
    resumed.mkdir(parents=True)
    with open_checkpoint(resumed, scope) as checkpoint:
        assert checkpoint.prepare([pair], 1024, lambda: None) == ('', {})
    assert list(resumed.iterdir()) == []


def test_faktur_checkpoint_lease_failure_blocks_without_advancing(tmp_path, monkeypatch):
    source = tmp_path / 'jobs' / JOB / 'faktur'
    source.mkdir(parents=True)

    def deny_lock(_fd):
        raise BlockingIOError('synthetic busy lease')

    monkeypatch.setattr(faktur_checkpoint, '_lock', deny_lock)
    with pytest.raises(faktur_checkpoint.FakturCheckpointUnavailable) as caught:
        with open_checkpoint(source, ('synthetic-scope', NPWP, 2025)):
            pytest.fail('busy lease must not yield a checkpoint')
    assert isinstance(caught.value.__cause__, BlockingIOError)
    assert not list((tmp_path / 'faktur-checkpoints').glob('*.json'))


def test_faktur_checkpoint_cannot_resume_after_retirement_cleanup_fails(tmp_path, monkeypatch):
    source = tmp_path / 'jobs' / JOB / 'faktur'
    source.mkdir(parents=True)
    root = tmp_path / 'diagnostics'
    scope = ('synthetic-scope', NPWP, 2025)
    pair = ('2025-01-Penjual-Faktur.csv', INVOICE)
    digests = {name: hashlib.sha256(INVOICE_BYTES).hexdigest() for name in pair}
    with open_checkpoint(source, scope) as checkpoint:
        checkpoint.prepare([pair], 1024, lambda: None)
        for name in pair:
            (source / name).write_bytes(INVOICE_BYTES)
        checkpoint.record_pair('SYNTHETIC', digests)
        unlink = Path.unlink

        def deny_marker(path, *args, **kwargs):
            if path == checkpoint.marker:
                raise PermissionError('synthetic busy marker')
            return unlink(path, *args, **kwargs)

        def deny_write(_path, _data):
            raise PermissionError('synthetic busy manifest')

        with monkeypatch.context() as locked_files:
            locked_files.setattr(Path, 'unlink', deny_marker)
            locked_files.setattr(faktur_checkpoint, '_atomic_checkpoint', deny_write)
            with session(root, 'worker', level='INFO', job_id=JOB):
                checkpoint.retire()

    log, = (root / 'logs').glob('*.jsonl')
    rows = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines()]
    warning, = [row for row in rows if row['event'] == 'faktur.checkpoint_retire_failed']
    assert warning['level'] == 'WARNING'
    assert warning['operation'] == 'faktur'
    assert checkpoint.marker.is_file()
    assert json.loads(checkpoint.manifest.read_text(encoding='utf-8'))['files'] == digests

    next_source = tmp_path / 'jobs' / ('b' * 32) / 'faktur'
    next_source.mkdir(parents=True)
    with open_checkpoint(next_source, scope) as next_checkpoint:
        assert next_checkpoint.prepare([pair], 1024, lambda: None) == ('', {})
    assert not list(next_source.iterdir())


@pytest.mark.parametrize('persistent', [False, True])
@pytest.mark.parametrize('destination', ['index', 'manifest'])
def test_faktur_checkpoint_retries_only_bounded_sharing_errors(tmp_path, monkeypatch, persistent, destination):
    source = tmp_path / 'jobs' / JOB / 'faktur'
    source.mkdir(parents=True)
    install = faktur_checkpoint._atomic_checkpoint
    attempts = []

    def install_with_sharing_error(path, data):
        if (path.parent.name == 'faktur-checkpoints') == (destination == 'index'):
            attempts.append(path)
            if len(attempts) == 1 or persistent:
                error = OSError('synthetic sharing violation')
                error.winerror = 32
                raise error
        install(path, data)

    monkeypatch.setattr(faktur_checkpoint, '_atomic_checkpoint', install_with_sharing_error)
    with open_checkpoint(source, ('synthetic-scope', NPWP, 2025)) as checkpoint:
        if persistent:
            with pytest.raises(faktur_checkpoint.FakturCheckpointUnavailable):
                checkpoint.prepare([], 1024, lambda: None)
        else:
            assert checkpoint.prepare([], 1024, lambda: None) == ('', {})
    assert len(attempts) == (4 if persistent else 2)
    assert attempts[0].is_file() is not persistent


@pytest.mark.parametrize(('approve', 'code', 'status'), [(True, 0, 'COMPLETE'), (False, 4, 'CANCELLED')])
def test_invoice_worker_asks_operator_before_replacing_complete_output(
        tmp_path, monkeypatch, owned_browser, approve, code, status):
    root, downloads = tmp_path / 'workspace', tmp_path / 'Redirected Downloads'
    reports = [b'Tahun,Masa,Status\r\n2025,01,LENGKAP\r\n',
               b'Tahun,Masa,Status\r\n2025,01,LENGKAP\r\n2025,02,LENGKAP\r\n']
    current = [reports[0]]

    def open_portal(page, login_required, check_cancel, **options):
        check_cancel()

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        files = {AUDIT: current[0], INVOICE: INVOICE_BYTES}
        for name, content in files.items():
            (destination / name).write_bytes(content)
        on_progress(24, 24)
        return True, {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}, 'SYNTHETIC'

    monkeypatch.setattr(worker, 'open_faktur', open_portal)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []
    assert worker.run_faktur(NPWP, '2025', root, JOB, 'msedge', events.append, lambda: False) == 0
    published = standalone_folder(downloads, root / 'jobs' / JOB / 'faktur')
    prior = {path.name: path.read_bytes() for path in published.iterdir()}
    assert prior[AUDIT] == reports[0]

    asked = []

    class Channel:
        def request(self, kind, payload, percent):
            asked.append((kind, payload, percent))
            return {'overwrite': approve}

    events.clear()
    current[0] = reports[1]
    assert worker.run_faktur(NPWP, '2025', root, 'b' * 32, 'msedge', events.append, lambda: False,
                             requests=Channel()) == code
    assert len(asked) == 1
    kind, payload, percent = asked[0]
    assert (kind, payload['folder'], set(payload['files'])) == ('overwrite', str(published), set(prior))
    assert type(percent) is int and 0 <= percent < 100
    assert (published / AUDIT).read_bytes() == (reports[1] if approve else reports[0])
    assert events[-1]['status'] == status


def test_invoice_excel_joins_exact_scoped_keys_and_preserves_unmatched_rows(tmp_path):
    files = {
        '2025-01-Penjual-Faktur.csv': 'TAX_INVOICE_NUMBER|AMOUNT\n0007|100\n8|180\n8|181\n |190\n',
        '2025-01-Pembeli-Faktur.csv': 'TAX_INVOICE_NUMBER|AMOUNT\n0007|900\n',
        '2025-01-Penjual-Detail.csv': 'NO_FAKTUR|ITEM\n0007|item-a\n0007|item-b\n7|other\n8|ambiguous\n |blank\n',
        '2025-02-Penjual-Detail.csv': 'NO_FAKTUR|ITEM\n0007|later\n',
    }
    for name, body in files.items():
        (tmp_path / name).write_text(body, encoding='utf-8')
    destination = tmp_path / FAKTUR_WORKBOOK_NAME
    write_faktur_workbook(tmp_path, sorted(files), destination, lambda: None)
    workbook = load_workbook(destination)
    try:
        assert workbook.sheetnames == ['Faktur Pembelian', 'Faktur Penjualan']
        buyer = workbook['Faktur Pembelian']
        sheet = workbook['Faktur Penjualan']
        assert buyer.freeze_panes == sheet.freeze_panes == 'A3'
        assert buyer.auto_filter.ref == 'A2:J3' and sheet.auto_filter.ref == 'A2:J11'
        buyer_row, = buyer.iter_rows(min_row=3, values_only=True)
        assert buyer_row[2] == 'Pembeli'
        assert (buyer_row[3], *buyer_row[6:]) == ('Detil tidak ditemukan', '0007', '900', None, None)
        rows = list(sheet.iter_rows(min_row=3, values_only=True))
        assert all(row[2] == 'Penjual' for row in rows)
        assert [(r[3], r[6], r[7], r[8], r[9]) for r in rows] == [
            ('Cocok', '0007', '100', '0007', 'item-a'),
            ('Cocok', '0007', '100', '0007', 'item-b'),
            ('Faktur tidak ditemukan', None, None, '7', 'other'),
            ('Nomor faktur ambigu', None, None, '8', 'ambiguous'),
            ('Faktur tidak ditemukan', None, None, ' ', 'blank'),
            ('Faktur tidak ditemukan', None, None, '0007', 'later'),
            ('Nomor faktur ambigu', '8', '180', None, None),
            ('Nomor faktur ambigu', '8', '181', None, None),
            ('Nomor faktur kosong', ' ', '190', None, None),
        ]
    finally:
        workbook.close()


def test_invoice_excel_uses_reviewed_layout_and_safe_cell_formats(tmp_path):
    invoice_header = 'TAX_INVOICE_NUMBER;TAX_INVOICE_DATE;SELLER_TIN;SELLING_PRICE;VAT;STLG\n'
    detail_header = 'NO_FAKTUR;SK_TGL_FAKTUR;NAMA_BARANG_JASA;NIL_JML_TRANSAKSI_ASLI;NIL_DPP_LAIN\n'
    files = {
        '2025-01-Pembeli-Faktur.csv': invoice_header
        + '0007;04-Jan-25;0000000000000007;1200,25;0;-15\n'
        + '0008;29-Feb-25;0000000000000007;1234567890123456;=1+1;-0\n'
        + '0009;04-Jan-24;0000000000000007;1.200;00;1e5\n',
        '2025-01-Pembeli-Detail.csv': detail_header
        + '0007;20250104;synthetic;02,50;1234567890123,45\n'
        + '0008;20250229;synthetic;;\n',
        '2025-01-Penjual-Faktur.csv': invoice_header
        + '0007;04-Jan-25;0000000000000007;12;2;0\n',
        '2025-01-Penjual-Detail.csv': detail_header
        + '0007;20250104;synthetic;1;3\n',
    }
    for name, body in files.items():
        (tmp_path / name).write_text(body, encoding='utf-8')
    destination = tmp_path / FAKTUR_WORKBOOK_NAME
    write_faktur_workbook(tmp_path, sorted(files), destination, lambda: None)
    workbook = load_workbook(destination)
    try:
        buyer, seller = workbook.worksheets
        assert workbook.active is seller
        assert buyer['A1'].value == buyer.title and seller['A1'].value == seller.title
        assert buyer.row_dimensions[1].height == 18.75 and seller.row_dimensions[1].height == 20.1
        assert buyer['F2'].value == seller['F2'].value == 'CSV Detil Faktur'
        assert buyer['F2'].alignment.wrap_text
        assert buyer['F2'].border.bottom.style == buyer['Q4'].border.bottom.style == 'thin'
        assert buyer['Q4'].value is None
        assert buyer.column_dimensions['O'].width == 46
        assert seller.column_dimensions['O'].width == 91.42578125
        assert buyer['G3'].value == '0007' and buyer['I3'].value == '0000000000000007'
        assert buyer['M3'].value == '0007' and buyer['P3'].value == '02,50'
        assert buyer['H3'].value == buyer['N3'].value == seller['N3'].value == datetime(2025, 1, 4)
        assert buyer['H3'].number_format == buyer['N3'].number_format == 'mm-dd-yy'
        assert seller['H3'].value == '04-Jan-25' and seller['H3'].data_type == 's'
        assert (buyer['J3'].value, buyer['K3'].value, buyer['L3'].value) == (1200.25, 0, -15)
        assert buyer['Q3'].value == 1234567890123.45
        assert buyer['J3'].data_type == buyer['Q3'].data_type == 'n'
        assert '#,##0' in buyer['J3'].number_format
        assert buyer['J3'].number_format == buyer['Q3'].number_format
        assert [buyer[cell].value for cell in ('H4', 'J4', 'K4', 'L4', 'N4')] == [
            '29-Feb-25', '1234567890123456', '=1+1', '-0', '20250229',
        ]
        assert buyer['K4'].data_type == 's'
        assert [buyer[cell].value for cell in ('H5', 'J5', 'K5', 'L5')] == [
            '04-Jan-24', '1.200', '00', '1e5',
        ]
    finally:
        workbook.close()


@pytest.mark.parametrize('failure', ['missing-key', 'damaged-zip', 'changed-cell'])
def test_invoice_excel_failure_publishes_csv_and_reports_partial(tmp_path, monkeypatch, owned_browser, failure):
    root, downloads = tmp_path / 'workspace', tmp_path / 'Downloads'
    files = {AUDIT: b'synthetic audit\r\n', INVOICE: INVOICE_BYTES}
    if failure == 'missing-key':
        files[INVOICE] = b'Unknown,Amount\r\nfixture,1\r\n'
    else:
        save_original = faktur_excel.Workbook.save

        def corrupt_saved_workbook(book, destination):
            save_original(book, destination)
            if not book.write_only:
                return
            if failure == 'damaged-zip':
                destination.write_bytes(b'not an Excel workbook')
            else:
                changed = load_workbook(destination)
                try:
                    changed['Faktur Penjualan']['G3'] = 'SYNTHETIC_CHANGED_VALUE'
                    changed.save(destination)
                finally:
                    changed.close()

        monkeypatch.setattr(faktur_excel.Workbook, 'save', corrupt_saved_workbook)

    def capture(page, destination, npwp, year, progress, check_cancel):
        for name, content in files.items():
            (destination / name).write_bytes(content)
        return True, {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}, 'SYNTHETIC'

    monkeypatch.setattr(worker, 'open_faktur', lambda *_, **options: None)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []
    assert worker.run_faktur(NPWP, 2025, root, JOB, 'msedge', events.append, lambda: False) == 2
    published = Path(events[-1]['output'])
    assert events[-1]['status'] == 'PARTIAL'
    assert 'Excel gabungan gagal dibuat' in events[-1]['message']
    assert {path.name: path.read_bytes() for path in published.iterdir()} == files


@pytest.mark.parametrize(('failure', 'code', 'status'), [
    ('stop', 4, 'CANCELLED'),
    ('login', 3, 'BLOCKED'),
    ('exception', 1, 'ERROR'),
])
def test_invoice_worker_closes_owned_browser_and_withholds_output_on_failure(
        tmp_path, monkeypatch, owned_browser, failure, code, status):
    downloads = tmp_path / 'Downloads'
    stop = threading.Event()

    def open_portal(page, login_required, check_cancel, *, headless):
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


@pytest.mark.parametrize('boundary', ['browser_launch', 'portal_menu'])
def test_early_browser_failure_names_the_stage_and_cleanup_cannot_mask_it(
        tmp_path, monkeypatch, owned_browser, boundary):
    root = tmp_path / 'workspace'
    marker = 'SYNTHETIC_PRIVATE_BROWSER_ERROR'
    events = []
    owned_browser.close_error = BrowserError(marker)
    if boundary == 'browser_launch':
        owned_browser.launch_error = BrowserError(marker)

    def open_portal(page, login_required, check_cancel, *, headless):
        assert boundary == 'portal_menu'
        with worker.faktur_browser_step(boundary):
            raise BrowserError(marker)

    monkeypatch.setattr(worker, 'open_faktur', open_portal)
    with session(tmp_path / 'diagnostics', 'worker', level='INFO', job_id=JOB):
        status = worker.run_faktur(NPWP, 2025, root, JOB, 'msedge', events.append, lambda: False)

    assert status == 1
    terminal, = events
    assert (terminal['status'], terminal['output']) == ('ERROR', None)
    expected = {'browser_launch': 'Browser untuk Appportal tidak dapat dibuka.',
                'portal_menu': 'Menu Aplikasi Konfirmasi A tidak dapat dibuka.'}
    assert terminal['message'] == expected[boundary]
    raw_log, = (tmp_path / 'diagnostics' / 'logs').glob('*.jsonl')
    raw = raw_log.read_text(encoding='utf-8')
    assert marker not in raw and marker not in str(events) and NPWP not in raw
    log = [json.loads(line) for line in raw.splitlines()]
    phases = [row['faktur_boundary'] for row in log if row['event'] == 'phase.failed']
    assert phases == ([boundary] if boundary == 'browser_launch' else [boundary, 'browser_close'])
    failure, = [row for row in log if row['event'] == 'operation.failed']
    assert (failure['faktur_boundary'], failure['headless']) == (boundary, True)
    assert not (root / 'jobs' / JOB / 'faktur' / AUDIT).exists()


def test_invoice_worker_publishes_only_audit_when_taxpayer_name_is_unavailable(tmp_path, monkeypatch, owned_browser):
    root, downloads = tmp_path / 'workspace', tmp_path / 'Downloads'
    audit = b'synthetic audit\r\n'

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        (destination / AUDIT).write_bytes(audit)
        (destination / INVOICE).write_bytes(INVOICE_BYTES)
        return True, {AUDIT: hashlib.sha256(audit).hexdigest(),
                      INVOICE: hashlib.sha256(INVOICE_BYTES).hexdigest()}, ''

    monkeypatch.setattr(worker, 'open_faktur', lambda *_, **options: None)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []
    assert worker.run_faktur(NPWP, 2025, root, JOB, 'msedge', events.append, lambda: False) == 2
    assert owned_browser.lifecycle == ['browser_closed', 'driver_closed']
    source = root / 'jobs' / JOB / 'faktur'
    published = standalone_folder(downloads, source, f'{NPWP} - {UNVERIFIED_TAXPAYER_FOLDER_NAME}')
    assert (events[-1]['status'], events[-1]['output']) == ('PARTIAL', str(published))
    assert {file.name: file.read_bytes() for file in published.iterdir()} == {AUDIT: audit}
    assert (source / INVOICE).read_bytes() == INVOICE_BYTES


def test_manual_login_returns_to_owned_background_browser_before_capture(tmp_path, monkeypatch, owned_browser):
    root, downloads = tmp_path / 'workspace', tmp_path / 'Downloads'
    lifecycle = owned_browser.lifecycle

    def open_portal(page, login_required, check_cancel, *, headless, reuse_session=False):
        assert headless and page is owned_browser.page
        if not reuse_session:
            raise worker.FakturManualLogin('Synthetic manual login')
        assert lifecycle[-1] == 'accepted_portal_session'
        lifecycle.append('reopened_portal')

    def authenticate(page, login_required, check_cancel, *, manual_only):
        assert page is owned_browser.login_page and manual_only
        login_required()
        lifecycle.append('visible_login')

    def capture(page, destination, npwp, year, on_progress, check_cancel):
        assert page is owned_browser.page and lifecycle[-1] == 'reopened_portal'
        audit = b'synthetic audit\r\n'
        (destination / AUDIT).write_bytes(audit)
        return True, {AUDIT: hashlib.sha256(audit).hexdigest()}, 'SYNTHETIC'

    monkeypatch.setattr(worker, 'open_faktur', open_portal)
    monkeypatch.setattr(worker, 'authenticate_faktur', authenticate)
    monkeypatch.setattr(worker, 'capture_faktur', capture)
    monkeypatch.setattr(worker, 'downloads_folder', lambda: downloads)
    events = []
    assert worker.run_faktur(NPWP, 2025, root, JOB, 'msedge', events.append, lambda: False) == 0

    (hidden_profile, hidden), (visible_profile, visible) = owned_browser.launches
    assert hidden and not visible and hidden_profile != visible_profile
    assert not hidden_profile.exists() and not visible_profile.exists()
    assert lifecycle == ['visible_login', 'read_portal_session', 'browser_closed', 'clear_portal_session',
                         'accepted_portal_session', 'reopened_portal', 'browser_closed', 'driver_closed']
    assert sum(event['type'] == 'login_required' for event in events) == 1
    assert events[-1]['status'] == 'COMPLETE'


def test_authorized_worker_refuses_invoice_stop_before_any_workspace_write(tmp_path, monkeypatch, capsys):
    command = json.dumps({'job_id': JOB, 'command': 'stop'})
    monkeypatch.setattr(worker.sys, 'stdin', io.StringIO(command + '\n'))
    root = tmp_path / 'workspace'

    assert worker.main(['--npwp', NPWP, '--year', '2025', '--root', str(root),
                        '--job-id', JOB, '--faktur']) == 4

    terminal = json.loads(capsys.readouterr().out)
    assert (terminal['job_id'], terminal['status'], terminal['output']) == (JOB, 'CANCELLED', None)
    assert not root.exists()


@pytest.mark.parametrize('headless', [False, True])
def test_authorized_start_dispatches_invoice_runner(tmp_path, monkeypatch, capsys, headless):
    authorized = iter([json.dumps({'job_id': JOB, 'command': 'start'}) + '\n'])
    release_stdin = threading.Event()

    def readline(limit):
        try:
            return next(authorized)
        except StopIteration:
            release_stdin.wait(5)
            return ''

    def run_invoice(npwp, year, root, job_id, browser, emit, cancelled, *, headless, requests):
        assert not cancelled()
        modes.append(headless)
        assert requests is not None
        assert (npwp, year, root, job_id, browser) == (NPWP, '2025', tmp_path, JOB, 'chrome')
        worker.Progress(job_id, emit).finished(False, None, status='BLOCKED')
        return 3

    def unexpected_export(*args, **kwargs):
        pytest.fail('Invoice authorization dispatched the Coretax export worker')

    monkeypatch.setattr(worker.sys, 'stdin', SimpleNamespace(readline=readline))
    monkeypatch.setattr(worker, 'run_faktur', run_invoice)
    monkeypatch.setattr(worker, 'run_job', unexpected_export)

    modes = []
    arguments = ['--npwp', NPWP, '--year', '2025', '--root', str(tmp_path),
                 '--job-id', JOB, '--browser', 'chrome', '--faktur']
    if not headless:
        arguments.append('--visible')
    try:
        assert worker.main(arguments) == 3
    finally:
        release_stdin.set()

    terminal = controller.parse_event(capsys.readouterr().out, JOB, operation='faktur')
    assert terminal is not None and terminal['status'] == 'BLOCKED'
    assert modes == [headless]


def test_invoice_publication_rolls_back_stop_after_install(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    files = {AUDIT: b'synthetic audit\r\n', INVOICE: INVOICE_BYTES}
    for name, content in files.items():
        (source / name).write_bytes(content)
    digests = {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
    downloads = tmp_path / 'Downloads'
    published = standalone_folder(downloads, source)

    def cancel_after_install():
        if published.is_dir():
            raise worker.CaptureCancelled('Synthetic stop after install')

    with pytest.raises(worker.CaptureCancelled, match='after install'):
        publish_faktur(source, downloads, JOB, digests, cancel_after_install, scope=SCOPE, complete=True)

    assert list(published.parent.iterdir()) == []
    assert {path.name: path.read_bytes() for path in source.glob('*.csv')} == files


def test_invoice_publication_never_replaces_existing_job(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'new synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    published = standalone_folder(downloads, source)
    published.mkdir(parents=True)
    (published / AUDIT).write_bytes(b'existing synthetic audit\r\n')

    with pytest.raises(OSError):
        publish_faktur(source, downloads, JOB, {AUDIT: hashlib.sha256(report).hexdigest()}, lambda: None, scope=SCOPE)

    assert list(published.parent.iterdir()) == [published]
    assert (published / AUDIT).read_bytes() == b'existing synthetic audit\r\n'


@pytest.mark.parametrize('decision', ['approve', 'decline', 'changed', 'install_failure', 'stop'])
def test_repeat_complete_invoice_requires_snapshot_consent_and_rolls_back(tmp_path, monkeypatch, decision):
    from spt_desktop import output

    source = tmp_path / 'capture'
    source.mkdir()
    downloads = tmp_path / 'Downloads'

    def publish(audit, **options):
        files = {AUDIT: audit, INVOICE: INVOICE_BYTES}
        for name, content in files.items():
            (source / name).write_bytes(content)
        return publish_faktur(source, downloads, JOB, {name: hashlib.sha256(data).hexdigest()
                               for name, data in files.items()}, check_cancel, scope=SCOPE, complete=True, **options)

    def check_cancel():
        if decision == 'stop' and approved and path.exists() and (path / AUDIT).read_bytes() == b'new audit\n':
            raise worker.CaptureCancelled('synthetic Stop')

    approved = []
    path, _ = publish(b'old audit\n')
    prior = {file.name: (file.stat().st_ino, file.read_bytes()) for file in path.iterdir()}
    assert set(prior) == {AUDIT, FAKTUR_WORKBOOK_NAME}
    related = path.parent / 'resume.xlsx'
    # Use a non-receipt sibling to ensure replacement stays inside Detail Faktur.
    related = related.with_suffix('.txt')
    related.write_bytes(b'other tool')

    def confirm(folder, files):
        assert folder == path
        assert set(files) == set(prior)
        assert (path / AUDIT).read_bytes() == b'old audit\n'
        approved.append(True)
        if decision == 'changed':
            (path / AUDIT).write_bytes(b'external edit')
        return decision != 'decline'

    move = output._move_no_replace

    def move_with_failure(source, destination):
        if decision == 'install_failure' and destination == path and source.name.startswith('.spt-faktur-'):
            raise OSError('synthetic publish failure')
        move(source, destination)

    monkeypatch.setattr(output, '_move_no_replace', move_with_failure)
    if decision == 'approve':
        result, _ = publish(b'new audit\n', confirm_replacement=confirm)
        assert result == path
        assert (path / AUDIT).read_bytes() == b'new audit\n'
    else:
        error = {'decline': worker.CaptureCancelled, 'changed': ValueError,
                 'install_failure': OSError, 'stop': worker.CaptureCancelled}[decision]
        with pytest.raises(error):
            publish(b'new audit\n', confirm_replacement=confirm)
        if decision == 'changed':
            prior[AUDIT] = (prior[AUDIT][0], b'external edit')
        assert {file.name: (file.stat().st_ino, file.read_bytes()) for file in path.iterdir()} == prior
    assert approved == [True]
    assert related.read_bytes() == b'other tool'
    assert set(path.parent.iterdir()) == {path, related}


def test_repeat_complete_invoice_refuses_unexpected_existing_entry(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'new synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    published = standalone_folder(downloads, source)
    (published / 'nested').mkdir(parents=True)

    with pytest.raises(ValueError, match='unsupported entry'):
        publish_faktur(source, downloads, JOB, {AUDIT: hashlib.sha256(report).hexdigest()},
                       lambda: None, scope=SCOPE, complete=True,
                       confirm_replacement=lambda folder, files: pytest.fail('Unsupported entry must refuse first'))

    assert list(published.iterdir()) == [published / 'nested']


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
    destination, audit_only = publish_faktur(source, downloads, JOB, digests, lambda: None,
                                             scope=dict(SCOPE, taxpayer_name=''))
    assert not audit_only
    assert destination == year_folder / 'Detail Faktur'
    assert (destination / AUDIT).read_bytes() == report
    assert (latest / 'resume.xlsx').read_bytes() == receipt
    assert not (older / 'Detail Faktur').exists()
    assert not (latest / 'Detail Faktur').exists()


def test_invoice_publication_refuses_wrong_spt_scope(tmp_path):
    source = tmp_path / 'capture'
    source.mkdir()
    report = b'synthetic audit\r\n'
    (source / AUDIT).write_bytes(report)
    downloads = tmp_path / 'Downloads'
    digests = {AUDIT: hashlib.sha256(report).hexdigest()}
    latest = downloads / TAXPAYER_FOLDER / '2025' / '20251202-100000-000000-abcd'
    latest.mkdir(parents=True)
    wrong_scope = dict(SCOPE, npwp='0000000000000002', complete=True, records=[], errors=[], audit=[])
    export_workbook(wrong_scope, latest / 'resume.xlsx', include_details=False)

    with pytest.raises(ValueError, match='scope differs'):
        publish_faktur(source, downloads, JOB, digests, lambda: None, scope=SCOPE)
    assert not (latest / 'Detail Faktur').exists()
    assert (source / AUDIT).read_bytes() == report


@pytest.mark.parametrize('headless', [True, False])
def test_invoice_controller_starts_requested_mode_with_literal_validated_scope(tmp_path, monkeypatch, headless):
    instance = controller.JobController(tmp_path, lambda event: None)
    launches = []

    def start(arguments, browser, headless, operation):
        launches.append((arguments, browser, headless, operation))
        return JOB

    monkeypatch.setattr(instance, '_start_worker', start)
    with pytest.raises(ValueError, match='NPWP'):
        instance.start_faktur(NPWP + ' ', '2025', 'chrome')
    assert instance.start_faktur(NPWP, '2025', 'chrome', headless) == JOB
    expected = ['--npwp', NPWP, '--year', '2025', '--faktur']
    assert launches == [(expected, 'chrome', headless, 'faktur')]


@pytest.mark.parametrize(('location', 'audit_exists', 'exit_code', 'status'), [
    ('owned', True, 0, 'COMPLETE'),
    ('missing-workbook', True, 0, 'ERROR'),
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
    standalone = downloads / TAXPAYER_FOLDER / '2025' / f'20251202-100000-000000-{JOB[:12]}-faktur' / 'Detail Faktur' / JOB
    output = {
        'owned': standalone,
        'missing-workbook': standalone,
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
    if location != 'missing-workbook':
        (output / FAKTUR_WORKBOOK_NAME).touch()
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


@pytest.mark.parametrize('kind', ['selection_required', 'kkp_required'])
def test_invoice_protocol_refuses_coretax_consent(kind):
    event = json.dumps({'job_id': JOB, 'type': kind, 'percent': 20, 'request_id': 'b' * 32})
    assert controller.parse_event(event, JOB, operation='faktur') is None


@pytest.mark.parametrize('operation', ['faktur', 'kkp_ews'])
def test_replacement_consent_is_accepted_for_tool_results(operation):
    event = {'job_id': JOB, 'type': 'overwrite_required', 'percent': 20, 'request_id': 'b' * 32}
    assert controller.parse_event(json.dumps(event), JOB, operation=operation) == event
    assert controller.parse_event(json.dumps(event), JOB, operation='kkp') is None


def test_legacy_detail_csv_keeps_original_bytes_and_exports_text(tmp_path):
    csv_file = tmp_path / INVOICE
    raw = b'NO_FAKTUR;NAMA_BARANG_JASA\r\n0000123;Synthetic \x93item\x94\r\n'
    csv_file.write_bytes(raw)
    assert _validate_csv(csv_file, caption='Detil Objek Faktur') == hashlib.sha256(raw).hexdigest()
    destination = tmp_path / FAKTUR_WORKBOOK_NAME
    write_faktur_workbook(tmp_path, [csv_file.name], destination, lambda: None)
    workbook = load_workbook(destination, read_only=True)
    try:
        rows = list(workbook['Faktur Penjualan'].values)
    finally:
        workbook.close()
    assert rows[2][-2:] == ('0000123', 'Synthetic “item”')
    assert csv_file.read_bytes() == raw


@pytest.mark.parametrize(('caption', 'raw'), [
    ('Detil Objek Faktur', b'NO_FAKTUR;Item\r\n1;\xc3\xa9\x94\r\n'),
    ('Detil Objek Faktur', b'\xef\xbb\xbfNO_FAKTUR;Item\r\n1;\x94\r\n'),
    ('Detil Objek Faktur', b'NO_FAKTUR;Item\r\n1;\x81\r\n'),
    ('Detil Objek Faktur', b'NO_FAKTUR;Item\r\n1;' + b'a' * 8192 + b'\x94\x00\r\n'),
    ('Detil Objek Faktur', b'Other;Item\r\n1;\x94\r\n'),
    ('Faktur Penjualan', b'TAX_INVOICE_NUMBER;Item\r\n1;\x94\r\n'),
])
def test_capture_rejects_unverified_legacy_encoding(tmp_path, caption, raw):
    csv_file = tmp_path / INVOICE
    csv_file.write_bytes(raw)
    with pytest.raises(FakturIncomplete, match='encoding'):
        _validate_csv(csv_file, caption=caption)
    assert csv_file.read_bytes() == raw
