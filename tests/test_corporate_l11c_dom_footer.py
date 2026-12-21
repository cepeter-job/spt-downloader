"""Synthetic DOM L11-C footer/worksheet custody contracts; CI runners only."""
from copy import deepcopy

from openpyxl import load_workbook
import pytest

import coretax
import coretax_exporter as exporter
from support_templates import section, source_run


HEADERS = [
    'NO.', 'PEMBERI PINJAMAN / NAMA', 'PEMBERI PINJAMAN / ALAMAT',
    'PEMBERI PINJAMAN / NEGARA/YURISDIKSI', 'MATA UANG / KODE',
    'MATA UANG / KURS AKHIR TAHUN', 'POKOK UTANG (Rp) / AWAL TAHUN',
    'POKOK UTANG (Rp) / MUTASI / PENAMBAHAN',
    'POKOK UTANG (Rp) / MUTASI / PENGURANGAN',
    'POKOK UTANG (Rp) / AKHIR TAHUN',
    'JANGKA WAKTU PINJAMAN / Tanggal Mulai',
    'JANGKA WAKTU PINJAMAN / Tanggal Jatuh Tempo',
    'BUNGA / TINGKAT (%)', 'BUNGA / JUMLAH (Rp)',
    'BIAYA TERKAIT PEROLEHAN PINJAMAN SELAIN BUNGA (Rp)',
    'PERUNTUKAN PINJAMAN',
]
BODY = [
    '1', 'SYNTHETIC CREDITOR', 'SYNTHETIC ADDRESS', 'SYNTHETIC COUNTRY',
    'IDR', '1', '1.000.000', '200.000', '0', '1.200.000,00',
    '01-01-2025', '01-01-2026', '4,38', '12.500', '0', 'SYNTHETIC PURPOSE',
]
FOOTER = ['', 'TOTAL', '1.000.000', '200.000', '0', '1.200.000,00',
          '', '', '', '12.500', '0', '']
HEADER_FIELDS = [
    {'group': 'HEADER', 'label': 'Tahun Pajak/Bagian Tahun Pajak',
     'field': 'TaxPeriodYear', 'value': '2025'},
    {'group': 'HEADER', 'label': 'Nomor Identitas WP',
     'field': 'CollectorTin', 'value': '0000000000000002'},
]


def saved_dom(tmp_path, *, footer=None, spans=None, fields=None, complete=True, include_table=True):
    row = list(BODY)
    total = list(FOOTER if footer is None else footer)
    table = {
        'name': 'Tabel 1', 'group': 'LAPORAN UTANG SWASTA LUAR NEGERI',
        'headers': list(HEADERS), 'rows': [row, total],
        'body_row_count': 1, 'source_total': 1, 'pages': 1,
        'complete': complete, 'footer': [total],
        'footer_spans': [list(spans if spans is not None else [1, 5, *([1] * 10)])],
    }
    sections = [section('L11-C', fields=HEADER_FIELDS if fields is None else fields,
                        tables=[table] if include_table else [],
                        text='SYNTHETIC READ-ONLY DOM PAGE CONTEXT')]
    run = source_run('PPh Badan', sections)
    if not complete:
        run['records'][0]['capture_complete'] = False
    before = deepcopy(run)
    reports = []
    paths = exporter.export_split_workbooks(run, tmp_path, mapping_reports=reports)
    assert run == before  # Raw DOM custody never changes during rendering.
    coretax.verify_outputs(run, tmp_path)
    saved, = [name for name in paths if name != 'resume.xlsx']
    return load_workbook(tmp_path / saved), reports[0]


def assert_mapped_headers(sheet, report):
    assert [sheet[f'A{row}'].value for row in (1, 2)] == [
        'Tahun Pajak/Bagian Tahun Pajak', 'Nomor Identitas WP']
    for row, value in [(1, '2025'), (2, '0000000000000002')]:
        assert sheet[f'P{row}'].value == value
        assert sheet[f'P{row}'].data_type == 's'
        assert sheet[f'P{row}'].number_format == '@'
        assert f'A{row}:O{row}' in sheet.merged_cells
    assert sheet['A3'].value.strip() == 'LAPORAN UTANG SWASTA LUAR NEGERI'
    assert report['mapped_dom_header_fields'] == 2
    assert report.get('reviewed_redundant_fields', 0) == 0


@pytest.mark.parametrize('label', ['TOTAL', 'JUMLAH'])
def test_observed_dom_l11c_footer_is_bound_to_reviewed_merged_total(tmp_path, label):
    footer = list(FOOTER)
    footer[1] = label
    book, report = saved_dom(tmp_path, footer=footer)
    try:
        sheet = book['L11-C']
        assert sheet.max_row == 6
        assert sheet.max_column == 16
        assert_mapped_headers(sheet, report)
        assert 'A6:F6' in sheet.merged_cells
        assert sheet['A5'].value == '1'
        assert sheet['B5'].value == 'SYNTHETIC CREDITOR'
        assert sheet['P5'].value == 'SYNTHETIC PURPOSE'
        assert [sheet[f'{column}5'].value for column in 'GHIJ'] == [
            1000000, 200000, 0, 1200000]
        assert sheet['N5'].value == 12500 and sheet['O5'].value == 0
        assert sheet['A6'].value == 'JUMLAH'
        assert [sheet[f'{column}6'].value for column in 'GHIJ'] == [
            1000000, 200000, 0, 1200000]
        assert sheet['N6'].value == 12500 and sheet['O6'].value == 0
        assert sheet['M5'].value == '4,38'
        assert not any('Data sumber tambahan' in str(cell.value)
                       for row in sheet for cell in row)
        assert not any('SYNTHETIC READ-ONLY DOM PAGE CONTEXT' in str(cell.value)
                       for row in sheet for cell in row)
        assert report['unmapped_tables'] == report['unmapped_rows'] == 0
        assert report['unmapped_fields'] == 0
        assert report['complete']
    finally:
        book.close()


