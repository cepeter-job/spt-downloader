"""Headless coverage of the Audit Program bulk helpers (CSV, picker)."""

import pytest

from spt_desktop.audit_program import AuditDraftError, AuditPosition


PAPER = 'Kertas Kerja Bea Meterai'
PAPERS = (PAPER,)
HEADER = ('working_paper,return_type,position,objective,method,technique,'
          'procedure,PIC')


def csv_text(*rows):
    return '\n'.join((HEADER, *rows)) + '\n'


def test_parse_positions_csv_accepts_valid_rows():
    from spt_desktop.audit_program_bulk import parse_positions_csv

    report = parse_positions_csv(csv_text(
        f'{PAPER},SPT PPh Badan Rupiah,EWS_SDT_SD_TOT01_ACC01,Tujuan,Metode,Teknik,Prosedur,PIC',
        f'{PAPER},SPT PPh Badan Rupiah,EWS_SDT_SD_TOT02_ACC02,,,,,',
    ), working_papers=PAPERS)
    assert [entry.error for entry in report] == [None, None]
    assert [entry.line for entry in report] == [2, 3]
    assert report[0].position == AuditPosition(
        PAPER, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01',
        objective='Tujuan', method='Metode', technique='Teknik',
        procedure='Prosedur', assignee='PIC')
    assert report[1].position.assignee == ''


def test_parse_positions_csv_reports_each_invalid_row_with_a_reason():
    from spt_desktop.audit_program_bulk import parse_positions_csv

    report = parse_positions_csv(csv_text(
        'Kertas Kerja Tidak Dipilih,SPT,EWS_SDT_SD_TOT01_ACC01,,,,,',
        f'{PAPER},,EWS_SDT_SD_TOT01_ACC01,,,,,',
        f'{PAPER},SPT,EWS_SDT_SD_TOT01_ACC01,,,,,,extra',
        f'{PAPER},SPT,text\x00nul,,,,,',
    ), working_papers=PAPERS)
    assert [entry.error for entry in report] == ['position', 'position', 'columns', 'text']
    assert all(entry.position is None for entry in report)
    assert [entry.line for entry in report] == [2, 3, 4, 5]


def test_parse_positions_csv_requires_the_exact_header_and_skips_blank_lines():
    from spt_desktop.audit_program_bulk import parse_positions_csv

    with pytest.raises(AuditDraftError, match='header'):
        parse_positions_csv('working_paper,return_type\n', working_papers=PAPERS)
    with pytest.raises(AuditDraftError, match='header'):
        parse_positions_csv('', working_papers=PAPERS)
    report = parse_positions_csv(
        csv_text('', f'{PAPER},SPT,EWS_SDT_SD_TOT01_ACC01,,,,,'), working_papers=PAPERS)
    assert [entry.line for entry in report] == [3]


def test_parse_positions_csv_refuses_oversized_text():
    from spt_desktop.audit_program_bulk import parse_positions_csv

    with pytest.raises(AuditDraftError, match='size'):
        parse_positions_csv('x' * (2 * 1024 * 1024 + 1), working_papers=PAPERS)


