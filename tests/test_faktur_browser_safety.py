"""Synthetic refusal cases for Appportal result and CSV custody."""
import base64
from contextlib import contextmanager
import csv
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error as BrowserError

from coretax_browser import CaptureCancelled
from support_isolated_browser import browser as browser, context as context
from spt_desktop import diagnostics, faktur
from spt_desktop.faktur import FakturIncomplete, FakturRefused, _result, _search, _validate_csv, capture_faktur
from test_faktur_browser import HEAD, HOME, NPWP, SITE, attachment_name, invoice_routes


RESULT_TITLE = 'Hasil Pencarian : Tahun Pajak 2025 Masa Pajak 01'
TAXPAYER_CELLS = f'<td>{NPWP}</td>' + '<td>synthetic</td>' * 5
EMPTY_ROW = f'<tr>{TAXPAYER_CELLS}<td>tidak ada data</td></tr>'


@pytest.mark.parametrize('disposition', [
    'ATTACHMENT \t; filename = "{name}" \t;',
    'attachment; filename= {name} \t;',
])
def test_attachment_name_accepts_reviewed_quoting_and_spacing(disposition):
    name = attachment_name('summary', '1')
    faktur._bind_filename(disposition.format(name=name), 'download_oracle1.php', NPWP, 2025, '01', '1')


@pytest.mark.parametrize('disposition', [
    'attachment; filename="{name}',
    'attachment; filename={name}; extra=unexpected',
    'attachment; filename="{name}\n"',
])
def test_attachment_name_rejects_unreviewed_header_forms(disposition):
    name = attachment_name('summary', '1')
    with pytest.raises(FakturIncomplete, match='did not identify'):
        faktur._bind_filename(disposition.format(name=name), 'download_oracle1.php', NPWP, 2025, '01', '1')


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
    pytest.param('<td>tidak ada data</td>', '<td><button>tidak ada data</button></td>',
                 FakturRefused, 'actions', id='empty-caption-with-control'),
    pytest.param('<td>tidak ada data</td>', '<td hidden>tidak ada data</td>',
                 FakturRefused, 'actions', id='hidden-empty-caption'),
    pytest.param('<td>tidak ada data</td>', '<td><span hidden>tidak ada data</span></td>',
                 FakturRefused, 'actions', id='hidden-descendant'),
    pytest.param('<td>tidak ada data</td>', '<td><span style="display:none">tidak ada data</span></td>',
                 FakturRefused, 'actions', id='styled-hidden-descendant'),
    pytest.param('<td>tidak ada data</td>', '<td><span class="unknown">tidak ada data</span></td>',
                 FakturRefused, 'actions', id='unreviewed-descendant-class'),
    pytest.param(f'<td>{NPWP}</td>', f'<td><span hidden>{NPWP}</span></td>',
                 FakturRefused, 'taxpayer', id='hidden-identity'),
    pytest.param('<td>synthetic</td>', '<td><span aria-hidden="true">synthetic</span></td>',
                 FakturRefused, 'taxpayer', id='hidden-name'),
    pytest.param('<th>Nama WP</th>', '<th><span hidden>Nama WP</span></th>',
                 FakturRefused, 'headers', id='hidden-header'),
    pytest.param('<th>Nama WP</th>', '<th colspan="2">Nama WP</th>',
                 FakturRefused, 'headers', id='foreign-header-span'),
    pytest.param('<th>Nama WP</th>', '<th><span style="font-size:0px">Nama WP</span></th>',
                 FakturRefused, 'headers', id='zero-font-header'),
    pytest.param('<th>Nama WP</th>', '<th><font color="red" hidden>Nama WP</font></th>',
                 FakturRefused, 'headers', id='hidden-font-header'),
    pytest.param('<th>Nama WP</th>', '<th><span style="display:none">Nama WP</span></th>',
                 FakturRefused, 'headers', id='hidden-styled-header'),
    pytest.param('<th>Nama WP</th>', '<th><span class="unknown">Nama WP</span></th>',
                 FakturRefused, 'headers', id='unknown-header-class'),
    pytest.param('<th>Nama WP</th>', '<th><span onclick="void(0)">Nama WP</span></th>',
                 FakturRefused, 'headers', id='interactive-header'),
    pytest.param('<th>Nama WP</th>', '<th><span style="color:transparent">Nama WP</span></th>',
                 FakturRefused, 'headers', id='transparent-header'),
    pytest.param('<th>Nama WP</th>', '<th rowspan="2">Nama WP</th>',
                 FakturRefused, 'headers', id='rowspan-header'),
    pytest.param('</tr></tbody>', '<td>x</td><td>y</td></tr></tbody>', FakturRefused, 'actions', id='extra-action'),
])
def test_unknown_result_structure_cannot_certify_an_empty_month(context, original, replacement, error, message):
    result = (f'<div id="output"><div class="panel-heading">{RESULT_TITLE}</div>'
              f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{EMPTY_ROW}</tbody></table></div>')
    page = context.new_page()
    observed = page.evaluate(faktur._RESULT_JS, result.replace(original, replacement, 1))
    with pytest.raises(error, match=message):
        _result(observed, NPWP, 2025, '01')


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
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    assert _result(observed, NPWP, 2025, '01', role=role) == ('synthetic', None)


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
    '<td><span hidden>hanya ada di masa 02</span></td>',
    '<td><span style="visibility:hidden">hanya ada di masa 02</span></td>',
])
def test_other_period_list_refuses_conflicts_and_unreviewed_controls(context, status_cell):
    page = context.new_page()
    row = EMPTY_ROW.replace('<td>tidak ada data</td>', status_cell)
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    with pytest.raises(FakturRefused, match='actions'):
        _result(observed, NPWP, 2025, '01', role='1')


