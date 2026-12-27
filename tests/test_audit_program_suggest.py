"""Headless coverage of the resume-data suggestion scaffold (APG-13)."""

import pytest

from spt_desktop.audit_program_suggest import ResumeSuggestion, suggest_from_resume


def rows():
    return [
        {'tax': 'SPT Tahunan PPh Badan', 'period': '2025-01'},
        {'tax': 'SPT Tahunan PPh Badan', 'period': '2025-03', 'amendment': True},
        {'tax': 'SPT Masa PPN', 'period': '2025-01'},
        {'tax': 'SPT Masa PPN', 'period': '2025-02'},
        {'tax': 'SPT Masa PPN', 'period': '2025-04'},
    ]


def by_tax(suggestions):
    return {suggestion.tax: suggestion for suggestion in suggestions}


def test_suggestions_cover_every_reviewed_tax_type_present_or_missing():
    suggestions = suggest_from_resume(rows())
    assert len(suggestions) == 4
    found = by_tax(suggestions)
    assert found['PPh Badan'].present and found['PPN'].present
    assert not found['PPh 21-26'].present and not found['Unifikasi'].present
    assert found['PPh Badan'].working_paper == 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'
    assert found['PPN'].working_paper == 'Kertas Kerja Pajak Pertambahan Nilai'
    assert found['PPh Badan'].return_type == 'SPT PPh Badan Rupiah'
    assert found['PPN'].return_type == 'SPT Masa PPN'
    assert found['PPh 21-26'].return_type == 'SPT Masa PPh Pasal 21/26'
    assert found['Unifikasi'].return_type == 'SPT Masa PPh Unifikasi'


def test_amendments_and_period_gaps_are_flagged_per_tax():
    found = by_tax(suggest_from_resume(rows()))
    assert found['PPh Badan'].amendments == 1
    assert found['PPh Badan'].gaps == ('2025-02',)
    assert found['PPN'].amendments == 0
    assert found['PPN'].gaps == ('2025-03',)
    assert found['PPh 21-26'].amendments == 0 and found['PPh 21-26'].gaps == ()


def test_malformed_rows_are_ignored_and_output_stays_typed():
    suggestions = suggest_from_resume([
        None, 'bukan baris', {}, {'tax': '   '},
        {'tax': 'SPT Masa PPN', 'period': 'bukan periode', 'amendment': 'ya'},
        {'tax': 'SPT Masa PPN', 'period': '2025-06', 'amendment': True},
    ])
    found = by_tax(suggestions)
    assert found['PPN'].present and found['PPN'].amendments == 1
    assert found['PPN'].gaps == ()
    assert all(isinstance(item, ResumeSuggestion) for item in suggestions)


def test_rules_without_a_catalog_working_paper_are_skipped(monkeypatch):
    from spt_desktop import audit_program_suggest

    entries = audit_program_suggest.load_bundled_catalog()
    trimmed = {key: dict(value) for key, value in entries.items()}
    del trimmed['working_papers']['WP_ICT_CI_GTS']
    found = by_tax(suggest_from_resume(rows(), catalog=trimmed))
    assert 'PPh Badan' not in found
    assert len(found) == 3


def test_matching_labels_are_aggregated_per_rule():
    found = by_tax(suggest_from_resume([
        {'tax': 'SPT Masa PPN', 'period': '2025-01'},
        {'tax': 'ppn', 'period': '2025-03', 'amendment': True},
        {'tax': 'SPT Tahunan PPh Badan', 'period': '2024-12'},
    ]))
    assert found['PPN'].present and found['PPN'].amendments == 1
    assert found['PPN'].gaps == ('2025-02',)
    assert found['PPh Badan'].present and found['PPh Badan'].gaps == ()


def test_submission_basis_receipts_present_no_masa_gaps():
    found = by_tax(suggest_from_resume([
        {'tax': 'SPT Masa PPN', 'period': '2025-01'},
        {'tax': 'SPT Masa PPN', 'period': '2025-04'},
    ], year_basis='submission'))
    assert found['PPN'].present and found['PPN'].gaps == ()
    assert found['PPN'].amendments == 0


def test_multi_year_gaps_are_computed_per_year():
    found = by_tax(suggest_from_resume([
        {'tax': 'SPT Masa PPN', 'period': '2024-11'},
        {'tax': 'SPT Masa PPN', 'period': '2025-01'},
        {'tax': 'SPT Masa PPN', 'period': '2025-03'},
    ]))
    # Per-year gaps: only November was observed in 2024, so 2024-12 is not a
    # gap; 2025 observed January and March, so 2025-02 is.
    assert found['PPN'].gaps == ('2025-02',)


def test_unknown_year_basis_is_refused():
    with pytest.raises(ValueError):
        suggest_from_resume(rows(), year_basis='unknown')
