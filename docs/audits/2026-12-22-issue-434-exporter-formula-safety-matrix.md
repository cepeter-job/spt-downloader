# Issue #434 coverage matrix: exporter formula safety and diagnostic privacy

Synthetic fixtures only; no taxpayer data. Unless another test is named, a row
is covered by `tests/test_exporter_formula_safety_matrix.py`. Positive payload
cases use `=1+1`, `=HYPERLINK(...)`, `+1+1`, `-1+1`, `@SUM(A1)`, leading
tab/CR/LF/space and `=cmd|' /c calc'!A0`.

The scope of each case is narrow:

- **Payload cases** save a workbook (or the route's own outputs), reopen it and
  assert the untrusted cell is literal text: `data_type == 's'`, no hyperlink,
  value equal to the source payload (a lone CR may be normalized to LF by the
  XML round trip).
- **Link-inventory cases** also reopen with `keep_links=True` and compare
  `(sheet, coordinate, target, location)` plus the external-link relationship
  identities exactly against the same route exported with a benign payload.
  External workbook links must be empty on both sides.
- **Negative controls** assert refusal, not acceptance: `test_faktur_workbook_refuses...`
  expects `FakturIncomplete`, `test_corporate_control_rejects_control_characters_and_non_text`
  expects rejected input, and `test_link_inventory_helper_rejects_...` checks the
  test helper itself rejects moved, duplicated, transformed, unrelated,
  other-sheet and external-link variants.
- **Numeric and trusted-formula preservation** is not re-asserted by the new
  text-cell cases. It stays covered by existing tests:
  `tests/test_export_safety.py::test_supported_excel_numbers_round_trip_unchanged`
  (numeric round trip), `tests/test_ppn_numeric_layout.py`
  (`test_only_monetary_appendix_columns_become_numeric`,
  `test_induk_amount_numeric_but_period_and_status_keep_text`),
  `tests/test_pph21_template.py::test_induk_header_fields_and_amounts_fill_only_their_reference_slots`
  (numeric amounts), and `tests/test_corporate_dom_attachment_headers.py::test_dom_l11b_header_insertion_preserves_derived_formula_and_unrelated_control`
  (trusted DER template formula preserved).

## Workbook sinks

| Sink | Guard | Coverage |
| --- | --- | --- |
| `coretax_exporter.put` (administration, detail, resume) | `coretax_exporter.py` `put`: string `data_type='s'`, number format `@` | `test_generic_administration_and_detail_export_keep_payload_literal`, `test_resume_layout_keeps_payload_literal`; existing `tests/test_exporter.py`, `tests/test_export_safety.py` |
| `coretax_template_cells._write` (shared Masa/PPh21/Unifikasi/Badan primitive) | `coretax_template_cells.py` `_write`: string `data_type='s'` | `test_template_cell_writer_keeps_payload_literal_after_save` |
| PPN template (`coretax_masa_templates`) | above primitive | `test_masa_ppn_template_keeps_payload_literal_after_save`; existing `tests/test_ppn_numeric_layout.py` |
| PPh21 template (`coretax_pph21`) | above primitive | `test_pph21_template_keeps_payload_literal_after_save` |
| Corporate control rows (`coretax_badan_template._write_control_row`, `_literal_control`) | primitive plus length/control-character rejection | `test_corporate_control_row_keeps_payload_literal`, `test_corporate_control_rejects_control_characters_and_non_text`. This is the standalone control-row writer only, not full Corporate template acceptance; full-form coverage stays with the Corporate template tests. |
| MPN workbook (`coretax_mpn_export`) | reuses `put`; physical proof re-reads every row | existing `tests/test_mpn_publication.py::test_mpn_round_trip_keeps_negative_amount_identifiers_and_literal_reference` |
| Faktur XLSX (`spt_desktop/faktur_excel._append_row`) | `data_type='s'`; post-save verifier rejects any non `s/n/d` cell | `test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes` (also re-reads the source CSVs after the write); refusal case: `test_faktur_workbook_refuses_a_payload_it_cannot_read_back_unchanged` |
| Raw Faktur CSVs | copied byte-for-byte, never rewritten | asserted in the Faktur test above and existing `tests/test_faktur_worker.py` |

## Diagnostic sinks

| Sink | Guard | Coverage |
| --- | --- | --- |
| `spt_desktop.diagnostics` JSONL (CLI, desktop, worker) | flat allowlist `_safe_fields`; no free text or object serialization | `test_diagnostics_drops_nested_and_container_values_without_stringifying`: four container/object values are dropped per allowlisted field, every `record()` returns True, the JSONL is parsed, the field is absent, sequence numbers are contiguous, and a positive control (`operation.finished`, `status=COMPLETE`, `exit_code=0`) survives verbatim. Existing `tests/test_diagnostics.py` covers top-level sensitive keys, exceptions and malicious objects. |

## Outstanding #434 coverage (not delivered by this PR)

The issue also asks for publication copies, and full Unifikasi and diagnostic
route coverage. Not yet covered here:

- Desktop publication copies (`spt_desktop/output.py` `publish_workbooks`,
  `publish_faktur`) and replaced/resumed output.
- Faktur audit CSV (`Audit_Faktur.csv`) and the raw portal CSV publication path.
- Unifikasi template forms beyond the shared primitive.
- CLI, desktop and worker diagnostic sinks (crash/recovery, optional
  debug/probe paths), and nested sensitive keys inside exception objects.

## Findings

No leak found in this slice. The diagnostics allowlist already drops nested
containers because it only accepts exact scalar types per allowlisted field.
The Faktur workbook verifier fails closed when a payload cannot be read back
unchanged, so no formula or changed value is published.
