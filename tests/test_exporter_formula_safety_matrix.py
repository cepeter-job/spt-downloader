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
    """Sheet/coordinate hyperlinks plus stable external workbook-link identities."""
    from openpyxl import load_workbook

    workbook = load_workbook(path, keep_links=True)
    try:
        links = set()
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.hyperlink is not None:
                        link = cell.hyperlink
                        links.add((sheet.title, cell.coordinate, link.target, link.location))
        # ExternalLink objects have identity equality; compare their stable
        # relationship identity (target, type, target mode), never the objects.
        external = {(link.file_link.Target, link.file_link.Type, link.file_link.TargetMode)
                    for link in workbook._external_links}
        return links, external
    finally:
        workbook.close()


def assert_link_inventory(path, baseline_path):
    """Only the baseline's trusted links survive at the same place; no new or moved target.

    The baseline is the same route exported from a benign payload, so a newly
    created, rewritten, relocated or unrelated link fails here even when it
    does not contain the tested payload. External workbook links must be empty
    in both inventories: no route may emit one.
    """
    links, external = external_links(path)
    expected_links, expected_external = external_links(baseline_path)
    assert expected_external == set()
    assert external == set()
    assert links == expected_links
    assert not any((target or '').startswith(('file:', 'javascript:', 'ms-excel:', 'cmd:'))
                   for _, _, target, _ in links)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_template_cell_writer_keeps_payload_literal_after_save(tmp_path, payload):
    paths = {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        workbook = Workbook()
        template_write(workbook.active, 1, 1, value)
        paths[name] = tmp_path / f'{name}.xlsx'
        workbook.save(paths[name])
        workbook.close()

    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        assert_literal(reopened.active['A1'], payload)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


@pytest.mark.parametrize('payload', PAYLOADS)
def test_generic_administration_and_detail_export_keep_payload_literal(tmp_path, payload):
    paths = {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        run = fixture_run()
        run['records'][0]['sections'][0]['fields'][0]['value'] = value
        run['records'][0]['meta']['Model SPT'] = value
        original = deepcopy(run)
        paths[name] = tmp_path / f'{name}.xlsx'
        exporter.export_workbook(run, paths[name])
        assert run == original

    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        assert_literal(reopened['Daftar SPT']['E5'], payload)
        assert_literal(reopened.worksheets[3]['C7'], payload)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


@pytest.mark.parametrize('payload', PAYLOADS)
def test_resume_layout_keeps_payload_literal(tmp_path, payload):
    paths = {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        run = fixture_run()
        run['taxpayer_name'] = value
        run['scope_description'] = value
        folder = tmp_path / name
        exporter.export_split_workbooks(run, folder)
        paths[name] = folder / 'resume.xlsx'

    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        # resume_format.xlsx owns these slots: identity at B4, scope text at B11.
        assert_literal(reopened['Ringkasan']['B4'], payload)
        assert_literal(reopened['Ringkasan']['B11'], payload)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


@pytest.mark.parametrize('payload', PAYLOADS)
def test_masa_ppn_template_keeps_payload_literal_after_save(tmp_path, payload):
    paths = {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        identity = {'field': 'Masa Pajak', 'label': 'Masa Pajak', 'value': value}
        amount = {'field': '', 'label': 'PPN kurang atau (lebih) bayar (III.A - III.B - III.C - III.D)',
                  'value': value}
        folder = tmp_path / name
        folder.mkdir()
        workbook, _, source = export_ppn(folder, [section('Induk', fields=[identity, amount])])
        try:
            assert [field['value'] for field in source['records'][0]['sections'][0]['fields']] == [value] * 2
        finally:
            workbook.close()
        paths[name] = folder / 'SPT Masa PPN/SPT_PPN_Januari 2025_Normal.xlsx'

    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        assert_literal(reopened['Induk']['D4'], payload)
        assert_literal(reopened['Induk']['E45'], payload)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


@pytest.mark.parametrize('payload', [p for p in PAYLOADS if '\r' not in p])
def test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes(tmp_path, payload):
    import csv

    from spt_desktop.faktur_excel import write_faktur_workbook

    destinations, raw = {}, {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        source = tmp_path / name / 'faktur'
        source.mkdir(parents=True)
        files = {}
        for filename, header in (
                ('2025-01-Penjual-Faktur.csv', ('TAX_INVOICE_NUMBER', 'SELLER_TAXPAYER_NAME')),
                ('2025-01-Penjual-Detail.csv', ('NO_FAKTUR', 'NAMA_BARANG_JASA'))):
            with (source / filename).open('w', encoding='utf-8', newline='') as stream:
                csv.writer(stream).writerows([header, ('001', value)])
            files[filename] = (source / filename).read_bytes()
        destinations[name] = tmp_path / name / 'Faktur.xlsx'
        write_faktur_workbook(source, sorted(files), destinations[name], lambda: None)
        # Re-read after the write: the source CSVs must be unchanged raw evidence.
        raw[name] = {filename: (source / filename).read_bytes() for filename in files}
        assert raw[name] == files

    reopened = load_workbook(destinations['payload'], keep_links=False)
    try:
        seen = [cell for sheet in reopened for row in sheet.iter_rows()
                for cell in row if cell.value == payload]
        assert len(seen) == 2
        assert all(cell.data_type == 's' and cell.hyperlink is None for cell in seen)
    finally:
        reopened.close()
    assert_link_inventory(destinations['payload'], destinations['baseline'])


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

    paths = {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        row = ['1', '0000000000000002', value, 'SYNTHETIC', '02-01-2025', '21-100-01', '1.234,50',
               '123,45', 'SYNTHETIC FACILITY', 'SYNTHETIC COUNTRY', '0000000000000002000001',
               '411121-100', 'SYNTHETIC STATUS']
        run = run_for([section('L-IB', tables=[table('BPA1', [row])])])
        folder = tmp_path / name
        with reference_geometry():
            exporter.export_split_workbooks(run, folder)
        coretax.verify_outputs(run, folder)
        paths[name] = folder / 'SPT Masa 21/SPT_21_Januari 2025_Normal.xlsx'

    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        seen = [cell for cells in reopened['L-IB'].iter_rows() for cell in cells
                if isinstance(cell.value, str) and cell.value.strip('\r\n') == payload.lstrip('\r\n')]
        assert len(seen) == 1
        assert_literal(seen[0], payload)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


@pytest.mark.parametrize('payload', PAYLOADS)
def test_corporate_control_row_keeps_payload_literal(tmp_path, payload):
    from coretax_badan_template import _literal_control, _write_control_row

    admitted, value = _literal_control(payload)
    assert admitted and value == payload
    paths = {}
    for name, cell_value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        workbook = Workbook()
        _write_control_row(workbook.active, 1, 'SYNTHETIC CAPTION', cell_value, width=4)
        paths[name] = tmp_path / f'{name}.xlsx'
        workbook.save(paths[name])
        workbook.close()

    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        assert_literal(reopened.active.cell(1, 1), 'SYNTHETIC CAPTION')
        assert_literal(reopened.active.cell(1, 4), payload)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


def test_corporate_control_rejects_control_characters_and_non_text():
    from coretax_badan_template import _literal_control

    for value in ('SYNTHETIC\x00', 'SYNTHETIC\x1f', '\ud800', 123, ['=1+1']):
        assert _literal_control(value) == (False, None)


def test_link_inventory_helper_rejects_moved_duplicated_and_transformed_targets(tmp_path):
    # Synthetic control for the predicate itself: baseline has one trusted link.
    baseline = tmp_path / 'baseline.xlsx'
    workbook = Workbook()
    workbook.active['A1'] = 'trusted'
    workbook.active['A1'].hyperlink = 'https://trusted.invalid/source'
    workbook.save(baseline)
    workbook.close()

    def saved(name, links, external=None):
        path = tmp_path / f'{name}.xlsx'
        book = Workbook()
        second = book.create_sheet('Other')
        for sheet, coordinate, target, location in links:
            target_sheet = book.active if sheet == book.active.title else second
            cell = target_sheet[coordinate]
            cell.value = 'synthetic'
            cell.hyperlink = target if location is None else f"{target}#{location}"
        if external is not None:
            from openpyxl.packaging.relationship import Relationship
            from openpyxl.workbook.external_link.external import ExternalBook, ExternalLink
            link = ExternalLink(externalBook=ExternalBook())
            link.file_link = Relationship(type='externalLink', Target=external, TargetMode='External')
            book._external_links.append(link)
        book.save(path)
        book.close()
        return path

    assert_link_inventory(baseline, baseline)
    for name, links in (
            ('moved', [('Sheet', 'B2', 'https://trusted.invalid/source', None)]),
            ('duplicated', [('Sheet', 'A1', 'https://trusted.invalid/source', None),
                            ('Other', 'A1', 'https://trusted.invalid/source', None)]),
            ('transformed', [('Sheet', 'A1', 'https://transformed.invalid/other', None)]),
            ('unrelated', [('Sheet', 'A1', 'https://trusted.invalid/source', None),
                           ('Other', 'A2', 'https://unrelated.invalid/', None)]),
            ('other-sheet', [('Other', 'A1', 'https://trusted.invalid/source', None)])):
        with pytest.raises(AssertionError):
            assert_link_inventory(saved(name, links), baseline)
    # Negative external workbook-link case: a payload-side external link fails,
    # even with the trusted hyperlink unchanged and even if the baseline has one.
    trusted = [('Sheet', 'A1', 'https://trusted.invalid/source', None)]
    with pytest.raises(AssertionError):
        assert_link_inventory(saved('external', trusted, 'file:///synthetic-only/external.xlsx'), baseline)
    with_external_baseline = saved('external-baseline', trusted, 'file:///synthetic-only/external.xlsx')
    with pytest.raises(AssertionError):
        assert_link_inventory(saved('external-both', trusted, 'file:///synthetic-only/external.xlsx'),
                              with_external_baseline)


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
