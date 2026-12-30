import ctypes
from contextlib import nullcontext
import io
from itertools import count
import json
import os
import stat
import struct
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import openpyxl
from playwright.sync_api import Error as PlaywrightError


def _monitor(path):
    """Open a monitor workbook; openpyxl workbooks are not context managers."""
    return nullcontext(openpyxl.load_workbook(path))

from support_isolated_browser import browser as browser, context as context
from spt_desktop import kkp_ews, kkp_monitor
from spt_desktop.auth import AuthBlocked
from spt_desktop.paths import KKP_EWS_FOLDERS, kkp_ews_output, kkp_ews_scope, valid_kkp_ews_output
from spt_desktop.kkp_ews import (
    EwsCase, EwsReader, EwsRefused, collect_ews, plan_ews_downloads, plan_ews_uploads,
)


@pytest.fixture
def fake_clock(monkeypatch):
    """Deterministic fast clock for the My Task settle/evaluate gates.

    The real quiet window, settle deadline and retry sleeps stay in place;
    fake sleep advances an in-memory clock, so polling, timeouts and delayed
    href changes are exercised without real waits. Opt in per test instead of
    globally zeroing the delay constants for every test.
    """
    clock = {'t': 0.0}

    def monotonic():
        return clock['t']

    def sleep(seconds):
        clock['t'] += seconds

    monkeypatch.setattr(kkp_ews, 'time', SimpleNamespace(monotonic=monotonic, sleep=sleep))
    return clock

CASE_UUID = '11111111-2222-4333-8444-555555555555'
CASE_ID = '0123456789abcdef01234567'
URL = f'https://ews.intranet.pajak.go.id/mytask/{CASE_UUID}?caseId={CASE_ID}'
BADAN = '=Audit Résumé + A&B.xlsm'
PPH21 = 'KKP PPh 21 (01).xlsm'
MY_TASK_OPTION = {'url': URL, 'tin': '0000000000000001', 'taxpayer_name': 'Synthetic WP',
                  'tax_year': '2025', 'case_number': 'C001'}


class _CaseChannel:
    def __init__(self, url=URL, *, overwrite=False, upload=False):
        self.url = url
        self.overwrite = overwrite
        self.upload = upload
        self.asked = []

    def request(self, kind, payload, percent):
        self.asked.append((kind, payload, percent))
        if kind == 'case':
            return {'case': self.url}
        if kind == 'upload':
            return {'upload': self.upload}
        return {'overwrite': self.overwrite}


def _fake_my_task(monkeypatch, url=URL, **overrides):
    monkeypatch.setattr(kkp_ews, 'open_ews_mytask', lambda *args, **kwargs: None)
    monkeypatch.setattr(kkp_ews, 'list_my_task_cases', lambda page, check: [
        {**MY_TASK_OPTION, 'url': url, **overrides}])


def _scope(downloads):
    scope = downloads / '0000000000000001 - Synthetic WP' / '2025'
    scope.mkdir(parents=True, exist_ok=True)
    return scope


def _case(rows, *, case_uuid=CASE_UUID):
    return {'result': {'caseID': case_uuid, 'excelfiles': {'ewsfiles': rows}}}


def _row(tax, name, *, period=None):
    row = {'ewsTypeName': tax, 'originFile': name}
    if period is not None:
        row['taxPeriodCode'] = period
    return row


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
    for wrong in (URL.replace('https:', 'http:'), URL.replace('/mytask/', '/mycase/'),
                  URL + '&caseId=' + CASE_ID, URL.replace('ews.intranet', 'ews.intranet.invalid'),
                  URL + '#fragment'):
        with pytest.raises(EwsRefused):
            EwsCase.parse(wrong)


def test_inventory_preserves_literal_names_and_expected_tax_folders():
    rows, missing = plan_ews_downloads(EwsCase.parse(URL), _case([
        _row('PPh Badan Sektor General, Trading, and Service Corporate Income Tax', BADAN, period='01122025'),
        _row('PPh Pasal 21', PPH21, period='01012025'), _row('PPN', 'PPN.xlsm', period='02022025'),
        _row('PPh Pasal 23', 'PPh23.xlsm', period='012024-012025'), _row('PPh Pasal 4 Ayat (2)', 'Final.xlsm'),
        _row('Unrelated tax', 'Unrelated.xlsm'), _row('PPh Pasal 21', None),
    ]))
    assert [(row.filename, row.folder, row.tax, row.period, row.saved_name, row.period_parsed) for row in rows] == [
        (BADAN, 'SPT Badan', 'PPh Badan', 'Januari - Desember 2025', 'Januari - Desember 2025.xlsm', True),
        (PPH21, 'SPT PPh 21', 'PPh Pasal 21', 'Januari 2025', 'Januari 2025.xlsm', True),
        ('PPN.xlsm', 'SPT PPN', 'PPN', 'Februari 2025', 'Februari 2025.xlsm', True),
        ('PPh23.xlsm', 'SPT PPh 23', 'PPh Pasal 23', '012024-012025', 'PPh23.xlsm', False),
        ('Final.xlsm', 'SPT PPh 4 ayat 2', 'PPh Pasal 4 ayat 2 Final', '', 'Final.xlsm', False),
    ]
    assert missing == 1


def test_renamed_filenames_disambiguate_same_folder_periods_without_overwriting():
    rows, missing = plan_ews_downloads(EwsCase.parse(URL), _case([
        _row('PPh Pasal 21', 'a.xlsm', period='01012025'),
        _row('PPh Pasal 21 Final', 'b.xlsm', period='01012025'),
        _row('PPh Pasal 21 Final', 'c.xlsm', period='01012025'),
        _row('PPN', 'd.xlsm', period='01012025'),
        _row('PPN', 'e.xlsm', period='01012025'),
        _row('PPh Pasal 23', 'Januari 2025.xlsm'),
        _row('PPh Pasal 23', 'f.xlsm', period='01012025'),
    ]))
    assert missing == 0
    assert [(row.filename, row.folder, row.saved_name) for row in rows] == [
        ('a.xlsm', 'SPT PPh 21', 'Januari 2025 - PPh Pasal 21.xlsm'),
        ('b.xlsm', 'SPT PPh 21', 'Januari 2025 - PPh Pasal 21 Final.xlsm'),
        ('c.xlsm', 'SPT PPh 21', 'Januari 2025 - PPh Pasal 21 Final (2).xlsm'),
        ('d.xlsm', 'SPT PPN', 'Januari 2025.xlsm'),
        ('e.xlsm', 'SPT PPN', 'Januari 2025 (2).xlsm'),
        ('Januari 2025.xlsm', 'SPT PPh 23', 'Januari 2025.xlsm'),
        ('f.xlsm', 'SPT PPh 23', 'Januari 2025 (2).xlsm'),
    ]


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
    for tax in ('PPh Pasal 21', 'PPN', 'PPh Pasal 23', 'PPh Pasal 4 Ayat (2)', 'Unrelated tax'):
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
    inventory = _case([_row('PPh Badan', BADAN, period='01122025'), _row('PPh Pasal 21', PPH21, period='01012025')])
    original = _book()

    def save_download(name, path):
        payload = original if name == BADAN else bad_body
        if payload is None:
            raise EwsRefused('download')
        path.write_bytes(payload)

    folder, saved, total = collect_ews(
        case, inventory, save_download, tmp_path, 'a' * 32, lambda: None,
        lambda done, count, verified: None, scope=_scope(tmp_path),
    )
    assert isinstance(folder, Path)
    assert (saved, total) == (1, 2)
    assert valid_kkp_ews_output(folder, tmp_path, 'a' * 32, _scope(tmp_path).parent)
    assert (folder / 'SPT Badan' / 'Januari - Desember 2025.xlsm').read_bytes() == original
    assert not (folder / 'SPT Badan' / BADAN).exists()
    assert not (folder / 'SPT PPh 21').exists()
    assert {entry.name for entry in folder.iterdir()} == {'monitor.xlsx', 'SPT Badan'}
    with _monitor(folder / 'monitor.xlsx') as monitor:
        assert monitor.sheetnames == ['Monitor']
        sheet = monitor['Monitor']
        assert [tuple(row) for row in sheet.iter_rows(values_only=True)] == [
            ('no', 'file name', 'Jenis Pajak', 'Masa Pajak'),
            (1, BADAN, 'PPh Badan', 'Januari - Desember 2025'),
        ]
        for column in range(1, 5):
            header = sheet.cell(row=1, column=column)
            assert header.font.name == 'Arial' and header.font.sz == 10 and header.font.bold
            assert header.alignment.horizontal == 'center' and header.alignment.vertical == 'center'
            assert all(side.style == 'thin' for side in
                       (header.border.left, header.border.right, header.border.top, header.border.bottom))
            body = sheet.cell(row=2, column=column)
            assert body.font.name == 'Arial' and body.font.sz == 10 and not body.font.bold
            assert all(side.style == 'thin' for side in
                       (body.border.left, body.border.right, body.border.top, body.border.bottom))
        assert sheet.column_dimensions['A'].width >= 4
        assert sheet.column_dimensions['B'].width >= 112
        assert sheet.column_dimensions['C'].width >= 23
        assert sheet.column_dimensions['D'].width >= 15


@pytest.mark.parametrize('second_status', [200, 403, 503])
@pytest.mark.parametrize('headless', [False, True])
def test_browser_uses_the_bound_case_and_original_download_api(context, tmp_path, monkeypatch, second_status, headless):
    expected_document = _case([
        _row('PPh Badan Sektor General, Trading, and Service Corporate Income Tax', BADAN, period='01122025'),
        _row('PPh Pasal 21', PPH21, period='01012025'),
    ])
    book = _book()
    requests = []
    second_forbidden = second_status == 403
    second_attempts = 0
    token = 'Bearer synthetic-test-session'
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': quote(token), 'url': URL}])

    def serve(route):
        nonlocal second_attempts
        request = route.request
        if request.url == URL:
            route.fulfill(body='<div>NPWP:0000000000000001</div><div>Nama WP:Synthetic WP</div><div>Periode:102024-092025</div><section role="tabpanel" aria-label="Kertas Kerja">KKP</section>',
                          content_type='text/html')
            return
        parts = urlsplit(request.url)
        query = parse_qs(parts.query)
        requests.append((request.method, parts.path, query, request.header_value('authorization')))
        if parts.path == f'/api/v1/detail-assignment/{CASE_ID}':
            route.fulfill(body=json.dumps(expected_document), content_type='application/json')
        elif (parts.path == '/api/v1/download-file'
              and query.get('filename', [None])[0] in (BADAN, PPH21)):
            if query['filename'] == [PPH21]:
                second_attempts += 1
                if second_attempts == 1 and second_status != 200:
                    route.fulfill(status=second_status)
                    return
            route.fulfill(body=book, content_type='application/octet-stream')
        else:
            route.abort()

    context.route('**/*', serve)
    events = []
    launches = []
    def launch(*args, **kwargs):
        launches.append(kwargs['headless'])
        return context
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: tmp_path)
    _fake_my_task(monkeypatch, tax_year='2024')
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace', 'b' * 32, 'msedge',
        events.append, lambda: None, headless=headless, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    ) == (2 if second_forbidden else 0)
    terminal = events[-1]
    assert terminal['status'] == ('PARTIAL' if second_forbidden else 'COMPLETE')
    location = Path(terminal['output'])
    assert launches == [headless]
    assert valid_kkp_ews_output(location, tmp_path, 'b' * 32)
    assert location.parent == tmp_path / '0000000000000001 - Synthetic WP' / '2024'
    saved_badan = location / 'SPT Badan' / 'Januari - Desember 2025.xlsm'
    assert saved_badan.read_bytes() == book
    if sys.platform == 'win32':
        with open(str(saved_badan) + ':Zone.Identifier', encoding='utf-8') as stream:
            assert 'ZoneId=' in stream.read()
    expected_rows = [
        ['no', 'file name', 'Jenis Pajak', 'Masa Pajak'],
        [1, BADAN, 'PPh Badan', 'Januari - Desember 2025'],
    ]
    pph21 = location / 'SPT PPh 21' / 'Januari 2025.xlsm'
    if second_forbidden:
        assert not (location / 'SPT PPh 21').exists()
        assert {entry.name for entry in location.iterdir()} == {'monitor.xlsx', 'SPT Badan'}
    else:
        assert pph21.read_bytes() == book
        assert {entry.name for entry in location.iterdir()} == {'monitor.xlsx', 'SPT Badan', 'SPT PPh 21'}
        expected_rows.append([2, PPH21, 'PPh Pasal 21', 'Januari 2025'])
    with _monitor(location / 'monitor.xlsx') as monitor:
        sheet = monitor['Monitor']
        assert [list(row) for row in sheet.iter_rows(values_only=True)] == expected_rows
    second_request = ('GET', '/api/v1/download-file', {'filename': [PPH21], 'typeField': ['ORIGINAL']}, token)
    assert requests == [
        ('GET', f'/api/v1/detail-assignment/{CASE_ID}', {}, token),
        ('GET', '/api/v1/download-file', {'filename': [BADAN], 'typeField': ['ORIGINAL']}, token),
        *([second_request] * (2 if second_status == 503 else 1)),
    ]


@pytest.mark.parametrize('case_period,rows,year', [
    ('', [dict(_row('PPh Badan', BADAN), taxYear=2026),
          dict(_row('Unsupported tax', None), taxYear=2026)], 2026),
    ('', [dict(_row('PPh Badan', BADAN), taxYear=2026), _row('Unsupported tax', None)], None),
    ('', [dict(_row('PPh Badan', BADAN), taxYear=2026),
          dict(_row('PPh Pasal 21', None), taxYear=2025)], None),
    *[('', [dict(_row('PPh Badan', BADAN), taxYear=value)], None)
      for value in (None, '2026', 2026.0, 2026.5, True, 1899, 2101)],
    ('', [], None),
    ('<div>Periode:invalid</div>', [dict(_row('PPh Badan', BADAN), taxYear=2026)], None),
    ('<div>Periode:</div>', [dict(_row('PPh Badan', BADAN), taxYear=2026)], None),
    ('<div>Info Kasus <span>Periode:</span></div>', [dict(_row('PPh Badan', BADAN), taxYear=2026)], None),
    ('<div>Periode:102024-092025</div><div>Info Kasus <span>Periode:invalid</span></div>',
     [dict(_row('PPh Badan', BADAN), taxYear=2026)], None),
    ('<div>Periode:102024-092025</div>', [_row('PPh Badan', BADAN)], 2024),
])
def test_worker_resolves_year_before_download(context, tmp_path, monkeypatch, case_period, rows, year):
    body = f'''<div><label>NPWP</label><input readonly value="0000000000000001"></div>
               <div><label>NAMA WAJIB PAJAK</label><input readonly value="Synthetic WP"></div>
               {case_period}
               <button id="workbook-tab">Kertas Kerja</button>
               <section role="tabpanel" aria-labelledby="workbook-tab">
                 <table><thead><tr><th>Informasi Kertas Kerja</th></tr></thead>
                   <tbody><tr><td><div><span>Periode</span></div><div>: <span>01012026</span></div></td></tr></tbody>
                 </table>
               </section>'''
    case = EwsCase.parse(URL)
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': 'synthetic', 'url': URL}])
    requests = []

    def serve(route):
        request = route.request
        if request.url == URL:
            route.fulfill(body=body, content_type='text/html')
            return
        path = urlsplit(request.url).path
        requests.append((request.method, path))
        if path == case.detail_path:
            route.fulfill(body=json.dumps(_case(rows)), content_type='application/json')
        elif path == '/api/v1/download-file':
            route.fulfill(body=_book(), content_type='application/octet-stream')
        else:
            route.abort()

    context.route('**/*', serve)
    clock = count(step=11)
    monkeypatch.setattr(kkp_ews, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    downloads = tmp_path / 'downloads'
    downloads.mkdir()
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: downloads)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context))
    events = []
    _fake_my_task(monkeypatch, tax_year=str(year) if year else '2025')
    status = kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace', 'b' * 32, 'msedge',
        events.append, lambda: None, headless=False, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    )
    if year is None:
        assert status == 3
        assert events[-1]['status'] == 'BLOCKED'
        assert events[-1]['output'] is None
        assert requests == [('GET', case.detail_path)]
        assert not list(downloads.iterdir())
    else:
        assert status == 0
        assert events[-1]['status'] == 'COMPLETE'
        assert Path(events[-1]['output']).parent == downloads / '0000000000000001 - Synthetic WP' / str(year)
        assert requests == [('GET', case.detail_path), ('GET', '/api/v1/download-file')]



def test_existing_output_is_never_replaced(tmp_path, monkeypatch):
    case = EwsCase.parse(URL)
    scope = _scope(tmp_path)
    existing = kkp_ews_output(scope, 'c' * 32)
    monkeypatch.setattr(kkp_ews, 'kkp_ews_output', lambda *_args, **_kwargs: existing)
    existing.mkdir(parents=True)
    monitor = existing / 'monitor.xlsx'
    monitor.write_bytes(b'previous run')
    with pytest.raises(EwsRefused, match='existing_output'):
        collect_ews(case, _case([]), lambda name, path: pytest.fail('no files'),
                    tmp_path, 'c' * 32, lambda: None, lambda *args: None, scope=scope)
    assert monitor.read_bytes() == b'previous run'
    assert list(scope.iterdir()) == [existing]


def _write_monitor_workbook(path, rows):
    # Happy-path fixtures go through the production writer so writer/reader
    # drift is test-visible; defect fixtures below build raw workbooks.
    files = [SimpleNamespace(filename=name, tax=tax, period=period)
             for name, tax, period in rows]
    kkp_monitor.write_monitor(path, files, lambda: None)


def _read_monitor(path, check_cancel=lambda: None):
    return kkp_monitor.read_monitor(path, check_cancel)


