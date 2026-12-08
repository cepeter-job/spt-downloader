# Induk D11 catalogue presence — #385

## Live confirmation and source review

Merged main a7c02f3, run 48029353870: Amendment and large Normal both
COMPLETE/native JSON and v9. D11 rate_admitted on both, but 26/27
reviewed slots in each. Amendment's other eight slots are fixed.
Original tables unchanged; all 13 large sheets and all nine non-Induk
Amendment sheets identical to baseline.

Rechecked original retained passive singleton packets read-only: two
Amendment packets and one large Normal packet, each byte hash verified
against its manifest, identical full snapshot. All four unique codes
TX01–TX04 are present; every row omits ValidFrom and explicitly includes
ValidTo null. ParameterData is string; no DisplayIndex branch. Earlier
D11 report mistakenly described ValidFrom as explicit null. No original
packets, descriptions, private values or identifiers copied into the repo.

Decoded CIT provider full SHA-256 again verified:
cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239.
At 2807590–2807905 createTaxRatType consumes the singleton options,
sorts by code digit and prefixes CodeDescription. At 2950870–2951270
the original TaxRate control and options are bound. This reviewed
consumer does not consult ValidFrom or ValidTo. The shared catalogue
validator already records missing separately from null and uses
explicit open-ended ValidTo for each unique code; do not change it.

## Minimal contract extension

Only v9 can admit the exact four-code, uniformly absent ValidFrom,
explicit-null ValidTo snapshot. The existing all-explicit-null profile
is unchanged, including its field/ledger layout for v4–v9. Mixed,
dated, empty, coercive or incomplete new profiles remain unresolved.
The passive singleton transport, positive provider tuple, attempt,
clock, lifetime, full snapshot hash, original selected code, unique
option, safe literal description and all existing independent contract
checks remain mandatory. No catalogue fetch, cache read, rate arithmetic
or inferred code/description.

For the new profile only, record valid_from_presence=missing in the
D11 receipt, with selected option ValidFrom type missing and ValidTo
type null, each bound to its original path, sequence and destination.
Full snapshot digest and all retained original bytes are unchanged.
Independent field/ledger expectations and consumer verify these extra
receipts; prior explicit-null and legacy descriptors retain their
previous interpretation. No changes to observer, shared catalogue
selection, workbook renderer or unrelated controls. Small Normal
without a passive snapshot remains unbound.

Synthetic regressions reproduce the live four-row wire order, fields,
one/two identical packets, all selected codes, legacy refusal, malformed
presence, receipt tampering, snapshot contradiction and Excel rendering.
Hosted CI, peer review and merged-main live acceptance are pending.
Issue #385 remains open; L11-B and DOM are out of scope.
