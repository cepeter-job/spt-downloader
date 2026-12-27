"""Headless bulk helpers for the Audit Program position editor.

CSV import validation and position-code suggestions stay Tk-free so they are
unit-testable headless; the window only renders their results. Row validation
reuses the shared draft validators from ``audit_program`` — an imported row
must pass exactly the same checks as a manually edited row.
"""

from dataclasses import dataclass
import csv
import io
import re

from .audit_program import (
    AuditDraftError, AuditPosition, duplicate_position_key, validate_position,
)
from .audit_program_api import WORKING_PAPER_SPECS
from .audit_program_catalog import load_bundled_catalog


# Header names as the operator writes them in the CSV; ``PIC`` matches the
# Person-in-Charge column of the description table.
CSV_COLUMNS = ('working_paper', 'return_type', 'position', 'objective',
               'method', 'technique', 'procedure', 'PIC')

_ACCOUNT_PREFIXES = {spec.code: spec.account_prefix for spec in WORKING_PAPER_SPECS}
# The frozen registry emits underscore-separated account prefixes (ICT_CI_CB,
# SDT_SD, VAT_VAT, ...), so the prefix is alphanumeric segments joined by
# single underscores — exactly the shape ``suggest_positions`` generates and
# ``validate_position_code`` in ``audit_program`` enforces per working paper.
_POSITION_CODE = re.compile(
    r'EWS_[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*_TOT([0-9]{2})_ACC([0-9]{2})')
_MAX_CSV_TEXT = 2 * 1024 * 1024
_MAX_SUGGESTIONS = 12


@dataclass(frozen=True)
class CsvRowReport:
    """One dry-run row: the parsed position or the fixed refusal code."""

    line: int
    position: AuditPosition | None
    error: str | None


def parse_positions_csv(text, *, working_papers, catalog=None):
    """Validate CSV text row by row without changing any draft state.

    The first row must be the exact column header. Every data row is checked
    with the shared ``validate_position`` validator against the currently
    selected working papers and the caller's catalog — the editor passes its
    active catalog so a synced catalog's codes are accepted and removed codes
    are refused exactly like a manually edited row; blank lines are skipped.
    Returns one report row per data line in file order.
    """
    if not isinstance(text, str) or len(text) > _MAX_CSV_TEXT:
        raise AuditDraftError('size')
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or [cell.strip().lower() for cell in rows[0]] != [
            name.lower() for name in CSV_COLUMNS]:
        raise AuditDraftError('header')
    report = []
    for number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(CSV_COLUMNS):
            report.append(CsvRowReport(number, None, 'columns'))
            continue
        values = {name: cell.strip() for name, cell in zip(CSV_COLUMNS, row, strict=True)}
        position = AuditPosition(
            working_paper=values['working_paper'],
            return_type=values['return_type'],
            position=values['position'],
            objective=values['objective'],
            method=values['method'],
            technique=values['technique'],
            procedure=values['procedure'],
            assignee=values['PIC'],
        )
        try:
            validate_position(position, working_papers, catalog)
        except AuditDraftError as error:
            report.append(CsvRowReport(number, None, str(error)))
            continue
        report.append(CsvRowReport(number, position, None))
    return tuple(report)


def mark_duplicate_csv_rows(report, existing, *, catalog=None):
    """Mark dry-run rows whose canonical key already exists or repeats.

    Uses the one shared ``duplicate_position_key`` identity from
    ``audit_program``: a CSV row that repeats a row already in the table, or a
    previous row of the same import, keeps its line in the report but is
    refused with the fixed ``duplicate`` code instead of being applied or
    silently dropped. The first occurrence stays valid; only later repeats are
    marked, in file order.
    """
    seen = {duplicate_position_key(item, catalog) for item in existing}
    marked = []
    for entry in report:
        if entry.error is not None or entry.position is None:
            marked.append(entry)
            continue
        key = duplicate_position_key(entry.position, catalog)
        if key in seen:
            marked.append(CsvRowReport(entry.line, entry.position, 'duplicate'))
            continue
        seen.add(key)
        marked.append(entry)
    return tuple(marked)


def suggest_positions(working_paper, existing, *, catalog=None,
                      limit=_MAX_SUGGESTIONS):
    """Return free ``EWS_<prefix>_TOTnn_ACCnn`` codes for one working paper.

    Candidates follow the reviewed position-code pattern with the working
    paper's account prefix from the frozen spec registry; the ``TOT`` and
    ``ACC`` indices stay equal because no captured evidence separates them.
    Codes already used by an existing row of the same working paper are
    skipped, so the first suggestion is always the next free number.
    """
    entries = load_bundled_catalog() if catalog is None else catalog
    papers = entries.get('working_papers') if isinstance(entries, dict) else None
    code = next((code for code, caption in (papers or {}).items()
                 if caption == working_paper), None)
    prefix = _ACCOUNT_PREFIXES.get(code)
    if prefix is None:
        return ()
    used = {item.position for item in existing if item.working_paper == working_paper}
    suggestions = []
    for number in range(1, 100):
        candidate = f'EWS_{prefix}_TOT{number:02d}_ACC{number:02d}'
        if _POSITION_CODE.fullmatch(candidate) is None or candidate in used:
            continue
        suggestions.append(candidate)
        if len(suggestions) >= max(1, int(limit)):
            break
    return tuple(suggestions)
