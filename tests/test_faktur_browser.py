"""Offline invoice UI fixture with distinct listing and detail CSV downloads."""
import csv
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest

from support_isolated_browser import browser as browser, context as context
from spt_desktop import credentials, faktur
from spt_desktop.faktur import FakturIncomplete, FakturRefused, _search, capture_faktur
from spt_desktop.output import publish_faktur


SITE = 'https://appportal.intranet.pajak.go.id'
SATU = 'https://satu.intranet.pajak.go.id'
HOME = SITE + '/portal/index.php'
NPWP = '0000000000000001'
LOGIN_FORM = '''<!doctype html><form id="loginform" method="post" action="/login/login/loging_simpel">
<input type="text" name="username"><input id="passwordField" type="password" name="password">
<input id="loginsub" type="submit" value="Login"></form>'''
PORTAL_MENU = '''<!doctype html><a href="#" id="confirm">APLIKASI KONFIRMASI A</a>
<div id="objekfakturct" hidden><a href="#">Detil e-Faktur CTAS</a></div>
<button id="btnSrc" hidden>Cari</button><script>
document.querySelector('#confirm').onclick = () => { document.querySelector('#objekfakturct').hidden = false; };
document.querySelector('#objekfakturct a').onclick = () => { document.querySelector('#btnSrc').hidden = false; };
</script>'''
PORTAL = '''<!doctype html><meta charset="utf-8">
<select id="thpj"><option value="2025">2025</option></select>
<select id="masa"></select>
<select id="ddfaktur"><option value="1">Penjual</option><option value="2">Pembeli</option></select>
<select id="ddpkpm"><option value="1">Semua</option></select>
<select id="ddsts"><option value="2">Semua Status</option></select>
<input id="txtNPWP"><button id="btnSrc">Cari</button>
<div id="loading" style="display:none">Loading</div><div id="output"></div>
<script>
const field = id => document.getElementById(id);
for (let i = 1; i <= 12; ++i) {
    const month = String(i).padStart(2, '0');
    field('masa').add(new Option(month, month));
}
field('btnSrc').onclick = async () => {
    field('loading').style.display = 'block';
    field('output').replaceChildren();
    const fields = { thpj: 'thpj', masa: 'masa', faktur: 'ddfaktur', pkpm: 'ddpkpm',
                     npwp: 'txtNPWP', status: 'ddsts' };
    const body = new URLSearchParams(Object.entries(fields).map(([key,id]) => [key,field(id).value]));
    body.append('kasus', '');
    const response = await fetch('objekfakturct/hasil_oracle.php', {method:'POST', body});
    field('output').innerHTML = await response.text();
    field('loading').style.display = 'none';
};
field('output').addEventListener('click', ({target}) => {
    if (!target.matches('td.tomawas1, td.tomawas2')) return;
    const route = target.matches('.tomawas1') ? 'download_oracle1.php' : 'download_oracle_detil.php';
    window.open('objekfakturct/' + route + '?enwp1=' + target.getAttribute('enwp1'), 'JendelaMawas');
});
</script>'''
HEAD = ('<th>NPWP</th><th>Nama WP</th><th>Jalan</th><th>Telp</th><th>Kd KLU</th><th>Tgl PKP</th>'
        '<th>Download (yang menjadi acuan adalah nilai dpp di header)</th>')


