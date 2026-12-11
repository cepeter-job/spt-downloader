"""Synthetic refusal cases for Appportal result and CSV custody."""
import csv
import hashlib
import json
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error as BrowserError

from support_isolated_browser import browser as browser, context as context
from spt_desktop import diagnostics, faktur
from spt_desktop.faktur import FakturIncomplete, FakturRefused, _result, _search, _validate_csv, capture_faktur
from test_faktur_browser import HEAD, HOME, NPWP, PORTAL, SITE, invoice_routes


RESULT_TITLE = 'Hasil Pencarian : Tahun Pajak 2025 Masa Pajak 01'
TAXPAYER_CELLS = f'<td>{NPWP}</td>' + '<td>synthetic</td>' * 5
EMPTY_ROW = f'<tr>{TAXPAYER_CELLS}<td>tidak ada data</td></tr>'


def test_browser_interruption_records_only_the_fixed_stage_and_pending_scopes(tmp_path, monkeypatch):
    calls = []

    def interrupt(page, npwp, year, month, role, check_cancel):
        calls.append((month, role))
        raise BrowserError('SYNTHETIC_UNSAFE_BROWSER_EXCEPTION')

    monkeypatch.setattr(faktur, '_search', interrupt)
    complete, digests, taxpayer_name = capture_faktur(object(), tmp_path, NPWP, 2025, lambda *_: None, lambda: None)
    audit = tmp_path / 'Audit_Faktur.csv'
    with audit.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert not complete and taxpayer_name == '' and calls == [('01', '1')]
    assert set(digests) == {audit.name}
    assert (rows[0]['Status'], rows[0]['Keterangan']) == ('PARTIAL', 'Pencarian terhenti')
    assert [row['Status'] for row in rows[1:]] == ['BELUM DIPROSES'] * 23
    assert 'SYNTHETIC_UNSAFE_BROWSER_EXCEPTION' not in audit.read_text(encoding='utf-8-sig')


