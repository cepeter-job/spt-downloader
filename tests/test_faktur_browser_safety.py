"""Synthetic refusal cases for Appportal result and CSV custody."""
import csv
import hashlib
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error as BrowserError

from support_isolated_browser import browser as browser, context as context
from spt_desktop import faktur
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


@pytest.mark.parametrize(('body_change', 'error'), [
    ("body.set('faktur', '2');", 'binding changed'),
    ("body.delete('status');", 'binding changed'),
    ("body.append('status', '2');", 'Unexpected Appportal search fields'),
])
def test_search_refuses_a_post_with_incorrect_scope_fields(context, body_change, error):
    portal = PORTAL.replace('const response = await fetch', body_change + '\n    const response = await fetch')
    posts = []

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
])
def test_invalid_csv_is_refused_without_changing_its_bytes(tmp_path, raw, error):
    path = tmp_path / 'synthetic.csv'
    path.write_bytes(raw)
    with pytest.raises(FakturIncomplete, match=error):
        _validate_csv(path)
    assert path.read_bytes() == raw


def test_utf16_csv_hashes_original_bytes(tmp_path):
    path = tmp_path / 'synthetic.csv'
    raw = b'\xff\xfe' + 'Kind\tAmount\r\nSynthetic\t1\r\n'.encode('utf-16-le')
    path.write_bytes(raw)
    assert _validate_csv(path) == hashlib.sha256(raw).hexdigest()
    assert path.read_bytes() == raw


@pytest.mark.parametrize(('filename', 'body'), [
    ('synthetic.txt', b'Kind;Amount\r\nSynthetic;1\r\n'),
    ('synthetic.csv', b'<strong>synthetic error</strong>'),
])
def test_missing_verified_detail_keeps_summary_and_marks_only_affected_role_partial(context, tmp_path, filename, body):
    queries, downloads = invoice_routes(context)
    rejected = []

    def detail_attachment(route):
        rejected.append(urlsplit(route.request.url).path)
        route.fulfill(headers={'content-type': 'text/csv',
                               'content-disposition': f'attachment; filename="{filename}"'}, body=body)

    path = '/portal/objekfakturct/download_oracle_detil.php'
    detail_url = SITE + path + '?enwp1=detail1'
    context.route(lambda url: url == detail_url, detail_attachment)
    page = context.new_page()
    page.goto(HOME)

    complete, digests, taxpayer_name = capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)

    assert not complete and rejected == [path] and len(queries) == 24
    assert downloads == ['summary1', 'summary2', 'detail2']
    summary = '2025-01-Penjual-Faktur.csv'
    with (tmp_path / 'Audit_Faktur.csv').open(encoding='utf-8-sig', newline='') as stream:
        audit = list(csv.DictReader(stream))
    assert (audit[0]['Status'], audit[0]['Faktur'], audit[0]['Detil Objek Faktur']) == ('PARTIAL', summary, '')
    assert [row['Status'] for row in audit[1:]] == ['LENGKAP'] + ['KOSONG'] * 22
    assert {file.name for file in tmp_path.iterdir()} == {
        'Audit_Faktur.csv', summary, '2025-01-Pembeli-Faktur.csv', '2025-01-Pembeli-Detail.csv',
    }
    assert digests[summary] == hashlib.sha256(b'Kind;Amount\r\nsummary1;1\r\n').hexdigest()