def test_monitor_reader_accepts_literal_rows(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    rows = [('a.xlsm', 'PPh Badan', 'Januari - Desember 2025'),
            ('b.xlsm', 'PPh Pasal 21', 'Januari 2025')]
    _write_monitor_workbook(monitor, rows)
    monitor_state, recorded = _read_monitor(monitor)
    assert recorded == rows
    assert monitor_state[2] == monitor.stat().st_size


def test_monitor_reader_refuses_formula_cells(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Monitor'
    sheet.append(kkp_monitor._MONITOR_HEADERS)
    sheet.append((1, '=SUM(A1)', 'PPh Badan', 'Januari 2025'))
    book.save(monitor)
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_keeps_literal_equal_prefixed_text(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Monitor'
    sheet.append(kkp_monitor._MONITOR_HEADERS)
    for column, value in enumerate((1, '=SUM(A1)', 'PPh Badan', '=literal period'), 1):
        cell = sheet.cell(2, column)
        cell.value = value
        if isinstance(value, str):
            cell.data_type = 's'
    book.save(monitor)
    _, recorded = _read_monitor(monitor)
    assert recorded == [('=SUM(A1)', 'PPh Badan', '=literal period')]


def test_monitor_reader_refuses_oversized_declared_dimension(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Monitor'
    sheet.append(kkp_monitor._MONITOR_HEADERS)
    sheet.append((1, 'a.xlsm', 'PPh Badan', 'Januari 2025'))
    payload = io.BytesIO()
    book.save(payload)
    with ZipFile(payload) as original, ZipFile(monitor, 'w', ZIP_DEFLATED) as hostile:
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename == 'xl/worksheets/sheet1.xml':
                data = data.replace(b'<dimension ref="A1:D2" />', b'<dimension ref="A1:XFD2001" />')
            hostile.writestr(info, data)
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def _hostile_monitor(tmp_path, replacement):
    """Write a valid two-row monitor, then rewrite one sheet-XML fragment."""
    monitor = tmp_path / 'monitor.xlsx'
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Monitor'
    sheet.append(kkp_monitor._MONITOR_HEADERS)
    sheet.append((1, 'a.xlsm', 'PPh Badan', 'Januari 2025'))
    payload = io.BytesIO()
    book.save(payload)
    with ZipFile(payload) as original, ZipFile(monitor, 'w', ZIP_DEFLATED) as hostile:
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename == 'xl/worksheets/sheet1.xml':
                data = data.replace(*replacement)
            hostile.writestr(info, data)
    return monitor


def test_monitor_reader_refuses_trailing_rows_hidden_by_understated_dimension(tmp_path):
    monitor = _hostile_monitor(tmp_path, (b'<dimension ref="A1:D2" />', b'<dimension ref="A1:D1" />'))
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_refuses_conflicting_cell_coordinates(tmp_path):
    monitor = _hostile_monitor(tmp_path, (b'r="C2"', b'r="B2"'))
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_refuses_out_of_range_cell_coordinates(tmp_path):
    monitor = _hostile_monitor(tmp_path, (b'r="D2"', b'r="E2"'))
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_refuses_equivalent_coordinate_aliases(tmp_path):
    monitor = _hostile_monitor(tmp_path, (b'r="C2"', b'r="C02"'))
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_refuses_oversized_expanded_members(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    with ZipFile(monitor, 'w', ZIP_DEFLATED) as hostile:
        hostile.writestr('xl/worksheets/sheet1.xml',
                         b'<' + b'0' * (kkp_monitor._MAX_MONITOR_MEMBER_BYTES + 1))
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_refuses_rows_beyond_the_cap(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    _write_monitor_workbook(monitor, [(f'f{index}.xlsm', 'PPh Badan', 'Januari 2025')
                                      for index in range(kkp_ews._MAX_CASE_ROWS + 2)])
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_refuses_malformed_worksheet_xml(tmp_path):
    monitor = tmp_path / 'monitor.xlsx'
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'Monitor'
    sheet.append(kkp_monitor._MONITOR_HEADERS)
    sheet.append((1, 'a.xlsm', 'PPh Badan', 'Januari 2025'))
    payload = io.BytesIO()
    book.save(payload)
    with ZipFile(payload) as original, ZipFile(monitor, 'w', ZIP_DEFLATED) as hostile:
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename == 'xl/worksheets/sheet1.xml':
                data = data.replace(b'</row>', b'</row', 1)
            hostile.writestr(info, data)
    with pytest.raises(EwsRefused, match='existing_output'):
        _read_monitor(monitor)


def test_monitor_reader_honors_stop_during_iteration(tmp_path):
    from coretax_browser import CaptureCancelled

    monitor = tmp_path / 'monitor.xlsx'
    _write_monitor_workbook(monitor, [(f'f{index}.xlsm', 'PPh Badan', 'Januari 2025')
                                      for index in range(50)])
    calls = count()

    def stop():
        if next(calls) >= 2:
            raise CaptureCancelled('synthetic stop')

    with pytest.raises(CaptureCancelled):
        _read_monitor(monitor, stop)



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
        {'account': '', 'unblock': False}, tmp_path, 'd' * 32, 'msedge', events.append, stop, headless=True,
        playwright_factory=lambda: pytest.fail('Stop happened before browser launch'),
        requests=_CaseChannel(),
    ) == 4
    assert events[-1]['status'] == 'CANCELLED'
    assert events[-1]['output'] is None


def test_unready_original_yields_header_only_monitor_and_partial_counts(tmp_path):
    case = EwsCase.parse(URL)
    location, saved, total = collect_ews(
        case, _case([_row('PPh Badan', None)]), lambda name, path: pytest.fail('file unavailable'),
        tmp_path, 'e' * 32, lambda: None, lambda *args: None, scope=_scope(tmp_path),
    )
    assert (saved, total) == (0, 1)
    assert valid_kkp_ews_output(location, tmp_path, 'e' * 32, _scope(tmp_path).parent)
    assert {entry.name for entry in location.iterdir()} == {'monitor.xlsx'}
    with _monitor(location / 'monitor.xlsx') as monitor:
        sheet = monitor['Monitor']
        rows = list(sheet.iter_rows(values_only=True))
        assert len(rows) == 1
        assert tuple(rows[0]) == ('no', 'file name', 'Jenis Pajak', 'Masa Pajak')


def test_controller_sends_case_link_privately_through_the_owned_start_packet(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    controller = jobs.JobController(tmp_path, lambda event: None)
    starts = []

    def start(args, browser, headless, operation, *, start_payload):
        starts.append((args, browser, headless, operation, start_payload))
        return 'synthetic-job'

    monkeypatch.setattr(controller, '_start_worker', start)
    assert controller.start_kkp_ews(account='synthetic-account') == 'synthetic-job'
    assert starts == [(['--kkp-ews'], 'msedge', True, 'kkp_ews',
                      {'account': 'synthetic-account', 'unblock': False})]
    assert controller.start_kkp_ews(headless=False, unblock=True) == 'synthetic-job'
    assert starts[-1][2] is False
    assert starts[-1][4]['unblock'] is True
    for bad_unblock in (1, 0, 'true', None):
        with pytest.raises(ValueError):
            controller.start_kkp_ews(unblock=bad_unblock)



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



def test_controller_validates_case_selection_request_and_reply(tmp_path):
    import threading
    from spt_desktop import controller as jobs
    from spt_desktop.interaction import _write_message

    job_id, request_id = 'a' * 32, 'c' * 32
    controller = jobs.JobController(tmp_path, lambda event: None)
    controller.job_id, controller.operation, controller.active = job_id, 'kkp_ews', True
    controller._cancel, controller._terminal = threading.Event(), None
    controller.process = SimpleNamespace(stdin=io.StringIO(), poll=lambda: None)
    _write_message(tmp_path / 'jobs' / job_id, job_id, request_id,
                   {'cases': [{key: MY_TASK_OPTION[key]
                               for key in ('url', 'taxpayer_name', 'tax_year', 'case_number')}]})
    controller._pending_request = (job_id, 'case', request_id)
    event = {'job_id': job_id, 'type': 'case_required', 'request_id': request_id}
    assert controller.read_request(event) == {'cases': [
        {key: MY_TASK_OPTION[key] for key in ('url', 'taxpayer_name', 'tax_year', 'case_number')}]}
    assert controller.respond('case', request_id, {'case': URL}) is True
    assert json.loads(controller.process.stdin.getvalue()) == {
        'job_id': job_id, 'command': 'case', 'request_id': request_id}
    with pytest.raises(ValueError):
        controller._case_reply_count({'cases': [MY_TASK_OPTION]}, {'case': URL.replace(CASE_ID, 'a' * 24)})
    with pytest.raises(ValueError, match='Case selection request is invalid'):
        jobs._case_request_cases({'cases': [{**MY_TASK_OPTION, 'tax_year': '25'}]})


def test_worker_dispatches_case_and_overwrite_commands_for_downloader(tmp_path, monkeypatch, capsys):
    import threading
    from spt_desktop import worker as worker_module

    job = 'k' * 32
    lines = iter([
        json.dumps({'job_id': job, 'command': 'start'}) + '\n',
        json.dumps({'job_id': job, 'command': 'case', 'request_id': 'a' * 32}) + '\n',
        json.dumps({'job_id': job, 'command': 'overwrite', 'request_id': 'b' * 32}) + '\n',
    ])
    release = threading.Event()
    forwarded = []

    def readline(limit):
        try:
            return next(lines)
        except StopIteration:
            release.wait(5)
            return ''

    class Channel:
        def respond(self, kind, request_id):
            forwarded.append((kind, request_id))
            return True

    def run(payload, root, job_id, browser, emit, check_cancel, *, headless, playwright_factory,
            requests):
        assert isinstance(requests, Channel)
        return 0

    monkeypatch.setattr(worker_module.sys, 'stdin', SimpleNamespace(readline=readline))
    monkeypatch.setattr(worker_module, 'Requests',
                        lambda folder, job_id, emit, check_cancel: Channel())
    monkeypatch.setattr(worker_module, 'run_kkp_ews', run)
    try:
        assert worker_module.main(['--kkp-ews', '--root', str(tmp_path), '--job-id', job]) == 0
    finally:
        release.set()
    assert forwarded == [('case', 'a' * 32), ('overwrite', 'b' * 32)]


def test_my_task_scan_reads_active_cases_and_verified_taxpayer_year(context):
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': 'synthetic', 'url': kkp_ews.EWS_ORIGIN + '/'}])
    requests = []

    def serve(route):
        request = route.request
        parts = urlsplit(request.url)
        if parts.path == '/mytask':
            route.fulfill(body='<main>My Tasks</main>', content_type='text/html')
            return
        requests.append((parts.path, parse_qs(parts.query)))
        if parts.path == '/api/v1/my-task':
            route.fulfill(body=json.dumps({
                'result': [
                    {'caseID': CASE_UUID, '_id': CASE_ID, 'caseStatus': 'WORKING PAPER READY',
                     'assignmentDocNumber': 'C001'},
                    {'caseID': '22222222-3333-4444-8555-666666666666',
                     '_id': '111111111111111111111111', 'caseStatus': 'OPEN',
                     'assignmentDocNumber': 'C002'},
                ],
                'totalPages': 1, 'totalRows': 2, 'success': True,
            }), content_type='application/json')
        elif parts.path == f'/api/v1/detail-assignment/{CASE_ID}':
            route.fulfill(body=json.dumps({'result': {
                'caseID': CASE_UUID,
                'taxpayer': {'tin': '0000000000000001', 'taxpayerName': 'Synthetic WP'},
                'wpfiles': {'taxYear': '2025'},
                'excelfiles': {'ewsfiles': [{'taxYear': 2025}]},
            }}), content_type='application/json')
        elif parts.path == '/api/v1/detail-assignment/111111111111111111111111':
            route.fulfill(body=json.dumps({'result': {
                'caseID': '22222222-3333-4444-8555-666666666666',
                'taxpayer': {'tin': '0000000000000002', 'taxpayerName': '  '},
                'wpfiles': {'taxYear': '2024'},
                'excelfiles': {'ewsfiles': [{'taxYear': 2024}]},
            }}), content_type='application/json')
        else:
            route.abort()

    context.route('**/*', serve)
    page = context.new_page()
    page.goto(f'{kkp_ews.EWS_ORIGIN}/mytask', wait_until='domcontentloaded')
    options = kkp_ews.list_my_task_cases(page, lambda: None)
    assert options == [MY_TASK_OPTION]
    assert requests[0] == ('/api/v1/my-task', {'page': ['1'], 'pageSize': ['100'], 'filtered': ['[]']})
    assert [path for path, _ in requests[1:]] == [
        f'/api/v1/detail-assignment/{CASE_ID}',
        '/api/v1/detail-assignment/111111111111111111111111',
    ]


def test_ews_auth_shell_waits_for_satu_before_consuming_saved_login(monkeypatch):
    # The EWS /auth/login shell bootstraps a client-side Satu redirect. The
    # one-shot saved-login offer must survive the shell: it is consumed only
    # once the real Satu origin has committed. page.url stays stale at
    # /mytask throughout, so the document href drives every decision.
    calls = {'n': 0, 'logins': 0}
    offers = []

    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def goto(self, *args, **kwargs):
            pass

        def wait_for_timeout(self, ms):
            pass

        def evaluate(self, script, payload=None):
            calls['n'] += 1
            if calls['logins']:
                return f'{kkp_ews.EWS_ORIGIN}/mytask'
            # First poll iteration: ready + advance both see the EWS shell.
            if calls['n'] <= 2:
                return f'{kkp_ews.EWS_ORIGIN}/auth/login'
            return f'{kkp_ews.LOGIN_ORIGIN}/login'

    def saved_login(page, check_cancel, *, account=None):
        offers.append(account)
        calls['logins'] += 1
        return True

    monkeypatch.setattr(kkp_ews, 'try_saved_login', saved_login)
    kkp_ews.open_ews_mytask(Page(), '0000000000000001', lambda: None, lambda: None,
                            wait_seconds=3, allow_manual=False)
    # No offer was consumed on the EWS shell; exactly one Satu saved login.
    assert offers == ['0000000000000001']
    assert calls['logins'] == 1


def test_satu_saved_login_failure_raises_manual_and_keeps_account(monkeypatch):
    page = SimpleNamespace(url=f'{kkp_ews.LOGIN_ORIGIN}/login')
    page.evaluate = lambda script, payload=None: f'{kkp_ews.LOGIN_ORIGIN}/login'
    calls = []

    def saved_login(candidate, check_cancel, *, account=None):
        calls.append(account)
        return False

    monkeypatch.setattr(kkp_ews, 'try_saved_login', saved_login)
    state = {'offered': False, 'notified': False, 'reopened': False}
    with pytest.raises(kkp_ews.EwsManualLoginRequired):
        kkp_ews._advance_ews_page(
            page, f'{kkp_ews.EWS_ORIGIN}/mytask', '0000000000000001',
            lambda: None, lambda: None, False, state)
    assert calls == ['0000000000000001']
    # The failed offer is consumed; a later Satu appearance cannot retry it.
    assert state['offered'] is True


def test_offer_login_falls_back_to_saved_credential_without_account(monkeypatch):
    offered = []
    monkeypatch.setattr(kkp_ews, 'try_saved_login',
                        lambda page, check_cancel, *, account=None: offered.append(account) or True)
    state = {'offered': False, 'notified': False, 'reopened': False}
    assert kkp_ews._offer_ews_login(
        SimpleNamespace(), '', lambda: None, lambda: None, False, state) is True
    assert offered == [None]


def test_mytask_readiness_requires_exact_document_href():
    # Trailing slash / query / fragment are not the bound My Task URL; the JS
    # gates would refuse them, so readiness must not false-accept either.
    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def __init__(self, href):
            self.href = href

        def goto(self, *args, **kwargs):
            pass

        def wait_for_timeout(self, ms):
            pass

        def evaluate(self, script, payload=None):
            return self.href

    for variant in ('/mytask/', '/mytask?tab=1', '/mytask#x'):
        page = Page(f'{kkp_ews.EWS_ORIGIN}{variant}')
        with pytest.raises(AuthBlocked, match='EWS login'):
            kkp_ews.open_ews_mytask(page, '0000000000000001', lambda: None, lambda: None,
                                    wait_seconds=0, allow_manual=False)


def test_my_task_scan_recovers_expired_session_with_one_relogin(monkeypatch):
    old_page, new_page = SimpleNamespace(name='old'), SimpleNamespace(name='new')
    recovery = []
    monkeypatch.setattr(kkp_ews, 'open_ews_mytask', lambda *a, **k: None)

    def fake_relaunch(launch, context, account, check_cancel, login_required):
        recovery.append(account)
        return SimpleNamespace(name='new-context'), new_page

    monkeypatch.setattr(kkp_ews, '_manual_login_relaunch', fake_relaunch)
    scanned = []

    def scan(page, check_cancel):
        scanned.append(page)
        if len(scanned) == 1:
            raise AuthBlocked('case_binding')
        return [MY_TASK_OPTION]

    monkeypatch.setattr(kkp_ews, 'list_my_task_cases', scan)
    launch = lambda hidden: (SimpleNamespace(), SimpleNamespace())
    context, page, cases = kkp_ews._scan_my_task_cases(
        launch, SimpleNamespace(), old_page, '0000000000000001', lambda: None, lambda: None)
    assert recovery == ['0000000000000001']
    assert scanned == [old_page, new_page]
    assert context.name == 'new-context'
    assert page is new_page and cases == [MY_TASK_OPTION]


def test_my_task_scan_does_not_recover_verification_refusal(monkeypatch):
    monkeypatch.setattr(kkp_ews, '_manual_login_relaunch',
                        lambda *a, **k: pytest.fail('verification refusal is not auth drift'))

    def refuse(page, check_cancel):
        raise EwsRefused('my_task')

    monkeypatch.setattr(kkp_ews, 'list_my_task_cases', refuse)
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews._scan_my_task_cases(
            lambda hidden: (None, None), None, SimpleNamespace(), '', lambda: None, None)


def test_my_task_relaunch_retires_active_context_before_next_launch(monkeypatch):
    # P1 ownership: a manual relaunch from _open_my_task replaces the context
    # and page. A late scan drift must close that ACTIVE context (holding the
    # persistent profile lock) before launching again, not the stale original.
    events = []
    contexts = {}

    def make_context(cid):
        ctx = SimpleNamespace(id=cid)

        def close():
            events.append(('close', cid))

        ctx.close = close
        contexts[cid] = ctx
        return ctx

    def make_page(pid, cid):
        page = SimpleNamespace(id=pid)
        page.context = contexts[cid]
        return page

    c0 = make_context('C0'); p0 = make_page('P0', 'C0')
    c1 = make_context('C1'); p1 = make_page('P1', 'C1')
    c2 = make_context('C2'); p2 = make_page('P2', 'C2')
    c3 = make_context('C3'); p3 = make_page('P3', 'C3')
    c4 = make_context('C4'); p4 = make_page('P4', 'C4')

    # Initial hidden launch raises manual login; the real relaunch consumes
    # visible C1/P1 then hidden C2/P2; late scan drift consumes C3/P3, C4/P4.
    launches = [
        (False, c1, p1),
        (True, c2, p2),
        (False, c3, p3),
        (True, c4, p4),
    ]

    def launch(hidden):
        expected_hidden, ctx, page = launches.pop(0)
        assert hidden is expected_hidden
        events.append(('launch', hidden, ctx.id))
        return ctx, page

    def fake_open(page, account, on_login, check_cancel, **kwargs):
        if page is p0:
            raise kkp_ews.EwsManualLoginRequired('EWS manual login')

    monkeypatch.setattr(kkp_ews, 'open_ews_mytask', fake_open)

    scans = []

    def fake_list(page, check_cancel):
        scans.append(page.id)
        if page is p2:
            raise AuthBlocked('case_binding')
        return [MY_TASK_OPTION]

    monkeypatch.setattr(kkp_ews, 'list_my_task_cases', fake_list)

    check_cancel = lambda: None
    login_required = lambda *a, **k: None

    # Initial hidden browser C0/P0 needs manual login; _open_my_task returns
    # the relaunched hidden context C2/P2, not the stale C0.
    context, page = kkp_ews._open_my_task(
        launch, c0, p0, '0000000000000001', True, check_cancel, login_required)
    assert (context, page) == (c2, p2)

    # Late auth drift during the scan recovers once on the active context.
    context, page, cases = kkp_ews._scan_my_task_cases(
        launch, context, page, '0000000000000001', check_cancel, login_required)
    assert (context, page) == (c4, p4)
    assert cases == [MY_TASK_OPTION]
    assert scans == ['P2', 'P4']

    # Every active context is retired before the next persistent-profile
    # launch; the stale original C0 is never closed a second time.
    assert events == [
        ('close', 'C0'),
        ('launch', False, 'C1'),
        ('close', 'C1'),
        ('launch', True, 'C2'),
        ('close', 'C2'),
        ('launch', False, 'C3'),
        ('close', 'C3'),
        ('launch', True, 'C4'),
    ]
    assert launches == []


def test_my_task_evaluate_retries_destroyed_context_and_refuses_persistent_navigation(fake_clock):
    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def __init__(self, failures):
            self.failures = list(failures)
            self.evaluations = 0

        def evaluate(self, script, payload=None):
            if script == '() => location.href':
                return self.url
            self.evaluations += 1
            failure = self.failures.pop(0) if self.failures else None
            if failure is not None:
                raise PlaywrightError(failure)
            return {'ok': True}

    # One destroyed-context navigation, then the settled page reads fine.
    page = Page(['Page.evaluate: Execution context was destroyed, most likely '
                 'because of a navigation'])
    assert kkp_ews._my_task_evaluate(page, 'script', {}, lambda: None) == {'ok': True}
    assert page.evaluations == 2

    # Unrelated evaluation errors are never retried.
    page = Page(['Page.evaluate: something else'])
    with pytest.raises(PlaywrightError, match='something else'):
        kkp_ews._my_task_evaluate(page, 'script', {}, lambda: None)
    assert page.evaluations == 1

    # A page that keeps navigating can never look verified.
    page = Page([None] * 0 + ['Page.evaluate: Execution context was destroyed'] * 3)
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews._my_task_evaluate(page, 'script', {}, lambda: None)
    assert page.evaluations == 3


def test_wait_url_quiet_settles_on_exact_mytask(fake_clock):
    href = f'{kkp_ews.EWS_ORIGIN}/mytask'
    page = SimpleNamespace(url=href)
    page.evaluate = lambda script, payload=None: href
    assert kkp_ews._wait_url_quiet(page, lambda: None) == href
    assert fake_clock['t'] >= kkp_ews._URL_QUIET_SECONDS


@pytest.mark.parametrize('auth_href', [
    f'{kkp_ews.EWS_ORIGIN}/auth/login',
    f'{kkp_ews.LOGIN_ORIGIN}/login',
])
def test_wait_url_quiet_classifies_delayed_auth_route_as_session_drift(fake_clock, auth_href):
    mytask = f'{kkp_ews.EWS_ORIGIN}/mytask'

    class Page:
        url = mytask

        def evaluate(self, script, payload=None):
            if script != '() => location.href':
                return {'ok': True}
            # The expired-session redirect lands after the shell loaded.
            return mytask if fake_clock['t'] < 0.3 else auth_href

    with pytest.raises(AuthBlocked, match='EWS session'):
        kkp_ews._wait_url_quiet(Page(), lambda: None)


def test_wait_url_quiet_refuses_persistent_generic_navigation(fake_clock):
    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def evaluate(self, script, payload=None):
            raise PlaywrightError(
                'Page.evaluate: Execution context was destroyed, most likely because of a navigation')

    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews._wait_url_quiet(Page(), lambda: None)
    # Bounded by the settle limit on the fake clock, not an infinite wait.
    assert fake_clock['t'] >= kkp_ews._URL_SETTLE_LIMIT_SECONDS


def test_wait_url_quiet_does_not_widen_auth_origins(fake_clock):
    # Only the real Satu origin and the EWS /auth shell are auth drift; an
    # unrelated settled route is generic refusal, never a credential offer.
    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def evaluate(self, script, payload=None):
            return 'https://other.example.invalid/somewhere'

    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews._wait_url_quiet(Page(), lambda: None)


def test_my_task_evaluate_checks_stop_after_gate_before_dispatch(monkeypatch):
    # A cancellation during the settle wait must not dispatch the list read:
    # Stop is checked again immediately before page.evaluate.
    monkeypatch.setattr(kkp_ews, '_wait_url_quiet', lambda page, check_cancel: None)

    def must_not_evaluate(script, payload=None):
        pytest.fail('page.evaluate must not run after Stop')

    page = SimpleNamespace(evaluate=must_not_evaluate)

    def check_cancel():
        raise RuntimeError('stopped')

    with pytest.raises(RuntimeError, match='stopped'):
        kkp_ews._my_task_evaluate(page, 'script', {}, check_cancel)


def test_my_task_scan_refuses_empty_and_invalid_lists(fake_clock):
    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def __init__(self, reply):
            self.reply = reply

        def evaluate(self, script, payload=None):
            if script == '() => location.href':
                return self.url
            return self.reply

    # One declared page with no rows contradicts the pagination convention.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page({'result': [], 'totalPages': 1, 'totalRows': 0}), lambda: None)
    with pytest.raises(EwsRefused, match='my_task_empty'):
        kkp_ews.list_my_task_cases(Page({'result': [], 'totalPages': 0, 'totalRows': 0}), lambda: None)
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page({'result': [{'caseID': 'bad', 'caseId': 'bad'}]}), lambda: None)
    with pytest.raises(AuthBlocked):
        kkp_ews.list_my_task_cases(Page({'error': 'session'}), lambda: None)
    with pytest.raises(AuthBlocked, match='case_binding'):
        kkp_ews.list_my_task_cases(Page({'error': 'case_binding'}), lambda: None)


def test_my_task_scan_refuses_pagination_drift_and_malformed_years(fake_clock):
    class Page:
        url = f'{kkp_ews.EWS_ORIGIN}/mytask'

        def __init__(self, replies):
            self.replies = list(replies)

        def evaluate(self, script, payload=None):
            if script == '() => location.href':
                return self.url
            return self.replies.pop(0)

    def row(case_id, uuid=CASE_UUID):
        return {'caseID': uuid, 'caseId': case_id, 'caseStatus': 'WORKING PAPER READY',
                'assignmentDocNumber': 'C001'}

    def summary(*, uuid=CASE_UUID, tin='0000000000000001', name='Synthetic WP',
                year='2025', workbook=(2025,)):
        return {'caseID': uuid, 'tin': tin, 'taxpayerName': name, 'taxYear': year,
                'workbookYears': list(workbook)}

    # Genuine multipage scan keeps both verified cases.
    page = Page([
        {'result': [row(CASE_ID), row('b' * 24, '22222222-3333-4444-8555-666666666666')],
         'totalPages': 2, 'totalRows': 3},
        {'result': [row('c' * 24, '33333333-4444-5555-8666-777777777777')],
         'totalPages': 2, 'totalRows': 3},
        summary(),
        summary(uuid='22222222-3333-4444-8555-666666666666', tin='0000000000000002', name='Other WP'),
        summary(uuid='33333333-4444-5555-8666-777777777777', tin='0000000000000003', name='Third WP'),
    ])
    options = kkp_ews.list_my_task_cases(page, lambda: None, page_size=2)
    assert [option['tin'] for option in options] == ['0000000000000001', '0000000000000002',
                                                     '0000000000000003']

    # A second page that drops the promised rows can never look verified.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID)], 'totalPages': 2, 'totalRows': 2},
            {'result': [], 'totalPages': 0, 'totalRows': 2},
        ]), lambda: None, page_size=1)
    # A changed totalRows between pages is a drift refusal.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID)], 'totalPages': 2, 'totalRows': 2},
            {'result': [row('b' * 24)], 'totalPages': 2, 'totalRows': 3},
        ]), lambda: None, page_size=1)
    # Two full pages cannot satisfy a declared single row: pages must equal
    # ceil(totalRows / pageSize), so this counterexample is refused outright.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID), row('b' * 24)], 'totalPages': 2, 'totalRows': 1},
        ]), lambda: None, page_size=2)
    # A page count that cannot hold the declared rows is refused.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID), row('b' * 24)], 'totalPages': 2, 'totalRows': 5},
        ]), lambda: None, page_size=2)
    # The explicit empty convention (pages == 0, totalRows == 0, no rows)
    # verifies but is reported as an empty My Task list.
    with pytest.raises(EwsRefused, match='my_task_empty'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [], 'totalPages': 0, 'totalRows': 0},
        ]), lambda: None)
    # A declared empty list that still carries rows is refused.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID)], 'totalPages': 0, 'totalRows': 0},
        ]), lambda: None)
    # Hex case variants of the same identity are duplicates.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID), row('B' * 24, CASE_UUID.upper())],
             'totalPages': 1, 'totalRows': 2},
        ]), lambda: None)
    # A repeated UUID paired with a different Mongo id is a contradiction.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID), row('c' * 24)], 'totalPages': 1, 'totalRows': 2},
        ]), lambda: None)
    # A repeated Mongo id paired with a different UUID is a contradiction.
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(Page([
            {'result': [row(CASE_ID), row(CASE_ID, '22222222-3333-4444-8555-666666666666')],
             'totalPages': 1, 'totalRows': 2},
        ]), lambda: None)
    # A summary with a mismatched case identity is never offered.
    page = Page([
        {'result': [row(CASE_ID)], 'totalPages': 1, 'totalRows': 1},
        summary(uuid='99999999-9999-9999-8999-999999999999'),
    ])
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(page, lambda: None)
    # Non-integer workbook years cannot establish the fallback year.
    page = Page([
        {'result': [row(CASE_ID)], 'totalPages': 1, 'totalRows': 1},
        summary(year=None, workbook=['2025']),
    ])
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(page, lambda: None)


