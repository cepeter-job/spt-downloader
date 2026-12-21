# L11-B header/question mapping ? issue #385

## Source review

Independently rechecked full decoded CIT, MAIN and VENDOR SHA-256 against
the current accepted live provider tuple documented in the L10-C
2026-12-07 control mapping report. No browser/product execution, new
business requests, or credentials. L11-B was inspected separately in the
same CIT bytes.

Decoded CIT character positions:
- 288759: constructor declares IsDocumentListForm, TaxPeriodYear and CollectorTin.
- 291306: disabled header setter takes original parent mainFormData.PeriodYear
  and mainFormData.TIN; parent passes baseFormData at 2638457?2639250.
- 294443: child hydration sets IsDocumentListForm to string 1 or 0 from the
  original boolean; getter at 298113 defaults to string 0.
- 298606?303015: component template specifies Tahun Pajak/Bagian Tahun Pajak,
  NPWP, private foreign debt question and literal radio options Tidak=0,
  Ya=1. Both radios follow the cost grid in Part III.
- 299995 and 310156: exact conditional instruction and visibility binding.
- 2667886: original L11BFormData assigned as child input. The same previously
  verified vendor writeValue excerpt applies to its string values.

## Version and worksheet boundary

Only the exact independently reviewed provider tuple with all pre-existing
positive loaded-provider, lifetime, submitted lifecycle, manual/hydrated
and conditional grid checks offers corporate-l11b-hydrated-controls-v3.
Other pinned versions and existing hydrated-v2 checkpoints keep the old
descriptor and output. Require original numeric four-digit year, safe
literal nonblank TIN and actual JSON boolean (no numeric/string coercion).
Independently bind the two outer payload operands and one child operand
to their explicit field destinations. Original raw table and all previous
ledger entries remain unchanged. Do not widen null, manual, row, average,
EBITDA or DER constraints.

Generate two header rows above Part I, a question after the cost table,
and the exact instruction only for Ya. Adjust captured footer coordinates
and DER row before generating existing formulas; retain source amounts,
display precision and derivation formulas. Do not infer a completed L11-C
from the question. Visible non-exact DER remains partial; raw evidence
still contributes to unresolved audit counts, even if all three controls
map. Do not promise 31/31. Hosted CI, review and exact-build live workbook
acceptance remain required.
