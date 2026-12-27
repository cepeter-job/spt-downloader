"""Worker-side coverage of the read-only resume-reader mode (APG-13)."""

import pytest

from coretax_browser import CaptureCancelled

NPWP = '0000000000000001'
YEAR = '2025'


def resume_workbook(rows, npwp=NPWP, year=2025):
    """Build one minimal workbook with the real administrative layout."""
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


def index_row(number, tax='SPT Masa PPN', period='2025-01', model='Normal'):
    return (number, tax, 'Normal', period, model, 'Submitted', 'Bukti',
            '20-01-2025', 'OK', 'Bagian', 'https://synthetic.invalid/case')


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    """Point the reader's derived location at a synthetic Downloads root."""
    from spt_desktop import audit_program_resume

    monkeypatch.setattr(audit_program_resume, 'downloads_folder', lambda: tmp_path)
    return tmp_path


def write_resume(downloads, rows, npwp=NPWP, year=YEAR, taxpayer='Synthetic'):
    folder = downloads / f'{npwp} - {taxpayer}' / year
    folder.mkdir(parents=True, exist_ok=True)
    workbook = resume_workbook(rows, npwp=npwp, year=int(year))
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


def test_resume_reader_streams_parsed_rows_in_chunks(downloads):
    from spt_desktop.audit_program_resume import CHUNK_ROWS, run_resume_reader

    rows = [index_row(number, tax='SPT Masa PPN' if number % 2 else 'SPT Tahunan PPh Badan',
                      period=f'2025-{number % 12 + 1:02d}',
                      model='Pembetulan 1' if number % 2 == 0 else 'Normal')
            for number in range(1, CHUNK_ROWS + 51)]
    write_resume(downloads, rows)
    events = []

    def emit(event):
        events.append(event)

    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', emit, lambda: False)
    assert code == 0
    chunks = [event for event in events if event['type'] == 'resume_rows']
    assert [len(chunk['rows']) for chunk in chunks] == [CHUNK_ROWS, 50]
    assert all(chunk['stage'] == 'audit_program' for chunk in chunks)
    assert all(event['job_id'] == 'synthetic-job' for event in events)
    parsed = [row for chunk in chunks for row in chunk['rows']]
    assert parsed[0] == {'tax': 'SPT Masa PPN', 'period': '2025-02'}
    assert parsed[1] == {'tax': 'SPT Tahunan PPh Badan', 'period': '2025-03',
                         'amendment': True}
    assert all(set(row) <= {'tax', 'period', 'amendment'} for row in parsed)
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'COMPLETE'
    assert terminal['percent'] == 100 and terminal['output'] is None


def test_resume_reader_skips_rows_without_usable_tax_text(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    write_resume(downloads, [index_row(1, tax='   '), index_row(2)])
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 0
    parsed = [row for event in events if event['type'] == 'resume_rows'
              for row in event['rows']]
    # Full-dict comparison including absent keys: a non-amendment row carries
    # no 'amendment' key and a well-formed masa keeps 'period'.
    assert parsed == [{'tax': 'SPT Masa PPN', 'period': '2025-01'}]
    assert all(set(row) == {'tax', 'period'} for row in parsed)


def test_resume_reader_refuses_a_scope_mismatch_workbook(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    write_resume(downloads, [index_row(1)], npwp='0000000000000002')
    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 1
    assert [event for event in events if event['type'] == 'resume_rows'] == []
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'ERROR'


def test_resume_reader_reports_a_missing_resume_as_error(downloads):
    from spt_desktop.audit_program_resume import run_resume_reader

    events = []
    code = run_resume_reader(NPWP, YEAR, 'synthetic-job', events.append, lambda: False)
    assert code == 1
    terminal = events[-1]
    assert terminal['type'] == 'terminal' and terminal['status'] == 'ERROR'


def test_resume_reader_honours_cancellation_between_chunks(downloads):
    from spt_desktop.audit_program_resume import CHUNK_ROWS, run_resume_reader

    write_resume(downloads, [index_row(number) for number in range(1, CHUNK_ROWS + 51)])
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