def invoice_routes(context, npwp=NPWP, *, portal=PORTAL, populated_month='01', headers=HEAD, other_periods=False,
                   action_markup=('{caption}', '{caption}')):
    queries, downloads = [], []

    def handle(route):
        url = urlsplit(route.request.url)
        if url.path == '/portal/index.php':
            route.fulfill(content_type='text/html', body=portal)
        elif url.path.endswith('/hasil_oracle.php'):
            posted = parse_qs(route.request.post_data, keep_blank_values=True, strict_parsing=True)
            month, role = posted['masa'][0], posted['faktur'][0]
            queries.append(posted)
            if month == populated_month:
                caption = 'Faktur Penjualan' if role == '1' else 'Faktur Pembelian'
                summary = action_markup[0].format(caption=caption)
                detail = action_markup[1].format(caption='Detil Objek Faktur')
                cells = (f'<td class="tomawas1" title="klik untuk download detil" enwp1="summary{role}">{summary}</td>'
                         f'<td class="tomawas2" title="klik untuk download detil" enwp1="detail{role}">{detail}</td>')
            else:
                cells = (f'<td>hanya ada di masa {populated_month}</td>' if other_periods
                         else '<td>tidak ada data</td>')
            result = (f'<div class="panel-heading">Hasil Pencarian : Tahun Pajak 2025  Masa Pajak {month}</div>'
                      f'<table id="example"><thead><tr>{headers}</tr></thead>'
                      f'<tbody><tr><td>{npwp}</td>{"<td>synthetic</td>" * 5}{cells}</tr></tbody></table>')
            route.fulfill(content_type='text/html', body=result)
        elif url.path.split('/')[-1] in ('download_oracle1.php', 'download_oracle_detil.php'):
            token = parse_qs(url.query)['enwp1'][0]
            downloads.append(token)
            name = attachment_name(token[:-1], token[-1], populated_month)
            route.fulfill(headers={'content-type': 'text/csv',
                                   'content-disposition': f'attachment; filename="{name}"'},
                          body=f'Kind;Amount\r\n{token};1\r\n'.encode())
        else:
            route.abort()

    context.route(SITE + '/**', handle)
    return queries, downloads


def attachment_name(kind, role, month='01', npwp=NPWP):
    prefix = 'objekfakturdetil' if kind == 'detail' else 'objekfaktur'
    role_name = {'1': 'penjual', '2': 'pembeli'}[role]
    return f'{prefix}_{npwp}_tahun_2025{month}_{role_name}_semua.csv'


@pytest.mark.parametrize(('saved', 'headless'), [(True, False), (False, False), (True, True)])
def test_open_faktur_authenticates_then_uses_the_portal_menu(context, monkeypatch, saved, headless):
    requests, reads, prompts = [], [], []

    def handle(route):
        path = urlsplit(route.request.url).path
        if path == '/login/':
            script = '''<script>
document.querySelector('form').onsubmit = async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const reply = await fetch(form.action, {method:'POST', body:new URLSearchParams(new FormData(form))});
    if (reply.ok) location.assign('/portal/index.php');
};</script>'''
            route.fulfill(content_type='text/html', body=LOGIN_FORM + script)
        elif path == '/login/login/loging_simpel':
            requests.append(parse_qs(route.request.post_data, strict_parsing=True))
            route.fulfill(status=200, body='OK')
        elif path == '/portal/index.php':
            route.fulfill(content_type='text/html', body=PORTAL_MENU)
        else:
            route.abort()

    def read(target, *, read_blob=True):
        reads.append((target, read_blob))
        if target == 'SPTDownloader:login:' + SITE:
            return 'SYNTHETIC_PORTAL_USER', 'SYNTHETIC_LEGACY_PASSWORD'.encode('utf-16-le') if read_blob else b''
        if target == 'SPTDownloader:login:' + SATU:
            return 'SYNTHETIC_SATU_USER', 'SYNTHETIC_SHARED_PASSWORD'.encode('utf-16-le')
        return None

    context.route(SITE + '/**', handle)
    monkeypatch.setattr(credentials, '_read_credential', read)
    page = context.new_page()

    def login_required():
        prompts.append(True)
        if not saved:
            page.goto(HOME)

    account = faktur.open_faktur(page, login_required, lambda: None, headless=headless)
    assert account == ('SYNTHETIC_PORTAL_USER' if headless else None)
    assert page.locator('#btnSrc').is_visible() and prompts == ([] if headless else [True])
    assert reads == ([('SPTDownloader:login:' + SITE, False), ('SPTDownloader:login:' + SATU, True)] if saved else [])
    assert requests == ([{'username': ['SYNTHETIC_PORTAL_USER'],
                          'password': ['SYNTHETIC_SHARED_PASSWORD']}] if saved else [])


@pytest.mark.parametrize('variant', ['different-origin', 'different-action', 'challenge',
                                    'extra-control', 'hidden-password', 'no-username', 'no-satu'])