@pytest.mark.parametrize(('original', 'replacement', 'error', 'message'), [
    pytest.param('id="example"', 'id="unexpected"', FakturIncomplete, 'unavailable', id='unknown-table'),
    pytest.param('class="panel-heading"', 'class="unexpected"', FakturIncomplete, 'unavailable', id='missing-period'),
    pytest.param(RESULT_TITLE, RESULT_TITLE.replace('01', '02'), FakturRefused, 'period', id='wrong-period'),
    pytest.param('<th>Nama WP</th>', '<th>Unexpected</th>', FakturRefused, 'headers', id='changed-header'),
    pytest.param('<th>NPWP</th><th>Nama WP</th>', '<th>Nama WP</th><th>NPWP</th>',
                 FakturRefused, 'headers', id='reordered-headers'),
    pytest.param(EMPTY_ROW, '', FakturRefused, 'ambiguous', id='missing-taxpayer-row'),
    pytest.param(EMPTY_ROW, EMPTY_ROW * 2, FakturRefused, 'ambiguous', id='duplicate-taxpayer-rows'),
    pytest.param('<td>tidak ada data</td>', '', FakturRefused, 'taxpayer', id='missing-result-cell'),
    pytest.param('tidak ada data', 'belum tersedia', FakturRefused, 'actions', id='unreviewed-empty-caption'),
    pytest.param('</tr></tbody>', '<td>x</td><td>y</td></tr></tbody>', FakturRefused, 'actions', id='extra-action'),
])
def test_unknown_result_structure_cannot_certify_an_empty_month(context, original, replacement, error, message):
    result = (f'<div id="output"><div class="panel-heading">{RESULT_TITLE}</div>'
              f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{EMPTY_ROW}</tbody></table></div>')
    page = context.new_page()
    page.set_content(result.replace(original, replacement, 1))
    with pytest.raises(error, match=message):
        _result(page, NPWP, 2025, '01')


@pytest.mark.parametrize('caption', [
    'hanya ada di masa 02',
    'hanya ada di masa 02, 03, 12',
    'Hanya ada di masa 02,03,12.',
    'hanya ada di masa 02, 03, 12,',
    'hanya ada di masa 02, 03, 04, 05, 06, 07, 08, 09, 10, 11, 12',
])
@pytest.mark.parametrize('role', ['1', '2'])
def test_other_period_list_certifies_only_requested_empty_month(context, caption, role):
    page = context.new_page()
    row = EMPTY_ROW.replace('tidak ada data', caption)
    page.set_content(f'<div id="output"><div class="panel-heading">{RESULT_TITLE}</div>'
                     f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table></div>')
    assert _result(page, NPWP, 2025, '01', role=role) == ('synthetic', None)


@pytest.mark.parametrize('status_cell', [
    '<td>hanya ada di masa 01, 02</td>',
    '<td>hanya ada di masa 02, 02</td>',
    '<td>hanya ada di masa 00, 02</td>',
    '<td>hanya ada di masa 02, 13</td>',
    '<td>hanya ada di masa 02, 03, dst...</td>',
    '<td>hanya ada di masa 02, 03 tetapi gagal</td>',
    '<td>hanya ada di masa</td>',
    '<td colspan="2">hanya ada di masa 02</td>',
    '<td rowspan="2">hanya ada di masa 02</td>',
    '<td class="tomawas1" enwp1="synthetic">hanya ada di masa 02</td>',
    '<td><a href="#">hanya ada di masa 02</a></td>',
    '<td onclick="void(0)">hanya ada di masa 02</td>',
    '<td><button>hanya ada di masa 02</button></td>',
])
def test_other_period_list_refuses_conflicts_and_unreviewed_controls(context, status_cell):
    page = context.new_page()
    row = EMPTY_ROW.replace('<td>tidak ada data</td>', status_cell)
    page.set_content(f'<div id="output"><div class="panel-heading">{RESULT_TITLE}</div>'
                     f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table></div>')
    with pytest.raises(FakturRefused, match='actions'):
        _result(page, NPWP, 2025, '01', role='1')


def test_result_shape_records_only_structure_and_preserves_refusal(context, tmp_path):
    private = 'SYNTHETIC_PRIVATE_TAXPAYER'
    token = 'SYNTHETIC_PRIVATE_TOKEN'
    action_cells = (f'<td colspan="2">Tidak Ada Data</td><td><a class="tomawas1" enwp1="{token}" '
                    'title="klik untuk download detil">Faktur Penjualan</a></td>'
                    f'<td rowspan="2"><button class="tomawas2" enwp1="{token}">Detil Objek Faktur</button></td>')
    row = f'<tr><td>{NPWP}</td><td>{private}</td>' + '<td>synthetic</td>' * 4 + action_cells + '</tr>'
    page = context.new_page()
    page.set_content(f'<div id="output"><div class="panel-heading">{RESULT_TITLE}</div>'
                     f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table></div>')
    with diagnostics.session(tmp_path, 'worker') as log:
        with pytest.raises(FakturRefused, match='actions'):
            _result(page, NPWP, 2025, '01', role='1')
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    assert all(value not in data for value in (NPWP, private, token, 'Tidak Ada Data'))
    records = [json.loads(line) for line in data.splitlines()]
    shape = next(row for row in records if row['event'] == 'faktur.result_shape')
    assert shape['faktur_result_cells'] == 9 and shape['faktur_result_role'] == 'seller'
    assert shape['faktur_result_month'] == 1
    cells = {row['faktur_result_cell']: row for row in records if row['event'] == 'faktur.result_cell_shape'}
    assert len(cells) == 9 and all(cells[i]['faktur_result_caption'] == 'identity' for i in range(1, 7))
    assert cells[7]['faktur_result_colspan'] == 2 and cells[7]['faktur_result_caption'] == 'empty_variant'
    assert cells[8]['faktur_result_summary_nested'] == 1 and cells[8]['faktur_result_summary_self'] == 0
    assert cells[8]['faktur_result_token_controls'] == cells[8]['faktur_result_title_controls'] == 1
    assert cells[8]['faktur_result_links'] == 1 and cells[8]['faktur_result_caption'] == 'seller'
    assert cells[9]['faktur_result_rowspan'] == 2 and cells[9]['faktur_result_detail_nested'] == 1
    assert cells[9]['faktur_result_buttons'] == 1 and cells[9]['faktur_result_caption'] == 'detail'


@pytest.mark.parametrize('valid', [True, False])
def test_optional_result_shape_failure_cannot_change_result_validation(context, monkeypatch, valid):
    def broken_recorder(*_args):
        raise TypeError('synthetic result diagnostic failure')

    monkeypatch.setattr(faktur.diagnostics, 'active', lambda: True)
    monkeypatch.setattr(faktur, '_record_result_shape', broken_recorder)
    page = context.new_page()
    row = EMPTY_ROW if valid else EMPTY_ROW.replace('tidak ada data', 'unreviewed')
    page.set_content(f'<div id="output"><div class="panel-heading">{RESULT_TITLE}</div>'
                     f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table></div>')
    if valid:
        assert _result(page, NPWP, 2025, '01') == ('synthetic', None)
    else:
        with pytest.raises(FakturRefused, match='actions'):
            _result(page, NPWP, 2025, '01')


@pytest.mark.parametrize(('body_change', 'error', 'field_count', 'status_count', 'kasus_count'), [
    ("body.set('faktur', '2');", 'binding changed', 7, 1, 1),
    ("body.delete('status');", 'binding changed', 6, 0, 1),
    ("body.append('status', '2');", 'Unexpected Appportal search fields', 8, 2, 1),
    ("body.set('kasus', 'synthetic');", 'binding changed', 7, 1, 1),
    ("body.append('kasus', '');", 'Unexpected Appportal search fields', 8, 1, 2),
    ("body.delete('kasus'); body.append('unknown', '');", 'binding changed', 7, 1, 0),
    ("body.set('npwp', '');", 'binding changed', 7, 1, 1),
])
def test_search_refuses_a_post_with_incorrect_scope_fields(context, body_change, error, field_count, status_count, kasus_count, monkeypatch):
    portal = PORTAL.replace('const response = await fetch', body_change + '\n    const response = await fetch')
    posts = []
    shapes = []
    monkeypatch.setattr(faktur.diagnostics, 'active', lambda: True)
    monkeypatch.setattr(faktur.diagnostics, 'record', lambda event, **fields: shapes.append((event, fields)))

    def handle(route):
        path = urlsplit(route.request.url).path
        if path == '/portal/index.php':
            route.fulfill(content_type='text/html', body=portal)
        elif path == '/portal/objekfakturct/hasil_oracle.php':
            posts.append(route.request.method)
            route.fulfill(content_type='text/html', body='<div>synthetic search</div>')
        else:
            route.abort()

    context.route(SITE + '/**', handle)
    page = context.new_page()
    page.goto(HOME)
    with pytest.raises(FakturRefused, match=error):
        _search(page, NPWP, 2025, '01', '1', lambda: None)
    assert posts == ['POST']
    event, shape = shapes[-1]
    assert event == 'faktur.search_shape'
    assert shape['faktur_post_encoding'] == 'form'
    assert shape['faktur_post_status'] == status_count
    assert shape['faktur_post_kasus'] == kasus_count
    assert shape['faktur_post_fields'] == field_count
    assert NPWP not in str(shapes)


@pytest.mark.parametrize('valid', [True, False])
def test_optional_shape_failure_cannot_change_search_acceptance(context, monkeypatch, valid):
    attempts = []

    def broken_recorder(*_args):
        attempts.append(True)
        raise TypeError('synthetic diagnostic failure')

    monkeypatch.setattr(faktur.diagnostics, 'active', lambda: True)
    monkeypatch.setattr(faktur, '_record_search_shape', broken_recorder)
    portal = PORTAL if valid else PORTAL.replace("body.append('kasus', '');", "body.append('kasus', 'wrong');")
    queries, downloads = invoice_routes(context, portal=portal, populated_month='02')
    page = context.new_page()
    page.goto(HOME)
    if valid:
        _, cells = _search(page, NPWP, 2025, '01', '1', lambda: None)
        assert cells is None
    else:
        with pytest.raises(FakturRefused, match='binding changed'):
            _search(page, NPWP, 2025, '01', '1', lambda: None)
    assert attempts == [True] and len(queries) == 1 and downloads == []


def test_unavailable_search_option_prevents_dispatch(context):
    queries, downloads = invoice_routes(context)
    page = context.new_page()
    page.goto(HOME)
    with pytest.raises(FakturIncomplete, match='filter unavailable'):
        _search(page, NPWP, 2024, '01', '1', lambda: None)
    assert queries == downloads == []


@pytest.mark.parametrize(('raw', 'error'), [
    pytest.param(b'', 'did not deliver a CSV', id='empty'),
    pytest.param(b'\xef\xbb\xbf \r\n\t', 'did not deliver a CSV', id='blank-after-bom'),
    pytest.param(b'<b>synthetic; error</b>', 'did not deliver a CSV', id='html'),
    pytest.param(b'{"status":"failed", "error":"synthetic"}', 'did not deliver a CSV', id='json'),
    pytest.param(b'Kind,Amount\x00\r\n', 'did not deliver a CSV', id='nul'),
    pytest.param(b'synthetic error\r\nKind,Amount\r\n', 'header', id='missing-header'),
    pytest.param(b'"Only one field, despite the comma"\r\n', 'header', id='quoted-single-field'),
    pytest.param(b'Faktur Penjualan\r\n<html>error, message</html>', 'header', id='html-after-title'),
    pytest.param(b'sep=|\r\n<html>error|message</html>', 'header', id='html-after-directive'),
    pytest.param(b'sep=^\r\nKind^Amount\r\n', 'separator', id='unknown-directive'),
])
def test_invalid_csv_is_refused_without_changing_its_bytes(tmp_path, raw, error):
    path = tmp_path / 'synthetic.csv'
    path.write_bytes(raw)
    with pytest.raises(FakturIncomplete, match=error):
        _validate_csv(path, caption='Faktur Penjualan')
    assert path.read_bytes() == raw


@pytest.mark.parametrize('raw', [
    pytest.param(b'\xff\xfe' + 'Kind\tAmount\r\nSynthetic\t1\r\n'.encode('utf-16-le'), id='utf16-tab'),
    pytest.param(b'Kind|Amount\r\nSynthetic|1\r\n', id='pipe'),
    pytest.param(b'sep=|\r\nKind|Amount\r\nSynthetic|1\r\n', id='declared-pipe'),
    pytest.param(b'"Faktur Penjualan"\r\n\r\nKind;Amount\r\nSynthetic;1\r\n', id='known-title'),
    pytest.param(b'"Invoice\r\nkind";Amount\r\nSynthetic;1\r\n', id='multiline-header'),
])
def test_csv_hashes_original_bytes(tmp_path, raw):
    path = tmp_path / 'synthetic.csv'
    path.write_bytes(raw)
    assert _validate_csv(path, caption='Faktur Penjualan') == hashlib.sha256(raw).hexdigest()
    assert path.read_bytes() == raw


def test_csv_header_diagnostics_emit_only_separator_categories(tmp_path, monkeypatch):
    path = tmp_path / 'synthetic.csv'
    path.write_bytes(b'SYNTHETIC_PRIVATE_TITLE\r\nColumn A|Column B\r\n')
    events = []
    monkeypatch.setattr(faktur.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    with pytest.raises(FakturIncomplete, match='header'):
        _validate_csv(path, caption='Faktur Penjualan')
    assert events == [('faktur.csv_header_rejected', {
        'level': 'WARNING', 'operation': 'faktur',
        'faktur_csv_first_separator': 'none', 'faktur_csv_second_separator': 'pipe',
    })]


@pytest.mark.parametrize(('failed', 'filename', 'body'), [
    ('detail', 'synthetic.txt', b'Kind;Amount\r\nSynthetic;1\r\n'),
    ('detail', 'synthetic.csv', b'<strong>synthetic error</strong>'),
    ('summary', 'synthetic.csv', b'Synthetic error\r\nKind;Amount\r\n'),
])
def test_rejected_csv_keeps_verified_companion_and_marks_only_affected_role_partial(
        context, tmp_path, failed, filename, body):
    queries, downloads = invoice_routes(context)
    rejected = []

    def rejected_attachment(route):
        rejected.append(urlsplit(route.request.url).path)
        route.fulfill(headers={'content-type': 'text/csv',
                               'content-disposition': f'attachment; filename="{filename}"'}, body=body)

    endpoint = 'download_oracle1.php' if failed == 'summary' else 'download_oracle_detil.php'
    path = '/portal/objekfakturct/' + endpoint
    rejected_url = SITE + path + '?enwp1=' + failed + '1'
    context.route(lambda url: url == rejected_url, rejected_attachment)
    page = context.new_page()
    page.goto(HOME)

    complete, digests, taxpayer_name = capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)

    assert not complete and rejected == [path] and len(queries) == 24
    kept = 'detail' if failed == 'summary' else 'summary'
    assert downloads == [kept + '1', 'summary2', 'detail2']
    companion = '2025-01-Penjual-' + ('Detail.csv' if kept == 'detail' else 'Faktur.csv')
    with (tmp_path / 'Audit_Faktur.csv').open(encoding='utf-8-sig', newline='') as stream:
        audit = list(csv.DictReader(stream))
    assert audit[0]['Status'] == 'PARTIAL'
    assert audit[0]['Faktur'] == (companion if kept == 'summary' else '')
    assert audit[0]['Detil Objek Faktur'] == (companion if kept == 'detail' else '')
    assert [row['Status'] for row in audit[1:]] == ['LENGKAP'] + ['KOSONG'] * 22
    assert {file.name for file in tmp_path.iterdir()} == {
        'Audit_Faktur.csv', companion, '2025-01-Pembeli-Faktur.csv', '2025-01-Pembeli-Detail.csv',
    }
    assert digests[companion] == hashlib.sha256(f'Kind;Amount\r\n{kept}1;1\r\n'.encode()).hexdigest()