def test_worker_refuses_scope_that_disagrees_with_selected_case(tmp_path, monkeypatch):
    option = {**MY_TASK_OPTION, 'taxpayer_name': 'Other WP', 'tax_year': '2024'}
    monkeypatch.setattr(kkp_ews, 'open_ews_mytask', lambda *args, **kwargs: None)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: None)
    monkeypatch.setattr(kkp_ews, 'list_my_task_cases', lambda page, check: [option])
    monkeypatch.setattr(EwsReader, 'inventory', lambda reader: _case([]))
    monkeypatch.setattr(EwsReader, 'case_scope', lambda reader, downloads, *, inventory: _scope(tmp_path))
    page = SimpleNamespace()
    context_stub = SimpleNamespace(pages=[page], close=lambda: None)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context_stub))
    events = []
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace', '7' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    ) == 3
    terminal = events[-1]
    assert terminal['status'] == 'BLOCKED' and terminal['output'] is None
    assert not (tmp_path / '0000000000000001 - Synthetic WP' / '2025' / 'KKP EWS').exists()


def test_my_task_reads_refuse_oversized_and_redirected_responses(context):
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': 'synthetic', 'url': kkp_ews.EWS_ORIGIN + '/'}])
    huge = 'x' * (kkp_ews._MYTASK_BYTE_LIMIT + 1)

    def serve(route):
        request = route.request
        parts = urlsplit(request.url)
        if parts.path == '/mytask':
            route.fulfill(body='<main>My Tasks</main>', content_type='text/html')
        elif parts.path == '/api/v1/my-task' and 'redirect' in (request.headers.get('x-synthetic') or ''):
            route.fulfill(status=302, headers={'Location': '/elsewhere'})
        elif parts.path == '/api/v1/my-task':
            route.fulfill(body=json.dumps({'result': [], 'totalPages': 0, 'totalRows': 0}) + huge,
                          content_type='application/json')
        else:
            route.abort()

    context.route('**/*', serve)
    page = context.new_page()
    page.goto(f'{kkp_ews.EWS_ORIGIN}/mytask', wait_until='domcontentloaded')
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(page, lambda: None)
    page.route('**/api/v1/my-task*',
               lambda route: route.fulfill(status=302, headers={'Location': '/elsewhere'}))
    with pytest.raises(EwsRefused, match='my_task'):
        kkp_ews.list_my_task_cases(page, lambda: None)


def test_select_case_accepts_only_scanned_url_and_handles_cancel():
    options = [MY_TASK_OPTION]
    progress = SimpleNamespace(percent=0)

    class Channel:
        def __init__(self, reply):
            self.reply = reply
            self.asked = []

        def request(self, kind, payload, percent):
            self.asked.append((kind, payload))
            return self.reply

    channel = Channel({'case': URL})
    assert kkp_ews._select_case(channel, options, progress) == (EwsCase.parse(URL), options[0])
    assert channel.asked == [('case', {'cases': [
        {key: options[0][key] for key in ('url', 'taxpayer_name', 'tax_year', 'case_number')}]})]
    assert kkp_ews._select_case(Channel({'case': ''}), options, progress) is None
    with pytest.raises(EwsRefused, match='selection'):
        kkp_ews._select_case(Channel({'case': URL.replace(CASE_ID, 'a' * 24)}), options, progress)
    with pytest.raises(EwsRefused, match='selection_response'):
        kkp_ews._select_case(Channel({'case': 1}), options, progress)


def test_worker_cancels_when_case_selection_is_declined(tmp_path, monkeypatch):
    _fake_my_task(monkeypatch)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: pytest.fail('no case opened'))
    page = SimpleNamespace()
    context_stub = SimpleNamespace(pages=[page], close=lambda: None)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context_stub))
    events = []
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace', '9' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(url=''),
    ) == 4
    assert events[-1]['status'] == 'CANCELLED' and events[-1]['output'] is None


def test_session_loss_after_inventory_publishes_only_the_monitor(tmp_path):
    def expired(name, path):
        raise AuthBlocked('synthetic expiry')

    location, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]), expired, tmp_path,
        'f' * 32, lambda: None, lambda *args: None, scope=_scope(tmp_path),
    )
    assert (saved, total) == (0, 1)
    assert valid_kkp_ews_output(location, tmp_path, 'f' * 32, _scope(tmp_path).parent)
    assert {entry.name for entry in location.iterdir()} == {'monitor.xlsx'}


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
            check_cancel, lambda *args: None, scope=_scope(tmp_path), before_publish=browser_teardown,
        )
    assert not list(_scope(tmp_path).iterdir())


def test_controller_output_layout_rejects_directory_reparse_points(tmp_path, monkeypatch):
    job = '1' * 32
    scope = _scope(tmp_path)
    output = kkp_ews_output(scope, job)
    badan = output / 'SPT Badan'
    badan.mkdir(parents=True)
    workbook = badan / BADAN
    workbook.touch()
    (output / 'monitor.xlsx').touch()
    assert valid_kkp_ews_output(output, tmp_path, job, scope.parent)

    actual_lstat = Path.lstat

    for target in (badan, workbook):
        def redirected(path, *args, _target=target, **kwargs):
            attributes = actual_lstat(path, *args, **kwargs)
            if path == _target:
                return SimpleNamespace(st_mode=attributes.st_mode,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return attributes

        monkeypatch.setattr(Path, 'lstat', redirected)
        assert not valid_kkp_ews_output(output, tmp_path, job, scope.parent)


@pytest.mark.parametrize('legacy', [False, True])
def test_controller_output_layout_rejects_empty_or_unexpected_entries(tmp_path, legacy):
    job = '1' * 32
    scope = _scope(tmp_path)
    if legacy:
        output = scope / '20251201-100000-000000-111111111111-kkp-ews' / 'KKP EWS' / job
    else:
        output = kkp_ews_output(scope, job)
    output.mkdir(parents=True)
    (output / 'monitor.xlsx').touch()
    assert valid_kkp_ews_output(output, tmp_path, job, scope.parent)

    empty = output / 'SPT PPh 21'
    empty.mkdir()
    assert not valid_kkp_ews_output(output, tmp_path, job, scope.parent)
    empty.rmdir()

    unexpected = output / 'Other'
    unexpected.mkdir()
    assert not valid_kkp_ews_output(output, tmp_path, job, scope.parent)
    unexpected.rmdir()

    file_as_folder = output / 'SPT Badan'
    file_as_folder.touch()
    assert not valid_kkp_ews_output(output, tmp_path, job, scope.parent)
    file_as_folder.unlink()

    badan = output / 'SPT Badan'
    badan.mkdir()
    (badan / 'notes.txt').touch()
    assert not valid_kkp_ews_output(output, tmp_path, job, scope.parent)
    (badan / 'notes.txt').unlink()
    (badan / BADAN).touch()
    assert valid_kkp_ews_output(output, tmp_path, job, scope.parent)


def test_stop_after_worker_exit_preserves_the_verified_publication(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    events = []
    controller = jobs.JobController(tmp_path / 'workspace', events.append)
    controller.active = True
    controller.operation = 'kkp_ews'
    controller.job_id = '2' * 32
    controller.process = SimpleNamespace(poll=lambda: 0, returncode=0, stdin=None, stdout=None, stderr=None)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    output = kkp_ews_output(_scope(tmp_path), controller.job_id)
    badan = output / 'SPT Badan'
    badan.mkdir(parents=True)
    (badan / BADAN).touch()
    (output / 'monitor.xlsx').touch()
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
        tmp_path, '3' * 32, lambda: None, lambda *args: None, scope=_scope(tmp_path),
    )
    assert (saved, total) == (0, 1)
    assert records == [
        ('kkp_ews.inventory', {'job_id': '3' * 32, 'total': 1, 'eligible': 1, 'pending': 0,
                               'unsupported': 0, 'period_unparsed': 1}),
        ('kkp_ews.file_failed', {'job_id': '3' * 32, 'ordinal': 1, 'kkp_ews_failure': reason}),
    ]
    assert kkp_ews.diagnostics._safe_fields({'ordinal': 1, 'kkp_ews_failure': reason}) == {
        'ordinal': 1, 'kkp_ews_failure': reason,
    }


def test_inventory_diagnostics_separate_eligible_pending_and_unsupported(tmp_path, monkeypatch):
    records = []
    monkeypatch.setattr(
        kkp_ews.diagnostics, 'record',
        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))),
    )
    _, saved, total = collect_ews(
        EwsCase.parse(URL),
        _case([
            _row('PPh Badan', BADAN, period='01122025'),
            _row('PPh Pasal 23', 'unparsed.xlsm', period='012024-012025'),
            _row('PPh Pasal 21', None),
            _row('PPN', ''),
            _row('Unrelated tax', 'ignored.xlsm'),
        ]),
        lambda name, path: path.write_bytes(_book()),
        tmp_path, 'a' * 32, lambda: None, lambda *args: None, scope=_scope(tmp_path),
    )
    assert (saved, total) == (2, 4)
    assert records == [
        ('kkp_ews.inventory', {'total': 5, 'eligible': 2, 'pending': 2, 'unsupported': 1, 'period_unparsed': 1}),
    ]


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


def test_scope_refuses_unrelated_or_non_year_directories(tmp_path):
    scope = _scope(tmp_path)
    assert kkp_ews_scope(tmp_path, scope) == scope
    for wrong in (tmp_path, scope.parent, scope / 'extra', tmp_path / 'other' / '2025'):
        with pytest.raises((OSError, ValueError)):
            kkp_ews_scope(tmp_path, wrong)