def test_login_form_fails_closed_without_credential_submission(context, monkeypatch, variant):
    change = {
        'different-action': ('/login/login/loging_simpel', SATU + '/login/'),
        'challenge': ('</form>', '</form><input name="captcha">'),
        'extra-control': ('</form>', '<input name="unreviewed"></form>'),
        'hidden-password': ('type="password"', 'type="password" hidden'),
    }
    reads, unexpected_posts = [], []

    def read(target, *, read_blob=True):
        reads.append((target, read_blob))
        if target == 'SPTDownloader:login:' + SITE and variant != 'no-username':
            return 'SYNTHETIC_PORTAL_USER', b''
        return None

    first, second = change.get(variant, ('</form>', '</form>'))
    page_url = (SATU if variant == 'different-origin' else SITE) + '/login/'
    context.route(page_url, lambda route: route.fulfill(
        content_type='text/html', body=LOGIN_FORM.replace(first, second)))
    monkeypatch.setattr(credentials, '_read_credential', read)
    page = context.new_page()
    page.on('request', lambda request: unexpected_posts.append(request.url) if request.method == 'POST' else None)
    page.goto(page_url)
    faktur._login_saved(page, lambda: None)
    expected_reads = {'no-username': [('SPTDownloader:login:' + SITE, False)],
                      'no-satu': [('SPTDownloader:login:' + SITE, False), ('SPTDownloader:login:' + SATU, True)]}
    assert reads == expected_reads.get(variant, [])
    assert page.locator('input[name="username"]').input_value() == ''
    assert page.locator('#passwordField').input_value() == ''
    assert not unexpected_posts


@pytest.mark.parametrize('action_markup', [
    ('{caption}', '{caption}'),
    ('<a href="#">{caption}</a>', '<a href="javascript:void(0);">{caption}</a>'),
])
def test_downloads_both_csv_types_for_each_populated_role_and_audits_all_24_searches(
        context, tmp_path, action_markup):
    wrapped_headers = HEAD.replace('<th>Download (yang menjadi acuan adalah nilai dpp di header)</th>',
                                   '<th colspan="2">Download <br><font color="red" size="2">'
                                   '(yang menjadi acuan adalah nilai dpp di header)</font></th>')
    queries, downloads = invoice_routes(context, headers=wrapped_headers, action_markup=action_markup)
    page = context.new_page()
    page.goto(HOME)
    counts = []
    complete, digests, taxpayer_name = capture_faktur(page, tmp_path, NPWP, 2025, lambda *count: counts.append(count), lambda: None)
    assert complete and taxpayer_name == 'synthetic'
    assert not page.locator('#output #example').count()
    assert context.pages == [page]
    assert [(q['masa'], q['faktur']) for q in queries] == [
        ([f'{month:02d}'], [role]) for month in range(1, 13) for role in ('1', '2')]
    assert all(q['npwp'] == [NPWP] and q['thpj'] == ['2025'] and q['pkpm'] == ['1'] and q['status'] == ['2']
               and q['kasus'] == ['']
               for q in queries)
    assert downloads == ['summary1', 'detail1', 'summary2', 'detail2']
    assert (tmp_path / '2025-01-Penjual-Faktur.csv').read_bytes() == b'Kind;Amount\r\nsummary1;1\r\n'
    assert (tmp_path / '2025-01-Pembeli-Detail.csv').read_bytes() == b'Kind;Amount\r\ndetail2;1\r\n'
    with (tmp_path / 'Audit_Faktur.csv').open(encoding='utf-8-sig', newline='') as stream:
        audit = list(csv.DictReader(stream))
    assert [row['Status'] for row in audit] == ['LENGKAP'] * 2 + ['KOSONG'] * 22
    assert counts[-1] == (24, 24)
    assert digests == {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in tmp_path.iterdir()}


def test_refuses_download_when_result_belongs_to_another_taxpayer(context, tmp_path):
    _, downloads = invoice_routes(context, npwp='0000000000000002')
    page = context.new_page()
    page.goto(HOME)
    with pytest.raises(FakturRefused, match='taxpayer'):
        capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)
    assert not downloads and not list(tmp_path.iterdir())


