# Issue #382 ? incremental Corporate field completeness

Baseline: main `d2f067b` (#405). Source completeness is independent of
worksheet mapping (#385), DOM acceptance (#406), and catalog acquisition.

## Why an incremental contract

The existing final section gate in `coretax_browser._corporate_contract_complete`
accepts a ledger entry or nonempty reviewed content. Individual source
projectors are stronger, but this seam cannot distinguish a full form from
one that lost a required field after projection. Do not reinterpret the
previous successful live exports as known incomplete.

## Step 1: L6 pilot

L6 is a reviewed scalar-only profile with seven amounts and three retained
boolean edit flags. Reuse the exact existing `L6_FIELDS`, `L6_EDIT_FLAGS`,
source root, kind and projector. Validate one enabled section/report, all
typed original-ledger entries in their existing order, actual verified
primary sequence selected independently by the adapter, container, exact
destinations and exact rendered fields. Reject malformed projection containers
before either existing projection gate consumes them.
A missing required output or proof refuses native admission. The existing
approved null/absent compensation value renders zero; missing output still
refuses. No new source read or change to pin, capture or worksheet mapping.

Test actual synthetic adapter output, mutations, null/absent and disabled
profiles, plus json-first whole-record fallback and strict json-only PARTIAL.
Run all hosted CI and independent review; exact-build authorized live
acceptance remains separate. Keep #382 open after this pilot.

## Subsequent slices

1. L10-A: prove zero-row versus populated contracts separately; require
   independent original totals, contiguous coverage, required column slots
   and header evidence for the applicable reviewed profile. Active and
   passive catalog proof is unchanged.
2. L3, L4, L9, L11-A: table-heavy profiles with conditional grids, independent
   totals and field/row-level proof. Preserve order, duplicate rows, footer
   semantics, positive empty proof and existing special exclusions.
3. Induk and remaining admitted forms: define reviewed, profile-specific
   required slots, including conditional values and explicit N/A. Do not
   infer required fields from what happened to be captured.
4. Once the full enabled-form/profile registry is reviewed and fixtures
   cover every supported variant, reject unknown requirements at the global
   gate. Check resume/held custody semantics separately; do not silently
   upgrade historical checkpoints. Preserve existing L10-B/L10-D worksheet
   exclusions, old #373/#375 regression assertions and JSON-only PARTIAL
   publication. Finish with exact-head hosted tests and authorized live
   Normal/Amendment comparisons.

This is a staged migration: unknown L6 proof kinds refuse in the first
slice; unknown contracts for other forms have not yet been globally gated.
