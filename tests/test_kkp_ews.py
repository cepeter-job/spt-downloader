from contextlib import nullcontext
import io
import json
import stat
import struct
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import xlrd

from support_isolated_browser import browser as browser, context as context
from spt_desktop import kkp_ews
from spt_desktop.auth import AuthBlocked
from spt_desktop.paths import valid_kkp_ews_output
from spt_desktop.kkp_ews import (
    EwsCase, EwsReader, EwsRefused, collect_ews, plan_ews_downloads,
)

CASE_UUID = '11111111-2222-4333-8444-555555555555'
CASE_ID = '0123456789abcdef01234567'
URL = f'https://ews.intranet.pajak.go.id/mycase/{CASE_UUID}?caseId={CASE_ID}'
BADAN = '=Audit Résumé + A&B.xlsm'
PPH21 = 'KKP PPh 21 (01).xlsm'


def _case(rows, *, case_uuid=CASE_UUID):
    return {'result': {'caseID': case_uuid, 'excelfiles': {'ewsfiles': rows}}}


def _row(tax, name):
    return {'ewsTypeName': tax, 'originFile': name}


def _book(*, workbook=None):
    output = io.BytesIO()
    with ZipFile(output, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml',
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Override PartName="/xl/workbook.xml" '
                         'ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/></Types>')
        archive.writestr('_rels/.rels',
                         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Target="xl/workbook.xml" '
                         'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
                         '</Relationships>')
        archive.writestr('xl/workbook.xml', workbook or
                         '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                         '<sheets><sheet name="Synthetic" sheetId="1"/></sheets></workbook>')
    return output.getvalue()


def test_case_link_binds_only_the_reviewed_host_and_path():
    scope = EwsCase.parse(URL)
    assert scope.case_uuid == CASE_UUID
    assert scope.detail_path == f'/api/v1/detail-assignment/{CASE_ID}'
    for wrong in (URL.replace('https:', 'http:'), URL.replace('/mycase/', '/myarchived/'),
                  URL + '&caseId=' + CASE_ID, URL.replace('ews.intranet', 'ews.intranet.invalid'),
                  URL + '#fragment'):
        with pytest.raises(EwsRefused):
            EwsCase.parse(wrong)


def test_inventory_preserves_literal_names_and_expected_tax_folders():
    rows, missing = plan_ews_downloads(EwsCase.parse(URL), _case([
        _row('PPh Badan Sektor General, Trading, and Service Corporate Income Tax', BADAN),
        _row('PPh Pasal 21', PPH21), _row('PPN', 'Unrelated.xlsm'), _row('PPh Pasal 21', None),
    ]))
    assert [(row.filename, row.folder, row.tax) for row in rows] == [
        (BADAN, 'SPT Badan', 'PPh Badan'), (PPH21, 'SPT PPh 21', 'PPh Pasal 21'),
    ]
    assert missing == 1


@pytest.mark.parametrize('bad', ['../escape.xlsm', 'NUL.xlsm', 'asset.xlsm:stream',
                                 'asset.xlms', 'original.xlsm '])
def test_preflight_refuses_paths_or_extensions_that_require_renaming(bad):
    with pytest.raises(EwsRefused):
        plan_ews_downloads(EwsCase.parse(URL), _case([_row('PPh Badan', bad)]))


def test_preflight_refuses_wrong_case_and_case_insensitive_path_collision():
    case = EwsCase.parse(URL)
    with pytest.raises(EwsRefused):
        plan_ews_downloads(case, _case([], case_uuid='aaaaaaaa-1111-4222-8333-444444444444'))
    with pytest.raises(EwsRefused):
        plan_ews_downloads(case, _case([
            _row('PPh Pasal 21', 'one.xlsm'), _row('PPh Pasal 21', 'ONE.xlsm'),
        ]))
    for tax in ('PPh Pasal 21', 'PPN'):
        for name in ('same.xlsm', 'SAME.XLSM'):
            with pytest.raises(EwsRefused, match='filename_collision'):
                plan_ews_downloads(case, _case([
                    _row('PPh Badan', 'same.xlsm'), _row(tax, name),
                ]))


def _corrupt_workbook_member():
    data = bytearray(_book())
    with ZipFile(io.BytesIO(data)) as archive:
        offset = archive.getinfo('xl/workbook.xml').header_offset
    name_size, extra_size = struct.unpack_from('<HH', data, offset + 26)
    data[offset + 30 + name_size + extra_size] = 0xff  # Invalid DEFLATE block type.
    return bytes(data)


@pytest.mark.parametrize('bad_body', [
    None, b'{"error":"session"}', _book(workbook='<wrong-workbook/>'), _corrupt_workbook_member(),
])
def test_publication_verifies_macro_package_and_round_trips_real_xls(tmp_path, bad_body):
    case = EwsCase.parse(URL)
    inventory = _case([_row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21)])
    original = _book()

    def save_download(name, path):
        payload = original if name == BADAN else bad_body
        if payload is None:
            raise EwsRefused('download')
        path.write_bytes(payload)

    folder, saved, total = collect_ews(
        case, inventory, save_download, tmp_path, 'a' * 32, lambda: None,
        lambda done, count, verified: None,
    )
    assert isinstance(folder, Path)
    assert (saved, total) == (1, 2)
    assert folder.parts[-2:] == ('KKP-EWS-' + 'a' * 32, 'KKP')
    assert (folder / 'SPT Badan' / BADAN).read_bytes() == original
    assert list((folder / 'SPT PPh 21').iterdir()) == []
    monitor = xlrd.open_workbook(str(folder / 'monitor.xls'))
    assert monitor.biff_version == 80
    sheet = monitor.sheet_by_index(0)
    assert [sheet.row_values(i) for i in range(sheet.nrows)] == [
        ['no', 'file name', 'Jenis Pajak'], [1, BADAN, 'PPh Badan'],
    ]
    assert sheet.cell(1, 1).ctype == xlrd.XL_CELL_TEXT