def test_all_five_types_publish_originals_and_monitor(tmp_path):
    rows = [
        *[_row(tax, f'original-{i}.xlsm') for i, tax in enumerate((
            'PPh Badan', 'PPh Pasal 21', 'PPh Pasal 23', 'PPh Pasal 4 Ayat (2)', 'PPN'))],
        _row('PPh Pasal 21', 'original-5.xlsm'),
    ]
    scope = _scope(tmp_path)
    output, saved, total = collect_ews(
        EwsCase.parse(URL), _case(rows), lambda name, path: path.write_bytes(_book()),
        tmp_path, '4' * 32, lambda: None, lambda *args: None, scope=scope,
    )
    assert (saved, total) == (6, 6)
    assert valid_kkp_ews_output(output, tmp_path, '4' * 32, scope.parent)
    assert output == scope / 'KKP EWS'
    populated = {'SPT Badan': 1, 'SPT PPh 21': 2, 'SPT PPh 23': 1, 'SPT PPh 4 ayat 2': 1, 'SPT PPN': 1}
    assert {entry.name for entry in output.iterdir()} == set(populated) | {'monitor.xlsx'}
    assert {name: len(list((output / name).glob('*.xlsm'))) for name in populated} == populated
    with _monitor(output / 'monitor.xlsx') as monitor:
        sheet = monitor['Monitor']
        assert [row[2] for row in sheet.iter_rows(min_row=2, values_only=True)] == [
            'PPh Badan', 'PPh Pasal 21', 'PPh Pasal 23', 'PPh Pasal 4 ayat 2 Final', 'PPN', 'PPh Pasal 21']


def test_manual_login_temporarily_uses_visible_browser_then_resumes_headless(tmp_path, monkeypatch):
    launches, opened, closed, collected, events = [], [], [], [], []
    scope = _scope(tmp_path)
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: tmp_path)

    def launch(*args, **kwargs):
        hidden = kwargs['headless']
        launches.append(hidden)
        page = SimpleNamespace(hidden=hidden)
        return SimpleNamespace(pages=[page], close=lambda: closed.append(hidden))

    def open_mytask(page, account, on_login, check_cancel, **kwargs):
        opened.append((page.hidden, kwargs.get('allow_manual', True)))
        if len(opened) == 1:
            raise kkp_ews.EwsManualLoginRequired('synthetic challenge')
        if not page.hidden:
            on_login()

    case_opened = []

    def open_case(page, case, account, on_login, check_cancel, **kwargs):
        case_opened.append((page.hidden, case.url, kwargs.get('allow_manual', True)))

    def inventory(reader):
        assert reader.page.hidden
        return _case([])

    def collect(*args, **kwargs):
        collected.append(kwargs['scope'])
        return kkp_ews_output(scope, '5' * 32), 0, 0

    monkeypatch.setattr(kkp_ews, 'open_ews_mytask', open_mytask)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', open_case)
    monkeypatch.setattr(kkp_ews, 'list_my_task_cases', lambda page, check: [MY_TASK_OPTION])
    monkeypatch.setattr(EwsReader, 'inventory', inventory)
    monkeypatch.setattr(EwsReader, 'case_scope', lambda reader, downloads, *, inventory: scope)
    monkeypatch.setattr(kkp_ews, 'collect_ews', collect)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace',
        '5' * 32, 'msedge', events.append, lambda: None, headless=True,
        playwright_factory=lambda: nullcontext(engine), requests=_CaseChannel(),
    ) == 0
    assert launches == [True, False, True]
    assert opened == [(True, False), (False, True), (True, False)]
    assert case_opened == [(True, URL, False)]
    assert collected == [scope]
    assert len([event for event in events if event['type'] == 'login_required']) == 1
    assert closed and events[-1]['status'] == 'COMPLETE'


def test_ews_covers_every_generator_catalog_object_without_duplicate_shared_tax():
    from spt_desktop.kkp_catalog import load_bundled_catalog
    from spt_desktop.kkp_plan import TAXES

    catalog = load_bundled_catalog()
    assert set(catalog) == set(TAXES)
    labels = sorted({obj for worksheets in catalog.values()
                     for objects in worksheets.values() for obj in objects})
    rows = [_row(label, f'object-{i}.xlsm') for i, label in enumerate(labels)]
    plans, missing = plan_ews_downloads(EwsCase.parse(URL), _case(rows), catalog=catalog)
    assert len(plans) == len(labels)
    assert missing == 0
    assert all(row.folder in KKP_EWS_FOLDERS for row in plans)
    assert [row.tax for row in plans].count('PPh Pasal 26') == 1
    assert any(row.tax == 'PPnBM' for row in plans)
    assert {row.tax for row in plans} >= {
        'PPh Pasal 15', 'PPh Pasal 15 Final', 'PPh Pasal 19 Final',
        'PPh Pasal 21', 'PPh Pasal 21 Final', 'PPh Pasal 22',
        'PPh Pasal 22 Final', 'PPh Pasal 23', 'PPh Pasal 26',
        'PPh Pasal 4 ayat 2 Final', 'PPN', 'PPnBM', 'PPh Badan'}


def test_ews_uses_refreshed_generator_catalog_not_independent_tax_allowlist():
    catalog = {'unifikasi': {'Synthetic worksheet': ['Pajak Penghasilan Pasal 23']}}
    plans, missing = plan_ews_downloads(EwsCase.parse(URL), _case([
        _row('PPh Pasal 23', 'included.xlsm'),
        _row('PPh Pasal 22', 'not-in-catalog.xlsm'),
        _row('PPN', 'not-in-spt-list.xlsm'),
    ]), catalog=catalog)
    assert [(row.filename, row.tax) for row in plans] == [('included.xlsm', 'PPh Pasal 23')]
    assert missing == 0


def test_ews_refuses_empty_catalog_instead_of_claiming_complete():
    with pytest.raises(EwsRefused, match='catalog'):
        plan_ews_downloads(EwsCase.parse(URL), _case([]), catalog={})


def test_ews_refuses_ambiguous_catalog_caption_instead_of_dropping_rows():
    from spt_desktop.kkp_catalog import load_bundled_catalog

    assert all(route is not None for route in kkp_ews._catalog_routes(load_bundled_catalog()).values())
    ambiguous = {
        'pph21': {'Synthetic A': ['Objek Ambigu']},
        'unifikasi': {'Synthetic B': ['Objek Ambigu', 'Pajak Penghasilan Pasal 23']},
    }
    for origin in ('ambiguous.xlsm', None):
        with pytest.raises(EwsRefused, match='catalog'):
            plan_ews_downloads(EwsCase.parse(URL), _case([_row('Objek Ambigu', origin)]), catalog=ambiguous)
    plans, pending = plan_ews_downloads(
        EwsCase.parse(URL),
        _case([_row('PPh Pasal 23', 'included.xlsm'), _row('Unrelated tax', 'ignored.xlsm')]),
        catalog=ambiguous,
    )
    assert [(row.filename, row.tax) for row in plans] == [('included.xlsm', 'PPh Pasal 23')]
    assert pending == 0


def test_worker_reports_catalog_refusal_boundary_and_dedicated_message(tmp_path, monkeypatch):
    from spt_desktop.event_messages import MESSAGES, annotate_message

    records, events = [], []
    scope = _scope(tmp_path)
    monkeypatch.setattr(
        kkp_ews.diagnostics, 'record',
        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))),
    )
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: tmp_path)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: None)
    monkeypatch.setattr(EwsReader, 'inventory', lambda reader: _case([]))
    monkeypatch.setattr(EwsReader, 'case_scope', lambda reader, downloads, *, inventory: scope)
    monkeypatch.setattr(kkp_ews, 'load_catalog', lambda root: {})
    page = SimpleNamespace()
    context_stub = SimpleNamespace(pages=[page], close=lambda: None)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *args, **kwargs: context_stub))
    _fake_my_task(monkeypatch)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: None)
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace', 'e' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    ) == 3
    blocked = [fields for event, fields in records
               if event == 'kkp_ews.boundary' and fields.get('kkp_ews_outcome') == 'blocked']
    assert blocked == [{
        'operation': 'kkp_ews', 'kkp_ews_boundary': 'publication',
        'kkp_ews_outcome': 'blocked', 'kkp_ews_failure': 'catalog',
    }]
    terminal = events[-1]
    assert terminal['status'] == 'BLOCKED'
    assert terminal['output'] is None
    assert terminal['message'] == MESSAGES['kkp_ews.catalog'].fallback
    assert annotate_message(terminal, 'kkp_ews')['message_code'] == 'kkp_ews.catalog'


@pytest.mark.parametrize('period, year', [
    ('01122025', 2025), ('102024-092025', 2024), ('012025-122025', 2025),
    ('01012025', 2025), ('122024-012025', 2024),
])
def test_period_start_year(period, year):
    assert kkp_ews.parse_ews_period(period)[0][0] == year


@pytest.mark.parametrize('raw, expected', [
    ('01012025', 'Januari 2025'),
    ('02022025', 'Februari 2025'),
    ('12122025', 'Desember 2025'),
    ('01122025', 'Januari - Desember 2025'),
    ('012025-062025', 'Januari - Juni 2025'),
    ('102024-092025', 'Oktober 2024 - September 2025'),
    ('012024-012025', '012024-012025'),
    (' 03032025 ', 'Maret 2025'),
    ('=SUM(A1)', '=SUM(A1)'),
    (None, ''),
    ('', ''),
    ('   ', ''),
    (2025, ''),
    ('bad\x00period', ''),
    ('0' * 65, ''),
])
def test_row_period_labels_and_safe_fallbacks(raw, expected):
    assert kkp_ews._parse_row_period(raw)[0] == expected


def test_monitor_preserves_literal_period_and_blank_cell_borders(tmp_path):
    case = EwsCase.parse(URL)
    inventory = _case([
        _row('PPh Badan', 'annual.xlsm', period='102024-092025'),
        _row('PPh Pasal 21', 'literal.xlsm', period='=SUM(A1)'),
        _row('PPN', 'missing-period.xlsm'),
    ])
    folder, saved, total = collect_ews(
        case, inventory, lambda name, path: path.write_bytes(_book()),
        tmp_path, 'd' * 32, lambda: None, lambda *args: None, scope=_scope(tmp_path),
    )
    assert (saved, total) == (3, 3)
    assert (folder / 'SPT Badan' / 'Oktober 2024 - September 2025.xlsm').is_file()
    assert (folder / 'SPT PPh 21' / 'literal.xlsm').is_file()
    assert (folder / 'SPT PPN' / 'missing-period.xlsm').is_file()
    with _monitor(folder / 'monitor.xlsx') as monitor:
        sheet = monitor['Monitor']
        assert [tuple(row) for row in sheet.iter_rows(values_only=True)] == [
            ('no', 'file name', 'Jenis Pajak', 'Masa Pajak'),
            (1, 'annual.xlsm', 'PPh Badan', 'Oktober 2024 - September 2025'),
            (2, 'literal.xlsm', 'PPh Pasal 21', '=SUM(A1)'),
            # A blank period round-trips as None; the resume reader normalizes it to ''.
            (3, 'missing-period.xlsm', 'PPN', None),
        ]
        literal = sheet.cell(row=3, column=4)
        assert literal.data_type == 's'
        blank = sheet.cell(row=4, column=4)
        assert (blank.value or '') == ''
        assert all(side.style == 'thin' for side in
                   (blank.border.left, blank.border.right, blank.border.top, blank.border.bottom))


@pytest.mark.parametrize('period', [
    '', '2025', '00122025', '13122025', '12012025', '102025-092024',
    '012024-122025', '102024-132025', '01122025abc', '01121899',
])
def test_invalid_period_refused(period):
    with pytest.raises(EwsRefused, match='period'):
        kkp_ews.parse_ews_period(period)


@pytest.mark.parametrize('values', [
    ['01122025', '102024-092025'], ['01122025', 'invalid'], ['13202025'],
])
def test_ambiguous_or_invalid_rendered_period_refused(values):
    page = SimpleNamespace(url=URL, evaluate=lambda *_: {'periods': values, 'npwps': ['0000000000000001'], 'names': ['Synthetic WP']})
    with pytest.raises(EwsRefused, match='period'):
        EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(Path('Downloads'))


def test_year_folder_created_only_under_selected_taxpayer(tmp_path):
    taxpayer = _scope(tmp_path).parent
    year = taxpayer / '2024'
    assert not year.exists()
    output, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
        lambda name, path: path.write_bytes(_book()), tmp_path, '6' * 32,
        lambda: None, lambda *args: None, scope=year,
    )
    assert (saved, total) == (1, 1)
    assert output.parent == year
    assert valid_kkp_ews_output(output, tmp_path, '6' * 32, taxpayer)
    other = tmp_path / '0000000000000002 - Other WP'
    other.mkdir()
    assert not valid_kkp_ews_output(output, tmp_path, '6' * 32, other)


@pytest.mark.parametrize('npwps,names', [
    ([], ['Synthetic WP']), (['000000000000001'], ['Synthetic WP']),
    (['0000000000000001', '0000000000000002'], ['Synthetic WP']),
    (['0000000000000001'], ['Synthetic WP', 'Other WP']),
    (['0000000000000001'], ['']),
])
def test_automatic_scope_refuses_missing_or_ambiguous_identity(tmp_path, npwps, names):
    with pytest.raises(EwsRefused, match='taxpayer'):
        kkp_ews._scope_from_fields(tmp_path, kkp_ews._metadata_fields({
            'npwps': npwps, 'names': names, 'periods': ['01122025'],
        }))
    assert not list(tmp_path.iterdir())


def test_automatic_scope_uses_same_taxpayer_sanitization_as_spt(tmp_path):
    assert kkp_ews._scope_from_fields(tmp_path, kkp_ews._metadata_fields({
        'npwps': ['0000000000000001'], 'names': ['Synthetic / WP'],
        'periods': ['102024-092025'],
    })) == tmp_path / '0000000000000001 - Synthetic _ WP' / '2024'


def _existing_spt(year_folder, name, *, npwp='0000000000000001', year=2025, basis='period', taxpayer_name='Synthetic WP'):
    from coretax import export_workbook
    result = year_folder / name
    result.mkdir(parents=True)
    export_workbook({'npwp': npwp, 'year': year, 'year_basis': basis,
                     'taxpayer_name': taxpayer_name, 'complete': True,
                     'records': [], 'errors': [], 'audit': []},
                    result / 'resume.xlsx', include_details=False)
    return result


def test_ews_reuses_same_verified_spt_destination_as_faktur(tmp_path):
    scope = _scope(tmp_path)
    actual = tmp_path / '0000000000000001 - Existing WP' / '2025'
    older = _existing_spt(actual, '20251201-100000-000000-abcd', taxpayer_name='Existing WP')
    newest = _existing_spt(actual, '20251202-100000-000000-efgh', taxpayer_name='Existing WP')
    previous = (newest / 'resume.xlsx').read_bytes()
    existing_faktur = actual / 'Detail Faktur'
    existing_faktur.mkdir()
    marker = existing_faktur / 'Audit_Faktur.csv'
    marker.write_bytes(b'unchanged')
    destination, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
        lambda name, path: path.write_bytes(_book()), tmp_path, '7' * 32,
        lambda: None, lambda *args: None, scope=scope,
    )
    assert destination == actual / 'KKP EWS'
    assert (saved, total) == (1, 1)
    assert valid_kkp_ews_output(destination, tmp_path, '7' * 32)
    with pytest.raises(FileExistsError, match='replacement consent'):
        collect_ews(EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
                    lambda *_: pytest.fail('Existing output must be retained'),
                    tmp_path, '8' * 32, lambda: None, lambda *args: None, scope=scope)
    assert (newest / 'resume.xlsx').read_bytes() == previous
    assert marker.read_bytes() == b'unchanged'
    assert not (older / 'KKP EWS').exists()
    assert not (newest / 'KKP EWS').exists()
    assert not (scope / 'KKP EWS').exists()


def test_partial_retry_verifies_and_keeps_original_workbook(tmp_path):
    inventory = _case([_row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21)])
    body = _book()

    def first(name, path):
        if name == PPH21:
            raise EwsRefused('response')
        path.write_bytes(body)

    scope = _scope(tmp_path)
    result, saved, total = collect_ews(
        EwsCase.parse(URL), inventory, first, tmp_path, 'a' * 32,
        lambda: None, lambda *args: None, scope=scope,
    )
    assert (saved, total) == (1, 2)
    original = result / 'SPT Badan' / BADAN
    previous = original.stat()
    assert original.read_bytes() == body

    retried, saved, total = collect_ews(
        EwsCase.parse(URL), inventory, lambda name, path: path.write_bytes(body),
        tmp_path, 'b' * 32, lambda: None, lambda *args: None, scope=scope,
    )
    assert (retried, saved, total) == (result, 2, 2)
    assert original.read_bytes() == body
    assert (original.stat().st_ino, original.stat().st_mtime_ns) == (previous.st_ino, previous.st_mtime_ns)
    assert (result / 'SPT PPh 21' / PPH21).read_bytes() == body
    with _monitor(result / 'monitor.xlsx') as monitor:
        sheet = monitor['Monitor']
        assert [row[1] for row in sheet.iter_rows(values_only=True)] == ['file name', BADAN, PPH21]


