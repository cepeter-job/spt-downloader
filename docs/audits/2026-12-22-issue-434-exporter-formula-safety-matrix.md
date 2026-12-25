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
| PPh Unifikasi full template (`Daftar I`, `Daftar II`, `Lampiran I`) | `coretax_masa_templates._unifikasi_appendix` through the shared primitive | `test_unifikasi_full_template_appendices_keep_payload_literal`: baseline and payload full workbooks exported per form/payload; both blocks of `Daftar I` and `Daftar II` and the single `Lampiran I` block are checked at exact header/body coordinates. Every intended text slot is literal `s` with no hyperlink, actual numeric money/rate slots retain numeric values and types, mapping reports are complete with no unmapped rows, the sheet has no raw-evidence fallback, and the full link inventory matches the benign baseline. `Induk` writes only matched labels and validated numeric slots; existing template tests cover those layouts. |
| PPh21 template (`coretax_pph21`) | above primitive | `test_pph21_template_keeps_payload_literal_after_save` |
| Corporate control rows (`coretax_badan_template._write_control_row`, `_literal_control`) | primitive plus length/control-character rejection | `test_corporate_control_row_keeps_payload_literal`, `test_corporate_control_rejects_control_characters_and_non_text`. This is the standalone control-row writer only, not full Corporate template acceptance; full-form coverage stays with the Corporate template tests. |
| MPN workbook (`coretax_mpn_export`) | reuses `put`; physical proof re-reads every row | existing `tests/test_mpn_publication.py::test_mpn_round_trip_keeps_negative_amount_identifiers_and_literal_reference` |
| Faktur XLSX (`spt_desktop/faktur_excel._append_row`) | `data_type='s'`; post-save verifier rejects any non `s/n/d` cell | `test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes` (also re-reads the source CSVs after the write); refusal case: `test_faktur_workbook_refuses_a_payload_it_cannot_read_back_unchanged` |
| Desktop publication copies (`spt_desktop/output.py` `publish_workbooks`, `_replace_selected`, `publish_faktur`) | Existing verified export bytes are copied or replaced through the publication transaction; workbook literals are not rewritten | `test_desktop_new_and_replaced_publication_keep_payload_literal`: payload-bearing first publication and successful replacement/resume publication, reopened `resume.xlsx` and Badan workbook after each publication, and exact link inventory for both workbook and resume compared against the benign baseline. `test_faktur_publication_keeps_payload_literal_and_raw_audit_csv_bytes`: partial and complete publication, reopened Faktur workbook, exact CSV bytes preserved. |
| Raw Faktur CSVs | Copied byte-for-byte, never rewritten, including formula-prefixed source text | `test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes`, `test_faktur_publication_keeps_payload_literal_and_raw_audit_csv_bytes`, existing `tests/test_faktur_worker.py`. Complete publication publishes only the audit CSV and workbook while the private raw CSV remains byte-identical. |
| Faktur audit CSV (`Audit_Faktur.csv`) | Fixed header and fixed status/filename values written with `csv.writer`; publication copies exact bytes | `test_faktur_audit_csv_uses_fixed_safe_values_and_bom` (exact `(1..24, 24)` progress sequence, 24 empty months, UTF-8 BOM, header, row shape, digest) and exact-byte checks in `test_faktur_publication_keeps_payload_literal_and_raw_audit_csv_bytes`. |

## Diagnostic sinks

| Sink | Guard | Coverage |
| --- | --- | --- |
| `spt_desktop.diagnostics` JSONL (CLI, desktop, worker) | flat allowlist `_safe_fields`; no free text or object serialization | `test_diagnostics_drops_nested_and_container_values_without_stringifying`: four container/object values are dropped per allowlisted field, every `record()` returns True, the JSONL is parsed, the field is absent, sequence numbers are contiguous, and a positive control (`operation.finished`, `status=COMPLETE`, `exit_code=0`) survives verbatim. Existing `tests/test_diagnostics.py` covers top-level sensitive keys, exceptions and malicious objects. |
| Crash/recovery events across CLI, worker and GUI (`operation.failed`, `publish.rollback`, `jobs.seal_failed`, `runtime.resource_access`, `gui.callback_failed`, `settings.failed`) | `_error_summary` extracts only closed exception type and allowlisted frames/errno/winerror; `_safe_fields` allowlist drops nested fields | `test_diagnostics_exception_nested_values_stay_private_across_roles_and_events`: exception args, `__dict__`, notes, cause and nested caller fields contain synthetic secrets; persisted JSONL contains none, and only safe error summary keys plus fixed positive-control fields survive. |
| Optional DOM RPC/host-CPU probe and run-boundary events | Probe schema allowlist plus immutable worker-owned opt-in flags | `test_probe_and_boundary_diagnostics_drop_nested_sensitive_fields`: nested sensitive payloads and exception objects are dropped from probe and timing records; valid bounded metrics survive; session/terminal events keep the exact worker flags. |

## Outstanding #434 coverage

The previously listed gaps (desktop publication copies and replaced/resumed
output, raw and audit Faktur CSV policy, full Unifikasi template appendices,
and CLI/desktop/worker crash/recovery/probe diagnostics with nested exception
objects) are now covered by the synthetic cases above. This closes the scoped
verification gap in issue #567 section B; it does not claim a live
vulnerability or leak was observed.

## Findings

No leak or formula rewrite was found in this slice. The diagnostics allowlist
already drops nested containers because it only accepts exact scalar types per
allowlisted field, and `_error_summary` never inspects exception args, notes,
attributes or chains. The Faktur workbook verifier fails closed when a payload
cannot be read back unchanged, so no formula or changed value is published.
These synthetic saved/reopened artifacts and JSONL logs do not certify packaged
live acceptance or third-party Excel/CSV viewer behavior.
