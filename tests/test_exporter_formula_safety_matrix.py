"""Issue #434: every exporter sink keeps untrusted text literal after save/reopen.

Synthetic payloads only. A leading =, +, -, @, tab, CR/LF or whitespace must
never become an Excel formula or an external link, while trusted template
formulas, numeric values and the original source text stay unchanged.
"""
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import coretax_exporter as exporter
import spt_desktop.diagnostics as diagnostics
from coretax_template_cells import _write as template_write
from support_templates import RAW_MARKER, TYPES, export_ppn, run_for, section, source_run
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


def normalized_text(value):
    return value.replace('\r\n', '\n').replace('\r', '\n') if isinstance(value, str) else value


def assert_literal(cell, payload):
    # XML parsers may normalize a lone CR to LF; what matters is literal text,
    # not a formula, and no active link.
    assert cell.value in (payload, normalized_text(payload)), (cell.value, payload)
    assert cell.data_type == 's'
    assert cell.hyperlink is None


def external_links(path):
    """Sheet/coordinate hyperlinks plus stable external workbook-link identities."""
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


def build_baseline_and_payload(tmp_path, payload, build):
    paths = {}
    for name, value in (('baseline', 'SYNTHETIC BASELINE'), ('payload', payload)):
        paths[name] = build(tmp_path, name, value)
    return paths


def assert_payload_workbook(tmp_path, payload, build, check):
    paths = build_baseline_and_payload(tmp_path, payload, build)
    reopened = load_workbook(paths['payload'], keep_links=False)
    try:
        check(reopened)
    finally:
        reopened.close()
    assert_link_inventory(paths['payload'], paths['baseline'])


def matching_literal_cells(workbook, payload, *, sheet=None):
    expected = normalized_text(payload)
    worksheets = [workbook[sheet]] if sheet is not None else workbook.worksheets
    return [cell for ws in worksheets for row in ws.iter_rows() for cell in row
            if normalized_text(cell.value) == expected]


def read_diag_rows(root):
    raw = '\n'.join(path.read_text(encoding='utf-8')
                    for path in sorted((root / 'logs').glob('diag-*.jsonl')))
    return raw, [json.loads(line) for line in raw.splitlines()]


@pytest.mark.parametrize('payload', PAYLOADS)
def test_template_cell_writer_keeps_payload_literal_after_save(tmp_path, payload):
    def build(root, name, value):
        workbook = Workbook()
        template_write(workbook.active, 1, 1, value)
        path = root / f'{name}.xlsx'
        workbook.save(path)
        workbook.close()
        return path

    assert_payload_workbook(tmp_path, payload, build,
                            lambda workbook: assert_literal(workbook.active['A1'], payload))


@pytest.mark.parametrize('payload', PAYLOADS)
def test_generic_administration_and_detail_export_keep_payload_literal(tmp_path, payload):
    def build(root, name, value):
        run = fixture_run()
        run['records'][0]['sections'][0]['fields'][0]['value'] = value
        run['records'][0]['meta']['Model SPT'] = value
        original = deepcopy(run)
        path = root / f'{name}.xlsx'
        exporter.export_workbook(run, path)
        assert run == original
        return path

    def check(workbook):
        assert_literal(workbook['Daftar SPT']['E5'], payload)
        assert_literal(workbook.worksheets[3]['C7'], payload)

    assert_payload_workbook(tmp_path, payload, build, check)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_resume_layout_keeps_payload_literal(tmp_path, payload):
    def build(root, name, value):
        run = fixture_run()
        run['taxpayer_name'] = value
        run['scope_description'] = value
        folder = root / name
        exporter.export_split_workbooks(run, folder)
        return folder / 'resume.xlsx'

    def check(workbook):
        # resume_format.xlsx owns these slots: identity at B4, scope text at B11.
        assert_literal(workbook['Ringkasan']['B4'], payload)
        assert_literal(workbook['Ringkasan']['B11'], payload)

    assert_payload_workbook(tmp_path, payload, build, check)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_masa_ppn_template_keeps_payload_literal_after_save(tmp_path, payload):
    def build(root, name, value):
        identity = {'field': 'Masa Pajak', 'label': 'Masa Pajak', 'value': value}
        amount = {'field': '', 'label': 'PPN kurang atau (lebih) bayar (III.A - III.B - III.C - III.D)',
                  'value': value}
        folder = root / name
        folder.mkdir()
        workbook, _, source = export_ppn(folder, [section('Induk', fields=[identity, amount])])
        try:
            assert [field['value'] for field in source['records'][0]['sections'][0]['fields']] == [value] * 2
        finally:
            workbook.close()
        return folder / 'SPT Masa PPN/SPT_PPN_Januari 2025_Normal.xlsx'

    def check(workbook):
        assert_literal(workbook['Induk']['D4'], payload)
        assert_literal(workbook['Induk']['E45'], payload)

    assert_payload_workbook(tmp_path, payload, build, check)