@pytest.mark.parametrize('action', ['summary', 'detail'])
def test_hidden_action_caption_refuses_both_downloads(context, action):
    page = context.new_page()
    captions = {'summary': 'Faktur Penjualan', 'detail': 'Detil Objek Faktur'}
    cells = []
    for kind, cls in [('summary', 'tomawas1'), ('detail', 'tomawas2')]:
        caption = captions[kind]
        if kind == action:
            caption = f'<span hidden>{caption}</span>'
        cells.append(f'<td class="{cls}" title="klik untuk download detil" enwp1="{kind}">{caption}</td>')
    row = f'<tr>{TAXPAYER_CELLS}{"".join(cells)}</tr>'
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    _, bound = _result(observed, NPWP, 2025, '01', role='1')
    index, cls = (6, 'tomawas1') if action == 'summary' else (7, 'tomawas2')
    with pytest.raises(FakturRefused, match='could not be verified'):
        faktur._bind_control(bound[index], cls, captions[action])


@pytest.mark.parametrize('markup', [
    '<a>{caption}</a>',
    '<a href="">{caption}</a>',
    '<a href="#"><strong>{caption}</strong></a>',
    '<a href="javascript:void(0)">{caption}</a>',
    '<a href="javascript:void(0);">{caption}</a>',
])
def test_owned_action_placeholder_link_preserves_binding(context, markup):
    page = context.new_page()
    caption = 'Faktur Pembelian'
    row = (f'<tr>{TAXPAYER_CELLS}<td class="tomawas1" title="klik untuk download detil" '
           f'enwp1="summary2">{markup.format(caption=caption)}</td>'
           '<td class="tomawas2" title="klik untuk download detil" enwp1="detail2">Detil Objek Faktur</td></tr>')
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    _, bound = _result(observed, NPWP, 2025, '01', role='2')
    assert faktur._bind_control(bound[6], 'tomawas1', caption) == 'summary2'
    assert bound[6]['shape']['faktur_action_markup'] == 'placeholder'