@pytest.mark.parametrize('footer,spans', [
    (['', 'UNREVIEWED TOTAL', *FOOTER[2:]], None),
    (['', 'total', *FOOTER[2:]], None),
    (FOOTER, [1, 4, 2, *([1] * 9)]),
    ([None, *FOOTER[1:]], None),
    (['UNEXPECTED PREFIX', *FOOTER[1:]], None),
])
def test_unproved_l11c_footer_keeps_raw_and_does_not_claim_mapping(tmp_path, footer, spans):
    book, report = saved_dom(tmp_path, footer=footer, spans=spans)
    try:
        sheet = book['L11-C']
        assert_mapped_headers(sheet, report)
        assert sheet['A5'].value in (None, '')
        assert report['unmapped_fields'] == 0
        # The reference footer merge is retained even when source binding fails.
        # Check the actual amount destinations rather than the template geometry.
        assert all(sheet[f'{column}6'].value in (None, '') for column in 'GHIJNO')
        assert any(cell.value == 'Data sumber tambahan / belum dipetakan'
                   for row in sheet for cell in row)
        assert any('SYNTHETIC READ-ONLY DOM PAGE CONTEXT' in str(cell.value)
                   for row in sheet for cell in row)
        assert not report['complete'] and report['unmapped_tables'] == 1
        assert report['unmapped_rows'] == 2
    finally:
        book.close()


def test_incomplete_capture_does_not_become_complete_due_to_footer_alias(tmp_path):
    book, report = saved_dom(tmp_path, complete=False)
    try:
        sheet = book['L11-C']
        assert_mapped_headers(sheet, report)
        assert sheet['A5'].value in (None, '')
        assert report['unmapped_fields'] == 0
        assert report['unmapped_rows'] == 2
        assert report['unmapped_tables'] == 1 and not report['complete']
        assert any(cell.value == 'Data sumber tambahan / belum dipetakan'
                   for row in sheet for cell in row)
        assert any('SYNTHETIC READ-ONLY DOM PAGE CONTEXT' in str(cell.value)
                   for row in sheet for cell in row)
    finally:
        book.close()


def test_unreviewed_l11c_field_is_not_silently_hidden_from_sheet(tmp_path):
    extra = {'group': 'HEADER', 'label': 'SYNTHETIC NEW CONTROL',
             'field': 'UnreviewedControl', 'value': 'SYNTHETIC UNMAPPED'}
    book, report = saved_dom(tmp_path, fields=[*HEADER_FIELDS, extra])
    try:
        sheet = book['L11-C']
        assert_mapped_headers(sheet, report)
        assert sheet['B5'].value == 'SYNTHETIC CREDITOR'
        assert any(cell.value == 'Data sumber tambahan / belum dipetakan'
                   for row in sheet for cell in row)
        assert any(cell.value == 'SYNTHETIC UNMAPPED' for row in sheet for cell in row)
        assert report['unmapped_fields'] == 1
        assert report['unmapped_tables'] == report['unmapped_rows'] == 0
        assert report['unmapped_field_identities'] == [
            {'group': extra['group'], 'field': extra['field'], 'label': extra['label']}]
        assert not report['complete']
    finally:
        book.close()


def test_duplicate_reviewed_l11c_header_is_visibly_unresolved(tmp_path):
    duplicate = {**HEADER_FIELDS[0], 'value': 'SYNTHETIC CONFLICTING YEAR'}
    book, report = saved_dom(tmp_path, fields=[*HEADER_FIELDS, duplicate])
    try:
        assert any(cell.value == 'Data sumber tambahan / belum dipetakan'
                   for row in book['L11-C'] for cell in row)
        assert report.get('mapped_dom_header_fields', 0) == 0
        assert report['unmapped_fields'] == report['reviewed_redundant_fields'] == 3
        assert not report['complete']
    finally:
        book.close()


def test_missing_dom_l11c_table_never_suppresses_source_context(tmp_path):
    book, report = saved_dom(tmp_path, include_table=False)
    try:
        sheet = book['L11-C']
        assert any(cell.value == 'Data sumber tambahan / belum dipetakan'
                   for row in sheet for cell in row)
        assert any('SYNTHETIC READ-ONLY DOM PAGE CONTEXT' in str(cell.value)
                   for row in sheet for cell in row)
        assert report.get('mapped_dom_header_fields', 0) == 0
        assert report['unmapped_fields'] == 2 and not report['complete']
    finally:
        book.close()