@pytest.mark.parametrize('second_forbidden', [False, True])
def test_browser_uses_the_bound_case_and_original_download_api(context, tmp_path, monkeypatch, second_forbidden):
    expected_document = _case([
        _row('PPh Badan Sektor General, Trading, and Service Corporate Income Tax', BADAN),
        _row('PPh Pasal 21', PPH21),
    ])
    book = _book()
    requests = []
    token = 'Bearer synthetic-test-session'
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': quote(token), 'url': URL}])

    def serve(route):
        request = route.request
        if request.url == URL:
            route.fulfill(body='<section role="tabpanel" aria-label="Kertas Kerja">KKP</section>',
                          content_type='text/html')
            return
        parts = urlsplit(request.url)
        query = parse_qs(parts.query)
        requests.append((request.method, parts.path, query, request.header_value('authorization')))
        if parts.path == f'/api/v1/detail-assignment/{CASE_ID}':
            route.fulfill(body=json.dumps(expected_document), content_type='application/json')
        elif (parts.path == '/api/v1/download-file'
              and query.get('filename', [None])[0] in (BADAN, PPH21)):
            if second_forbidden and query['filename'] == [PPH21]:
                route.fulfill(status=403)
            else:
                route.fulfill(body=book, content_type='application/octet-stream')
        else:
            route.abort()

    context.route('**/*', serve)
    events = []
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context))
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: tmp_path)
    assert kkp_ews.run_kkp_ews(
        {'url': URL, 'account': ''}, tmp_path / 'workspace', 'b' * 32, 'msedge',
        events.append, lambda: None, playwright_factory=lambda: nullcontext(engine),
    ) == (2 if second_forbidden else 0)
    terminal = events[-1]
    assert terminal['status'] == ('PARTIAL' if second_forbidden else 'COMPLETE')
    location = Path(terminal['output'])
    assert location == tmp_path / ('KKP-EWS-' + 'b' * 32) / 'KKP'
    assert (location / 'SPT Badan' / BADAN).read_bytes() == book
    expected_rows = [['no', 'file name', 'Jenis Pajak'], [1, BADAN, 'PPh Badan']]
    pph21 = location / 'SPT PPh 21' / PPH21
    if second_forbidden:
        assert not pph21.exists()
    else:
        assert pph21.read_bytes() == book
        expected_rows.append([2, PPH21, 'PPh Pasal 21'])
    with xlrd.open_workbook(str(location / 'monitor.xls')) as monitor:
        sheet = monitor.sheet_by_index(0)
        assert [sheet.row_values(i) for i in range(sheet.nrows)] == expected_rows
    assert requests == [
        ('GET', f'/api/v1/detail-assignment/{CASE_ID}', {}, token),
        ('GET', '/api/v1/download-file', {'filename': [BADAN], 'typeField': ['ORIGINAL']}, token),
        ('GET', '/api/v1/download-file', {'filename': [PPH21], 'typeField': ['ORIGINAL']}, token),
    ]