@pytest.mark.parametrize('payload', [p for p in PAYLOADS if '\r' not in p])
def test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes(tmp_path, payload):
    from spt_desktop.faktur_excel import write_faktur_workbook

    def build(root, name, value):
        source = root / name / 'faktur'
        source.mkdir(parents=True)
        files = {}
        for filename, header in (
                ('2025-01-Penjual-Faktur.csv', ('TAX_INVOICE_NUMBER', 'SELLER_TAXPAYER_NAME')),
                ('2025-01-Penjual-Detail.csv', ('NO_FAKTUR', 'NAMA_BARANG_JASA'))):
            with (source / filename).open('w', encoding='utf-8', newline='') as stream:
                csv.writer(stream).writerows([header, ('001', value)])
            files[filename] = (source / filename).read_bytes()
        destination = root / 'Faktur.xlsx'
        write_faktur_workbook(source, sorted(files), destination, lambda: None)
        # Re-read after the write: the source CSVs must be unchanged raw evidence.
        assert {filename: (source / filename).read_bytes() for filename in files} == files
        return destination

    def check(workbook):
        seen = matching_literal_cells(workbook, payload)
        assert len(seen) == 2
        assert all(cell.data_type == 's' and cell.hyperlink is None for cell in seen)

    assert_payload_workbook(tmp_path, payload, build, check)


def test_faktur_workbook_refuses_a_payload_it_cannot_read_back_unchanged(tmp_path):
    from spt_desktop import faktur
    from spt_desktop.faktur_excel import write_faktur_workbook

    source = tmp_path / 'faktur'
    source.mkdir()
    with (source / '2025-01-Penjual-Faktur.csv').open('w', encoding='utf-8', newline='') as stream:
        csv.writer(stream).writerows([('TAX_INVOICE_NUMBER', 'SELLER_TAXPAYER_NAME'), ('001', '\r=1+1')])
    original = (source / '2025-01-Penjual-Faktur.csv').read_bytes()
    with pytest.raises(faktur.FakturIncomplete, match='differed after saving'):
        write_faktur_workbook(source, ['2025-01-Penjual-Faktur.csv'], tmp_path / 'Faktur.xlsx', lambda: None)
    assert (source / '2025-01-Penjual-Faktur.csv').read_bytes() == original


@pytest.mark.parametrize('payload', PAYLOADS)
def test_pph21_template_keeps_payload_literal_after_save(tmp_path, payload):
    import coretax
    from support_masa_binding import reference_geometry
    from support_templates import table

    def build(root, name, value):
        row = ['1', '0000000000000002', value, 'SYNTHETIC', '02-01-2025', '21-100-01', '1.234,50',
               '123,45', 'SYNTHETIC FACILITY', 'SYNTHETIC COUNTRY', '0000000000000002000001',
               '411121-100', 'SYNTHETIC STATUS']
        run = run_for([section('L-IB', tables=[table('BPA1', [row])])])
        folder = root / name
        with reference_geometry():
            exporter.export_split_workbooks(run, folder)
        coretax.verify_outputs(run, folder)
        return folder / 'SPT Masa 21/SPT_21_Januari 2025_Normal.xlsx'

    def check(workbook):
        seen = matching_literal_cells(workbook, payload, sheet='L-IB')
        assert len(seen) == 1
        assert_literal(seen[0], payload)

    assert_payload_workbook(tmp_path, payload, build, check)


