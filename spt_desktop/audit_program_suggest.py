"""Advisory draft suggestions from already-downloaded resume data.

The GUI process is stdlib/Tk-only and must never import openpyxl (desktop
boundary), and resume.xlsx verification lives in the owned worker, so this
module never reads workbooks itself. The window injects a ``resume_reader``
callable that returns already-parsed resume index rows; tests inject a fake.
Production wiring runs the read-only ``--resume-reader`` worker mode through
the controller and resolves rows from the operator's downloaded resume.xlsx.

Every suggestion is advisory prefill only: the operator accepts or ignores
each row in the dialog, nothing is applied automatically, and nothing is ever
posted. The mapping below is a reviewed heuristic, not Coretax evidence.
"""

from dataclasses import dataclass
import re

from .audit_program_catalog import load_bundled_catalog


# Reviewed heuristic mapping from resume.xlsx tax-type text to working-paper
# and return-type codes. Keywords match case-insensitively in rule order; the
# first hit wins. Return codes stay empty when no caption is recorded in the
# bundled catalog, so nothing is guessed.
TAX_TYPE_RULES = (
    ('PPh Badan', ('badan',), 'WP_ICT_CI_GTS', 'ICT_RCITR'),
    ('PPh 21-26', ('21', '22', '23', '24', '25', '26'), 'WP_ICT_WH', 'ICT_WITR'),
    ('PPN', ('ppn',), 'WP_VAT_VAT', 'VAT_VATR'),
    ('Unifikasi', ('unifikasi',), 'WP_ICT_WH', 'ICT_WTR'),
)

_PERIOD = re.compile(r'[0-9]{4}-(0[1-9]|1[0-2])')


@dataclass(frozen=True)
class ResumeSuggestion:
    """One advisory row: proposed paper/return type plus masa flags."""

    tax: str
    working_paper: str
    return_type: str
    present: bool
    amendments: int
    gaps: tuple[str, ...]


def _gaps(periods):
    if not periods:
        return ()
    months = sorted({int(period[5:7]) for period in periods})
    year = periods[0][:4]
    return tuple(f'{year}-{month:02d}'
                 for month in range(months[0], months[-1] + 1)
                 if month not in months)


def suggest_from_resume(rows, *, catalog=None):
    """Map parsed resume index rows to advisory suggestions.

    ``rows`` is the injectable reader's output: a sequence of mappings with
    ``tax`` (text), optional ``period`` (``YYYY-MM``) and optional
    ``amendment`` (bool). Malformed rows are ignored. One suggestion is
    returned per reviewed tax-type rule, present or missing, so the operator
    also sees which expected tax types the resume does not cover.
    """
    entries = load_bundled_catalog() if catalog is None else catalog
    papers = entries.get('working_papers') if isinstance(entries, dict) else None
    returns = entries.get('return_sheet_types') if isinstance(entries, dict) else None
    observed = {}
    for row in rows if isinstance(rows, (list, tuple)) else ():
        if not isinstance(row, dict):
            continue
        tax = row.get('tax')
        if not isinstance(tax, str) or not tax.strip():
            continue
        bucket = observed.setdefault(tax.strip().lower(), {'periods': [], 'amendments': 0})
        if row.get('amendment') is True:
            bucket['amendments'] += 1
        period = row.get('period')
        if isinstance(period, str) and _PERIOD.fullmatch(period):
            bucket['periods'].append(period)
    suggestions = []
    for tax, keywords, paper_code, return_code in TAX_TYPE_RULES:
        paper = (papers or {}).get(paper_code)
        if paper is None:
            # A catalog without this working paper must not produce a
            # suggestion the editor cannot select.
            continue
        match = next((name for name in observed
                      if any(keyword in name for keyword in keywords)), None)
        bucket = observed.get(match, {'periods': [], 'amendments': 0})
        suggestions.append(ResumeSuggestion(
            tax=tax,
            working_paper=paper,
            return_type=(returns or {}).get(return_code, '') if return_code else '',
            present=match is not None,
            amendments=bucket['amendments'],
            gaps=_gaps(bucket['periods']),
        ))
    return tuple(suggestions)
