"""Worker-side coverage of the read-only resume-reader mode (APG-13)."""

import re

import pytest

from coretax_browser import CaptureCancelled

NPWP = '0000000000000001'
YEAR = '2025'


def resume_workbook(rows, npwp=NPWP, year=2025):
    """Build one minimal workbook with the real administrative layout.

    ``rows`` uses the published index values: 'Jenis Pajak' tax labels,
    'Masa Pajak' caption text and 'Model SPT' model text as captured.
    """
    from openpyxl import Workbook
    from coretax_resume_layout import AUDIT_HEADERS, INDEX_HEADERS, LABELS

    wb = Workbook()
    wb.active.title = 'Ringkasan'
    wb.create_sheet('Daftar SPT')
    wb.create_sheet('Audit')
    values = [npwp, year, 'Synthetic taxpayer', 'Masa/Tahun Pajak', 'COMPLETE',
              len(rows), len(rows), 'synthetic']
    for row, (label, value) in enumerate(zip(LABELS, values), 2):
        wb['Ringkasan'].cell(row, 1, label)
        wb['Ringkasan'].cell(row, 2, value)
    for col, value in enumerate(INDEX_HEADERS, 1):
        wb['Daftar SPT'].cell(4, col, value)
    for offset, entry in enumerate(rows):
        for col, value in enumerate(entry, 1):
            wb['Daftar SPT'].cell(5 + offset, col, value)
    for col, value in enumerate(AUDIT_HEADERS, 1):
        wb['Audit'].cell(3, col, value)
    return wb


def index_row(number, tax='PPN', period='Januari 2025', model='Normal'):
    return (number, tax, 'Normal', period, model, 'Submitted', 'Bukti Penerimaan',
            '20-01-2025', 'OK', 'Bagian', 'https://synthetic.invalid/case')


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    """Point the reader's derived location at a synthetic Downloads root."""
    from spt_desktop import audit_program_resume

    monkeypatch.setattr(audit_program_resume, 'downloads_folder', lambda: tmp_path)
    return tmp_path


def write_resume(downloads, rows, npwp=NPWP, year=YEAR, taxpayer='Synthetic',
                 scope_npwp=None, scope_year=None):
    folder = downloads / f'{npwp} - {taxpayer}' / year
    folder.mkdir(parents=True, exist_ok=True)
    workbook = resume_workbook(rows, npwp=scope_npwp or npwp,
                               year=int(scope_year or year))
    try:
        workbook.save(folder / 'resume.xlsx')
    finally:
        workbook.close()
    return folder / 'resume.xlsx'


def test_resume_path_resolves_the_single_scope_workbook(downloads):
    from spt_desktop.audit_program_resume import resolve_resume_path

    expected = write_resume(downloads, [index_row(1)])
    assert resolve_resume_path(NPWP, YEAR) == expected


@pytest.mark.parametrize('layout', ['missing', 'ambiguous', 'no_workbook'])
def test_resume_path_refuses_missing_ambiguous_or_incomplete_locations(downloads, layout):
    from spt_desktop.audit_program_resume import resolve_resume_path

    if layout in ('ambiguous', 'no_workbook'):
        write_resume(downloads, [index_row(1)])
    if layout == 'ambiguous':
        write_resume(downloads, [], taxpayer='Synthetic Duplikat')
    if layout == 'no_workbook':
        (downloads / f'{NPWP} - Synthetic' / YEAR / 'resume.xlsx').unlink()
    with pytest.raises(ValueError):
        resolve_resume_path(NPWP, YEAR)


@pytest.mark.parametrize('npwp,year', [
    ('000000000000000', YEAR), ('000000000000000a', YEAR),
    (NPWP, '202'), (NPWP, '2101'), (NPWP, 'abcd'),
])
def test_resume_path_refuses_malformed_scope(downloads, npwp, year):
    from spt_desktop.audit_program_resume import resolve_resume_path

    write_resume(downloads, [index_row(1)])
    with pytest.raises(ValueError):
        resolve_resume_path(npwp, year)