@pytest.mark.parametrize('payload', PAYLOADS)
def test_corporate_control_row_keeps_payload_literal(tmp_path, payload):
    from coretax_badan_template import _literal_control, _write_control_row

    admitted, value = _literal_control(payload)
    assert admitted and value == payload

    def build(root, name, cell_value):
        workbook = Workbook()
        _write_control_row(workbook.active, 1, 'SYNTHETIC CAPTION', cell_value, width=4)
        path = root / f'{name}.xlsx'
        workbook.save(path)
        workbook.close()
        return path

    def check(workbook):
        assert_literal(workbook.active.cell(1, 1), 'SYNTHETIC CAPTION')
        assert_literal(workbook.active.cell(1, 4), payload)

    assert_payload_workbook(tmp_path, payload, build, check)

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
    raw, rows = read_diag_rows(tmp_path)
    started = [row for row in rows if row['event'] == 'operation.started']
    assert len(started) == len(values)
    assert all(field not in row for row in started)
    assert all(row['role'] == 'worker' and isinstance(row['sequence'], int)
               and row['schema'] == 1 for row in started)
    control = [row for row in rows if row['event'] == 'operation.finished']
    assert len(control) == 1
    assert (control[0]['status'], control[0]['exit_code']) == ('COMPLETE', 0)
    assert [row['sequence'] for row in rows] == list(range(1, len(rows) + 1))
    assert secret not in raw


PUBLICATION_PAYLOADS = [PAYLOADS[0], PAYLOADS[1], PAYLOADS[-1]]


def assert_desktop_publication_payload(final, workbook_name, payload, baseline_final, baseline_name):
    resume_path = final / 'resume.xlsx'
    resume = load_workbook(resume_path, keep_links=False)
    try:
        assert_literal(resume['Ringkasan']['B11'], payload)
    finally:
        resume.close()
    workbook_path = final / workbook_name
    workbook = load_workbook(workbook_path, keep_links=False)
    try:
        seen = matching_literal_cells(workbook, payload)
        assert seen
        assert all(cell.data_type == 's' and cell.hyperlink is None for cell in seen)
        assert all(normalized_text(cell.value) == normalized_text(payload) for cell in seen)
    finally:
        workbook.close()
    assert_link_inventory(resume_path, baseline_final / 'resume.xlsx')
    assert_link_inventory(workbook_path, baseline_final / baseline_name)


@pytest.mark.parametrize('payload', PUBLICATION_PAYLOADS)
def test_desktop_new_and_replaced_publication_keep_payload_literal(tmp_path, payload):
    import coretax
    from spt_desktop import output
    from support_runs import fixture_run as desktop_fixture_run

    def prepared(root, name, value):
        run = desktop_fixture_run()
        run['scope_description'] = value
        run['records'][0]['sections'][0]['fields'][0]['value'] = value
        source = root / f'{name}-source'
        coretax.save_output(run, source)
        return run, source

    def badan_name(run):
        return next(name for name in run['output_files']
                    if name.startswith('SPT_Badan_') and name.endswith('_Normal.xlsx'))

    baseline_run, baseline_source = prepared(tmp_path / 'baseline', 'base', 'SYNTHETIC BASELINE')
    baseline_final = output.publish_workbooks(
        baseline_run, baseline_source, tmp_path / 'baseline' / 'Downloads', 'baseline-job')
    baseline_name = badan_name(baseline_run)

    payload_downloads = tmp_path / 'payload' / 'Downloads'
    first_run, first_source = prepared(tmp_path / 'payload', 'first', payload)
    first_final = output.publish_workbooks(
        first_run, first_source, payload_downloads, 'replace-first')
    assert_desktop_publication_payload(
        first_final, badan_name(first_run), payload, baseline_final, baseline_name)

    replacement = PUBLICATION_PAYLOADS[(PUBLICATION_PAYLOADS.index(payload) + 1)
                                       % len(PUBLICATION_PAYLOADS)]
    payload_run, payload_source = prepared(tmp_path / 'payload', 'replacement', replacement)
    final = output.publish_workbooks(
        payload_run, payload_source, payload_downloads, 'replace-second', overwrite=True)
    workbook_name = badan_name(payload_run)
    assert final == first_final
    assert_desktop_publication_payload(
        final, workbook_name, replacement, baseline_final, baseline_name)
    resume = load_workbook(final / 'resume.xlsx', keep_links=False)
    try:
        value = resume['Ringkasan']['B11'].value
        assert normalized_text(value) == normalized_text(replacement)
        assert normalized_text(value) != normalized_text(payload)
    finally:
        resume.close()