@pytest.mark.parametrize(('markup', 'reason'), [
    ('<a href="https://example.invalid/foreign">{caption}</a>', 'link_target'),
    ('<a href="/portal/other.php">{caption}</a>', 'link_target'),
    ('<a href="#other">{caption}</a>', 'link_target'),
    ('<a href="javascript:alert(1)">{caption}</a>', 'link_target'),
    ('<a href="#" onclick="void(0)">{caption}</a>', 'link_attributes'),
    ('<a href="#" enwp1="another">{caption}</a>', 'link_attributes'),
    ('<a href="#" class="tomawas2">{caption}</a>', 'link_attributes'),
    ('<a href="#" target="_blank">{caption}</a>', 'link_attributes'),
    ('<a href="#" hidden>{caption}</a>', 'hidden'),
    ('<a href="#"><span style="display:none">{caption}</span></a>', 'hidden'),
    ('<a href="#">{caption}</a><a href="#"></a>', 'link_count'),
    ('<a href="#">{caption}</a><button></button>', 'markup'),
    ('<a href="#"></a>{caption}', 'link_caption'),
])
def test_unreviewed_action_links_fail_closed_before_download(context, tmp_path, markup, reason):
    page = context.new_page()
    caption = 'Detil Objek Faktur'
    row = (f'<tr>{TAXPAYER_CELLS}<td class="tomawas1" title="klik untuk download detil" '
           'enwp1="summary2"><a href="#">Faktur Pembelian</a></td>'
           f'<td class="tomawas2" title="klik untuk download detil" enwp1="detail2">'
           f'{markup.format(caption=caption)}</td></tr>')
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    _, bound = _result(observed, NPWP, 2025, '01', role='2')
    assert bound[7]['shape']['faktur_action_markup'] == reason
    with pytest.raises(FakturRefused, match='could not be verified'):
        faktur._bind_control(bound[7], 'tomawas2', caption)
    # A valid first action must not be dispatched when the second is invalid.
    _, downloads = invoice_routes(context, action_markup=('<a href="#">{caption}</a>', markup))
    page.goto(HOME)
    with pytest.raises(FakturRefused, match='could not be verified'):
        capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)
    assert downloads == []


def test_action_link_diagnostic_never_records_target(context, tmp_path):
    private = 'SYNTHETIC_PRIVATE_LINK'
    row = (f'<tr>{TAXPAYER_CELLS}<td class="tomawas1" title="klik untuk download detil" '
           f'enwp1="summary2"><a href="https://example.invalid/{private}">Faktur Pembelian</a></td>'
           '<td class="tomawas2" title="klik untuk download detil" enwp1="detail2">Detil Objek Faktur</td></tr>')
    page = context.new_page()
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    with diagnostics.session(tmp_path, 'worker') as log:
        _result(observed, NPWP, 2025, '01', role='2')
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    assert private not in data and 'example.invalid' not in data and NPWP not in data
    records = [json.loads(line) for line in data.splitlines()]
    action = next(row for row in records if row['event'] == 'faktur.result_cell_shape'
                  and row['faktur_result_cell'] == 7)
    assert action['faktur_action_markup'] == 'link_target'


def test_plain_inline_formatting_preserves_reviewed_empty_caption(context):
    page = context.new_page()
    row = EMPTY_ROW.replace('tidak ada data', '<strong>tidak ada data</strong>')
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    assert _result(observed, NPWP, 2025, '01') == ('synthetic', None)


@pytest.mark.parametrize('headers', [
    HEAD.replace('<th>Download (', '<th colspan="2">Download ('),
    HEAD.replace('Download (yang menjadi acuan adalah nilai dpp di header)',
                 'Download <br><font color="red" size="2">(yang menjadi acuan adalah nilai dpp di header)</font>'),
    HEAD.replace('Download (yang menjadi acuan adalah nilai dpp di header)',
                 'Download <span style="font-size:12px; font-weight:bold">(yang menjadi acuan adalah nilai dpp di header)</span>'),
])
def test_reviewed_header_captions_allow_bounded_presentation(context, headers):
    page = context.new_page()
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{headers}</tr></thead><tbody>{EMPTY_ROW}</tbody></table>')
    assert _result(observed, NPWP, 2025, '01') == ('synthetic', None)


