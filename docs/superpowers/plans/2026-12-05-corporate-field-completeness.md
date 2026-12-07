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

## Step 2: L10-A table contract (6 December, main b01a4d9)

L6 desktop acceptance passed on 6161999; #413 was closed after #414
introduced bounded streaming run metadata verification. No retention changes
are included in this slice.

- Empty-v1: one exact original page, positively proven zero TotalRecords,
  null/array Data and retained Index; no fabricated header or row.
- Populated/reacquired: nine reviewed cells per occurrence in page order,
  exact original total, count, query and selected source sequence, all typed
  cell evidence, selected descriptions and retained row identifiers, complete
  catalog inventories and primary lifecycle/header/root evidence. Preserve
  legitimate blanks, duplicate rows, per-page Index profiles, existing
  acquisition authorization and the stronger-offer-to-empty downgrade.
- Compute compact versioned page digests independently of the final rows
  and ledger using verified original page operands and already-bound
  catalogs. Keep page-sized working data; persist digests and counts, not
  a second copy of raw provenance. Existing scalar renderers are reused;
  this is an additional output completeness check, not independent DOM
  rendering validation or a new source/pin authority.
- Compare exact output and evidence before native admission. Reject missing
  slots even if the original section gate passes. Preserve json-first
  whole-record fallback and strict json-only PARTIAL with unchanged coverage.
- Source header evidence is required for populated forms independently of
  the omitted worksheet slots; do not change #385 mapping policy.
- New regression tests use synthetic originals; existing deliberately
  projection-isolated raw-grid fixture remains an isolated coverage test.
  Hosted CI/review and exact-build live acceptance remain required.

## Step 3: L3 completeness (7 December, main f13264d)

L10-A populated Normal desktop acceptance passed with all 31 rows,
279 cell operands, 93 reference descriptions, 13 unchanged worksheets
and a valid job seal. Preserve L6, L10-A and #414.

- L3-A: require explicit original IncomeOverseas null/array state,
  exact original count, ten display columns (including generated row
  number), nine source cells per occurrence, reported overseas totals,
  both standalone controls and one footer. Preserve the already reviewed
  absent refund rule and original numeric/date/label rendering.
- L3-B: require every exact observed auxiliary page from the selected
  original response, contiguous offsets, consistent original total,
  eight display columns, retained row ID and any reviewed five metadata
  slots. The zero-count page is positive proof; no row absence shortcut.
  Verify all three footer rows against the separately captured footer
  callback and reviewed foreign-credit formula, not domestic row sums.
- Derive versioned compact expectations from verified original operands
  after existing pure projection source validation. Enumerate required
  rows/evidence independently of the projector result, reuse reviewed
  scalar renderers, hash one canonical item at a time, and retain compact
  body/page, field/footer and four ordered ledger-partition digests. No
  second full L3 ledger. Match page sequence and request against original
  event metadata and observed request inventory; bind direct evidence to
  selected primary/page/footer sequences and optional original Index.
- Preserve existing catalog authority and bare-label behavior, duplicate
  occurrences, source coverage, #385 mapping and #406 DOM-only boundaries.
  A digest is only a completeness comparison to verified originals,
  not authority to acquire data or upgrade old checkpoints.
- Add synthetic mutations, actual mode dispatch, positive zero profiles,
  Normal/Amendment adapter success, projector omission regression and
  466-page/4,654-row extended metadata test. Hosted CI/review and authorized
  pre-merge exact-candidate live acceptance remain independent, including
  comparable timing/memory observations and a valid job seal.

## Remaining-slice acceptance order (maintainer decision, 7 December 2026)

Starting with #416, require green exact-head hosted Windows CI, CodeQL,
packaging and review, then authorized manual live acceptance of the verified
PR merge-candidate artifact before merge. Record head/base/candidate SHA and
tree, run/attempt, artifact ID, archive SHA-256 and build-info. Keep the live
scope and original captures private. Require source and workbook parity,
earlier contract regressions, valid seal and comparable timing observations.