@pytest.mark.parametrize('complete', [False, True])
@pytest.mark.parametrize('payload', [p for p in PAYLOADS if '\r' not in p])
def test_faktur_publication_keeps_payload_literal_and_raw_audit_csv_bytes(tmp_path, payload, complete):
    from spt_desktop.output import publish_faktur
    from spt_desktop.paths import FAKTUR_WORKBOOK_NAME

    npwp = '0000000000000001'
    scope = {'npwp': npwp, 'year': 2025, 'year_basis': 'period', 'taxpayer_name': 'SYNTHETIC'}
    source = tmp_path / 'source'
    source.mkdir()
    audit = b'\xef\xbb\xbfNPWP,Tahun,Masa,Peran,Status,Faktur,Detil Objek Faktur,Keterangan\r\n'
    raw_csv = io.StringIO(newline='')
    writer = csv.writer(raw_csv, lineterminator='\r\n')
    writer.writerow(('TAX_INVOICE_NUMBER', 'SELLER_TAXPAYER_NAME'))
    writer.writerow(('001', payload))
    raw_bytes = raw_csv.getvalue().encode('utf-8')
    files = {'Audit_Faktur.csv': audit, '2025-01-Penjual-Faktur.csv': raw_bytes}
    for name, body in files.items():
        (source / name).write_bytes(body)
    digests = {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}

    destination, audit_only = publish_faktur(
        source, tmp_path / 'Downloads', 'a' * 32, digests, lambda: None, scope=scope, complete=complete)

    assert not audit_only
    assert {name: (source / name).read_bytes() for name in files} == files
    assert (destination / 'Audit_Faktur.csv').read_bytes() == audit
    if complete:
        assert not (destination / '2025-01-Penjual-Faktur.csv').exists()
    else:
        assert (destination / '2025-01-Penjual-Faktur.csv').read_bytes() == raw_bytes
    workbook_path = destination / FAKTUR_WORKBOOK_NAME
    workbook = load_workbook(workbook_path, keep_links=False)
    try:
        seen = matching_literal_cells(workbook, payload)
        assert seen
        assert all(cell.data_type == 's' and cell.hyperlink is None for cell in seen)
    finally:
        workbook.close()
    links, external = external_links(workbook_path)
    assert links == set() and external == set()


def test_faktur_audit_csv_uses_fixed_safe_values_and_bom(tmp_path, monkeypatch):
    from spt_desktop import faktur

    monkeypatch.setattr(faktur, '_search', lambda *args: ('SYNTHETIC', None))
    source = tmp_path / 'source'
    source.mkdir()
    progress = []
    complete, digests, taxpayer = faktur.capture_faktur(
        object(), source, '0000000000000001', 2025,
        lambda index, total: progress.append((index, total)), lambda: None)

    assert complete is True and taxpayer == 'SYNTHETIC'
    assert progress == [(index, 24) for index in range(1, 25)]
    audit = source / 'Audit_Faktur.csv'
    raw = audit.read_bytes()
    assert raw.startswith(b'\xef\xbb\xbf')
    lines = raw.decode('utf-8-sig').splitlines()
    assert lines[0] == 'NPWP,Tahun,Masa,Peran,Status,Faktur,Detil Objek Faktur,Keterangan'
    assert len(lines) == 25
    assert all(line.startswith('0000000000000001,2025,') and ',KOSONG,,,' in line for line in lines[1:])
    assert digests['Audit_Faktur.csv'] == hashlib.sha256(raw).hexdigest()