def test_mark_duplicate_csv_rows_excludes_table_and_batch_duplicates():
    from spt_desktop.audit_program import validate_return_type
    from spt_desktop.audit_program_bulk import mark_duplicate_csv_rows, parse_positions_csv

    # The table row stores the canonical code; the CSV row uses the caption.
    # The shared canonical key must treat both as the same row.
    code = validate_return_type('SPT PPh Badan Rupiah', PAPER)
    existing = (AuditPosition(PAPER, code, 'EWS_SDT_SD_TOT01_ACC01'),)
    report = parse_positions_csv(csv_text(
        f'{PAPER},SPT PPh Badan Rupiah,EWS_SDT_SD_TOT01_ACC01,Tujuan,,,,',
        f'{PAPER},SPT PPh Badan Rupiah,EWS_SDT_SD_TOT02_ACC02,,,,,',
        f'{PAPER},SPT PPh Badan Rupiah,EWS_SDT_SD_TOT02_ACC02,,,,,',
    ), working_papers=PAPERS)
    marked = mark_duplicate_csv_rows(report, existing)
    assert [entry.error for entry in marked] == ['duplicate', None, 'duplicate']
    assert [entry.line for entry in marked] == [2, 3, 4]
    # The first occurrence stays valid and keeps its parsed position for the
    # applied set; repeats are marked, never silently dropped.
    assert marked[1].position == AuditPosition(
        PAPER, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT02_ACC02')
    assert marked[0].position == AuditPosition(
        PAPER, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01', objective='Tujuan')


def test_mark_duplicate_csv_rows_keeps_rows_without_a_table():
    from spt_desktop.audit_program_bulk import mark_duplicate_csv_rows, parse_positions_csv

    report = parse_positions_csv(csv_text(
        f'{PAPER},SPT PPh Badan Rupiah,EWS_SDT_SD_TOT01_ACC01,,,,,',
    ), working_papers=PAPERS)
    marked = mark_duplicate_csv_rows(report, ())
    assert [entry.error for entry in marked] == [None]


def test_suggest_positions_returns_the_next_free_codes():
    from spt_desktop.audit_program_bulk import suggest_positions

    existing = (AuditPosition(PAPER, 'SPT', 'EWS_SDT_SD_TOT01_ACC01'),
                AuditPosition(PAPER, 'SPT', 'EWS_SDT_SD_TOT03_ACC03'))
    assert suggest_positions(PAPER, existing)[:3] == (
        'EWS_SDT_SD_TOT02_ACC02', 'EWS_SDT_SD_TOT04_ACC04', 'EWS_SDT_SD_TOT05_ACC05')
    assert suggest_positions(PAPER, ())[:2] == (
        'EWS_SDT_SD_TOT01_ACC01', 'EWS_SDT_SD_TOT02_ACC02')


def test_suggest_positions_ignores_other_working_papers_and_unknown_papers():
    from spt_desktop.audit_program_bulk import suggest_positions

    other = 'Kertas Kerja Pajak Pertambahan Nilai'
    existing = (AuditPosition(other, 'SPT', 'EWS_VAT_VAT_TOT01_ACC01'),)
    assert suggest_positions(PAPER, existing)[0] == 'EWS_SDT_SD_TOT01_ACC01'
    assert suggest_positions('Kertas Kerja Tidak Dikenal', ()) == ()


def test_position_code_pattern_accepts_every_registry_prefix_and_only_that_shape():
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS
    from spt_desktop.audit_program_bulk import _POSITION_CODE

    # Every candidate the registry's position-code generator can emit —
    # including underscored account segments such as SDT_SD and ICT_CI_CB —
    # must match the shared bulk pattern.
    for spec in WORKING_PAPER_SPECS:
        assert _POSITION_CODE.fullmatch(
            f'EWS_{spec.account_prefix}_TOT04_ACC04') is not None
    assert _POSITION_CODE.fullmatch('EWS_SDT_SD_TOT04_ACC04') is not None
    # The pattern stays exactly the generated shape: no doubled, leading or
    # trailing underscores in the prefix, and the TOTnn_ACCnn tail is fixed.
    assert _POSITION_CODE.fullmatch('EWS_SDT__SD_TOT04_ACC04') is None
    assert _POSITION_CODE.fullmatch('EWS__SDT_SD_TOT04_ACC04') is None
    assert _POSITION_CODE.fullmatch('EWS_SDT_SD__TOT04_ACC04') is None
    assert _POSITION_CODE.fullmatch('EWS_SDT_SD_TOT4_ACC04') is None
    assert _POSITION_CODE.fullmatch('EWS_SDT_SD_TOT04_ACC04_X') is None


def test_parse_positions_csv_validates_return_types_against_the_active_catalog():
    from spt_desktop.audit_program_catalog import load_bundled_catalog
    from spt_desktop.audit_program_bulk import parse_positions_csv

    bundled = load_bundled_catalog()
    active = {**bundled, 'return_sheet_types': {
        **bundled['return_sheet_types'], 'TEST_RCITR': 'SPT Uji Katalog Aktif'}}
    row = csv_text(f'{PAPER},SPT Uji Katalog Aktif,EWS_SDT_SD_TOT01_ACC01,,,,,')
    # A code that only exists in the synced active catalog is accepted when the
    # caller threads that catalog, and refused under the bundled default.
    assert [entry.error for entry in parse_positions_csv(
        row, working_papers=PAPERS, catalog=active)] == [None]
    assert [entry.error for entry in parse_positions_csv(
        row, working_papers=PAPERS)] == ['mapping']
    # A bundled caption that the active catalog removed is refused too.
    removed = {**bundled, 'return_sheet_types': {
        code: caption for code, caption in bundled['return_sheet_types'].items()
        if caption != 'SPT Masa PPN'}}
    assert [entry.error for entry in parse_positions_csv(
        csv_text(f'{PAPER},SPT Masa PPN,EWS_SDT_SD_TOT01_ACC01,,,,,'),
        working_papers=PAPERS, catalog=removed)] == ['mapping']