def test_resume_reader_streams_parsed_rows_in_verified_chunks(downloads):
    from spt_desktop.audit_program_resume import CHUNK_ROWS, run_resume_reader

    rows = [index_row(number, tax='PPN' if number % 2 else 'PPh Badan',
                      period=f'{number % 12 + 1:02d}022025' if number % 2 else 'Maret 2025',
                      model='Pembetulan 1' if number % 2 == 0 else 'Normal')
            for number in range(1, CHUNK_ROWS + 6)]
    write_resume(downloads, rows)
    events = []

    def emit(event):
        events.append(event)

    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', emit, lambda: False)
    assert code == 0
    chunks = [event for event in events if event['type'] == 'resume_rows']
    assert [len(chunk['rows']) for chunk in chunks] == [CHUNK_ROWS, 5]
    assert [chunk['index'] for chunk in chunks] == [0, 1]
    assert all(chunk['stage'] == 'audit_program' for chunk in chunks)
    assert all(chunk['total_rows'] == len(rows) and chunk['chunk_count'] == 2
               for chunk in chunks)
    assert all(chunk['year_basis'] == 'period' for chunk in chunks)
    assert all(event['job_id'] == 'synthetic-job' for event in events)
    parsed = [row for chunk in chunks for row in chunk['rows']]
    assert parsed[0] == {'tax': 'PPN', 'period': '2025-02'}
    assert parsed[1] == {'tax': 'PPh Badan', 'period': '2025-03', 'amendment': True}
    assert all(set(row) <= {'tax', 'period', 'amendment'} for row in parsed)
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'COMPLETE'
    assert terminal['percent'] == 100 and terminal['output'] is None