UNIFIKASI_APPENDIX_LAYOUT = {
    'Daftar I': {
        'source_header_rows': (4, 10),
        'output_header_rows': (4, 11),
        'body_rows': (5, 12),
        'caption_cells': ('B3', 'B9'),
        'numeric': {9: 1234.5, 10: 0.02, 11: 1234.5},
        'rate_columns': {10},
        'max_row': 19,
    },
    'Daftar II': {
        'source_header_rows': (4, 13),
        'output_header_rows': (4, 13),
        'body_rows': (5, 14),
        'caption_cells': ('B3', 'B12'),
        'numeric': {5: 1234.5, 7: 1234.5},
        'rate_columns': set(),
        'max_row': 18,
    },
    'Lampiran I': {
        'source_header_rows': (4,),
        'output_header_rows': (4,),
        'body_rows': (5,),
        'caption_cells': (None,),
        'numeric': {11: 1234.5, 13: 1234.5},
        'rate_columns': set(),
        'max_row': 7,
    },
}


@pytest.mark.parametrize('form', ['Daftar I', 'Daftar II', 'Lampiran I'])
@pytest.mark.parametrize('payload', PAYLOADS)
def test_unifikasi_full_template_appendices_keep_payload_literal(tmp_path, payload, form):
    import coretax
    from support_masa_binding import reference_geometry

    layout = UNIFIKASI_APPENDIX_LAYOUT[form]
    reference_path = Path(__file__).parent / 'fixtures' / TYPES['PPh Unifikasi']['reference']
    reference = load_workbook(reference_path, read_only=True)
    try:
        sheets = []
        for (source_header_row, output_header_row, body_row, caption_cell) in zip(
                layout['source_header_rows'], layout['output_header_rows'],
                layout['body_rows'], layout['caption_cells']):
            headers = [reference[form].cell(source_header_row, column).value
                       for column in range(1, reference[form].max_column + 1)]
            assert all(isinstance(header, str) for header in headers)
            caption = str(reference[form][caption_cell].value) if caption_cell else form
            sheets.append((headers, output_header_row, body_row, caption))
    finally:
        reference.close()

    numeric = layout['numeric']
    rate_columns = layout['rate_columns']

    def build(root, name, value):
        tables = []
        for headers, _, _, caption in sheets:
            row = []
            for column in range(1, len(headers) + 1):
                if column in numeric:
                    row.append('2,00' if column in rate_columns else '1.234,50')
                else:
                    row.append(value)
            tables.append({'name': caption, 'headers': list(headers), 'rows': [row],
                           'body_row_count': 1, 'source_total': 1,
                           'complete': True, 'footer': [], 'footer_spans': []})
        run = source_run('PPh Unifikasi', [section(form, tables=tables)])
        original = deepcopy(run)
        folder = root / name
        reports = []
        with reference_geometry():
            files = exporter.export_split_workbooks(run, folder, mapping_reports=reports)
        assert run == original
        coretax.verify_outputs(run, folder)
        assert set(files) == {'resume.xlsx', TYPES['PPh Unifikasi']['path']}
        assert len(reports) == 1
        report = reports[0]
        assert report['complete'] is True
        assert report['unmapped_tables'] == 0 and report['unmapped_rows'] == 0
        assert report.get('unmapped_fields', 0) == 0
        return folder / TYPES['PPh Unifikasi']['path']

    def check(workbook):
        sheet = workbook[form]
        assert sheet.max_row == layout['max_row']
        expected_literal = set()
        for headers, output_header_row, body_row, _ in sheets:
            assert [sheet.cell(output_header_row, column).value
                    for column in range(1, len(headers) + 1)] == headers
            for column in range(1, len(headers) + 1):
                cell = sheet.cell(body_row, column)
                if column in numeric:
                    assert cell.value == numeric[column]
                    assert cell.data_type == 'n'
                else:
                    assert_literal(cell, payload)
                    expected_literal.add((body_row, column))
        actual_literal = {(cell.row, cell.column) for row in sheet.iter_rows() for cell in row
                          if normalized_text(cell.value) == normalized_text(payload)}
        assert actual_literal == expected_literal
        assert not any(cell.value == RAW_MARKER for row in sheet.iter_rows() for cell in row)

    assert_payload_workbook(tmp_path, payload, build, check)


