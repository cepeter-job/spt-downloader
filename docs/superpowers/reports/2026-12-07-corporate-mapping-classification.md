# Issue #385 ? final retained-evidence audit classification

The approved template slot contract and source custody are separate. Do
not promote Induk/L11-B to COMPLETE solely because emitted controls have
a slot, or treat all raw source leaves as redundant. Keep the historical
unmapped field/table/row counts and derived reasons. Report exact
retained JSON table/row subset and the remaining pending table/row counts.
A single source table must match a single unresolved table apart from
the complete flag, with exact typed path rows, unique paths and valid
number tokens; otherwise no retained classification.

For Induk's 27 approved slots, report exact identity-only dispositions
after the exporter attempts rendering: rendered, bound_blank, unbound,
ambiguous, rejected. Bound blanks include the versioned hidden replacement
and Normal null balance receipts, not an inferred No/zero. Optional
identity absence remains unbound, not necessarily a defect. D11 without
catalog proof remains unbound; no inferred tax rate. Even 27/27 bound
slots do not prove every portal control or clear the retained raw table.
L11-B formula availability is distinct from exact source DER precision.
Visible Audit text explains these distinctions without taxpayer values.

## Consolidated regression repair

Hosted Windows run 47855531536 for head eb28db7 / merge candidate
2322ac1 failed 38 tests across four shards (12 + 9 + 8 + 9). Portable
and CodeQL succeeded; packaging skipped correctly. 37 L10-C failures
shared the independent source contract's projection-kind argument being
shadowed by the reference-kind loop. Use a distinct projection_kind
argument, retaining legacy v1 and new v2 kind facts exactly. The remaining
amendment type mutation targeted an already-string outer model operand;
target the actual original boolean ReplacementPrevious instead. No
test skip, CI weakening, or removal of independent validation.

Added 15 audit cases (five slot and ten exact custody subset cases), plus
expanded existing audit and DER assertions. AST/Ruff/diff checked;
hosted CI is the execution authority. No local product execution.
Complete acceptance requires exact-head green hosted CI, review, and
paired Normal/Amendment plus large native live export verification.