@pytest.mark.parametrize('decision', ['approve', 'decline', 'partial', 'install_failure'])
def test_repeat_complete_ews_replaces_only_after_consent_and_restores_on_failure(tmp_path, monkeypatch, decision):
    from coretax_browser import CaptureCancelled
    from spt_desktop import output

    case = EwsCase.parse(URL)
    inventory = _case([_row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21)])
    scope = _scope(tmp_path)
    old = _book()
    new = _book(workbook='<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                         '<sheets><sheet name="Changed" sheetId="1"/></sheets></workbook>')

    def publish(save, **options):
        return collect_ews(case, inventory, save, tmp_path, 'b' * 32, lambda: None,
                           lambda *args: None, scope=scope, **options)

    path, saved, total = publish(lambda name, target: target.write_bytes(old))
    assert (saved, total) == (2, 2)
    workbook = path / 'SPT Badan' / BADAN
    previous = {file.relative_to(path): (file.stat().st_ino, file.read_bytes())
                for file in path.rglob('*') if file.is_file()}
    asked = []

    def confirm(folder, files):
        assert folder == path
        assert {Path(name) for name in files} == previous.keys()
        assert workbook.read_bytes() == old
        asked.append(True)
        return decision != 'decline'

    def save(name, target):
        if decision == 'partial' and name == PPH21:
            raise EwsRefused('response')
        target.write_bytes(new)

    move = output._move_no_replace

    def move_with_failure(source, destination):
        if decision == 'install_failure' and destination == path and source.name.startswith('.spt-kkp-ews-'):
            raise OSError('synthetic publish failure')
        move(source, destination)

    monkeypatch.setattr(output, '_move_no_replace', move_with_failure)
    if decision == 'approve':
        assert publish(save, confirm_replacement=confirm) == (path, 2, 2)
        assert workbook.read_bytes() == new
        assert (path / 'SPT PPh 21' / PPH21).read_bytes() == new
    else:
        error = {'decline': CaptureCancelled, 'partial': EwsRefused, 'install_failure': OSError}[decision]
        with pytest.raises(error):
            publish(save, confirm_replacement=confirm)
        assert {file.relative_to(path): (file.stat().st_ino, file.read_bytes())
                for file in path.rglob('*') if file.is_file()} == previous
    assert asked == ([] if decision == 'partial' else [True])
    assert tuple(scope.iterdir()) == (path,)


def test_repeat_complete_ews_refuses_output_changed_after_consent(tmp_path):
    case = EwsCase.parse(URL)
    inventory = _case([_row('PPh Badan', BADAN)])
    scope = _scope(tmp_path)
    old = _book()
    new = _book(workbook='<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                         '<sheets><sheet name="Changed" sheetId="1"/></sheets></workbook>')
    path, saved, total = collect_ews(
        case, inventory, lambda name, target: target.write_bytes(old),
        tmp_path, 'b' * 32, lambda: None, lambda *args: None, scope=scope,
    )
    assert (saved, total) == (1, 1)
    workbook = path / 'SPT Badan' / BADAN

    def confirm(folder, files):
        assert folder == path
        workbook.write_bytes(old + b'external edit')
        return True

    with pytest.raises(EwsRefused):
        collect_ews(case, inventory, lambda name, target: target.write_bytes(new),
                    tmp_path, 'c' * 32, lambda: None, lambda *args: None, scope=scope,
                    confirm_replacement=confirm)

    assert workbook.read_bytes() == old + b'external edit'
    assert tuple(scope.iterdir()) == (path,)


@pytest.mark.parametrize('kind, reason', [
    ('changed_bytes', 'existing_output'),
    ('source_unavailable', 'existing_unverified'),
    ('reparse', 'existing_output'),
])
def test_partial_retry_refuses_unverifiable_original_and_preserves_result(tmp_path, monkeypatch, kind, reason):
    inventory = _case([_row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21)])
    body = _book()

    def first(name, path):
        if name == PPH21:
            raise EwsRefused('response')
        path.write_bytes(body)

    scope = _scope(tmp_path)
    result, _, _ = collect_ews(EwsCase.parse(URL), inventory, first, tmp_path, 'a' * 32,
                               lambda: None, lambda *args: None, scope=scope)
    original = result / 'SPT Badan' / BADAN
    if kind == 'changed_bytes':
        original.write_bytes(_book(
            workbook='<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                     '<sheets><sheet name="Edited" sheetId="1"/></sheets></workbook>',
        ))
    workbook_before = original.read_bytes()
    monitor_before = (result / 'monitor.xlsx').read_bytes()

    def recheck(name, path):
        if kind == 'source_unavailable':
            raise EwsRefused('transport')
        if kind == 'reparse':
            pytest.fail('Must refuse a reparse point before downloading')
        path.write_bytes(body)

    with monkeypatch.context() as patch:
        if kind == 'reparse':
            lstat = Path.lstat

            def reparse(candidate, *args, **kwargs):
                actual = lstat(candidate, *args, **kwargs)
                if candidate == original:
                    return SimpleNamespace(st_mode=actual.st_mode, st_size=actual.st_size,
                                           st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return actual

            patch.setattr(Path, 'lstat', reparse)
        with pytest.raises(EwsRefused, match=reason):
            collect_ews(EwsCase.parse(URL), inventory, recheck, tmp_path, 'b' * 32,
                        lambda: None, lambda *args: None, scope=scope)
    assert original.read_bytes() == workbook_before
    assert (result / 'monitor.xlsx').read_bytes() == monitor_before
    assert not (result / 'SPT PPh 21').exists()


def test_ews_retries_sharing_violation_in_scope_discovery(tmp_path, monkeypatch):
    from spt_desktop import output

    scope = _scope(tmp_path)
    _existing_spt(scope, '20251202-100000-000000-abcd')
    resolve = output._attachment_scope_folder
    attempts = []
    monkeypatch.setattr(kkp_ews.time, 'sleep', lambda delay: None)

    def sharing_violation(*args, **kwargs):
        attempts.append(None)
        if len(attempts) == 1:
            error = PermissionError(13, 'synthetic sharing violation')
            error.winerror = 32
            raise error
        return resolve(*args, **kwargs)

    monkeypatch.setattr(output, '_attachment_scope_folder', sharing_violation)
    _, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
        lambda name, path: path.write_bytes(_book()), tmp_path, 'a' * 32,
        lambda: None, lambda *args: None, scope=scope,
    )
    assert (saved, total) == (1, 1)
    assert len(attempts) >= 2


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows workbook file sharing')
def test_ews_can_read_resume_while_another_user_process_has_write_access(tmp_path):
    scope = _scope(tmp_path)
    receipt = _existing_spt(scope, '20251202-100000-000000-abcd') / 'resume.xlsx'
    before = receipt.read_bytes()
    # A writable handle models the share contract of an editor without
    # depending on Office, an administrator account, or private fixtures.
    with receipt.open('r+b'):
        _, saved, total = collect_ews(
            EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
            lambda name, path: path.write_bytes(_book()), tmp_path, 'a' * 32,
            lambda: None, lambda *args: None, scope=scope,
        )
    assert (saved, total) == (1, 1)
    assert receipt.read_bytes() == before


def test_retry_reconciles_workbooks_added_before_monitor_refresh(tmp_path):
    inventory = _case([_row('PPh Badan', BADAN), _row('PPh Pasal 21', PPH21)])
    body = _book()

    def first(name, path):
        if name == PPH21:
            raise EwsRefused('response')
        path.write_bytes(body)

    scope = _scope(tmp_path)
    result, _, _ = collect_ews(EwsCase.parse(URL), inventory, first, tmp_path, 'a' * 32,
                               lambda: None, lambda *args: None, scope=scope)
    already_added = result / 'SPT PPh 21' / PPH21
    already_added.parent.mkdir()
    already_added.write_bytes(body)
    identity = already_added.stat().st_ino
    _, saved, total = collect_ews(
        EwsCase.parse(URL), inventory, lambda name, path: path.write_bytes(body),
        tmp_path, 'b' * 32, lambda: None, lambda *args: None, scope=scope,
    )
    assert (saved, total) == (2, 2)
    assert already_added.stat().st_ino == identity
    assert already_added.read_bytes() == body
    with _monitor(result / 'monitor.xlsx') as monitor:
        sheet = monitor['Monitor']
        assert [row[1] for row in sheet.iter_rows(values_only=True)] == ['file name', BADAN, PPH21]


def test_transient_original_response_retries_once_and_preserves_exact_name(tmp_path, monkeypatch):
    requests = []
    monkeypatch.setattr(kkp_ews.time, 'sleep', lambda delay: None)

    def save(name, path):
        requests.append(name)
        if len(requests) == 1:
            raise EwsRefused('transient_response')
        path.write_bytes(_book())

    log_root = tmp_path / 'diagnostics'
    job = 'a' * 32
    with kkp_ews.diagnostics.session(log_root, 'worker', level='INFO') as session:
        _, saved, total = collect_ews(
            EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]), save,
            tmp_path, job, lambda: None, lambda *args: None, scope=_scope(tmp_path),
        )
        assert session.flush()
    assert (saved, total) == (1, 1)
    assert requests == [BADAN, BADAN]
    raw = '\n'.join(path.read_text(encoding='utf-8') for path in (log_root / 'logs').glob('diag-*.jsonl'))
    retries = [json.loads(line) for line in raw.splitlines() if 'kkp_ews.download_retry' in line]
    assert [(row['ordinal'], row['kkp_ews_failure']) for row in retries] == [(1, 'transient_response')]
    assert URL not in raw and BADAN not in raw and job not in raw


@pytest.mark.parametrize('wrong', [
    {'npwp': '0000000000000002'}, {'year': 2024}, {'basis': 'submission'},
])
def test_ews_refuses_mismatched_existing_spt_scope(tmp_path, wrong):
    scope = _scope(tmp_path)
    result = _existing_spt(scope, '20251202-100000-000000-abcd', **wrong)
    with pytest.raises(ValueError, match='scope differs'):
        collect_ews(EwsCase.parse(URL), _case([_row('PPh Badan', BADAN)]),
                    lambda *_: pytest.fail('Must validate scope before download'),
                    tmp_path, '9' * 32, lambda: None, lambda *args: None, scope=scope)
    assert not (result / 'KKP EWS').exists()


@pytest.mark.parametrize('body', [
    '<div>NPWP</div><div>0000000000000001</div><div>NAMA WAJIB PAJAK</div><div>PT SYNTHETIC - COMPANY</div><div>Periode:01122025</div>',
    '<pre>NPWP\n\n0000000000000001\nNAMA WAJIB PAJAK\n\nPT SYNTHETIC - COMPANY\nPeriode\n01122025</pre>',
    '<table><tr><td>NPWP</td><td>0000000000000001</td></tr><tr><td>NAMA WAJIB PAJAK</td><td>PT SYNTHETIC - COMPANY</td></tr><tr><td>Periode</td><td>01122025</td></tr></table>',
])
def test_ews_rendered_metadata_label_value_layouts(context, tmp_path, body):
    page = context.new_page()
    page.route(URL, lambda route: route.fulfill(body=body, content_type='text/html'))
    page.goto(URL)
    assert EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path) == (
        tmp_path / '0000000000000001 - PT SYNTHETIC - COMPANY' / '2025')


@pytest.mark.parametrize('reason', sorted(kkp_ews.diagnostics.ENUMS['kkp_ews_failure']))
def test_ews_boundary_diagnostics_allow_fixed_reason_only(reason):
    assert 'catalog' in kkp_ews.diagnostics.ENUMS['kkp_ews_failure']
    fields = {'kkp_ews_boundary': 'metadata', 'kkp_ews_outcome': 'blocked',
              'kkp_ews_failure': reason, 'npwp': 'private', 'url': 'private'}
    assert kkp_ews.diagnostics._safe_fields(fields) == {
        'kkp_ews_boundary': 'metadata', 'kkp_ews_outcome': 'blocked', 'kkp_ews_failure': reason,
    }


def test_inventory_case_identity_is_checked_before_metadata():
    reader = EwsReader(SimpleNamespace(), EwsCase.parse(URL), lambda: None)
    reader._get = lambda *_: {'result': {'caseID': 'unrelated'}}
    with pytest.raises(EwsRefused, match='case_binding'):
        reader.inventory()


@pytest.mark.parametrize('reply,expected_fields,reason', [
    ({'npwps': [], 'names': ['Synthetic WP'], 'periods': ['01122025']},
     ('missing', 'verified', 'verified'), 'taxpayer'),
    ({'npwps': ['0000000000000001'], 'names': [''], 'periods': ['01122025']},
     ('verified', 'empty', 'verified'), 'taxpayer'),
    ({'npwps': ['000000000000001'], 'names': ['Synthetic WP'], 'periods': ['01122025']},
     ('legacy_15_digits', 'verified', 'verified'), 'taxpayer'),
    ({'npwps': ['0000.0000.0000.0001'], 'names': ['Synthetic WP'], 'periods': ['01122025']},
     ('formatted_16_digits', 'verified', 'verified'), 'taxpayer'),
    ({'npwps': ['0000000000000001', '0000000000000002'],
      'names': ['Synthetic WP'], 'periods': ['01122025']},
     ('ambiguous', 'verified', 'verified'), 'taxpayer'),
    ({'npwps': ['0000000000000001'], 'names': ['Synthetic / WP', 'Synthetic ? WP'],
      'periods': ['01122025']}, ('verified', 'ambiguous', 'verified'), 'taxpayer'),
    ({'npwps': ['0000000000000001'], 'names': ['@@@'], 'periods': ['01122025']},
     ('verified', 'invalid_format', 'verified'), 'taxpayer'),
    ({'npwps': ['0000000000000001'], 'names': 'Synthetic WP', 'periods': ['01122025']},
     ('verified', 'malformed', 'verified'), 'taxpayer'),
    ({'npwps': ['0000000000000001'], 'names': ['Synthetic WP'], 'periods': ['2025']},
     ('verified', 'verified', 'invalid_format'), 'period'),
])
def test_ews_metadata_refusal_diagnoses_fields_without_identity(tmp_path, monkeypatch, reply,
                                                               expected_fields, reason):
    # External browser evaluation is replaced by a complete synthetic response.
    # The real resolver, diagnostic allowlist, refusal and filesystem stay active.
    records = []
    monkeypatch.setattr(kkp_ews.diagnostics, 'record',
                        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))))
    clock = iter((0, 11))
    monkeypatch.setattr(kkp_ews, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    page = SimpleNamespace(url=URL, evaluate=lambda *_: reply)
    with pytest.raises(EwsRefused, match=reason):
        EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path)
    assert records == [('kkp_ews.metadata', {
        'operation': 'kkp_ews', 'kkp_ews_metadata_shape': 'labels',
        'kkp_ews_npwp_state': expected_fields[0],
        'kkp_ews_name_state': expected_fields[1],
        'kkp_ews_period_state': expected_fields[2],
    })]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('reply,shape', [
    (None, 'invalid_reply'), ({'error': 'metadata'}, 'metadata_limit'),
    ({'error': 'case_binding'}, 'case_binding'),
])
def test_ews_metadata_diagnostic_distinguishes_source_shape(tmp_path, monkeypatch, reply, shape):
    records = []
    monkeypatch.setattr(kkp_ews.diagnostics, 'record',
                        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))))
    page = SimpleNamespace(url=URL, evaluate=lambda *_: reply)
    with pytest.raises(EwsRefused):
        EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path)
    assert records == [('kkp_ews.metadata', {
        'operation': 'kkp_ews', 'kkp_ews_metadata_shape': shape,
        'kkp_ews_npwp_state': 'unavailable', 'kkp_ews_name_state': 'unavailable',
        'kkp_ews_period_state': 'unavailable',
    })]
    assert not list(tmp_path.iterdir())


def test_ews_metadata_success_diagnoses_only_verified_states(tmp_path, monkeypatch):
    records = []
    monkeypatch.setattr(kkp_ews.diagnostics, 'record',
                        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))))
    reply = {'npwps': ['0000000000000001'], 'names': ['Synthetic WP'], 'periods': ['01122025']}
    page = SimpleNamespace(url=URL, evaluate=lambda *_: reply)
    assert EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path) == (
        tmp_path / '0000000000000001 - Synthetic WP' / '2025')
    assert records == [('kkp_ews.metadata', {
        'operation': 'kkp_ews', 'kkp_ews_metadata_shape': 'labels',
        'kkp_ews_npwp_state': 'verified', 'kkp_ews_name_state': 'verified',
        'kkp_ews_period_state': 'verified',
    })]



@pytest.mark.parametrize('body', [
    # Sanitized reconstruction of the EWS Informasi Penugasan two-column layout.
    '''<h2>INFORMASI PENUGASAN</h2><div style="display:flex">
       <div><label>NPWP</label></div><div><input disabled value="0000000000000001"></div>
       <div><label>NAMA WAJIB PAJAK</label></div><div><input readonly value="Synthetic WP"></div>
       </div><div>Periode:01122025</div>''',
    '''<label for="tax-id">NPWP</label><input id="tax-id" readonly value="0000000000000001">
       <label for="tax-name">NAMA WAJIB PAJAK</label><input id="tax-name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<div><label>NPWP<input readonly value="0000000000000001"></label></div>
       <div><label>NAMA WAJIB PAJAK<input disabled value="Synthetic WP"></label></div>
       <div>Periode:01122025</div>''',
])
def test_ews_scope_reads_explicit_visible_readonly_case_controls(context, tmp_path, monkeypatch, body):
    clock = iter((0, 11))
    monkeypatch.setattr(kkp_ews, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    page = context.new_page()
    page.route(URL, lambda route: route.fulfill(body=body, content_type='text/html'))
    page.goto(URL)
    assert EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path) == (
        tmp_path / '0000000000000001 - Synthetic WP' / '2025')


@pytest.mark.parametrize('body', [
    # The other taxpayer must not be chosen just because one input is valid.
    '''<label for="id1">NPWP</label><input id="id1" readonly value="0000000000000001">
       <label for="id2">NPWP</label><input id="id2" readonly value="0000000000000002">
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label for="id1">NPWP</label><input id="id1" readonly value="0000000000000001">
       <div>NPWP:0000000000000002</div>
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label for="id1">NPWP</label><input id="id1" readonly value="0000000000000001">
       <div>NPWP</div><div>0000000000000002</div>
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label for="id1">NPWP</label><input id="id1" hidden readonly value="0000000000000001">
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label for="id1">NPWP</label><input id="id1" value="0000000000000001">
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label for="id1">NPWP</label><input id="id1" readonly value="0000000000000001">
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <label for="other">NAMA WAJIB PAJAK</label><input id="other" value="Other WP">
       <div>Periode:01122025</div>''',
])
def test_ews_scope_refuses_unverified_or_conflicting_form_identity(context, tmp_path, monkeypatch, body):
    clock = iter((0, 11))
    monkeypatch.setattr(kkp_ews, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    page = context.new_page()
    page.route(URL, lambda route: route.fulfill(body=body, content_type='text/html'))
    page.goto(URL)
    with pytest.raises(EwsRefused, match='taxpayer'):
        EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path)
    assert not list(tmp_path.iterdir())

