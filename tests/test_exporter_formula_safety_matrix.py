"""Issue #434: every exporter sink keeps untrusted text literal after save/reopen.

Synthetic payloads only. A leading =, +, -, @, tab, CR/LF or whitespace must
never become an Excel formula or an external link, while trusted template
formulas, numeric values and the original source text stay unchanged.
"""
from copy import deepcopy
from pathlib import Path
import sys

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import coretax_exporter as exporter
import spt_desktop.diagnostics as diagnostics
from coretax_template_cells import _write as template_write
from support_templates import export_ppn, run_for, section
from test_export_safety import fixture_run

# Leading characters Excel or a CSV consumer may interpret as a formula.
PAYLOADS = [
    '=1+1',
    '=HYPERLINK("https://synthetic.invalid","SYNTHETIC")',
    '+1+1',
    '-1+1',
    '@SUM(A1)',
    '\t=1+1',
    '\r=1+1',
    '\n=1+1',
    ' =1+1',
    '=cmd|\' /c calc\'!A0',
]


def assert_literal(cell, payload):
    # XML parsers may normalize a lone CR to LF; what matters is literal text,
    # not a formula, and no active link.
    normalized = payload.replace('\r\n', '\n').replace('\r', '\n')
    assert cell.value in (payload, normalized), (cell.value, payload)
    assert cell.data_type == 's'
    assert cell.hyperlink is None


def external_links(path):
    """All hyperlinks and external workbook-link relationships in the saved file."""
    from openpyxl import load_workbook

    workbook = load_workbook(path, keep_links=True)
    try:
        links = set()
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.hyperlink is not None:
                        link = cell.hyperlink
                        links.add((link.target, link.location))
        return links, set(workbook._external_links)
    finally:
        workbook.close()


def assert_no_payload_links(path, payload):
    """Saved output never turns a payload into a hyperlink or external link."""
    links, external = external_links(path)
    assert not external
    assert not any(payload in (target or '') or payload in (location or '')
                   for target, location in links)
    assert not any((target or '').startswith(('file:', 'javascript:', 'ms-excel:'))
                   for target, _ in links)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_template_cell_writer_keeps_payload_literal_after_save(tmp_path, payload):
    workbook = Workbook()
    template_write(workbook.active, 1, 1, payload)
    path = tmp_path / 'template.xlsx'
    workbook.save(path)
    workbook.close()

    reopened = load_workbook(path, keep_links=False)
    try:
        assert_literal(reopened.active['A1'], payload)
    finally:
        reopened.close()
    assert_no_payload_links(path, payload)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_generic_administration_and_detail_export_keep_payload_literal(tmp_path, payload):
    run = fixture_run()
    run['records'][0]['sections'][0]['fields'][0]['value'] = payload
    run['records'][0]['meta']['Model SPT'] = payload
    original = deepcopy(run)
    path = tmp_path / 'report.xlsx'
    exporter.export_workbook(run, path)

    reopened = load_workbook(path, keep_links=False)
    try:
        assert_literal(reopened['Daftar SPT']['E5'], payload)
        assert_literal(reopened.worksheets[3]['C7'], payload)
        assert run == original
    finally:
        reopened.close()
    assert_no_payload_links(path, payload)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_resume_layout_keeps_payload_literal(tmp_path, payload):
    run = fixture_run()
    run['taxpayer_name'] = payload
    run['scope_description'] = payload
    folder = tmp_path / 'split'
    exporter.export_split_workbooks(run, folder)

    path = folder / 'resume.xlsx'
    reopened = load_workbook(path, keep_links=False)
    try:
        # resume_format.xlsx owns these slots: identity at B4, scope text at B11.
        assert_literal(reopened['Ringkasan']['B4'], payload)
        assert_literal(reopened['Ringkasan']['B11'], payload)
    finally:
        reopened.close()
    assert_no_payload_links(path, payload)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_masa_ppn_template_keeps_payload_literal_after_save(tmp_path, payload):
    identity = {'field': 'Masa Pajak', 'label': 'Masa Pajak', 'value': payload}
    amount = {'field': '', 'label': 'PPN kurang atau (lebih) bayar (III.A - III.B - III.C - III.D)',
              'value': payload}
    workbook, _, source = export_ppn(tmp_path, [section('Induk', fields=[identity, amount])])
    try:
        assert_literal(workbook['Induk']['D4'], payload)
        assert_literal(workbook['Induk']['E45'], payload)
        assert [field['value'] for field in source['records'][0]['sections'][0]['fields']] == [payload] * 2
    finally:
        workbook.close()
    assert_no_payload_links(tmp_path / 'SPT Masa PPN/SPT_PPN_Januari 2025_Normal.xlsx', payload)


@pytest.mark.parametrize('payload', [p for p in PAYLOADS if '\r' not in p])
def test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes(tmp_path, payload):
    import csv

    from spt_desktop.faktur_excel import write_faktur_workbook

    source = tmp_path / 'faktur'
    source.mkdir()
    files = {}
    for name, header, value in (
            ('2025-01-Penjual-Faktur.csv', ('TAX_INVOICE_NUMBER', 'SELLER_TAXPAYER_NAME'), payload),
            ('2025-01-Penjual-Detail.csv', ('NO_FAKTUR', 'NAMA_BARANG_JASA'), payload)):
        with (source / name).open('w', encoding='utf-8', newline='') as stream:
            csv.writer(stream).writerows([header, ('001', value)])
        files[name] = (source / name).read_bytes()
    destination = tmp_path / 'Faktur.xlsx'
    write_faktur_workbook(source, sorted(files), destination, lambda: None)

    assert {name: (source / name).read_bytes() for name in files} == files
    reopened = load_workbook(destination, keep_links=False)
    try:
        seen = [cell for sheet in reopened for row in sheet.iter_rows()
                for cell in row if cell.value == payload]
        assert len(seen) == 2
        assert all(cell.data_type == 's' and cell.hyperlink is None for cell in seen)
    finally:
        reopened.close()
    assert_no_payload_links(destination, payload)


