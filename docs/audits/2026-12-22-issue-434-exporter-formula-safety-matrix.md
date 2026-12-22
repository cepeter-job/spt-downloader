# Issue #434 coverage matrix: exporter formula safety and diagnostic privacy

Synthetic fixtures only; no taxpayer data. Every row is exercised by
`tests/test_exporter_formula_safety_matrix.py` unless another test is named.
Payloads per row: `=1+1`, `=HYPERLINK(...)`, `+1+1`, `-1+1`, `@SUM(A1)`,
leading tab/CR/LF/space, and `=cmd|' /c calc'!A0`.

## Workbook sinks

| Sink | Guard | Coverage |
| --- | --- | --- |
| `coretax_exporter.put` (administration, detail, resume) | `coretax_exporter.py` `put`: string `data_type='s'`, number format `@` | `test_generic_administration_and_detail_export_keep_payload_literal`, `test_resume_layout_keeps_payload_literal`; existing `tests/test_exporter.py`, `tests/test_export_safety.py` |
| `coretax_template_cells._write` (shared Masa/PPh21/Unifikasi/Badan primitive) | `coretax_template_cells.py` `_write`: string `data_type='s'` | `test_template_cell_writer_keeps_payload_literal_after_save` |
| PPN template (`coretax_masa_templates`) | above primitive | `test_masa_ppn_template_keeps_payload_literal_after_save`; existing `tests/test_ppn_numeric_layout.py` |
| PPh21 template (`coretax_pph21`) | above primitive | `test_pph21_template_keeps_payload_literal_after_save` |
| Corporate control rows (`coretax_badan_template._write_control_row`, `_literal_control`) | primitive plus length/control-character rejection | `test_corporate_control_row_keeps_payload_literal`, `test_corporate_control_rejects_control_characters_and_non_text` |
| MPN workbook (`coretax_mpn_export`) | reuses `put`; physical proof re-reads every row | existing `tests/test_mpn_publication.py::test_mpn_round_trip_keeps_negative_amount_identifiers_and_literal_reference` |
| Faktur XLSX (`spt_desktop/faktur_excel._append_row`) | `data_type='s'`; post-save verifier rejects any non `s/n/d` cell | `test_faktur_workbook_keeps_csv_payload_literal_and_raw_csv_bytes`; a value the verifier cannot read back unchanged is refused: `test_faktur_workbook_refuses_a_payload_it_cannot_read_back_unchanged` |
| Raw Faktur CSVs | copied byte-for-byte, never rewritten | asserted in the Faktur test above and existing `tests/test_faktur_worker.py` |

Trusted template formulas, numeric values and original captured text are
unchanged: every test compares the reopened cell value to the source payload
and checks `data_type == 's'` with no hyperlink. A lone CR may be normalized to
LF by the XML round trip; the text stays literal.

## Diagnostic sinks

| Sink | Guard | Coverage |
| --- | --- | --- |
| `spt_desktop.diagnostics` JSONL (CLI, desktop, worker) | flat allowlist `_safe_fields`; no free text or object serialization | `test_diagnostics_drops_nested_and_container_values_without_stringifying` (nested dict, list of dicts, tuple, list, object whose `__str__` raises); existing `tests/test_diagnostics.py` covers top-level sensitive keys, exceptions and malicious objects |

## Findings

No leak found in this slice. The diagnostics allowlist already drops nested
containers because it only accepts exact scalar types per allowlisted field.
The Faktur workbook verifier fails closed when a payload cannot be read back
unchanged, so no formula or changed value is published.