@pytest.mark.parametrize('body', [
    '''<div><span>NPWP</span></div><div><input id="case" readonly value="0000000000000001"></div>
       <label for="case">NOMOR KASUS</label>
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label>NPWP</label><input readonly aria-label="NOMOR KASUS" value="0000000000000001">
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
    '''<label for="id1">NPWP</label><input id="id1" readonly value="0000000000000001">
       <input id="id1" readonly value="0000000000000002">
       <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
       <div>Periode:01122025</div>''',
])
def test_ews_scope_refuses_controls_with_competing_binding(context, tmp_path, monkeypatch, body):
    clock = iter((0, 11))
    monkeypatch.setattr(kkp_ews, 'time', SimpleNamespace(monotonic=lambda: next(clock)))
    page = context.new_page()
    page.route(URL, lambda route: route.fulfill(body=body, content_type='text/html'))
    page.goto(URL)
    with pytest.raises(EwsRefused, match='taxpayer'):
        EwsReader(page, EwsCase.parse(URL), lambda: None).case_scope(tmp_path)
    assert not list(tmp_path.iterdir())

def test_ews_form_metadata_persists_only_safe_classifications(context, tmp_path):
    page = context.new_page()
    body = '''<label for="id1">NPWP</label><input id="id1" readonly value="0000000000000001">
              <label for="name">NAMA WAJIB PAJAK</label><input id="name" disabled value="Synthetic WP">
              <div>Periode:01122025</div>'''
    page.route(URL, lambda route: route.fulfill(body=body, content_type='text/html'))
    page.goto(URL)
    root = tmp_path / 'diagnostics'
    job = 'a' * 32
    with kkp_ews.diagnostics.session(root, 'worker') as session:
        reader = EwsReader(page, EwsCase.parse(URL), lambda: None, job_id=job)
        assert reader.case_scope(tmp_path / 'output') == (
            tmp_path / 'output' / '0000000000000001 - Synthetic WP' / '2025')
        kkp_ews.diagnostics.record('kkp_ews.metadata', job_id=job,
                                   kkp_ews_npwp_state='0000000000000001',
                                   kkp_ews_name_state='Synthetic WP',
                                   kkp_ews_period_state='01122025',
                                   kkp_ews_metadata_shape=URL)
        assert session.flush()
    raw = '\n'.join(file.read_text(encoding='utf-8') for file in (root / 'logs').glob('diag-*.jsonl'))
    assert all(private not in raw for private in (URL, '0000000000000001', 'Synthetic WP', '01122025', job))
    rows = [json.loads(line) for line in raw.splitlines() if line]
    first, second = [row for row in rows if row['event'] == 'kkp_ews.metadata']
    assert first['kkp_ews_metadata_shape'] == 'form_controls'
    assert first['kkp_ews_npwp_state'] == first['kkp_ews_name_state'] == first['kkp_ews_period_state'] == 'verified'
    assert first['job_ref'] == second['job_ref']
    assert not any(key.startswith('kkp_ews_') for key in second)


@pytest.mark.parametrize('scenario, header_ms, read_ms, succeeds', [
    ('slow_body', 250, 5000, True),
    ('stalled_body', 5000, 150, False),
    ('stalled_headers', 150, 5000, False),
])
def test_download_body_read_uses_separate_timeout_from_request_headers(
        context, tmp_path, monkeypatch, scenario, header_ms, read_ms, succeeds):
    book = _book()
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': 'synthetic', 'url': URL}])
    page = context.new_page()
    page.route(URL, lambda route: route.fulfill(body='<main>case</main>', content_type='text/html'))
    page.goto(URL)
    page.evaluate(r"""({scenario, bytes}) => {
        const data = new Uint8Array(bytes);
        const half = Math.floor(data.length / 2);
        window.fetch = (input, init) => {
            const href = new URL(input, location.origin).href;
            const signal = init?.signal;
            if (scenario === 'stalled_headers') {
                return new Promise((_, reject) => {
                    signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')));
                });
            }
            const stream = new ReadableStream({
                start(controller) {
                    let timer = null;
                    const abort = () => {
                        if (timer !== null) clearTimeout(timer);
                        controller.error(new DOMException('Aborted', 'AbortError'));
                    };
                    if (signal?.aborted) {
                        abort();
                        return;
                    }
                    signal?.addEventListener('abort', abort, {once: true});
                    controller.enqueue(data.slice(0, half));
                    if (scenario === 'slow_body') {
                        timer = setTimeout(() => {
                            if (signal?.aborted) return;
                            controller.enqueue(data.slice(half));
                            controller.close();
                        }, 450);
                    }
                },
            });
            const response = new Response(stream, {status: 200});
            Object.defineProperty(response, 'url', {value: href});
            return Promise.resolve(response);
        };
    }""", {'scenario': scenario, 'bytes': list(book)})
    monkeypatch.setattr(kkp_ews, '_REQUEST_TIMEOUT_MS', header_ms)
    monkeypatch.setattr(kkp_ews, '_WORKBOOK_READ_TIMEOUT_MS', read_ms)
    destination = tmp_path / BADAN
    reader = EwsReader(page, EwsCase.parse(URL), lambda: None)
    if succeeds:
        reader.save(BADAN, destination)
        assert destination.read_bytes() == book
    else:
        with pytest.raises(EwsRefused, match='transport'):
            reader.save(BADAN, destination)
        assert not destination.exists()


def test_worker_ews_replacement_consent_uses_the_private_channel(tmp_path, monkeypatch):
    asked = []

    class Channel:
        def request(self, kind, payload, percent):
            asked.append((kind, payload, percent))
            return {'overwrite': True}

    class Reader:
        def __init__(self, page, case, check_cancel, job_id=None):
            pass

        def inventory(self):
            return []

        def case_scope(self, downloads, inventory=None):
            return _scope(Path(downloads))

        def save(self, name, destination):
            raise AssertionError('collect_ews is stubbed')

    def collect(case, inventory, save, downloads, job_id, check_cancel, progress, *, scope,
                before_publish, catalog, unblock, on_unblock_failed, confirm_replacement):
        assert confirm_replacement is not None
        assert confirm_replacement(downloads / 'SPT Badan', ['SPT Badan/Januari - Desember 2025.xlsm']) is True
        return downloads / 'SPT Badan', 1, 1

    page = SimpleNamespace()
    context = SimpleNamespace(pages=[page], close=lambda: None)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context))
    monkeypatch.setattr(kkp_ews, 'temporary_profile', lambda root, name: nullcontext(tmp_path))
    monkeypatch.setattr(kkp_ews, 'system_ca_manager', lambda playwright: playwright)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *a, **kw: None)
    monkeypatch.setattr(kkp_ews, 'EwsReader', Reader)
    monkeypatch.setattr(kkp_ews, 'load_catalog', lambda root: {})
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: tmp_path)
    monkeypatch.setattr(kkp_ews, 'collect_ews', collect)
    _fake_my_task(monkeypatch)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: None)
    events = []
    channel = _CaseChannel(overwrite=True)
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': False}, tmp_path / 'workspace', 'e' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=channel) == 0
    assert [kind for kind, _payload, _percent in channel.asked] == ['case', 'overwrite']
    kind, payload, percent = channel.asked[1]
    assert (kind, payload) == ('overwrite', {'files': ['SPT Badan/Januari - Desember 2025.xlsm'],
                                             'folder': str(tmp_path / 'SPT Badan')})
    assert type(percent) is int and 0 <= percent < 100
    assert events[-1]['status'] == 'COMPLETE'


@pytest.mark.parametrize('payload', [
    {'account': '', 'unblock': 'true'},
    {'account': '', 'unblock': 1},
    {'account': '', 'unblock': None},
    {'account': '', 'unblock': True, 'extra': 1},
    {'url': URL, 'account': '', 'unblock': True},
])
def test_worker_rejects_invalid_unblock_payload(tmp_path, payload):
    events = []
    assert kkp_ews.run_kkp_ews(
        payload, tmp_path / 'workspace', 'u' * 32, 'msedge',
        events.append, lambda: None, headless=True,
        playwright_factory=lambda: pytest.fail('must refuse invalid payload before browser launch'),
        requests=_CaseChannel(),
    ) == 3
    assert events[-1]['status'] == 'BLOCKED'


def test_browser_opt_in_unblock_removes_zone_identifier_preserving_bytes(context, tmp_path, monkeypatch):
    book = _book()
    token = 'Bearer synthetic-ews-token'
    expected_document = _case([_row('PPh Badan', BADAN, period='01122025')])
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': quote(token), 'url': URL}])

    def serve(route):
        request = route.request
        if request.url == URL:
            route.fulfill(
                body='<div>NPWP:0000000000000001</div><div>Nama WP:Synthetic WP</div>'
                     '<div>Periode:01122025</div><section role="tabpanel" aria-label="Kertas Kerja">KKP</section>',
                content_type='text/html',
            )
            return
        parts = urlsplit(request.url)
        query = parse_qs(parts.query)
        if parts.path == f'/api/v1/detail-assignment/{CASE_ID}':
            route.fulfill(body=json.dumps(expected_document), content_type='application/json')
        elif parts.path == '/api/v1/download-file' and query.get('filename') == [BADAN]:
            route.fulfill(body=book, content_type='application/octet-stream')
        else:
            route.abort()

    context.route('**/*', serve)
    events, records = [], []
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context))
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: tmp_path)
    monkeypatch.setattr(
        kkp_ews.diagnostics, 'record',
        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))),
    )
    _fake_my_task(monkeypatch)
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': True}, tmp_path / 'workspace', 'c' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    ) == 0
    terminal = events[-1]
    assert terminal['status'] == 'COMPLETE'
    assert ('operation.started', {'operation': 'kkp_ews', 'headless': True, 'kkp_ews_unblock': True}) in records
    saved = Path(terminal['output']) / 'SPT Badan' / 'Januari - Desember 2025.xlsm'
    assert saved.read_bytes() == book
    if sys.platform == 'win32':
        with pytest.raises(FileNotFoundError):
            os.stat(str(saved) + ':Zone.Identifier')


def test_unblock_os_error_keeps_verified_file_and_reports_honest_message(tmp_path, monkeypatch):
    from spt_desktop import output_windows
    from spt_desktop.event_messages import MESSAGES, annotate_message

    book = _book()
    records = []
    monkeypatch.setattr(
        kkp_ews.diagnostics, 'record',
        lambda event, **fields: records.append((event, kkp_ews.diagnostics._safe_fields(fields))),
    )

    def denied(path):
        raise PermissionError('blocked by policy')

    monkeypatch.setattr(output_windows, 'remove_zone_identifier', denied)
    folder, saved, total = collect_ews(
        EwsCase.parse(URL), _case([_row('PPh Badan', BADAN, period='01122025')]),
        lambda name, path: path.write_bytes(book), tmp_path, 'd' * 32,
        lambda: None, lambda *args: None, scope=_scope(tmp_path), unblock=True,
    )
    assert (saved, total) == (1, 1)
    assert (folder / 'SPT Badan' / 'Januari - Desember 2025.xlsm').read_bytes() == book
    assert ('kkp_ews.file_failed', {'ordinal': 1, 'kkp_ews_failure': 'unblock'}) in records

    events = []
    records.clear()
    worker_downloads = tmp_path / 'worker-out'
    worker_downloads.mkdir()
    scope = _scope(worker_downloads)
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: worker_downloads)
    _fake_my_task(monkeypatch)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: None)
    monkeypatch.setattr(EwsReader, 'inventory', lambda reader: _case([_row('PPh Badan', BADAN, period='01122025')]))
    monkeypatch.setattr(EwsReader, 'case_scope', lambda reader, downloads, *, inventory: scope)
    monkeypatch.setattr(EwsReader, 'save', lambda reader, name, destination: destination.write_bytes(book))
    page = SimpleNamespace()
    context_stub = SimpleNamespace(pages=[page], close=lambda: None)
    engine = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context_stub))
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': True}, tmp_path / 'workspace', 'e' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    ) == 0
    terminal = events[-1]
    assert terminal['status'] == 'COMPLETE'
    assert terminal['message'] == MESSAGES['kkp_ews.complete_unblock_failed'].fallback
    assert annotate_message(terminal, 'kkp_ews')['message_code'] == 'kkp_ews.complete_unblock_failed'
    assert (Path(terminal['output']) / 'SPT Badan' / 'Januari - Desember 2025.xlsm').read_bytes() == book

    # PARTIAL runs also disclose unblock failures instead of silently dropping the warning.
    events.clear()
    partial_downloads = tmp_path / 'partial-out'
    partial_downloads.mkdir()
    scope = _scope(partial_downloads)
    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: partial_downloads)
    monkeypatch.setattr(
        EwsReader, 'inventory',
        lambda reader: _case([
            _row('PPh Badan', BADAN, period='01122025'),
            _row('PPh Pasal 21', None, period='01012025'),
        ]),
    )
    assert kkp_ews.run_kkp_ews(
        {'account': '', 'unblock': True}, tmp_path / 'workspace', 'f' * 32, 'msedge',
        events.append, lambda: None, headless=True, playwright_factory=lambda: nullcontext(engine),
        requests=_CaseChannel(),
    ) == 2
    partial = events[-1]
    assert partial['status'] == 'PARTIAL'
    assert partial['message'] == MESSAGES['kkp_ews.partial_unblock_failed'].fallback
    assert annotate_message(partial, 'kkp_ews')['message_code'] == 'kkp_ews.partial_unblock_failed'
    assert (Path(partial['output']) / 'SPT Badan' / 'Januari - Desember 2025.xlsm').read_bytes() == book


def test_remove_zone_identifier_handles_streams_and_guards(tmp_path, monkeypatch):
    from spt_desktop import output_windows

    target = tmp_path / 'sample.xlsm'
    payload = _book()
    target.write_bytes(payload)

    # Portable non-Windows platforms report no stream removed without altering the file.
    monkeypatch.setattr(output_windows, 'sys', SimpleNamespace(platform='linux'))
    assert output_windows.remove_zone_identifier(target) is False
    monkeypatch.undo()

    # Shared hard-linked files are refused before opening any stream.
    hardlink = tmp_path / 'hardlink.xlsm'
    os.link(target, hardlink)
    try:
        with pytest.raises(ValueError, match='Shared output file'):
            output_windows.remove_zone_identifier(target)
    finally:
        hardlink.unlink()

    if sys.platform != 'win32':
        return

    # Plain file with no :Zone.Identifier stream returns False cleanly.
    assert output_windows.remove_zone_identifier(target) is False
    assert target.read_bytes() == payload

    # File carrying :Zone.Identifier removes only that ADS and preserves exact bytes.
    ads = str(target) + ':Zone.Identifier'
    with open(ads, 'w', encoding='utf-8') as stream:
        stream.write('[ZoneTransfer]\nZoneId=3\nHostUrl=https://ews.intranet.pajak.go.id/\n')
    assert output_windows.remove_zone_identifier(target) is True
    assert target.read_bytes() == payload
    with pytest.raises(FileNotFoundError):
        os.stat(ads)

    # Non-ENOENT CreateFileW errors propagate as OSError.
    invalid_handle = ctypes.c_void_p(-1).value
    real_kernel = output_windows._kernel()

    class DeniedKernel:
        def CreateFileW(self, *args):
            ctypes.set_last_error(5)
            return invalid_handle

    monkeypatch.setattr(output_windows, '_kernel', lambda: DeniedKernel())
    with pytest.raises(PermissionError):
        output_windows.remove_zone_identifier(target)
    monkeypatch.undo()

    # File changing while CreateFileW reports missing stream is refused.
    class ChangedOnMissingKernel:
        def CreateFileW(self, *args):
            target.write_bytes(payload + b'0')
            ctypes.set_last_error(output_windows._ERROR_FILE_NOT_FOUND)
            return invalid_handle

    monkeypatch.setattr(output_windows, '_kernel', lambda: ChangedOnMissingKernel())
    with pytest.raises(ValueError, match='changed while checking'):
        output_windows.remove_zone_identifier(target)
    monkeypatch.undo()
    target.write_bytes(payload)

    # File changing after opening :Zone.Identifier is refused and closes its handle.
    with open(ads, 'w', encoding='utf-8') as stream:
        stream.write('[ZoneTransfer]\nZoneId=3\n')
    closed = []

    class ChangedAfterOpenKernel:
        def CreateFileW(self, *args):
            handle = real_kernel.CreateFileW(*args)
            target.write_bytes(payload + b'1')
            return handle

        def CloseHandle(self, handle):
            closed.append(handle)
            return real_kernel.CloseHandle(handle)

    monkeypatch.setattr(output_windows, '_kernel', lambda: ChangedAfterOpenKernel())
    with pytest.raises(ValueError, match='changed before removing'):
        output_windows.remove_zone_identifier(target)
    monkeypatch.undo()
    assert len(closed) == 1
    target.write_bytes(payload)

    # Failed SetFileInformationByHandle propagates WinError and still closes the handle.
    with open(ads, 'w', encoding='utf-8') as stream:
        stream.write('[ZoneTransfer]\nZoneId=3\n')
    closed.clear()

    class FailedDispositionKernel:
        def CreateFileW(self, *args):
            return real_kernel.CreateFileW(*args)

        def SetFileInformationByHandle(self, *args):
            ctypes.set_last_error(5)
            return 0

        def CloseHandle(self, handle):
            closed.append(handle)
            return real_kernel.CloseHandle(handle)

    monkeypatch.setattr(output_windows, '_kernel', lambda: FailedDispositionKernel())
    with pytest.raises(PermissionError):
        output_windows.remove_zone_identifier(target)
    monkeypatch.undo()
    assert len(closed) == 1
    assert output_windows.remove_zone_identifier(target) is True


def test_collect_ews_retries_transient_windows_move_locks_and_respects_stop(tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled
    from spt_desktop import output_windows

    def win_error(code):
        error = PermissionError(13, 'Access is denied') if code in (5, 32) else FileExistsError(17, 'Already exists')
        error.winerror = code
        return error

    book = _book()

    def publish(job_digit, rows, *, unblock=False):
        downloads = tmp_path / f'downloads-{job_digit}'
        downloads.mkdir()
        return collect_ews(
            EwsCase.parse(URL), _case(rows), lambda name, path: path.write_bytes(book),
            downloads, job_digit * 32, lambda: None, lambda *args: None,
            scope=_scope(downloads), unblock=unblock,
        )

    badan = [_row('PPh Badan', BADAN, period='01122025')]
    sleeps = []
    monkeypatch.setattr(kkp_ews.time, 'sleep', sleeps.append)
    real_move = output_windows.move_no_replace

    # Transient WinError 32 on file move and WinError 5 on directory move recover cleanly.
    file_attempts = 0
    dir_attempts = 0

    def flaky_move(source, target):
        nonlocal file_attempts, dir_attempts
        if source.is_dir():
            dir_attempts += 1
            if dir_attempts <= 2:
                raise win_error(5)
        else:
            file_attempts += 1
            if file_attempts == 1:
                raise win_error(32)
        return real_move(source, target)

    monkeypatch.setattr(output_windows, 'move_no_replace', flaky_move)
    folder, saved, total = publish('1', badan)
    assert (saved, total) == (1, 1)
    assert (folder / 'SPT Badan' / 'Januari - Desember 2025.xlsm').read_bytes() == book
    assert (file_attempts, dir_attempts) == (2, 3)
    assert sleeps == [kkp_ews._LOCK_RETRY_DELAYS[0], kkp_ews._LOCK_RETRY_DELAYS[0], kkp_ews._LOCK_RETRY_DELAYS[1]]

    # Non-transient WinError 183 (target already exists) fails immediately without retrying.
    sleeps.clear()
    attempts = 0

    def exists_error():
        nonlocal attempts
        attempts += 1
        raise win_error(183)

    with pytest.raises(FileExistsError):
        kkp_ews._retry_transient_lock(exists_error, lambda: None)
    assert attempts == 1 and not sleeps

    # Exhausting all transient lock retries propagates the original PermissionError.
    attempts = 0

    def persistent_lock():
        nonlocal attempts
        attempts += 1
        raise win_error(5)

    with pytest.raises(PermissionError) as exhausted:
        kkp_ews._retry_transient_lock(persistent_lock, lambda: None)
    assert exhausted.value.winerror == 5
    assert attempts == len(kkp_ews._LOCK_RETRY_DELAYS) + 1
    assert sleeps == list(kkp_ews._LOCK_RETRY_DELAYS)

    # Stop between retries aborts immediately before the next attempt.
    sleeps.clear()
    attempts = 0

    def stop_on_second():
        if attempts >= 1:
            raise CaptureCancelled('stop during retry')

    with pytest.raises(CaptureCancelled):
        kkp_ews._retry_transient_lock(persistent_lock, stop_on_second)
    assert attempts == 1 and sleeps == [kkp_ews._LOCK_RETRY_DELAYS[0]]

    # Unblock retries only WinError 32, never permanent WinError 5 EDR denials.
    sleeps.clear()
    unblock_attempts = 0

    def denied_unblock(path):
        nonlocal unblock_attempts
        unblock_attempts += 1
        raise win_error(5)

    monkeypatch.setattr(output_windows, 'move_no_replace', real_move)
    monkeypatch.setattr(output_windows, 'remove_zone_identifier', denied_unblock)
    folder, saved, total = publish('2', badan, unblock=True)
    assert (saved, total) == (1, 1)
    assert unblock_attempts == 1 and not sleeps

    # Transient WinError 32 on unblock retries and succeeds cleanly.
    sleeps.clear()
    unblock_attempts = 0

    def flaky_unblock(path):
        nonlocal unblock_attempts
        unblock_attempts += 1
        if unblock_attempts == 1:
            raise win_error(32)
        return True

    monkeypatch.setattr(output_windows, 'remove_zone_identifier', flaky_unblock)
    folder, saved, total = publish('4', badan, unblock=True)
    assert (saved, total) == (1, 1)
    assert unblock_attempts == 2 and sleeps == [kkp_ews._UNBLOCK_RETRY_DELAYS[0]]

    # Persistent WinError 32 on unblock is bounded per job: after 3 failures, subsequent files try once with no sleep.
    sleeps.clear()
    unblock_attempts = 0

    def locked_unblock(path):
        nonlocal unblock_attempts
        unblock_attempts += 1
        raise win_error(32)

    four_rows = [_row('PPh Pasal 21', f'pph21-{m:02d}.xlsm', period=f'{m:02d}{m:02d}2025') for m in range(1, 5)]
    monkeypatch.setattr(output_windows, 'remove_zone_identifier', locked_unblock)
    folder, saved, total = publish('5', four_rows, unblock=True)
    assert (saved, total) == (4, 4)
    expected_retries = kkp_ews._MAX_UNBLOCK_RETRY_FAILURES
    assert unblock_attempts == expected_retries * (len(kkp_ews._UNBLOCK_RETRY_DELAYS) + 1) + 1
    assert sleeps == list(kkp_ews._UNBLOCK_RETRY_DELAYS) * expected_retries

    # Transient WinError 5 on tax_folder.mkdir and monitor.xlsx creation recovers cleanly.
    sleeps.clear()
    mkdir_attempts = 0
    monitor_attempts = 0
    real_mkdir = Path.mkdir
    real_open = Path.open

    def flaky_mkdir(self, *args, **kwargs):
        nonlocal mkdir_attempts
        if self.name == 'SPT Badan' and self.parent.name.startswith('.spt-kkp-ews-'):
            mkdir_attempts += 1
            if mkdir_attempts == 1:
                raise win_error(5)
        return real_mkdir(self, *args, **kwargs)

    def flaky_open(self, mode='r', *args, **kwargs):
        nonlocal monitor_attempts
        if self.name == 'monitor.xlsx' and mode == 'xb':
            monitor_attempts += 1
            if monitor_attempts == 1:
                raise win_error(5)
        return real_open(self, mode, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'mkdir', flaky_mkdir)
        patch.setattr(Path, 'open', flaky_open)
        folder, saved, total = publish('6', badan)
    assert (saved, total) == (1, 1)
    assert (mkdir_attempts, monitor_attempts) == (2, 2)
    assert sleeps == [kkp_ews._LOCK_RETRY_DELAYS[0], kkp_ews._LOCK_RETRY_DELAYS[0]]

    # Stop raised during the final staging -> final directory move cancels cleanly and removes staging.
    sleeps.clear()
    final_dir_attempts = 0

    def lock_final_move(source, target):
        nonlocal final_dir_attempts
        if source.is_dir():
            final_dir_attempts += 1
            raise win_error(5)
        return real_move(source, target)

    def cancel_during_final_move():
        if final_dir_attempts >= 1:
            raise CaptureCancelled('stop during final publish move')

    monkeypatch.setattr(output_windows, 'move_no_replace', lock_final_move)
    cancelled_downloads = tmp_path / 'cancel-final'
    cancelled_downloads.mkdir()
    scope_cancel = _scope(cancelled_downloads)
    with pytest.raises(CaptureCancelled):
        collect_ews(
            EwsCase.parse(URL), _case([_row('PPh Badan', BADAN, period='01122025')]),
            lambda name, path: path.write_bytes(book), cancelled_downloads, '7' * 32,
            cancel_during_final_move, lambda *args: None, scope=scope_cancel,
        )
    assert final_dir_attempts == 1
    assert sleeps == [kkp_ews._LOCK_RETRY_DELAYS[0]]
    assert not list(scope_cancel.glob('.spt-kkp-ews-*'))
    assert not (scope_cancel / 'KKP EWS').exists()

    # Module constant _TRANSIENT_WINDOWS_ERRORS is resolved dynamically per call.
    sleeps.clear()
    monkeypatch.setattr(kkp_ews, '_TRANSIENT_WINDOWS_ERRORS', ())
    with pytest.raises(PermissionError):
        kkp_ews._retry_transient_lock(lambda: (_ for _ in ()).throw(win_error(5)), lambda: None)
    assert not sleeps


def test_ews_error_summary_preserves_allowlisted_frames_and_type(tmp_path, monkeypatch):
    from spt_desktop import output_windows

    def denied_move(source, target):
        error = PermissionError(13, 'private-path-must-never-appear')
        error.winerror = 5
        raise error

    monkeypatch.setattr(output_windows, 'move_no_replace', denied_move)
    monkeypatch.setattr(kkp_ews, '_LOCK_RETRY_DELAYS', ())
    with pytest.raises(PermissionError) as failed:
        collect_ews(
            EwsCase.parse(URL), _case([_row('PPh Badan', BADAN, period='01122025')]),
            lambda name, path: path.write_bytes(_book()), tmp_path, '3' * 32,
            lambda: None, lambda *args: None, scope=_scope(tmp_path),
        )
    summary = kkp_ews.diagnostics._error_summary(failed.value)
    assert summary['type'] == 'PermissionError'
    assert summary['winerror'] == 5
    assert 'private-path-must-never-appear' not in json.dumps(summary)
    assert any(frame['file'] == 'spt_desktop/kkp_ews.py' and frame['function'] == 'collect_ews'
               for frame in summary['frames'])
    assert kkp_ews.diagnostics._error_summary(EwsRefused('taxpayer'))['type'] == 'EwsRefused'

    with pytest.raises(EwsRefused) as bad_plan:
        plan_ews_downloads(EwsCase.parse(URL), {'result': {'caseID': 'other', 'excelfiles': {'ewsfiles': []}}})
    plan_summary = kkp_ews.diagnostics._error_summary(bad_plan.value)
    assert plan_summary['type'] == 'EwsRefused'
    assert any(frame['file'] == 'spt_desktop/kkp_ews.py' and frame['function'] == 'plan_ews_downloads'
               for frame in plan_summary['frames'])

    existing = tmp_path / 'existing-monitor.xlsx'
    existing.write_bytes(b'existing')
    with pytest.raises(FileExistsError) as monitor_exists:
        kkp_ews._write_monitor(existing, [], lambda: None)
    monitor_summary = kkp_ews.diagnostics._error_summary(monitor_exists.value)
    assert any(frame['file'] == 'spt_desktop/kkp_monitor.py' and frame['function'] == 'write_monitor'
               for frame in monitor_summary['frames'])


def _upload_scope(tmp_path, *, npwp='0000000000000001', year='2025'):
    return tmp_path / f'{npwp} - Synthetic WP' / year


def _upload_packet(*, status='FIRST_UPDATE', case_type='AUDIT', target_role=1, extra_rows=(),
                   rows=None):
    if rows is None:
        rows = [
            {**_row('PPh Badan Sektor General, Trading, and Service Corporate Income Tax', BADAN,
                    period='01122025'), '_id': '000000000000000000000001'},
            {**_row('PPh Pasal 21', PPH21, period='01012025'), '_id': '000000000000000000000002'},
        ]
    else:
        rows = list(rows)
    return {'result': {'caseID': CASE_UUID, 'caseTypeEws': case_type,
                       'statusUpdate': status, 'processUpload': 2, 'targetRole': target_role,
                       'excelfiles': {'ewsfiles': [*rows, *extra_rows]}}}


def _upload_folder(tmp_path, *, sheet_name='Synthetic', npwp='0000000000000001', year='2025'):
    folder = _upload_scope(tmp_path, npwp=npwp, year=year) / 'KKP EWS'
    (folder / 'SPT Badan').mkdir(parents=True)
    (folder / 'SPT PPh 21').mkdir(parents=True)
    book = _book(workbook=(
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1"/></sheets></workbook>'))
    (folder / 'SPT Badan' / 'Januari - Desember 2025.xlsm').write_bytes(book)
    (folder / 'SPT PPh 21' / 'Januari 2025.xlsm').write_bytes(book)
    return folder, book


class _UploadRequests:
    def __init__(self, answer=True, during=None):
        self.answer = answer
        self.during = during
        self.seen = []

    def request(self, kind, payload, percent):
        self.seen.append((kind, payload))
        if kind == 'case':
            return {'case': URL}
        if self.during is not None:
            self.during()
        return {'upload': self.answer}


def _run_upload(tmp_path, monkeypatch, folder, packet, upload, *, requests, events=None,
                check_cancel=None, job_id='a1' * 16, scope=None, downloads=None):
    downloads_root = tmp_path if downloads is None else downloads
    verified_scope = _upload_scope(tmp_path) if scope is None else scope
    events = [] if events is None else events
    check_cancel = (lambda: None) if check_cancel is None else check_cancel

    def inventory(reader):
        return packet

    def case_scope(reader, downloads, *, inventory):
        return verified_scope

    monkeypatch.setattr(kkp_ews, 'downloads_folder', lambda: downloads_root)
    _fake_my_task(monkeypatch)
    monkeypatch.setattr(kkp_ews, 'open_ews_case', lambda *args, **kwargs: None)
    monkeypatch.setattr(EwsReader, 'inventory', inventory)
    monkeypatch.setattr(EwsReader, 'case_scope', case_scope)
    monkeypatch.setattr(EwsReader, 'upload', upload)
    page = SimpleNamespace()
    context_stub = SimpleNamespace(pages=[page], close=lambda: None)
    engine = SimpleNamespace(chromium=SimpleNamespace(
        launch_persistent_context=lambda *a, **kw: context_stub))
    code = kkp_ews.run_kkp_ews_upload(
        {'account': '', 'folder': str(folder)}, downloads_root / 'workspace', job_id,
        'msedge', events.append, check_cancel, headless=True,
        playwright_factory=lambda: nullcontext(engine), requests=requests)
    return code, events


def test_plan_ews_uploads_uses_case_status_and_saved_local_names(tmp_path):
    case = EwsCase.parse(URL)
    folder, _ = _upload_folder(tmp_path)
    scope = _upload_scope(tmp_path)
    uploads, status, field = plan_ews_uploads(
        case, _upload_packet(), folder, downloads=tmp_path, scope=scope)
    assert (status, field) == ('FIRST_UPDATE', 'firstFile')
    assert [(row.row_id, row.folder, row.saved_name) for row in uploads] == [
        ('000000000000000000000001', 'SPT Badan', 'Januari - Desember 2025.xlsm'),
        ('000000000000000000000002', 'SPT PPh 21', 'Januari 2025.xlsm'),
    ]
    assert all(row.path.is_file() and len(row.fingerprint) == 5 and row.directories for row in uploads)
    _, _, final_field = plan_ews_uploads(
        case, _upload_packet(status='FINAL_UPDATE'), folder, downloads=tmp_path, scope=scope)
    assert final_field == 'finalFile'


def test_plan_ews_uploads_refuses_bad_status_role_missing_scope_and_supervisory_sheet(tmp_path):
    case = EwsCase.parse(URL)
    folder, _ = _upload_folder(tmp_path)
    scope = _upload_scope(tmp_path)
    for packet, reason in (
        (_upload_packet(status='DRAFT'), 'upload_state'),
        (_upload_packet(target_role=0), 'upload_role'),
    ):
        with pytest.raises(EwsRefused, match=reason):
            plan_ews_uploads(case, packet, folder, downloads=tmp_path, scope=scope)
    wrong_taxpayer, _ = _upload_folder(tmp_path, npwp='0000000000000002')
    wrong_year, _ = _upload_folder(tmp_path, year='2024')
    for wrong in (wrong_taxpayer, wrong_year):
        with pytest.raises(EwsRefused, match='upload_scope'):
            plan_ews_uploads(case, _upload_packet(), wrong, downloads=tmp_path, scope=scope)
    with pytest.raises(EwsRefused, match='upload_folder'):
        plan_ews_uploads(case, _upload_packet(), tmp_path / 'KKP EWS',
                         downloads=tmp_path, scope=scope)
    (folder / 'SPT PPh 21' / 'Januari 2025.xlsm').unlink()
    with pytest.raises(EwsRefused, match='upload_missing'):
        plan_ews_uploads(case, _upload_packet(), folder, downloads=tmp_path, scope=scope)
    folder2, _ = _upload_folder(tmp_path / 'second')
    with pytest.raises(EwsRefused, match='upload_workbook'):
        plan_ews_uploads(case, _upload_packet(case_type='TAX_SUPERVISORY'), folder2,
                         downloads=tmp_path / 'second', scope=_upload_scope(tmp_path / 'second'))
    folder3, _ = _upload_folder(tmp_path / 'third', sheet_name='0_0')
    uploads, _, _ = plan_ews_uploads(
        case, _upload_packet(case_type='TAX_SUPERVISORY'), folder3,
        downloads=tmp_path / 'third', scope=_upload_scope(tmp_path / 'third'))
    assert len(uploads) == 2
    with pytest.raises(EwsRefused, match='upload_pending'):
        plan_ews_uploads(case, _upload_packet(extra_rows=(
            _row('PPh Pasal 21', None, period='02022025'),)), folder3,
            downloads=tmp_path / 'third', scope=_upload_scope(tmp_path / 'third'))


def test_upload_refuses_reordered_collision_suffixed_mapping_without_posting(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message

    case = EwsCase.parse(URL)
    root = tmp_path / 'collision'
    scope = _upload_scope(root)
    folder = scope / 'KKP EWS'

    def rows(reverse=False):
        values = [
            {**_row('PPN', 'A.xlsm', period='01012025'), '_id': '000000000000000000000001'},
            {**_row('PPN', 'B.xlsm', period='01012025'), '_id': '000000000000000000000002'},
        ]
        return list(reversed(values)) if reverse else values

    planned, _ = plan_ews_downloads(case, _upload_packet(rows=rows()))
    assert [(row.filename, row.saved_name, row.collision_suffixed) for row in planned] == [
        ('A.xlsm', 'Januari 2025.xlsm', False),
        ('B.xlsm', 'Januari 2025 (2).xlsm', True),
    ]
    books = (
        _book(workbook='<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                        '<sheets><sheet name="RowA" sheetId="1"/></sheets></workbook>'),
        _book(workbook='<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                        '<sheets><sheet name="RowB" sheetId="1"/></sheets></workbook>'),
    )
    for row, data in zip(planned, books):
        target = folder / row.folder / row.saved_name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    reversed_packet = _upload_packet(rows=rows(reverse=True))
    with pytest.raises(EwsRefused, match='upload_ambiguous'):
        plan_ews_uploads(case, reversed_packet, folder, downloads=root, scope=scope)
    calls = []
    code, events = _run_upload(
        root, monkeypatch, folder, reversed_packet, lambda *args: calls.append(args),
        requests=_UploadRequests(), scope=scope, downloads=root, job_id='d4' * 16)
    assert code == 3 and not calls
    assert events[-1]['status'] == 'BLOCKED' and events[-1]['output'] is None
    assert annotate_message(events[-1], 'kkp_ews_upload')['message_code'] == 'kkp_ews_upload.ambiguous'


def test_run_kkp_ews_upload_confirms_then_uploads_verified_bytes(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message

    folder, book = _upload_folder(tmp_path)
    scope = _upload_scope(tmp_path)
    packet = _upload_packet()
    events, calls = [], []
    requests = _UploadRequests()

    def upload(reader, row, field_name, status_update, data):
        calls.append((row.row_id, row.saved_name, field_name, status_update, data))

    code, events = _run_upload(
        tmp_path, monkeypatch, folder, packet, upload, requests=requests,
        events=events, job_id='a1' * 16)
    assert code == 0
    assert requests.seen[0][0] == 'case'
    assert requests.seen[1:] == [('upload', {
        'folder': str(folder), 'scope': str(scope),
        'files': ['SPT Badan/Januari - Desember 2025.xlsm', 'SPT PPh 21/Januari 2025.xlsm'],
        'field': 'firstFile'})]
    assert [(row_id, saved, field, status, len(data)) for row_id, saved, field, status, data in calls] == [
        ('000000000000000000000001', 'Januari - Desember 2025.xlsm', 'firstFile', 'FIRST_UPDATE', len(book)),
        ('000000000000000000000002', 'Januari 2025.xlsm', 'firstFile', 'FIRST_UPDATE', len(book)),
    ]
    terminal = events[-1]
    assert terminal['status'] == 'COMPLETE' and terminal['output'] == str(folder)
    assert terminal['message'] == 'Unggahan KKP EWS selesai.'
    assert terminal['verified'] == 2 and terminal['total'] == 2
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == 'kkp_ews_upload.complete'
    progress = [event for event in events if event['type'] == 'progress']
    assert progress and progress[-1]['verified'] == 2


def test_run_kkp_ews_upload_declined_cancels_without_posting(tmp_path, monkeypatch):
    folder, _ = _upload_folder(tmp_path)
    calls = []
    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), lambda *args: calls.append(args),
        requests=_UploadRequests(answer=False), job_id='b2' * 16)
    assert code == 4
    assert events[-1]['status'] == 'CANCELLED' and events[-1]['output'] is None and not calls


def test_run_kkp_ews_upload_first_rejection_is_blocked(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message

    folder, _ = _upload_folder(tmp_path)

    def reject(self, *args):
        raise EwsRefused('upload_rejected')

    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), reject,
        requests=_UploadRequests(), job_id='c3' * 16)
    assert code == 3
    terminal = events[-1]
    assert terminal['status'] == 'BLOCKED' and terminal['output'] is None
    assert terminal['message'] == 'EWS menolak unggahan KKP EWS.'
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == 'kkp_ews_upload.rejected'


def test_run_kkp_ews_upload_wrong_taxpayer_or_year_blocks_before_consent(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message

    for kind, wrong_kwargs, job_id in (
        ('taxpayer', {'npwp': '0000000000000002'}, 'd5' * 16),
        ('year', {'year': '2024'}, 'e5' * 16),
    ):
        root = tmp_path / kind
        _upload_folder(root)
        wrong, _ = _upload_folder(root, **wrong_kwargs)
        requests = _UploadRequests()
        calls = []
        code, events = _run_upload(
            root, monkeypatch, wrong, _upload_packet(), lambda *args: calls.append(args),
            requests=requests, job_id=job_id)
        assert code == 3 and not calls and [kind for kind, _ in requests.seen] == ['case']
        terminal = events[-1]
        assert terminal['status'] == 'BLOCKED' and terminal['output'] is None
        assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == 'kkp_ews_upload.scope'


@pytest.mark.parametrize('kind, job_id', [('file', 'f6' * 16), ('directory', 'a7' * 16)])
def test_run_kkp_ews_upload_rejects_changed_file_or_directory_after_consent(
        tmp_path, monkeypatch, kind, job_id):
    from spt_desktop.event_messages import annotate_message

    folder, _ = _upload_folder(tmp_path)
    replacement = _book(workbook=(
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheets><sheet name="Replaced" sheetId="1"/></sheets></workbook>'))

    def tamper():
        if kind == 'file':
            (folder / 'SPT PPh 21' / 'Januari 2025.xlsm').write_bytes(replacement)
        else:
            tax_folder = folder / 'SPT PPh 21'
            tax_folder.rename(folder / 'SPT PPh 21.old')
            tax_folder.mkdir()
            (tax_folder / 'Januari 2025.xlsm').write_bytes(replacement)

    requests = _UploadRequests(during=tamper)
    calls = []
    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), lambda *args: calls.append(args),
        requests=requests, job_id=job_id)
    assert code == 3 and not calls and [kind for kind, _ in requests.seen] == ['case', 'upload']
    terminal = events[-1]
    assert terminal['status'] == 'BLOCKED' and terminal['output'] is None
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == 'kkp_ews_upload.changed'


def test_run_kkp_ews_upload_preserves_first_success_across_auth_failure(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message

    folder, _ = _upload_folder(tmp_path)
    calls = []

    def upload(reader, row, field_name, status_update, data):
        calls.append(row.row_id)
        if len(calls) == 2:
            raise AuthBlocked('synthetic session expiry')

    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), upload,
        requests=_UploadRequests(), job_id='b8' * 16)
    assert code == 2 and len(calls) == 2
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL' and terminal['output'] == str(folder)
    assert terminal['verified'] == 1 and terminal['total'] == 2
    assert terminal['message'] == (
        'Sebagian KKP EWS sudah terunggah (1/2), tetapi sebagian gagal. Periksa status EWS.')
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == 'kkp_ews_upload.partial'


def test_run_kkp_ews_upload_stop_after_acknowledged_write_preserves_partial(
        tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled
    from spt_desktop.event_messages import annotate_message

    folder, _ = _upload_folder(tmp_path)
    stopped = [False]

    def check_cancel():
        if stopped[0]:
            raise CaptureCancelled('synthetic stop')

    calls = []

    def upload(reader, row, field_name, status_update, data):
        calls.append(row.row_id)
        stopped[0] = True

    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), upload,
        requests=_UploadRequests(), check_cancel=check_cancel, job_id='c9' * 16)
    assert code == 2 and len(calls) == 1
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL' and terminal['output'] == str(folder)
    assert terminal['verified'] == 1 and terminal['total'] == 2
    assert terminal['message'] == (
        'Unggahan KKP EWS dihentikan setelah 1/2 file terunggah. '
        'Periksa status EWS sebelum mengunggah ulang.')
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == \
        'kkp_ews_upload.partial_cancelled'


def test_run_kkp_ews_upload_stop_before_first_post_cancels_without_output(tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled

    folder, _ = _upload_folder(tmp_path)
    stopped = [False]

    def check_cancel():
        if stopped[0]:
            raise CaptureCancelled('synthetic stop')

    calls = []
    requests = _UploadRequests(during=lambda: stopped.__setitem__(0, True))
    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), lambda *args: calls.append(args),
        requests=requests, check_cancel=check_cancel, job_id='d0' * 16)
    assert code == 4 and not calls and [kind for kind, _ in requests.seen] == ['case', 'upload']
    assert events[-1]['status'] == 'CANCELLED' and events[-1]['output'] is None


@pytest.mark.parametrize('fail_on, job_id', [(1, '1' * 32), (2, '2' * 32)])
def test_run_kkp_ews_upload_response_loss_reports_partial_caution(
        tmp_path, monkeypatch, fail_on, job_id):
    from spt_desktop.event_messages import annotate_message

    folder, _ = _upload_folder(tmp_path)
    calls = []

    def upload(reader, row, field_name, status_update, data):
        calls.append(row.row_id)
        if len(calls) == fail_on:
            raise EwsRefused('upload_uncertain')

    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), upload,
        requests=_UploadRequests(), job_id=job_id)
    expected = fail_on - 1
    assert code == 2 and len(calls) == fail_on
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL' and terminal['output'] == str(folder)
    assert terminal['verified'] == expected and terminal['total'] == 2
    assert terminal['message'] == (
        f'Status unggahan KKP EWS tidak dapat dipastikan ({expected}/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == \
        'kkp_ews_upload.partial_uncertain'


def test_controller_stop_preserves_upload_partial_confirmed_result(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    folder, _ = _upload_folder(tmp_path)
    events = []
    controller = jobs.JobController(tmp_path / 'workspace', events.append)
    controller.active = True
    controller.operation = 'kkp_ews_upload'
    controller.job_id = '9' * 32
    controller._kkp_ews_folder = folder.resolve()
    controller.process = SimpleNamespace(poll=lambda: 2, returncode=2,
                                        stdin=None, stdout=None, stderr=None)
    controller._cancel.set()
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'PARTIAL', 'percent': 95, 'output': str(folder),
        'message': ('Unggahan KKP EWS dihentikan setelah 1/2 file terunggah. '
                    'Periksa status EWS sebelum mengunggah ulang.'),
        'verified': 1, 'total': 2,
    })
    assert controller.poll() is False
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL' and terminal['output'] == str(folder)
    assert terminal['verified'] == 1 and terminal['total'] == 2


def test_controller_sends_upload_folder_privately(tmp_path, monkeypatch):
    from spt_desktop import controller as jobs

    controller = jobs.JobController(tmp_path, lambda event: None)
    starts = []

    def start(args, browser, headless, operation, *, start_payload):
        starts.append((args, browser, headless, operation, start_payload))
        return 'synthetic-job'

    monkeypatch.setattr(controller, '_start_worker', start)
    folder = tmp_path / 'KKP EWS'
    folder.mkdir()
    with pytest.raises(ValueError):
        controller.start_kkp_ews_upload('relative')
    with pytest.raises(ValueError):
        controller.start_kkp_ews_upload(str(tmp_path / 'missing'))
    assert controller.start_kkp_ews_upload(
        str(folder), account='synthetic-account') == 'synthetic-job'
    assert starts == [
        (['--kkp-ews-upload'], 'msedge', True, 'kkp_ews_upload',
         {'account': 'synthetic-account', 'folder': str(folder)})
    ]


def test_reader_upload_posts_only_bound_fields_and_maps_outcomes():
    from coretax_browser import CaptureCancelled

    calls = []

    def evaluate(script, payload):
        calls.append((script, payload))
        return {'success': True}

    page = SimpleNamespace(evaluate=evaluate)
    case = EwsCase.parse(URL)
    row = SimpleNamespace(row_id='000000000000000000000001', saved_name='Januari 2025.xlsm')
    EwsReader(page, case, lambda: None).upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    script, payload = calls[0]
    assert 'upload-assignment' in script and 'multipart/form-data' not in script
    assert payload == {
        'caseUrl': URL, 'fileBase64': 'YWJj', 'filename': 'Januari 2025.xlsm',
        'id': '000000000000000000000001', 'field': 'firstFile',
        'statusUpdate': 'FIRST_UPDATE', 'timeout': 60_000, 'readTimeout': 300_000,
    }
    stopped = [False]

    def evaluate_in_flight(script, payload):
        stopped[0] = True
        return {'success': True}

    def check_cancel():
        if stopped[0]:
            raise CaptureCancelled('synthetic stop')

    EwsReader(SimpleNamespace(evaluate=evaluate_in_flight), case, check_cancel).upload(
        row, 'firstFile', 'FIRST_UPDATE', b'abc')
    assert stopped[0]
    rejected = EwsReader(SimpleNamespace(evaluate=lambda *_: {'rejected': True}), case, lambda: None)
    with pytest.raises(EwsRefused, match='upload_rejected'):
        rejected.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    expired = EwsReader(SimpleNamespace(evaluate=lambda *_: {'error': 'session'}), case, lambda: None)
    with pytest.raises(AuthBlocked):
        expired.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    for reply in ({'error': 'transport'}, {'error': 'response'}, {'uncertain': True}, None):
        uncertain = EwsReader(SimpleNamespace(evaluate=lambda *_, reply=reply: reply),
                              case, lambda: None)
        with pytest.raises(EwsRefused, match='upload_uncertain'):
            uncertain.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    unreadable = EwsReader(SimpleNamespace(evaluate=lambda *_: {'error': 'file'}), case, lambda: None)
    with pytest.raises(EwsRefused, match='upload_file'):
        unreadable.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')


def test_reader_upload_maps_real_browser_envelopes_and_closed_page(context):
    case = EwsCase.parse(URL)
    row = SimpleNamespace(row_id='000000000000000000000001', saved_name='Januari 2025.xlsm')
    closed = context.new_page()
    closed.close()
    with pytest.raises(EwsRefused, match='upload_uncertain'):
        EwsReader(closed, case, lambda: None).upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    context.add_cookies([{'name': 'DJP-ACCESS-TOKEN', 'value': 'synthetic', 'url': URL}])
    page = context.new_page()
    response = {'body': {}}

    def serve(route):
        if '/api/v1/upload-assignment' not in route.request.url:
            route.fulfill(body='<main>case</main>', content_type='text/html')
        else:
            route.fulfill(body=json.dumps(response['body']), content_type='application/json')

    page.route('**/*', serve)
    page.goto(URL)
    reader = EwsReader(page, case, lambda: None)
    for envelope in ({}, {'success': 'true'}, None):
        response['body'] = envelope
        with pytest.raises(EwsRefused, match='upload_uncertain'):
            reader.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    response['body'] = {'success': False}
    with pytest.raises(EwsRefused, match='upload_rejected'):
        reader.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')
    response['body'] = {'success': True}
    reader.upload(row, 'firstFile', 'FIRST_UPDATE', b'abc')


def test_run_kkp_ews_upload_closed_page_after_success_reports_uncertain(
        tmp_path, monkeypatch, context):
    from spt_desktop.event_messages import annotate_message

    folder, _ = _upload_folder(tmp_path)
    closed = context.new_page()
    closed.close()
    original_upload = EwsReader.upload
    calls = []

    def upload(reader, row, field_name, status_update, data):
        calls.append(row.row_id)
        if len(calls) == 2:
            fake_reader = SimpleNamespace(
                page=SimpleNamespace(evaluate=closed.evaluate),
                case=EwsCase.parse(URL), check_cancel=lambda: None)
            original_upload(fake_reader, row, field_name, status_update, data)

    code, events = _run_upload(
        tmp_path, monkeypatch, folder, _upload_packet(), upload,
        requests=_UploadRequests(), job_id='e2' * 16)
    assert code == 2 and len(calls) == 2
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL' and terminal['output'] == str(folder)
    assert terminal['verified'] == 1 and terminal['total'] == 2
    assert terminal['message'] == (
        'Status unggahan KKP EWS tidak dapat dipastikan (1/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    assert annotate_message(terminal, 'kkp_ews_upload')['message_code'] == \
        'kkp_ews_upload.partial_uncertain'


def _controller_upload_harness(tmp_path, folder, returncode=None):
    from spt_desktop import controller as jobs

    events = []
    controller = jobs.JobController(tmp_path / 'workspace', events.append)
    controller.active = True
    controller.operation = 'kkp_ews_upload'
    controller.job_id = '7' * 32
    controller._kkp_ews_folder = folder.resolve()

    class Process:
        def __init__(self):
            self.returncode = returncode
            self.stdin = io.StringIO()
            self.stdout = self.stderr = None

        def poll(self):
            return self.returncode

    process = Process()

    class Job:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True
            if process.returncode is None:
                process.returncode = 1

    job = Job()
    controller.process = process
    controller._job = job
    return jobs, controller, process, job, events


@pytest.mark.parametrize('status, percent, verified, exit_code', [
    ('COMPLETE', 100, 2, 0), ('PARTIAL', 75, 1, 2),
])
def test_upload_terminal_keeps_remote_outcome_after_storage_replacement(
        tmp_path, status, percent, verified, exit_code):
    from spt_desktop.paths import snapshot_storage_folder
    from spt_desktop.ui_state import begin_export, reduce_export

    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    folder, _ = _upload_folder(downloads)
    _, controller, _, _, events = _controller_upload_harness(tmp_path, folder, exit_code)
    controller._storage_folder = snapshot_storage_folder(controller.root, lambda: downloads)
    downloads.rename(tmp_path / 'Previous Downloads')
    downloads.mkdir()
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished', 'status': status,
        'percent': percent, 'output': str(folder), 'verified': verified, 'total': 2,
        'message': ('Unggahan KKP EWS selesai.' if status == 'COMPLETE' else
                    'Status unggahan KKP EWS tidak dapat dipastikan (1/2 terkonfirmasi). '
                    'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.'),
    })
    assert controller.poll() is False
    final = events[-1]
    assert final['status'] == status and final['output'] is None
    assert (final['verified'], final['total']) == (verified, 2)
    if status == 'PARTIAL':
        assert 'Jangan unggah ulang' in final['message']
    state = reduce_export(begin_export(final['job_id'], '0000000000000001', '2025'),
                          final, controller_active=False,
                          operation='kkp_ews_upload')
    assert state.terminal_status == status and state.output is None


@pytest.mark.parametrize('verified, percent', [(0, 5), (1, 50)])
def test_controller_force_stop_without_terminal_preserves_upload_caution(
        tmp_path, monkeypatch, verified, percent):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    clock = [100.0]
    monkeypatch.setattr(jobs.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp_ews_upload',
        'percent': percent, 'message': f'KKP EWS terunggah {verified}/2.',
        'processed': 1 if verified else 0, 'total': 2, 'verified': verified,
    })
    assert controller.poll() is True
    assert not controller._cancel.is_set()
    controller.stop()
    assert json.loads(process.stdin.getvalue().splitlines()[-1]) == {
        'command': 'stop', 'job_id': controller.job_id}
    clock[0] = 116.0
    assert controller.poll() is False
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['output'] == str(folder.resolve())
    assert terminal['verified'] == verified and terminal['total'] == 2
    assert terminal['message'] == (
        f'Unggahan KKP EWS dihentikan; status unggahan belum dapat dipastikan '
        f'({verified}/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    assert terminal['message_code'] == 'kkp_ews_upload.controller_uncertain'


@pytest.mark.parametrize('verified, percent', [(0, 5), (1, 50)])
def test_controller_unexpected_upload_exit_preserves_caution_without_cancel(
        tmp_path, monkeypatch, verified, percent):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp_ews_upload',
        'percent': percent, 'message': f'KKP EWS terunggah {verified}/2.',
        'processed': 1 if verified else 0, 'total': 2, 'verified': verified,
    })
    assert controller.poll() is True
    assert not controller._cancel.is_set()
    assert process.stdin.getvalue() == ''
    process.returncode = 1
    assert controller.poll() is False
    assert not controller._cancel.is_set()
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['output'] == str(folder.resolve())
    assert terminal['verified'] == verified and terminal['total'] == 2
    assert terminal['message'] == (
        f'Unggahan KKP EWS dihentikan; status unggahan belum dapat dipastikan '
        f'({verified}/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    assert terminal['message_code'] == 'kkp_ews_upload.controller_uncertain'


def test_controller_pre_dispatch_cancel_without_progress_is_cancelled(tmp_path, monkeypatch):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller.stop()
    process.returncode = 4
    assert controller.poll() is False
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'CANCELLED'
    assert terminal['output'] is None
    assert 'verified' not in terminal and 'total' not in terminal
    assert terminal['message_code'] == 'kkp_ews_upload.controller_cancelled'


def test_controller_partial_terminal_exit_mismatch_preserves_upload_caution(
        tmp_path, monkeypatch):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    terminal_message = (
        'Status unggahan KKP EWS tidak dapat dipastikan (1/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp_ews_upload',
        'percent': 50, 'message': 'KKP EWS terunggah 1/2.',
        'processed': 1, 'total': 2, 'verified': 1,
    })
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'PARTIAL', 'percent': 99, 'output': str(folder),
        'message': terminal_message, 'verified': 1, 'total': 2,
        'message_code': 'kkp_ews_upload.partial_uncertain',
    })
    assert controller.poll() is True
    process.returncode = 1
    assert controller.poll() is False
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['output'] == str(folder.resolve())
    assert terminal['verified'] == 1 and terminal['total'] == 2
    assert terminal['message'] == terminal_message
    assert terminal['message_code'] == 'kkp_ews_upload.partial_uncertain'


def test_controller_error_terminal_after_upload_progress_preserves_uncertain(
        tmp_path, monkeypatch):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp_ews_upload',
        'percent': 50, 'message': 'KKP EWS terunggah 1/2.',
        'processed': 1, 'total': 2, 'verified': 1,
    })
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'ERROR', 'percent': 99, 'output': None,
        'message': 'Worker berhenti setelah kegagalan cleanup.',
        'message_code': 'kkp_ews_upload.error',
    })
    assert controller.poll() is True
    process.returncode = 1
    assert controller.poll() is False
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['output'] == str(folder.resolve())
    assert terminal['verified'] == 1 and terminal['total'] == 2
    assert terminal['message'] == (
        'Unggahan KKP EWS dihentikan; status unggahan belum dapat dipastikan '
        '(1/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    assert terminal['message_code'] == 'kkp_ews_upload.controller_uncertain'


def test_controller_stop_keeps_final_upload_complete_acknowledgement(tmp_path, monkeypatch):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'COMPLETE', 'percent': 100, 'output': str(folder),
        'message': 'Unggahan KKP EWS selesai.', 'verified': 2, 'total': 2,
    })
    controller.stop()
    assert controller._cancel.is_set()
    assert json.loads(process.stdin.getvalue().splitlines()[-1])['command'] == 'stop'
    process.returncode = 0
    assert controller.poll() is False
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'COMPLETE' and terminal['percent'] == 100
    assert terminal['output'] == str(folder)
    assert terminal['verified'] == 2 and terminal['total'] == 2


@pytest.mark.parametrize('request_stop', [False, True])
def test_controller_complete_exit_mismatch_preserves_uncertain(
        tmp_path, monkeypatch, request_stop):
    folder, _ = _upload_folder(tmp_path)
    jobs, controller, process, job, events = _controller_upload_harness(tmp_path, folder)
    monkeypatch.setattr(jobs, 'downloads_folder', lambda: tmp_path)
    controller._enqueue({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'finished',
        'status': 'COMPLETE', 'percent': 100, 'output': str(folder),
        'message': 'Unggahan KKP EWS selesai.', 'verified': 2, 'total': 2,
        'message_code': 'kkp_ews_upload.complete',
    })
    if request_stop:
        controller.stop()
        assert controller._cancel.is_set()
        assert json.loads(process.stdin.getvalue().splitlines()[-1]) == {
            'command': 'stop', 'job_id': controller.job_id}
    else:
        assert process.stdin.getvalue() == ''
    process.returncode = 1
    assert controller.poll() is False
    assert job.closed and not controller.active
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['output'] == str(folder.resolve())
    assert terminal['verified'] == 2 and terminal['total'] == 2
    assert terminal['message'] == (
        'Unggahan KKP EWS dihentikan; status unggahan belum dapat dipastikan '
        '(2/2 terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.')
    assert terminal['message_code'] == 'kkp_ews_upload.controller_uncertain'