Recheck head/base/candidate and review before merging. Changes to the tested
tree require reassessment and affected retesting. Verify the merged tree
matches the tested tree and final main CI/packaging succeeds. Do not repeat a
full live run routinely when the tree and relevant runtime behavior are
unchanged; retest on changes or incomplete evidence. This is a scoped manual
acceptance policy, not a waiver of automated GitHub-runner-only testing or
review gates. L6/L10-A historical main acceptance is unchanged.

## Consolidated remaining PR (maintainer decision, 7 December 2026)

L3 accepted on PR candidate 8a79901 and merged as 35238bd with identical
source trees. Keep all remaining #382 work on one draft PR, developed as
independently reviewable commits. Do not merge a partial registry or claim
#382 complete solely because selected existing profiles pass. The exact
candidate must have green CI, review and pre-merge live acceptance.

| Commit boundary | Required work |
| --- | --- |
| L4 | Empty, populated and reacquired A/B profiles; original grid counts, separate footer dependencies, catalog evidence and non-taxable body |
| L9 | Recap and every reviewed detail/conditional grid, counts, references and positive empty proof |
| L11-A | All five reviewed tables, entertainment-only profile, recap controls, previous/current and four paged sources |
| Induk | Identity and submitted profile controls; reviewed conditional/N/A proof, distinguish source completeness from unresolved mapping |
| Other admitted forms | L1-D, L2 variants, L7 variants, L8, L10-C, L11-B variants, L11-C; explicit source-derived requirements and mutations |
| Registry | Exact enabled form/profile allowlist; reject unknown, duplicate or missing requirements; preserve L10-B/L10-D non-display policies |
| Resume and final tests | Held-original replay under current policy; no grandfathered unknown DTO; preserve PARTIAL, PDF and custody, test Normal/Amendment and prior contracts |

Do not gate a form until its independently source-derived contract and
regressions are implemented. A digest copied from the projected output is
not proof of completeness. Keep source admission, rendering and #385 mapping
policy distinct. If an admitted shape cannot be independently reviewed,
record it as a blocker rather than invent a required field or default value.
Keep the consolidated PR draft until the full reviewed registry and resume
checks are ready. Recheck main and other sessions before each push; no
local automated product execution or unrelated refactors.

## Subsequent slices

1. L4, L9, L11-A: table-heavy profiles with conditional grids, independent
   totals and field/row-level proof. Preserve order, duplicate rows, footer
   semantics, positive empty proof and existing special exclusions.
2. Induk and remaining admitted forms: define reviewed, profile-specific
   required slots, including conditional values and explicit N/A. Do not
   infer required fields from what happened to be captured.
3. Once the full enabled-form/profile registry is reviewed and fixtures
   cover every supported variant, reject unknown requirements at the global
   gate. Check resume/held custody semantics separately; do not silently
   upgrade historical checkpoints. Preserve existing L10-B/L10-D worksheet
   exclusions, old #373/#375 regression assertions and JSON-only PARTIAL
   publication. Finish with exact-head hosted tests and authorized live
   Normal/Amendment comparisons.

## Implementation status in draft #417

All remaining display contracts, exact registry and held-source resume
checks are implemented; acceptance is pending. The individual validators
remain separately testable, but production requires the exact observed
inventory and all applicable validators. Unknown enabled profiles, including
enabled L1-B, fail closed. Keep non-display L10-B/L10-D custody separate
from display admission and retain unresolved #385 mappings.

Native corporate checkpoints now retain versioned observed bindings tied
to their held manifest hash. Reuse and final aggregation replay the held
packets and compare sections, coverage and provenance under current policy.
Older native checkpoints without this evidence cannot be reused as complete;
preserve originals and require a new output folder. This is not a migration
or an offline reexport change. DOM/other-tax and strict PARTIAL policy stays
separate. Include repeated replay time and memory in acceptance; do not infer
performance from source changes alone.

Keep #417 draft and #382 open through exact-head hosted CI, CodeQL, packaging,
review and authorized Normal/Amendment pre-merge acceptance. No live
acceptance or historical checkpoint compatibility claim is established by
this implementation.
