# Induk independent capabilities — #385

## Live baseline (main 12e2d84, 8 December 2026)

Three native JSON records completed, 25/31 mapping reports complete (14/31 before #419).
All three Induk reports remained v3, 18/27 slots bound. Full provider tuple matched.
Two records had a later capture-owned provider receipt and passive CIT_TAX_RATE
packets; one had neither. Existing logs did not identify which earlier dropdown
predicate failed. Later receipt presence is not evidence of availability at the
Induk observation point. Do not guess the live DOM shape.

## Scope

Introduce v8 only after the existing v3 ownership checks, exact reviewed loaded
provider hashes, environment and component lifetime. The original C2/C3/E16
fixed-point checks already own their numeric selectors and amount inputs; they
do not consume the D11 catalogue. D7/D9 and F18 checks retain their own exact
structure and original operand predicates, but are no longer nested under the
D11 gate or each other. A final lifetime check is mandatory. D11 continues to
require its original strict dropdown ownership and capture-owned provider receipt,
then exact passive catalogue and original-code binding. No new endpoint requests,
DOM values, tax rate inference, pin relaxation or legacy descriptor rewrite.

v8 uses a canonical prefix and ordered optional control groups, validates them
in the adapter and consumer, and keeps v1–v7 replay semantics unchanged.
The v3 prefix already contains UnderpaymentIncomeDueAmended; it must not imply
the optional amendment capability. Missing optional control groups do not
invalidate other positively proven groups. Original arithmetic and custody
contracts remain unchanged.

The diagnostic event corporate.induk_control_gate emits finite structural gate
names only (no identifiers, values, DOM attributes, URLs or hashes). It separates
wrapper count/owner/name/visibility, child dropdown count/owner and receipt/lifetime
from the independent amount groups. The exact failed live D11 predicate must be
verified in the next main run; no speculative selector relaxation.

## Evidence policy

Induk reviewed_slot_mapping_complete is a separate, conservative worksheet
disposition flag: all 27 reviewed slots bound, no unmapped fields, exactly one
classified retained-evidence table and zero other unmapped tables/rows. Historical
COMPLETE/PARTIAL, raw row counts, source completeness, and #382 remain unchanged.
No claim that all raw leaves are display redundant. L11-B DER and its evidence
policy are intentionally outside the Induk-only scope.

## Acceptance

Hosted CI, synthetic capability combinations and malformed proof refusals,
legacy parity, exact provider/operand gates, and three main live profiles.
Verify D11 diagnostic outcome, optional absent rate, active L4/L7, fiscal and
amendment dispositions, workbook parity and unchanged source custody. No local
product execution. #385 remains open until live evidence is reconciled.