@pytest.mark.parametrize(('role', 'event'), [
    ('cli', 'operation.failed'),
    ('worker', 'publish.rollback'),
    ('worker', 'jobs.seal_failed'),
    ('worker', 'runtime.resource_access'),
    ('gui', 'gui.callback_failed'),
    ('gui', 'settings.failed'),
])
def test_diagnostics_exception_nested_values_stay_private_across_roles_and_events(tmp_path, role, event):
    secret = 'SYNTHETIC_SECRET_NESTED_EXCEPTION_001234567890'
    error = ValueError({'token': secret, 'nested': [{'cookie': secret}]})
    error.details = {'payload': {'npwp': secret, 'password': secret}}
    error.add_note('SYNTHETIC_NOTE_' + secret)
    try:
        raise error from RuntimeError({'authorization': secret})
    except ValueError as caught:
        root = tmp_path / f'{role}-{event}'
        with diagnostics.session(root, role, level='DEBUG') as log:
            assert diagnostics.record(event, level='ERROR', error=caught, status='ERROR', exit_code=1,
                                      token=secret, payload={'npwp': secret},
                                      nested={'cookie': secret}) is True
            assert log.flush()

    raw, rows = read_diag_rows(root)
    assert secret not in raw and 'authorization' not in raw and 'SYNTHETIC_NOTE_' not in raw
    row = next(row for row in rows if row['event'] == event)
    assert row['role'] == role and row['status'] == 'ERROR' and row['exit_code'] == 1
    assert set(row['error']) <= {'type', 'frames', 'errno', 'winerror'}
    assert row['error']['type'] == 'ValueError'
    assert not {'token', 'payload', 'nested', 'details', 'args', 'message'} & row.keys()


def test_probe_and_boundary_diagnostics_drop_nested_sensitive_fields(tmp_path, monkeypatch):
    secret = 'SYNTHETIC_PRIVATE_PROBE_PAYLOAD_001234567890'
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', '1')
    error = ValueError({'token': secret})
    error.details = {'nested': {'cookie': secret, 'authorization': secret}}
    try:
        raise error
    except ValueError as caught:
        with diagnostics.session(tmp_path, 'worker', level='DEBUG') as log:
            assert diagnostics.record(
                'table.browser_rpc_probe', level='DEBUG', table_rpc_stage='before_previous_lookup',
                table_rpc_state='absent', form_ordinal=1, table_ordinal=1,
                duration_ms=10.0, table_rpc_renderer_ms=0.5, table_rpc_residual_ms=9.5,
                url=secret, selector=secret, nested={'token': secret}, error=caught) is True
            assert diagnostics.record(
                'table.existing_rpc_timing', level='DEBUG', table_existing_rpc_stage='pilot_label_lookup',
                table_existing_rpc_outcome='returned', table_host_cpu_state='unavailable',
                form_ordinal=1, table_ordinal=1, duration_ms=12.0,
                table_rpc_thread_cpu_ms=0.0, table_rpc_renderer_ms=0.5, table_rpc_residual_ms=11.5,
                payload={'cookie': secret}, error=caught) is True
            assert diagnostics.record('operation.finished', status='ERROR', exit_code=1,
                                      nested={'password': secret}, error=caught) is True
            assert log.flush()

    raw, rows = read_diag_rows(tmp_path)
    assert secret not in raw and 'authorization' not in raw and 'nested' not in raw
    probe = next(row for row in rows if row['event'] == 'table.browser_rpc_probe')
    assert (probe['table_rpc_stage'], probe['table_rpc_state']) == ('before_previous_lookup', 'absent')
    assert not {'url', 'selector', 'nested', 'payload'} & probe.keys()
    assert set(probe['error']) <= {'type', 'frames', 'errno', 'winerror'}
    timing = next(row for row in rows if row['event'] == 'table.existing_rpc_timing')
    assert (timing['table_existing_rpc_stage'], timing['table_existing_rpc_outcome']) == (
        'pilot_label_lookup', 'returned')
    assert timing['table_host_cpu_state'] == 'unavailable'
    assert not {'url', 'selector', 'nested', 'payload'} & timing.keys()
    assert set(timing['error']) <= {'type', 'frames', 'errno', 'winerror'}
    for event in ('session.started', 'operation.finished', 'session.closed'):
        row = next(row for row in rows if row['event'] == event)
        assert row['table_rpc_probe_enabled'] is True and row['table_host_cpu_enabled'] is True