def test_header_refusal_records_only_bounded_structure(context, tmp_path):
    private = 'SYNTHETIC_PRIVATE_HEADER'
    headers = HEAD.replace('<th>Nama WP</th>', f'<th><span class="{private}">{private}</span></th>')
    page = context.new_page()
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{headers}</tr></thead><tbody>{EMPTY_ROW}</tbody></table>')
    with diagnostics.session(tmp_path, 'worker') as log:
        with pytest.raises(FakturRefused, match='headers'):
            _result(observed, NPWP, 2025, '01', role='1')
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    assert private not in data and NPWP not in data
    records = [json.loads(line) for line in data.splitlines()]
    shape = next(row for row in records if row['event'] == 'faktur.header_shape')
    assert shape['faktur_header_count'] == 7 and shape['faktur_header_rows'] == 1
    cells = {row['faktur_header_index']: row for row in records if row['event'] == 'faktur.header_cell_shape'}
    assert cells[2]['faktur_header_reason'] == 'markup'
    assert cells[2]['faktur_header_attributes'] == cells[2]['faktur_header_descendants'] == 1
    assert cells[1]['faktur_header_reason'] == 'accepted'


def test_header_diagnostics_failure_preserves_refusal(context, monkeypatch):
    monkeypatch.setattr(faktur.diagnostics, 'active', lambda: True)

    def broken(*_args, **_kwargs):
        raise TypeError('synthetic diagnostic failure')

    monkeypatch.setattr(faktur, '_record_header_shape', broken)
    page = context.new_page()
    headers = HEAD.replace('Nama WP', 'Unexpected')
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{headers}</tr></thead><tbody>{EMPTY_ROW}</tbody></table>')
    with pytest.raises(FakturRefused, match='headers'):
        _result(observed, NPWP, 2025, '01')


def test_result_shape_records_only_structure_and_preserves_refusal(context, tmp_path):
    private = 'SYNTHETIC_PRIVATE_TAXPAYER'
    token = 'SYNTHETIC_PRIVATE_TOKEN'
    action_cells = (f'<td colspan="2">Tidak Ada Data</td><td><a class="tomawas1" enwp1="{token}" '
                    'title="klik untuk download detil">Faktur Penjualan</a></td>'
                    f'<td rowspan="2"><button class="tomawas2" enwp1="{token}">Detil Objek Faktur</button></td>')
    row = f'<tr><td>{NPWP}</td><td>{private}</td>' + '<td>synthetic</td>' * 4 + action_cells + '</tr>'
    page = context.new_page()
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    with diagnostics.session(tmp_path, 'worker') as log:
        with pytest.raises(FakturRefused, match='actions'):
            _result(observed, NPWP, 2025, '01', role='1')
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
    observed = page.evaluate(faktur._RESULT_JS, f'<div class="panel-heading">{RESULT_TITLE}</div>'
                             f'<table id="example"><thead><tr>{HEAD}</tr></thead><tbody>{row}</tbody></table>')
    if valid:
        assert _result(observed, NPWP, 2025, '01') == ('synthetic', None)
    else:
        with pytest.raises(FakturRefused, match='actions'):
            _result(observed, NPWP, 2025, '01')


def test_unavailable_search_option_prevents_dispatch(context):
    queries, downloads = invoice_routes(context)
    page = context.new_page()
    page.goto(HOME)
    with pytest.raises(FakturIncomplete, match='filter unavailable'):
        _search(page, NPWP, 2024, '01', '1', lambda: None)
    assert queries == downloads == []