def test_existing_output_is_never_replaced(tmp_path):
    case = EwsCase.parse(URL)
    existing = tmp_path / ('KKP-EWS-' + 'c' * 32) / 'KKP'
    existing.mkdir(parents=True)
    monitor = existing / 'monitor.xls'
    monitor.write_bytes(b'previous run')
    with pytest.raises(OSError):
        collect_ews(case, _case([]), lambda name, path: pytest.fail('no files'),
                    tmp_path, 'c' * 32, lambda: None, lambda *args: None)
    assert monitor.read_bytes() == b'previous run'
    assert list(tmp_path.iterdir()) == [existing.parent]



def test_browser_rejects_requests_from_a_page_outside_the_case(context):
    page = context.new_page()
    page.goto('about:blank')
    reader = EwsReader(page, EwsCase.parse(URL), lambda: None)
    with pytest.raises(AuthBlocked):
        reader.inventory()


def test_worker_honors_stop_before_starting_the_browser(tmp_path):
    from coretax_browser import CaptureCancelled

    events = []

    def stop():
        raise CaptureCancelled('synthetic stop')

    assert kkp_ews.run_kkp_ews(
        {'url': URL, 'account': ''}, tmp_path, 'd' * 32, 'msedge', events.append, stop,
        playwright_factory=lambda: pytest.fail('Stop happened before browser launch'),
    ) == 4
    assert events[-1]['status'] == 'CANCELLED'
    assert events[-1]['output'] is None


def test_unready_original_yields_header_only_monitor_and_partial_counts(tmp_path):
    case = EwsCase.parse(URL)
    location, saved, total = collect_ews(
        case, _case([_row('PPh Badan', None)]), lambda name, path: pytest.fail('file unavailable'),
        tmp_path, 'e' * 32, lambda: None, lambda *args: None,
    )
    assert (saved, total) == (0, 1)
    with xlrd.open_workbook(str(location / 'monitor.xls')) as monitor:
        sheet = monitor.sheet_by_index(0)
        assert sheet.nrows == 1
        assert sheet.row_values(0) == ['no', 'file name', 'Jenis Pajak']


def test_controller_sends_case_link_privately_through_the_owned_start_packet(tmp_path, monkeypatch):
    from spt_desktop.controller import JobController

    controller = JobController(tmp_path, lambda event: None)
    starts = []

    def start(args, browser, headless, operation, *, start_payload):
        starts.append((args, browser, headless, operation, start_payload))
        return 'synthetic-job'

    monkeypatch.setattr(controller, '_start_worker', start)
    with pytest.raises(ValueError):
        controller.start_kkp_ews(URL.replace('https:', 'http:'))
    assert not starts
    assert controller.start_kkp_ews(URL, account='synthetic-account') == 'synthetic-job'
    assert starts == [(['--kkp-ews'], 'msedge', False, 'kkp_ews',
                      {'url': URL, 'account': 'synthetic-account'})]



def test_unrelated_download_with_the_same_filename_cannot_be_saved(tmp_path):
    source = 'blob:https://ews.intranet.pajak.go.id/'
    download = SimpleNamespace(url=source + 'different-response', suggested_filename=BADAN)
    page = SimpleNamespace(
        expect_download=lambda **kwargs: nullcontext(SimpleNamespace(value=download)),
        evaluate=lambda expression, request: {'download': source + 'original-response'},
    )
    path = tmp_path / BADAN
    with pytest.raises(EwsRefused):
        EwsReader(page, EwsCase.parse(URL), lambda: None).save(BADAN, path)
    assert not path.exists()



def test_session_loss_after_inventory_publishes_only_the_monitor(tmp_path):
    def expired(name, path):
        raise AuthBlocked('synthetic expiry')

    location, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]), expired, tmp_path,
        'f' * 32, lambda: None, lambda *args: None,
    )
    assert (saved, total) == (0, 1)
    assert (location / 'monitor.xls').is_file()
    assert list((location / 'SPT Badan').iterdir()) == []


def test_stop_during_browser_teardown_aborts_publication(tmp_path):
    from coretax_browser import CaptureCancelled

    stopping = False

    def check_cancel():
        if stopping:
            raise CaptureCancelled('synthetic stop')

    def browser_teardown():
        nonlocal stopping
        stopping = True

    with pytest.raises(CaptureCancelled):
        collect_ews(
            EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
            lambda name, path: path.write_bytes(_book()), tmp_path, '0' * 32,
            check_cancel, lambda *args: None, before_publish=browser_teardown,
        )
    assert not list(tmp_path.iterdir())


