# Section-less records must not publish as a normal empty form

Status: accepted (option C) — 28 November 2026
Scope: `coretax_exporter.py`, publication gate, tests. No capture, gate or
diagnostics semantics change.

## Evidence

Job `5f7a369a` (27 Nov): the list-restore navigation died after 53 s. That
failure is terminal by design — `tests/test_list_restore_recovery.py::
test_other_restore_failure_is_not_retried` pins "retry one absent response,
never a changed owner or another failure", and PR #371 was closed for violating
it. The record therefore reached the exporter with zero sections.

`record_forms()` returns `[('SPT', [])]` for such a record, so
`_export_form_workbook` wrote a sheet named `SPT` containing nothing. The
operator opens a workbook that looks like a legitimate empty form; only
`resume.xlsx` (`PARTIAL`, section count 0) hints at the loss.

## Decision

1. A section-less record renders a sheet that states the capture produced no
   form (fixed reason `capture_no_sections`) instead of an empty grid, and the
   mapping report carries `complete=False`, `derived_complete=False`,
   `derived_reason=capture_no_sections` so the audit sheet prints the reason.
2. A publication where **every** selected record is section-less is refused by
   `spt_desktop/output.py` before anything is written: there is nothing
   deliverable, so nothing is published. The gate deliberately lives on the
   publication path, not in `validate_export_run` — the export/CLI paths keep
   their audited PARTIAL behaviour (a json-only run still exits 2), and a record
   whose only forms are display-excluded (L10-B/L10-D) is not a failed capture.
   The predicate reads the raw `record['sections']`, never the display-filtered
   list.

## Deliberately unchanged

- Capture, observer and JSON/DOM gate behaviour; a section-less record is still
  a PARTIAL record, never a COMPLETE one.
- The terminal-navigation contract: no retry is added.
- `record_forms`/`record_sheet_titles` naming, so existing sheet titles and the
  physical workbook proof are unaffected for populated records.
- The json-only / not-captured export path: an empty-sections record still
  produces an audited PARTIAL workbook and exit 2.
- Publication consent, staging, custody and rollback in `spt_desktop/output.py`.

## Verification

`tests/test_sectionless_export.py`: the failure sheet + audit reason for a mixed
run, refusal for an all-section-less run (nothing written), and the forms-only
export path. Existing exporter/publication suites stay the authority for
unchanged populated output; hosted CI is the final gate.