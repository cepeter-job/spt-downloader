# Induk replacement and F18 submitted controls ? #385

## Source review

Decoded CIT SHA-256 cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239
matches the accepted provider tuple in the preceding reports. Original
setter at 2813807?2814238 patches the prior amount, due amount and
replacement flag. At 2809424 the parent show flag is copied.
At 2818719?2819623 setAmendmentData patches the saved prior amount and
calls the difference routine. At 2830299?2830610 amount subscribers
recalculate F18b. At 2834628 the replacement writer is guarded by
not-submitted; 2855740?2856770 guards submitted F17a recalculation and
sets F18b to current minus prior on Amendment, null otherwise.
Compiled ordinary corporate F section at 2933559?2935500 instantiates
F18a (input 319) and F18b (input 328). The non-Normal condition at
2954244 governs adjacent explanatory content, not the two amount
inputs. Replacement checkbox constants at 2915468?2915581 are unused
in this current ordinary template: do not infer a displayed checkbox
from the raw value or unused label. Require actual structural absence.

Read-only evidence: all three recent records have both original flags
false and original prior/last-submitted payloads null. Amendment 001
has equal original current/prior balances and explicit numeric zero
difference; both Normal records have explicit numeric zero prior
amount and explicit null difference. No private financial values or
identities copied into this repository.

## Contract

V7 extends v6 only on the independently reviewed provider tuple with
existing submitted structure and both exact visible disabled decimal
controls, plus no replacement checkbox/label. Explicit false flags
authorize an omitted blank replacement slot, never a fabricated
unchecked answer. Active/unknown flags remain unresolved. F18a uses
the original signed whole-Rupiah value; Normal restricted to zero.
F18b requires a safe exact current-minus-prior fixed point for Amendment,
explicit null for Normal. V3's already emitted null F18b is retained
once, with unchanged order and ledger. Keep original numeric lexemes,
typed flags and outer model/lifecycle evidence; independent field and
ledger digests. Legacy v1?v6 unchanged. No new requests or editing
actions; no inferred previous-return data. Induk remains PARTIAL until
separate final evidence classification. Hosted tests, peer review and
exact-build live acceptance pending.