def test_resume_reader_parses_only_unambiguous_single_month_masa(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    rows = [
        index_row(1, period='Januari 2025'),
        index_row(2, period='02022025'),
        index_row(3, period='03042025'),
        index_row(4, period='Januari - Desember 2025'),
        index_row(5, period='2025'),
        index_row(6, period='Februari 2023 - Januari 2024'),
        index_row(7, period='Bukan masa'),
    ]
    write_resume(downloads, rows)
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 0
    parsed = [row for event in events if event['type'] == 'resume_rows'
              for row in event['rows']]
    assert parsed == [
        {'tax': 'PPN', 'period': '2025-01'},
        {'tax': 'PPN', 'period': '2025-02'},
        {'tax': 'PPN'},
        {'tax': 'PPN'},
        {'tax': 'PPN'},
        {'tax': 'PPN'},
        {'tax': 'PPN'},
    ]


def test_resume_reader_skips_rows_without_usable_tax_text(downloads):
    from spt_desktop.audit_program_resume import MAX_TAX_TEXT, run_resume_reader

    write_resume(downloads, [index_row(1, tax='   '), index_row(2),
                             index_row(3, tax='PPh ' + 'x' * MAX_TAX_TEXT)])
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 0
    parsed = [row for event in events if event['type'] == 'resume_rows'
              for row in event['rows']]
    # Full-dict comparison including absent keys: a non-amendment row carries
    # no 'amendment' key and a well-formed masa keeps 'period'.
    assert parsed == [{'tax': 'PPN', 'period': '2025-01'}]
    assert all(set(row) == {'tax', 'period'} for row in parsed)


def test_resume_reader_refuses_a_verified_scope_mismatch_workbook(downloads):
    """The workbook lives under the requested folder but records another NPWP."""
    from spt_desktop.audit_program_resume import run_resume_reader

    write_resume(downloads, [index_row(1)], scope_npwp='0000000000000002')
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 1
    assert [event for event in events if event['type'] == 'resume_rows'] == []
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'ERROR'


def test_resume_reader_refuses_a_verified_year_mismatch_workbook(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    write_resume(downloads, [index_row(1)], scope_year='2024')
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 1
    assert [event for event in events if event['type'] == 'resume_rows'] == []


def test_resume_reader_reports_a_missing_resume_as_error(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 1
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'ERROR'


def test_resume_reader_emits_one_declared_chunk_for_an_empty_index(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    write_resume(downloads, [])
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 0
    chunks = [event for event in events if event['type'] == 'resume_rows']
    assert len(chunks) == 1
    assert chunks[0]['rows'] == []
    assert chunks[0]['total_rows'] == 0 and chunks[0]['chunk_count'] == 1
    assert chunks[0]['index'] == 0 and chunks[0]['year_basis'] == 'period'
    assert events[-1]['status'] == 'COMPLETE'


def test_resume_reader_honours_cancellation_between_chunks(downloads):
    from spt_desktop.audit_program_resume import CHUNK_ROWS, run_resume_reader

    write_resume(downloads, [index_row(number) for number in range(1, CHUNK_ROWS + 6)])
    checks = {'count': 0}

    def check_cancel():
        checks['count'] += 1
        if checks['count'] > 1:
            raise CaptureCancelled('Stop requested')

    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, check_cancel)
    assert code == 4
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'CANCELLED'
    assert [event for event in events if event['type'] == 'resume_rows'] == []


def test_verify_workbook_bounds_accept_a_real_workbook(downloads):
    from spt_desktop.audit_program_resume import _verify_workbook_bounds

    with write_resume(downloads, [index_row(1)]).open('rb') as stream:
        _verify_workbook_bounds(stream)


def test_verify_workbook_bounds_refuse_oversized_members(tmp_path, monkeypatch):
    from zipfile import ZipFile, ZipInfo

    from spt_desktop import audit_program_resume as reader

    path = tmp_path / 'synthetic.xlsx'
    # A real minimal archive: the preflight must open the locked stream as a
    # zip before the patched member list is consulted.
    with ZipFile(path, 'w') as archive:
        archive.writestr('a.txt', 'x')
    real_infolist = ZipFile.infolist

    def inflated(self):
        info = ZipInfo('xl/worksheets/sheet1.xml')
        info.file_size = reader._MAX_MEMBER_BYTES + 1
        return [*real_infolist(self), info]

    monkeypatch.setattr(ZipFile, 'infolist', inflated)
    with path.open('rb') as stream:
        with pytest.raises(ValueError, match='batas ukuran'):
            reader._verify_workbook_bounds(stream)


def test_verify_workbook_bounds_refuse_an_oversized_expansion_total(tmp_path, monkeypatch):
    from zipfile import ZipFile, ZipInfo

    from spt_desktop import audit_program_resume as reader

    path = tmp_path / 'synthetic.xlsx'
    with ZipFile(path, 'w') as archive:
        archive.writestr('a.txt', 'x')
    real_infolist = ZipFile.infolist
    # Four max-sized members plus the real 1-byte member = 33,554,433 bytes,
    # which deterministically exceeds the 32 MiB total bound (exactly 32 MiB
    # would not). Each member stays within the per-member limit.
    member = reader._MAX_MEMBER_BYTES

    def inflated(self):
        infos = []
        for number in range(4):
            info = ZipInfo(f'xl/part{number}.xml')
            info.file_size = member
            infos.append(info)
        return [*real_infolist(self), *infos]

    monkeypatch.setattr(ZipFile, 'infolist', inflated)
    with path.open('rb') as stream:
        with pytest.raises(ValueError, match='batas ukuran'):
            reader._verify_workbook_bounds(stream)


def test_resume_rows_refuse_declared_counts_without_physical_rows():
    from spt_desktop.audit_program_resume import _resume_rows

    class _Cell:
        def __init__(self, value):
            self.value = value

    class _Sheet:
        def __init__(self, rows):
            self._rows = rows

        def iter_rows(self, min_row, max_row, max_col):
            return iter(self._rows)

    class _Workbook:
        def __init__(self, sheet):
            self.sheet = sheet

        def __getitem__(self, name):
            assert name == 'Daftar SPT'
            return self.sheet

    present = [_Cell(value) for value in
               (1, 'PPN', 'Normal', 'Januari 2025', 'Normal')]
    # Read-only iteration trusts the declared dimension: a declared data row
    # that is empty in the archive refuses instead of parsing short.
    missing = [_Cell(None) for _ in range(11)]
    with pytest.raises(ValueError, match='dideklarasikan'):
        _resume_rows(_Workbook(_Sheet([present, missing])), 2)
    assert _resume_rows(_Workbook(_Sheet([present, present])), 2) == [
        {'tax': 'PPN', 'period': '2025-01'}, {'tax': 'PPN', 'period': '2025-01'}]


def test_resume_rows_refuse_extra_data_past_the_declared_extent():
    from spt_desktop.audit_program_resume import _resume_rows

    class _Cell:
        def __init__(self, value):
            self.value = value

    class _Sheet:
        def __init__(self, rows):
            self._rows = rows

        def iter_rows(self, min_row, max_row, max_col):
            return iter(self._rows)

    class _Workbook:
        def __init__(self, sheet):
            self.sheet = sheet

        def __getitem__(self, name):
            assert name == 'Daftar SPT'
            return self.sheet

    present = [_Cell(value) for value in
               (1, 'PPN', 'Normal', 'Januari 2025', 'Normal')]
    expected = [{'tax': 'PPN', 'period': '2025-01'},
                {'tax': 'PPN', 'period': '2025-01'}]
    # One row past the declared extent must be empty: physical data there
    # means the sheet holds more rows than declared, so it refuses instead
    # of being silently truncated by the bounded range.
    extra = [_Cell('PPN') for _ in range(11)]
    with pytest.raises(ValueError, match='melebihi jumlah yang dideklarasikan'):
        _resume_rows(_Workbook(_Sheet([present, present, extra])), 2)
    # A single empty row past the extent is the expected end of data.
    empty = [_Cell(None) for _ in range(11)]
    assert _resume_rows(_Workbook(_Sheet([present, present, empty])), 2) == expected


def _mutate_sheet(path, mutate, *, sheet='xl/worksheets/sheet2.xml'):
    import io
    import zipfile

    source = path.read_bytes()
    buffer = io.BytesIO(source)
    out = io.BytesIO()
    # Daftar SPT is sheet2 in the synthetic resume workbook (sheet1 Ringkasan,
    # sheet2 Daftar SPT, sheet3 Audit) and is the only sheet carrying row 5 data.
    with zipfile.ZipFile(buffer) as archive, zipfile.ZipFile(out, 'w') as patched:
        for item in archive.infolist():
            data = archive.read(item.filename)
            if item.filename == sheet:
                data = mutate(data.decode('utf-8')).encode('utf-8')
            patched.writestr(item, data)
    path.write_bytes(out.getvalue())


def test_read_verified_rows_refuses_a_mutated_row_after_a_gap(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_resume(downloads, [index_row(1)])
    # record_count is 1 so the declared extent ends at row 5; row 8 after a
    # gap proves extra physical data beyond the declared range.
    _mutate_sheet(path, lambda xml: xml.replace(
        '</sheetData>',
        '<row r="8"><c r="B8" t="inlineStr"><is><t>X</t></is></c></row></sheetData>'))
    with pytest.raises(ValueError, match='melebihi jumlah yang dideklarasikan'):
        _read_verified_rows(NPWP, YEAR)


def test_read_verified_rows_refuses_a_mutated_cell_outside_declared_columns(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_resume(downloads, [index_row(1)])
    # Column L is outside the approved A-K extent even when the row is in range.
    _mutate_sheet(path, lambda xml: xml.replace(
        '<row r="5">', '<row r="5"><c r="L5" t="inlineStr"><is><t>X</t></is></c>', 1))
    with pytest.raises(ValueError, match='melebihi jumlah yang dideklarasikan'):
        _read_verified_rows(NPWP, YEAR)


def test_read_verified_rows_refuses_a_mutated_ringkasan_row_after_gap(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_resume(downloads, [index_row(1)])
    _mutate_sheet(path, lambda xml: xml.replace(
        '</sheetData>',
        '<row r="99"><c r="A99" t="inlineStr"><is><t>X</t></is></c></row></sheetData>'),
        sheet='xl/worksheets/sheet1.xml')
    with pytest.raises(ValueError, match='melebihi jumlah yang dideklarasikan'):
        _read_verified_rows(NPWP, YEAR)


def test_read_verified_rows_refuses_a_mutated_ringkasan_cell_outside_columns(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_resume(downloads, [index_row(1)])
    _mutate_sheet(path, lambda xml: xml.replace(
        '<row r="2">', '<row r="2"><c r="C2" t="inlineStr"><is><t>X</t></is></c>', 1),
        sheet='xl/worksheets/sheet1.xml')
    with pytest.raises(ValueError, match='melebihi jumlah yang dideklarasikan'):
        _read_verified_rows(NPWP, YEAR)


def test_read_verified_rows_accepts_a_valid_combined_mpn_declaration(downloads):
    from coretax_mpn_export import apply_resume_mpn
    from spt_desktop.audit_program_resume import _read_verified_rows

    folder = downloads / f'{NPWP} - Synthetic' / YEAR
    folder.mkdir(parents=True, exist_ok=True)
    wb = resume_workbook([index_row(1)])
    run = {
        'npwp': NPWP,
        'year': 2025,
        'year_basis': 'period',
        'retained_mpn': {
            'filename': 'MPN_2025.xlsx',
            'status': 'COMPLETE',
            'scope': [NPWP, 2025, 'period'],
        },
    }
    # One tax-type count starts at Ringkasan row 14; the MPN declaration is
    # the next row and is the only approved column-C extension.
    apply_resume_mpn(wb, run, 16, reference=wb['Audit'])
    try:
        wb.save(folder / 'resume.xlsx')
    finally:
        wb.close()

    rows, year_basis = _read_verified_rows(NPWP, YEAR)
    assert rows == [{'tax': 'PPN', 'period': '2025-01'}]
    assert year_basis == 'period'


def write_combined_mpn_resume(downloads):
    from coretax_mpn_export import apply_resume_mpn

    folder = downloads / f'{NPWP} - Synthetic' / YEAR
    folder.mkdir(parents=True, exist_ok=True)
    wb = resume_workbook([index_row(1)])
    run = {
        'npwp': NPWP,
        'year': 2025,
        'year_basis': 'period',
        'retained_mpn': {
            'filename': 'MPN_2025.xlsx',
            'status': 'COMPLETE',
            'scope': [NPWP, 2025, 'period'],
        },
    }
    apply_resume_mpn(wb, run, 16, reference=wb['Audit'])
    path = folder / 'resume.xlsx'
    try:
        wb.save(path)
    finally:
        wb.close()
    return path


def test_combined_mpn_resume_refuses_a_missing_hyperlink(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_combined_mpn_resume(downloads)
    _mutate_sheet(path, lambda xml: re.sub(
        r'<hyperlink\b(?=[^>]*\bref="C16")[^>]*?(?:/>|>.*?</hyperlink>)',
        '', xml, flags=re.S),
        sheet='xl/worksheets/sheet1.xml')
    with pytest.raises(ValueError, match='MPN'):
        _read_verified_rows(NPWP, YEAR)


def test_combined_mpn_resume_refuses_a_changed_relationship_target(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_combined_mpn_resume(downloads)
    _mutate_sheet(path, lambda xml: xml.replace(
        'Target="MPN_2025.xlsx"', 'Target="MPN_OTHER.xlsx"'),
        sheet='xl/worksheets/_rels/sheet1.xml.rels')
    with pytest.raises(ValueError, match='MPN'):
        _read_verified_rows(NPWP, YEAR)


def test_combined_mpn_resume_refuses_a_duplicate_declaration(downloads):
    from spt_desktop.audit_program_resume import _read_verified_rows

    path = write_combined_mpn_resume(downloads)
    duplicate_row = (
        '<row r="15"><c r="A15" t="inlineStr"><is><t>MPN</t></is></c>'
        '<c r="B15" t="inlineStr"><is><t>COMPLETE</t></is></c>'
        '<c r="C15" t="inlineStr"><is><t>MPN_2025.xlsx</t></is></c></row>')
    def insert_duplicate(xml):
        if '<row r="16"' not in xml:
            raise AssertionError('MPN declaration row 16 was not found')
        return xml.replace('<row r="16"', duplicate_row + '<row r="16"', 1)

    _mutate_sheet(path, insert_duplicate, sheet='xl/worksheets/sheet1.xml')
    with pytest.raises(ValueError, match='MPN'):
        _read_verified_rows(NPWP, YEAR)