@pytest.mark.parametrize(('raw', 'error'), [
    pytest.param(b'Kind,Amount\n' + b'A,1\n' * 2100 + b'B\0,2\n', 'did not deliver a CSV', id='late-nul'),
    pytest.param(('Kind,Amount\n' + 'A,1\n' * 1100 + 'B\0,2\n').encode('utf-16'),
                 'did not deliver a CSV', id='late-nul-utf16'),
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
    pytest.param(b'sep=;\rKind;Amount\rSynthetic;1\r', id='declared-cr'),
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


@pytest.mark.parametrize(('failed', 'use_scoped_name', 'body'), [
    ('detail', False, b'Kind;Amount\r\nSynthetic;1\r\n'),
    ('detail', True, b'<strong>synthetic error</strong>'),
    ('summary', True, b'Synthetic error\r\nKind;Amount\r\n'),
])
def test_rejected_csv_keeps_verified_companion_and_marks_only_affected_role_partial(
        context, tmp_path, failed, use_scoped_name, body):
    queries, downloads = invoice_routes(context)
    rejected = []

    def rejected_attachment(route):
        rejected.append(urlsplit(route.request.url).path)
        filename = attachment_name(failed, '1') if use_scoped_name else 'synthetic.txt'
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


@pytest.mark.parametrize('filename', [
    attachment_name('detail', '1'),
    attachment_name('summary', '2'),
    attachment_name('summary', '1', '02'),
    attachment_name('summary', '1', npwp='0000000000000002'),
])
def test_foreign_attachment_is_fatal_before_saving_or_requesting_companion(context, tmp_path, filename):
    queries, downloads = invoice_routes(context)
    context.route(SITE + '/portal/objekfakturct/download_oracle1.php?enwp1=summary1', lambda route: route.fulfill(
        headers={'content-type': 'text/csv', 'content-disposition': f'attachment; filename="{filename}"'},
        body=b'Kind;Amount\r\nSynthetic;1\r\n'))
    page = context.new_page()
    page.goto(HOME)
    with pytest.raises(FakturRefused, match='different scope'):
        capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)
    assert len(queries) == 1 and not downloads and not list(tmp_path.iterdir())


def test_oversize_csv_is_partial_and_preserves_companion_original_bytes(context, tmp_path, monkeypatch):
    monkeypatch.setattr(faktur, '_CHUNK', 4)
    monkeypatch.setattr(faktur, '_DOWNLOAD_LIMIT', 40)
    queries, downloads = invoice_routes(context)
    context.route(SITE + '/portal/objekfakturct/download_oracle_detil.php?enwp1=detail1',
                  lambda route: route.fulfill(
                      headers={'content-type': 'text/csv', 'content-disposition':
                               f'attachment; filename="{attachment_name("detail", "1")}"'},
                      body=b'Kind;Amount\r\nSynthetic;' + b'1' * 64 + b'\r\n'))
    page = context.new_page()
    page.goto(HOME)
    complete, digests, _ = capture_faktur(page, tmp_path, NPWP, 2025, lambda *_: None, lambda: None)
    kept = tmp_path / '2025-01-Penjual-Faktur.csv'
    raw = b'Kind;Amount\r\nsummary1;1\r\n'
    assert not complete and len(queries) == 24 and downloads == ['summary1', 'summary2', 'detail2']
    assert kept.read_bytes() == raw and digests[kept.name] == hashlib.sha256(raw).hexdigest()
    assert not (tmp_path / '2025-01-Penjual-Detail.csv').exists()
    assert not list(tmp_path.glob('*.part'))


def test_stop_during_csv_chunks_cleans_partial_file(tmp_path, monkeypatch):
    monkeypatch.setattr(faktur, '_CHUNK', 4)
    chunks, closed = [], []

    class Transfer:
        def evaluate(self, _, byte_range):
            chunks.append(byte_range)
            return base64.b64encode(b'Kind')

    @contextmanager
    def transfer(_page, _method, _path, url, *_args):
        state = {'phase': 'done', 'status': 200, 'url': url, 'type': 'basic', 'redirected': False, 'size': 10,
                 'disposition': f'attachment; filename="{attachment_name("summary", "1")}"'}
        try:
            yield Transfer(), state
        finally:
            closed.append(True)

    def check_cancel():
        if chunks:
            raise CaptureCancelled('Stop requested')

    monkeypatch.setattr(faktur, '_transfer', transfer)
    with pytest.raises(CaptureCancelled):
        faktur._download(None, 'synthetic', 'Faktur Penjualan', 'download_oracle1.php', tmp_path / 'faktur.csv',
                         check_cancel, npwp=NPWP, year=2025, month='01', role='1')
    assert chunks == [[0, 4]] and closed == [True]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('expiry', ['fetch', 'chunk', 'validation'])
def test_download_deadline_covers_fetch_chunks_and_validation(tmp_path, monkeypatch, expiry):
    raw = b'Kind;Amount\r\nSynthetic;1\r\n'
    clock = [0.0]
    closed, chunks = [], []
    monkeypatch.setattr(faktur, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(faktur, '_DOWNLOAD_TIMEOUT_MS', 1000)
    monkeypatch.setattr(faktur, '_CHUNK', 8)

    class Transfer:
        def evaluate(self, _, byte_range):
            chunks.append(byte_range)
            offset, length = byte_range
            if expiry == 'chunk':
                clock[0] = 1.0
            return base64.b64encode(raw[offset:offset + length])

    @contextmanager
    def transfer(_page, _method, _path, url, _body, _limit, timeout_ms, _check, deadline):
        assert timeout_ms == 1000 and deadline == 1.0
        clock[0] = 1.0 if expiry == 'fetch' else 0.5
        state = {'phase': 'done', 'status': 200, 'url': url, 'type': 'basic', 'redirected': False,
                 'size': len(raw), 'disposition': f'attachment; filename="{attachment_name("summary", "1")}"'}
        try:
            yield Transfer(), state
        finally:
            closed.append(True)

    validate = faktur._validate_csv

    def slow_validation(path, *, caption, check):
        if expiry == 'validation':
            clock[0] = 1.0
        return validate(path, caption=caption, check=check)

    monkeypatch.setattr(faktur, '_transfer', transfer)
    monkeypatch.setattr(faktur, '_validate_csv', slow_validation)
    with pytest.raises(faktur.FakturTransferInterrupted, match='timed out'):
        faktur._download(None, 'synthetic', 'Faktur Penjualan', 'download_oracle1.php', tmp_path / 'faktur.csv',
                         lambda: None, npwp=NPWP, year=2025, month='01', role='1')
    assert closed == [True]
    assert not list(tmp_path.iterdir())
    if expiry == 'fetch':
        assert not chunks
    elif expiry == 'chunk':
        assert chunks == [[0, 8]]
    else:
        assert sum(length for _, length in chunks) == len(raw)


@pytest.mark.parametrize('interrupt', [CaptureCancelled, faktur.FakturTransferInterrupted])
def test_stop_or_deadline_before_reading_csv_continuation(interrupt):
    def lines():
        yield '"first line\n'
        pytest.fail('Read another physical line after interruption')

    interrupted = False

    def check():
        if interrupted:
            raise interrupt('synthetic')

    checked = faktur._checked_csv_lines(lines(), check)
    assert next(checked) == '"first line\n'
    interrupted = True
    with pytest.raises(interrupt):
        next(checked)


def test_stop_during_multiline_csv_record(tmp_path):
    path = tmp_path / 'synthetic.csv'
    path.write_bytes(b'Kind,Amount\n"line one\nline two\nline three",1\n')
    reading = False
    checks = 0

    def check():
        nonlocal checks
        if reading:
            checks += 1
            if checks == 3:
                raise CaptureCancelled()

    with faktur.open_faktur_csv(path, '', check=check) as (_, records):
        reading = True
        with pytest.raises(CaptureCancelled):
            next(records)


@pytest.mark.parametrize('stop', [True, False])
def test_stop_precedes_legacy_line_refusal(tmp_path, stop):
    path = tmp_path / 'synthetic.csv'
    path.write_bytes(b'NO_FAKTUR,Item\n1,"caf\xe9\nsecond\x01"\n')
    reading = False
    checks = 0

    def check():
        nonlocal checks
        if reading:
            checks += 1
            if stop and checks == 4:  # After reading the second physical line.
                raise CaptureCancelled()

    expected = pytest.raises(CaptureCancelled) if stop else pytest.raises(FakturIncomplete, match='encoding')
    with expected, faktur.open_faktur_csv(path, 'Detil Objek Faktur', check=check) as (_, records):
        reading = True
        next(records)
    assert checks == 4