def test_faktur_workbook_refuses_a_payload_it_cannot_read_back_unchanged(tmp_path):
    import csv

    from spt_desktop.faktur import FakturIncomplete
    from spt_desktop.faktur_excel import write_faktur_workbook

    source = tmp_path / 'faktur'
    source.mkdir()
    with (source / '2025-01-Penjual-Faktur.csv').open('w', encoding='utf-8', newline='') as stream:
        csv.writer(stream).writerows([('TAX_INVOICE_NUMBER', 'SELLER_TAXPAYER_NAME'), ('001', '\r=1+1')])
    original = (source / '2025-01-Penjual-Faktur.csv').read_bytes()
    with pytest.raises(FakturIncomplete, match='differed after saving'):
        write_faktur_workbook(source, ['2025-01-Penjual-Faktur.csv'], tmp_path / 'Faktur.xlsx', lambda: None)
    assert (source / '2025-01-Penjual-Faktur.csv').read_bytes() == original


@pytest.mark.parametrize('payload', PAYLOADS)
def test_pph21_template_keeps_payload_literal_after_save(tmp_path, payload):
    import coretax
    from support_masa_binding import reference_geometry
    from support_templates import table

    row = ['1', '0000000000000002', payload, 'SYNTHETIC', '02-01-2025', '21-100-01', '1.234,50',
           '123,45', 'SYNTHETIC FACILITY', 'SYNTHETIC COUNTRY', '0000000000000002000001',
           '411121-100', 'SYNTHETIC STATUS']
    run = run_for([section('L-IB', tables=[table('BPA1', [row])])])
    folder = tmp_path / 'pph21'
    with reference_geometry():
        exporter.export_split_workbooks(run, folder)
    coretax.verify_outputs(run, folder)
    path = folder / 'SPT Masa 21/SPT_21_Januari 2025_Normal.xlsx'
    reopened = load_workbook(path, keep_links=False)
    try:
        seen = [cell for cells in reopened['L-IB'].iter_rows() for cell in cells
                if isinstance(cell.value, str) and cell.value.strip('\r\n') == payload.lstrip('\r\n')]
        assert len(seen) == 1
        assert_literal(seen[0], payload)
    finally:
        reopened.close()
    assert_no_payload_links(path, payload)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_corporate_control_row_keeps_payload_literal(tmp_path, payload):
    from coretax_badan_template import _literal_control, _write_control_row

    admitted, value = _literal_control(payload)
    assert admitted and value == payload
    workbook = Workbook()
    _write_control_row(workbook.active, 1, 'SYNTHETIC CAPTION', payload, width=4)
    assert_literal(workbook.active.cell(1, 1), 'SYNTHETIC CAPTION')
    assert_literal(workbook.active.cell(1, 4), payload)
    path = tmp_path / 'corporate-control.xlsx'
    workbook.save(path)
    workbook.close()

    reopened = load_workbook(path, keep_links=False)
    try:
        assert_literal(reopened.active.cell(1, 1), 'SYNTHETIC CAPTION')
        assert_literal(reopened.active.cell(1, 4), payload)
    finally:
        reopened.close()
    assert_no_payload_links(path, payload)


def test_corporate_control_rejects_control_characters_and_non_text():
    from coretax_badan_template import _literal_control

    for value in ('SYNTHETIC\x00', 'SYNTHETIC\x1f', '\ud800', 123, ['=1+1']):
        assert _literal_control(value) == (False, None)


@pytest.mark.parametrize('field', ['status', 'operation'])
def test_diagnostics_drops_nested_and_container_values_without_stringifying(tmp_path, field):
    import json

    secret = 'SYNTHETIC_SECRET_NESTED'
    calls = []

    class Untrusted:
        def __str__(self):
            calls.append('__str__')
            raise AssertionError('Must never stringify arbitrary diagnostic values')

    values = [{'token': secret, 'nested': [{'cookie': secret}]}, [secret],
              Untrusted(), ('status', secret)]
    with diagnostics.session(tmp_path, 'worker', level='DEBUG') as log:
        results = [diagnostics.record('operation.started', **{field: value}) for value in values]
        # Positive control: a valid allowlisted field must survive verbatim.
        sentinel = diagnostics.record('operation.finished', status='COMPLETE', exit_code=0)
        assert log.flush()

    assert results == [True] * len(values)
    assert sentinel is True
    assert calls == []
    rows = [json.loads(line) for path in sorted((tmp_path / 'logs').glob('diag-*.jsonl'))
            for line in path.read_text(encoding='utf-8').splitlines()]
    started = [row for row in rows if row['event'] == 'operation.started']
    assert len(started) == len(values)
    assert all(field not in row for row in started)
    assert all(row['role'] == 'worker' and isinstance(row['sequence'], int)
               and row['schema'] == 1 for row in started)
    control = [row for row in rows if row['event'] == 'operation.finished']
    assert len(control) == 1
    assert (control[0]['status'], control[0]['exit_code']) == ('COMPLETE', 0)
    assert [row['sequence'] for row in rows] == list(range(1, len(rows) + 1))
    data = '\n'.join(path.read_text(encoding='utf-8')
                     for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    assert secret not in data