def test_controller_output_layout_rejects_directory_reparse_points(tmp_path, monkeypatch):
    job = '1' * 32
    output = tmp_path / ('KKP-EWS-' + job) / 'KKP'
    badan = output / 'SPT Badan'
    badan.mkdir(parents=True)
    (output / 'SPT PPh 21').mkdir()
    (output / 'monitor.xls').touch()
    assert valid_kkp_ews_output(output, tmp_path, job)

    actual_lstat = Path.lstat

    def redirected(path, *args, **kwargs):
        attributes = actual_lstat(path, *args, **kwargs)
        if path == badan:
            return SimpleNamespace(st_mode=attributes.st_mode,
                                   st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return attributes

    monkeypatch.setattr(Path, 'lstat', redirected)
    assert not valid_kkp_ews_output(output, tmp_path, job)



def test_stop_after_worker_exit_preserves_the_verified_publication(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    events = []
    controller = jobs.JobController(tmp_path / 'workspace', events.append)
    controller.active = True
    controller.operation = 'kkp_ews'
    controller.job_id = '2' * 32
    controller.process = SimpleNamespace(poll=lambda: 0, returncode=0, stdin=None, stdout=None, stderr=None)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    output = tmp_path / ('KKP-EWS-' + controller.job_id) / 'KKP'
    (output / 'SPT Badan').mkdir(parents=True)
    (output / 'SPT PPh 21').mkdir()
    (output / 'monitor.xls').touch()
    controller._enqueue({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                         'percent': 100, 'output': str(output)})
    assert controller.stop() is False
    assert controller.poll() is False
    assert events[-1]['status'] == 'COMPLETE'
    assert events[-1]['output'] == str(output)



def test_stop_reaches_worker_published_during_cancellation(tmp_path):
    from spt_desktop.controller import JobController

    controller = JobController(tmp_path, lambda event: None)
    controller.active = True
    controller.operation = 'kkp_ews'
    controller.job_id = 'synthetic-ews'
    worker_input = io.StringIO()
    worker = SimpleNamespace(stdin=worker_input, poll=lambda: None)
    controller._cancel = SimpleNamespace(set=lambda: setattr(controller, 'process', worker))
    controller.stop()
    assert json.loads(worker_input.getvalue()) == {'command': 'stop', 'job_id': 'synthetic-ews'}


@pytest.mark.parametrize('verified', [-1, 2, 0.5, True])
def test_ews_progress_refuses_invalid_verified_count(verified):
    from spt_desktop.events import Progress

    events = []
    progress = Progress('synthetic-job', events.append)
    with pytest.raises(ValueError, match='Invalid verified count'):
        progress.kkp_ews(1, 2, verified)
    assert not events
    progress.kkp_ews(1, 2, 1)
    assert events[-1]['verified'] == 1


@pytest.mark.parametrize('failure, reason', [
    (EwsRefused('download'), 'download'),
    (EwsRefused('response'), 'response'),
    (EwsRefused('private-filename.xlsm'), 'unknown'),
    (AuthBlocked('private-token'), 'session'),
])
def test_file_failure_diagnostics_only_record_fixed_category(tmp_path, monkeypatch, failure, reason):
    records = []
    monkeypatch.setattr(kkp_ews.diagnostics, 'record', lambda event, **fields: records.append((event, fields)))

    def fail(name, path):
        raise failure

    _, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]), fail,
        tmp_path, '3' * 32, lambda: None, lambda *args: None,
    )
    assert (saved, total) == (0, 1)
    assert records == [('kkp_ews.file_failed', {'job_id': '3' * 32, 'ordinal': 1,
                                                'kkp_ews_failure': reason})]
    assert kkp_ews.diagnostics._safe_fields({'ordinal': 1, 'kkp_ews_failure': reason}) == {
        'ordinal': 1, 'kkp_ews_failure': reason,
    }


@pytest.mark.parametrize('operation', ['export', 'faktur', 'kkp', 'offline', 'resume', 'login_check'])
def test_stop_after_other_worker_exit_does_not_set_cancel(tmp_path, operation):
    from spt_desktop.controller import JobController

    controller = JobController(tmp_path, lambda event: None)
    controller.active = True
    controller.operation = operation
    controller.process = SimpleNamespace(poll=lambda: 0)
    assert controller.stop() is False
    assert not controller._cancel.is_set()
    assert controller._stop_at is None