def test_search_does_not_use_empty_seller_result_for_buyer_of_same_month(context):
    queries, _ = invoice_routes(context, populated_month='02')
    buyer = []

    def omit_buyer_table(route):
        fields = parse_qs(route.request.post_data, keep_blank_values=True)
        if fields['faktur'] == ['2']:
            buyer.append(fields['masa'])
            route.fulfill(content_type='text/html', body='<div>synthetic incomplete response</div>')
        else:
            route.fallback()

    context.route(SITE + '/portal/objekfakturct/hasil_oracle.php', omit_buyer_table)
    page = context.new_page()
    page.goto(HOME)
    assert _search(page, NPWP, 2025, '01', '1', lambda: None) == ('synthetic', None)
    with pytest.raises(FakturIncomplete, match='table was unavailable'):
        _search(page, NPWP, 2025, '01', '2', lambda: None)
    assert [query['faktur'] for query in queries] == [['1']]
    assert buyer == [['01']]


def test_invoice_publication_refuses_a_csv_changed_after_capture(tmp_path):
    source = tmp_path / 'private'
    source.mkdir()
    report = source / 'Audit_Faktur.csv'
    report.write_bytes(b'Tahun,Masa,Status\r\n2025,01,KOSONG\r\n')
    csv_name = '2025-02-Pembeli-Detail.csv'
    invoice = source / csv_name
    first = b'Kind,Amount\r\nfixture,1\r\n'
    invoice.write_bytes(b'Kind,Amount\r\nfixture,2\r\n')
    checksums = {report.name: hashlib.sha256(report.read_bytes()).hexdigest(),
                 csv_name: hashlib.sha256(first).hexdigest()}
    downloads = tmp_path / 'Downloads'
    job = 'a' * 32
    scope = {'npwp': NPWP, 'year': 2025, 'year_basis': 'period', 'taxpayer_name': 'SYNTHETIC'}
    final = downloads / f'{NPWP} - SYNTHETIC' / '2025' / 'Detail Faktur'

    with pytest.raises(ValueError, match='changed after capture'):
        publish_faktur(source, downloads, job, checksums, lambda: None, scope=scope)
    assert not final.exists()

    invoice.write_bytes(first)
    published, audit_only = publish_faktur(source, downloads, job, checksums, lambda: None, scope=scope)
    assert published == final and not audit_only
    assert (published / csv_name).read_bytes() == first


def test_search_interruption_keeps_audit_partial_and_remaining_scopes_pending(context, tmp_path, monkeypatch):
    queries, downloads = invoice_routes(context)
    context.route(SITE + '/portal/objekfakturct/hasil_oracle.php', lambda route: route.abort())
    page = context.new_page()
    page.goto(HOME)
    captured = []
    monkeypatch.setattr(faktur.diagnostics, 'record', lambda event, **fields: captured.append((event, fields)))

    complete, digests, name = capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)

    assert not complete and not name and not queries and not downloads
    assert set(digests) == {'Audit_Faktur.csv'}
    event, fields = captured[0]
    assert (event, fields['faktur_step'], fields['faktur_search_phase']) == ('capture.partial', 'search', 'request')
    with (tmp_path / 'Audit_Faktur.csv').open(encoding='utf-8-sig', newline='') as stream:
        audit = list(csv.DictReader(stream))
    assert audit[0]['Keterangan'] == 'Pencarian terhenti saat pengiriman Cari'
    assert [row['Status'] for row in audit] == ['PARTIAL'] + ['BELUM DIPROSES'] * 23


def test_other_period_status_keeps_all_24_searches_and_downloads(context, tmp_path):
    queries, downloads = invoice_routes(context, populated_month='02', other_periods=True)
    page = context.new_page()
    page.goto(HOME)
    complete, digests, taxpayer_name = capture_faktur(
        page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)
    assert complete and taxpayer_name == 'synthetic'
    assert len(queries) == 24
    assert [(q['masa'][0], q['faktur'][0]) for q in queries] == [
        (f'{month:02d}', role) for month in range(1, 13) for role in ('1', '2')]
    assert downloads == ['summary1', 'detail1', 'summary2', 'detail2']
    assert len(digests) == 5
    with (tmp_path / 'Audit_Faktur.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert [row['Status'] for row in rows] == ['KOSONG'] * 2 + ['LENGKAP'] * 2 + ['KOSONG'] * 20
