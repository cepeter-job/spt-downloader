# Pilot combined write RPC ? KKP

<a id="batasan"></a>
## Constraints

Separate PR after #461; initially write was an opt-in pilot.
After live generate 61/61 and delete 35/35 were verified,
combined write became the default. The exact value
`SPT_KKP_COMBINED_WRITE_RPC=0` selects legacy rollback;
`1` or no flag selects combined. Other values use the default.
The override applies only to the worker, not to bootstrap, operator
approval, or additional endpoint authorization. The read default
from #461 remains independent.
Live acceptance evidence: PR #466 comments 7772863034 and 7774357093.
No additional live writes were performed for the default promotion.

<a id="kontrak"></a>
## Contract

- The allowlist remains context, create, delete; read POSTs still
  follow the separate read mode.
- One RPC with the original handle, parent route, child URL,
  component binding, and child document identity. Check again
  immediately before fetch. At most one fetch per call.
- Use the shared transport, child window primitives, original
  request body/header, and the same timers and response handling.
- Tokens do not leave the browser. No automatic fallback,
  write retry, consent change, or reduction of read inventory.
- A binding refusal with pre-dispatch evidence may return the
  previous create/delete marker; a lost RPC or a post-dispatch
  change does not prove the write did not happen.
- Context updates must not be repeated after an ambiguous result;
  the existing flow must check case/context/inventory before
  create. Create/delete markers are not context markers.
- Stop is still checked before/after the synchronous RPC; it does
  not guarantee cancellation of a write that has already entered
  the RPC.
- Ambiguous write results still require Coretax inspection and
  fresh consent. Exact, acknowledged reconciliation remains
  mandatory before declaring a row successful.

## Acceptance

Synthetic browser tests: request parity for context/create/delete,
HTTP refusal/error/malformed, token, binding refusal before and
after dispatch, lost RPC, Stop, timeout applied/not applied,
context not visible, wrong deletion, decline, multi-row success,
and stopping before the next row when the result is uncertain.
Default/rollback are tested separately. Full CI and review are required.
Live acceptance must be authorized separately: fresh preview,
small deliberately intended create/delete batches, exact artifact,
check combined_write, write count, outcome and inventory;
do not perform additional writes merely for benchmarking.

