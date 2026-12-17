# Development instructions

Before merging a PR, review the preceding PR merged by another session and its
interaction with the current change. Understand the affected functions and
repository contracts, and verify the latest `main` baseline before merging.
Update this file when a significant change alters behavior, architecture, output
contracts or verification requirements.

This repository is the development home for the read-only Coretax SPT downloader
and the explicitly confirmed Coretax KKP Generator. Keep changes small,
explicit and covered by behavior tests.

Panduan kontributor bahasa Indonesia: mulai dari [docs/README.md](docs/README.md), lalu baca [setup dan pengujian](docs/pengembangan.md), [kontrak arsitektur](docs/arsitektur.md), dan [CI/rilis](docs/ci-dan-rilis.md). CLI dan desktop dikembangkan bersama pada `main` melalui PR.

Navigasi kontrak pada berkas ini: [perubahan/merge](#change-and-merge-discipline),
[data/akses](#data-and-access-safety), [native JSON](#native-json-boundaries),
[output](#output-contract), [diagnostik](#issue-143-diagnostics-boundary),
[verifikasi](#verification), [CLI live](#cli-first-live-testing-scraping-and-export-development), dan [desktop](#desktop-boundaries). Untuk pemilik
fungsi dan tes, gunakan [peta kode](docs/peta-kode.md). Pin/resource worker
mengikuti `spt_desktop.runtime`, bukan hitungan pada laporan historis.

## Windows CI timing

- Full PR/main-push validation uses eight isolated Windows shards and restored caches. Manual dispatch defaults to eight and retains serial, two, four and six as explicit alternatives; four is the rollback benchmark. Docs-only and scheduled audit-only routing remain unchanged. Six/eight use the reviewed local median timing seed; two/four retain their fixed routing. Every selected mode requires complete Windows inventory/coverage/package gates. Per-node timing is diagnostic synthetic metadata, not evidence of a pass. Refresh timing weights only with complete reviewed measurements.

## Change and merge discipline

- Tool configuration has one owner per policy: pytest/mypy settings
  use `pyproject.toml`, lint uses `ruff.toml`, and coverage uses `.coveragerc`.
  Keep CI's explicit `--rcfile=.coveragerc`, required `RUNNER_TEMP` data path,
  branch settings and existing thresholds/omissions. Do not recreate an
  incomplete alternate coverage policy in TOML.
- Distribution is the verified Windows EXE with commit/run/attempt build-info;
  `pyproject.toml` owns tool configuration only, with no Python package or
  semantic-version release promise. Keep the locked setuptools dependency used
  by the existing build toolchain and preserve build-info/SBOM identities.
- F401 applies repository-wide. Preserve fixture registration and compatibility
  names with explicit same-name re-exports; do not bulk-remove imports based on
  lint alone. The adopted Bugbear subset is B006/B012/B016/B018/B020; remaining
  findings require contract-specific triage before enabling additional rules.
- The source of user-visible UI copy is `resources/ui/id-ID.xml`. Developer source
  runs load this catalog; Windows packaging compiles it into
  `spt_desktop/_ui_copy_generated.py` (ignored build output). Frozen EXEs must
  never read editable external XML; preserve approved text IDs, placeholders,
  locked labels and the `copy_text()` contract. No user text editor or runtime
  override is supported. Keep schema validation and UI-copy tests in the gates.
  The catalog also owns Tk presentation copy in app.py, ui_views.py, and
  spt_gui.py, including Settings, cleanup confirmations and update notices.
  Source-domain parsing labels, persisted enums, and worker event messages
  remain separate from editable copy as protocol/diagnostic data. All reviewed
  worker and local controller presentation messages are classified at producer
  boundaries into fixed allowlisted codes in event_messages.py; typed counters
  and setup version are bounded. GUI resolves only catalog keys, never arbitrary
  worker text for newly coded events. Legacy uncoded events remain compatible.
  Unknown producer messages use a generic catalog key; unknown wire codes are
  refused. Worker and CLI retain fixed fallback prose; editable text never
  controls status, progress, consent, or capture. Non-count UI templates use reviewed
  DISPLAY_PARAMETERS and format_text(); packaging rejects missing literal IDs.
- The frozen GUI `--self-test` is a release gate: always use explicit `require(condition, fixed_description)` checks within `spt_gui.self_test`, never Python `assert` (which disappears under `-O` / `PYTHONOPTIMIZE`). A failure must exit nonzero and disclose only its fixed synthetic check label; keep the self-test offline and free of account/browser access. The existing `build_desktop.py` EXE invocation and report validation remain mandatory.
- Understand the existing functions and repository contracts before changing behavior.
- Generated Corporate attachment header rows for the reviewed year/period and
  taxpayer identity controls remain present with literal text values, but are
  hidden in both native and DOM exports. Do not hide the business questions,
  table headings or change the bundled reference workbook to achieve this.
- Before merging a PR, review preceding PRs merged by other sessions and the latest `main`. Read their changed functions, tests and contracts, preserve their changes, and verify interactions with the candidate being merged.
- Update this `AGENTS.md` when making significant behavior or architecture changes, recording the actual supported boundaries rather than inferring new permissions.


## CLI-first live testing (scraping and export development)

For live investigation of shared capture/export behavior (DOM pagination, native
JSON/DOM fallback, mapping, checkpoints and Excel/PDF output), prefer a
**source-run CLI smoke test** from the exact checked-out change before waiting
for a rebuilt Windows EXE. This shortens iteration but is **additional
pre-acceptance evidence**, never a substitute for the project's required
GitHub-hosted CI checks, peer review, frozen-EXE build/self-test or final
Windows application acceptance. Follow
[Windows CLI usage](README.md#memakai-cli-di-windows) and the
[private manual acceptance checklist](docs/penerimaan-manual.md).

1. On an authorized Windows machine, identify the tested source commit with
   `git rev-parse HEAD`. Prepare the project's pinned environment with
   `setup.cmd` if needed; the actual CLI entry point is
   `.venv\Scripts\python.exe coretax.py`. Do not treat a test of one commit as
   evidence for another commit.
2. Use only authorized NPWP/year scope, a **dedicated CLI browser profile** and
   a **fresh private output folder outside the repository**. Let the CLI own
   its browser; do not implicitly attach to a running desktop/personal session
   or run concurrent CLI/GUI jobs against a shared profile. Perform any
   CAPTCHA/MFA manually. Never put real NPWP, passwords, cookies, captures,
   workbook contents or private paths in public issues, PRs, commits or logs.
3. Select `--detail-source dom` for a DOM baseline, or
   `--detail-source json-first` to exercise JSON-hybrid with whole-record DOM
   fallback. For a strict JSON-only test of Corporate return details, use
   `--detail-source json-only --spt-badan-only`. Incomplete/unverified JSON
   MUST remain PARTIAL without DOM detail-value fallback. Inventory, UI form
   binding verification, and financial PDF capture remain read-only.
   `--detail-limit N` is a short **first-N inventory** smoke test,
   not a choice of specific SPT IDs/forms; `--inventory-only` checks listing
   only. Limited runs are PARTIAL (CLI exit code 2) when records remain, not
   COMPLETE. Remove limits for a full-scope comparison and verify the output
   independently.
4. Examine the private run checkpoint, `resume.xlsx` Audit, sheet mapping,
   complete/partial counts and privacy-safe diagnostic stage/timing/reason
   categories. For fallback fixes, compare equivalent authorized DOM and
   JSON-first runs in separate output folders; do not infer native JSON success
   merely because JSON-first produced an Excel file. To test rendering only,
   `--from-json` rebuilds Excel offline and does **not** prove live capture.
5. Record the exact source SHA, mode, bounded test scope, terminal status
   (COMPLETE/PARTIAL/blocked), observed fallback category and remaining gaps
   in a privacy-safe PR summary. A partial/failed run must not be described as
   full live acceptance. Do not bypass any existing CI/release checks to save
   build time.

PowerShell example from the repository root (private values stay local):

```powershell
$npwp = Read-Host "Authorized NPWP (16 digits)"
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
& ".\.venv\Scripts\python.exe" ".\coretax.py" `
  --npwp $npwp --year 2025 --detail-source json-first --detail-limit 2 `
  --output "$env:LOCALAPPDATA\SPTDownloader-CLI\json-first-$runId" `
  --profile "$env:LOCALAPPDATA\SPTDownloader-CLI\profile"
```

This CLI path **does not** verify desktop-specific authentication/credential
handling, user SPT selection and consent, worker/controller/Stop behavior, job
cleanup, settings/XML copy, publication to Downloads, update notifications or
frozen-runtime packaging. Exercise these with Windows application tests and
an exact-build EXE during integration/release acceptance. Required PR CI,
Windows build gates and the existing release safety contract remain unchanged.

## Public update notification boundary

Public update announcements are **informational-only** and fetched from the
user-approved exact `https://divine-hill-13fc.punzer4.workers.dev/` Worker
root; no Cloudflare Pages or `/latest.json` route is used. The operator
manually deploys four-field release JSON only after CI/review, verified
source-main release publication and distribution acceptance. No PR build,
unreviewed source commit, OneDrive credentials, private metadata, or
download links supplied by public Worker metadata may be advertised. The
exception is the fixed in-app navigation destination explicitly approved by
the owner: an organization-shared folder in the owner's personal OneDrive
within the organizational tenant, **not** a SharePoint team-site library.
The folder is access-controlled by Microsoft 365 and its URL is visible in
source/distributed binaries; loss of owner account, sharing, or folder location
requires a separately reviewed migration. The GUI says only `update tersedia`,
provides **Update** (opens the fixed organization-permissioned SharePoint
folder in the user's browser) and **Close** (dismisses). No auto-download,
installer, GitHub/Graph client call or Coretax/worker network mutation is
permitted. Updates are checked off Tk's thread with a bounded no-redirect
HTTPS JSON GET, strict source-build identity validation, no source tax data,
and idle-only notifications. Failed checks never block jobs; keep synthetic
offline tests and frozen GUI self-test gates. See
[update notification contract](docs/update-notifications.md).

CLI opt-in `--spt-badan-only` is an exact literal PPh Badan detail
selection, not a filter on submitted-list inventory acquisition. Keep the
original full inventory and persisted hash-bound `selection.json` intact;
only the identified PPh Badan records may receive View/detail capture,
and MPN must not run for this explicitly selected scope. No matching
records must fail closed; a resumed Corporate-only run must explicitly
retain its scope. Ordinary CLI behavior and other taxes remain unchanged.
Source/Excel COMPLETE refers only to the explicitly selected Corporate
scope, never to unrelated SPT or MPN. Preserve exact year, NPWP,
original record identity, DOM-only opt-in, Stop, and PARTIAL contracts.

## Data and access safety

- Commit source, documentation and clearly synthetic tests only. Never commit real taxpayer identifiers/records, captured JSON, Excel/PDF outputs, cookies, credentials, browser profiles or local virtual environments.
- Preserve NPWP, year, return identifiers and source values exactly. Use only authorized browser access; never bypass login, CAPTCHA, MFA or taxpayer permissions.
- Authentication session reuse stays inside the dedicated application-owned persistent browser profile. Do not export/import standalone browser cookies or storage-state credentials, or introduce a parallel replay lifecycle without a separately reviewed security design and synthetic integration evidence. A session discovered while waiting for the sign-in form may be reused in manual account mode only after normal search-page readiness verification; a selected saved account with unproved identity must remain blocked. Stop takes priority before reuse.
- Click only inspected read-only navigation/View controls. KKP creation and
  selected-draft deletion use the explicitly confirmed working-paper API actions
  below. Never guess row actions,
  submit or cancel returns, generate other remote documents, or send emails.
- Stop requests take precedence over running capture. Delayed process notifications must not restart a stopped job. Keep limited or failed runs explicitly PARTIAL.
- Do not fabricate missing tax data, simulate live API output, or create files for tax types absent from the captured scope.
- New live inventories collect only the inspected same-taxpayer SPT Dilaporkan list. Do not scan archived or other status lists, reinterpret old all-status checkpoints as submitted-only evidence, or certify a missing/ambiguous submitted link as an empty inventory.

## Native JSON boundaries

Issue #382 is incremental: the existing source, coverage, audit-dump and
section gates remain necessary. For an enabled Corporate L6, native
publication additionally requires exactly one reviewed L6 section and
projection report, all seven amount slots, all three typed retained edit
flags, matching source paths/destinations and the actual adapter-selected
verified primary response sequence (recorded independently of the ledger),
and replay-equivalent field output. Reject malformed projection containers
before the audit-dump and section gates consume them. Preserve only the existing reviewed FiscalLossCompensation
null/absent-to-zero policy. This check consumes the already verified ledger;
it grants no source, pin or replay authority. Refusal keeps whole-record DOM
fallback in json-first and PARTIAL with no DOM values in json-only.
For enabled Corporate L10-A, additionally require exactly one reviewed
empty/populated/reacquired section and report. The adapter retains compact
versioned page expectations independently enumerated from verified original
pages and bound catalogs, including the earliest selected sequence, exact
query/total, all nine ordered cell slots, retained row IDs, typed original
controls and selected descriptions. Require contiguous page counts, exact
coverage totals, original primary root/header/predicate and catalog inventory
proof, and exact rendered cells. Empty-v1 requires the positive original
zero-count null/array Data proof, not absence. The two populated header
controls remain required source fields even when the reviewed worksheet
omits their slots (#385). Do not change catalog acquisition or infer
permission from the compact digests; they are final DTO completeness checks
against an already source-verified adapter result, not independent source
admission or a historical checkpoint migration.
For enabled Corporate L3, require exactly one reviewed section and
corporate-l3-v1 report, with both ordered overseas/domestic tables and two
standalone fields. The source contract must retain positive null/array
overseas state and original counts, contiguous domestic auxiliary pages
(including a positive zero-count page for an empty grid), exact selected
response sequences and query digests, the distinct authoritative footer
callback, and source-derived body/field/footer digests. Preserve all eleven
scalar controls, row IDs, typed metadata, selected description evidence,
catalog inventories and optional null envelope Index controls in the exact
ordered ledger. Stream canonical evidence hashing one entry at a time; do
not build a second full ledger or replace authoritative domestic footer
operands with sums of visible rows. Preserve existing bare-label resolution,
date/number semantics, optional absent refund policy and source/mapping
boundaries. The DTO check is not independent source admission, historical
checkpoint migration or DOM acceptance. Both source modes must retain
their existing whole-record fallback/PARTIAL behavior.
For enabled Corporate L4, require one reviewed empty/populated/reacquired
report and both ordered A/B tables. Bind exact original paginated A totals
and query/sequence, positive empty Data and Index controls, every displayed
cell and retained row metadata, original B null/array state and count,
stored totals and all declared authoritative footer callbacks. Independently
enumerate and incrementally hash the complete ordered original operand and
catalog evidence; bind every direct operand to the selected primary/page/
footer sequence. Preserve fractional USD evidence and existing exact gross
income reduce, null/signed-zero, catalog acquisition, and absent-form policies.
Do not certify a missing B body from an empty rendered table alone or replace
a callback with a body sum. This slice does not establish new source authority
or Excel mapping acceptance.
For enabled Corporate L9, recap-only remains incomplete. Require the
reviewed details-v1 report, all six recap fields, twelve retained reduction
operands, nonmigrated control, and all twelve exact original detail group
inventories with their reviewed headers/owners. Require contiguous original
page counts/queries/sequences, positive zero-count null/array Data proof,
ordered cell and typed metadata evidence, catalog descriptions and inventory,
and stored per-group footer operands. Independently derive incremental
ledger/body digests from originals; preserve existing cents/remainder
reconciliation and initial stored footer semantics, never sum displayed
detail rows to fabricate a total. Bind page, primary, response hash and
attempt metadata; keep unresolved grids and recap-only refusal intact.
For enabled Corporate L11-A, require one reviewed full or
entertainment-only report, all five ordered tables and twelve recap slots.
Verify original four auxiliary page inventories, selected response/query
bindings even for zero pages without Index, exact ordered cell/row ID
evidence, and original Facilities null/array state/count. Require the
current-only previous-state proof and explicit inert missing-cost-total rule;
preserve the existing six-cost calculation, date rendering and catalog
authority (including overlapping contributor inventories). Hash required
rows and evidence incrementally, keep optional original envelope Index
controls in declaration order. Entertainment-only requires the positive
nonempty entertainment table and null/empty other source inventories with
no catalog acquisition. Do not invent footer rows, promote omitted
non-display metadata into display requirements, or change mapping policy.
For reviewed Induk identity-v1 and submitted-v2/v3, require all
original present identity slots and explicit missing/null/blank states for
optional identities; exact eight submitted amount controls, permitted null
defaults, negative-main predicates, base-identity and lifecycle evidence.
The v3 inactive controls require the original typed fixed point, never just
a structural claim. Independently derive ordered field/ledger digests and
complete original MainFormData custody (including unresolved captions),
bound to the verified primary query/sequence. Do not guess unreviewed
amounts, declare them N/A or change partial template mapping (#385).
All fourteen reviewed display-form contracts now have an implementation
in draft #417, including L1-D tree, balance and omitted-account evidence;
L2 owner tables; L7 regular and negative-compensation profiles; L8 original
fixed-point controls; L10-C original rows and controls; L11-B hydrated and
restricted profiles; and L11-C debt and reference inventories. Source-derived
expectations remain independent of projector output.
Production requires the exact enabled registry in addition to each
individual contract. Require Induk proof, reject unknown/missing/duplicate
bindings and surplus sections/reports/contracts; an inert reviewed disabled
root is not a display form. Preserve L7 negative and L10-A reviewed empty
selection, L10-B original-only validation and L10-D non-display custody
without granting either a worksheet. Enabled L1-B remains unsupported.
A new native corporate checkpoint records the observer binding inventory and
manifest hash. Resume and final aggregation replay held original packets,
re-run current admission gates and compare saved projection, coverage and
provenance exactly before reuse. Historical native checkpoints without the
registry evidence are refused with a new-output-folder instruction, not
deleted, migrated or silently accepted. DOM, other taxes, strict PARTIAL
and historical offline export remain separate. For reviewed optional corporate
leaves, preserve missing, explicit null and empty collections as distinct
evidence even when the rendered blank or zero is identical. This does not
relax any source shape or required operand. Replay refuses stale evidence
that encoded an absent key as null; preserve old checkpoints and use a new
output folder rather than rewriting their ledger. Verify replay overhead in
authorized live acceptance; do not assume performance parity.
Implementation is not acceptance: hosted checks, independent review and
exact-candidate live acceptance remain required; #385 mapping is separate.

### Issue #382 consolidated implementation (7 December 2026)

After accepted L6/L10-A/L3, the maintainer requests one draft PR containing
all remaining completeness slices in focused commits. Preserve each reviewed
form's independent source-derived requirements, synthetic mutation tests,
existing admission/mapping boundaries and the pre-merge live acceptance
below. Do not merge incomplete registry enforcement or treat a checksum of
projected output as an independently source-derived contract. Keep unknown
profiles explicitly blocked once the reviewed registry is complete; resolve
held/resume compatibility without silently grandfathering historical DTOs.
Keep #382 open until the full registry, hosted checks, review, authorized
Normal/Amendment acceptance and final main checks succeed.

### Issue #382 pre-merge live acceptance (7 December 2026)

For remaining completeness slices starting with L3/#416, the maintainer
requires live acceptance before merge. This is a scoped exception to the
earlier main-only manual acceptance sequence, not to runner-only automated
test/build requirements. Use the hosted PR merge-candidate Windows artifact
only after exact-head CI, CodeQL, packaging and review pass. Record PR head,
base, tested merge-candidate SHA/tree, workflow run/attempt, artifact ID and
SHA-256; verify archive and build-info before the authorized operator manually
launches it from a separate Downloads directory. Preserve private scope,
consent, capture custody and recovery protections.

Validate required original operands/ledger/worksheet parity, earlier accepted
contracts, valid job sealing and comparable phase timings. Missing or failed
acceptance blocks merge. Recheck exact head/base/candidate tree, CI and review
before maintainer-authorized merge; if the tested tree changed, reassess and
repeat affected acceptance. Verify identical merged source tree and green main
CI/packaging afterwards. An identical tested tree with equivalent relevant
build/runtime behavior does not routinely need a second full live test; repeat
when evidence or relevant behavior differs. Never infer global, Amendment or
strict-mode acceptance from a single Normal workload. Historical L6/L10-A
main-build acceptance is unchanged. No local automated product execution.

Submitted-list JSON metadata supports the reviewed `ICT_RCIT/ICT_RCITR`,
`VAT_VAT/VAT_VATR`, `ICT_WIT/ICT_WITR` and `ICT_WT/ICT_WTR` pairs, including mixed
pages. Bind the six current reference/model captions without reading control
values or checked state; require flat unspanned rows. Corporate periods remain
January-to-December; Masa periods require the same valid month at both ends of
the eight ASCII digit code and a nonzero year. Accept its exact literal code or
reviewed Indonesian caption without normalizing metadata. Unknown pairs,
monthly ranges, null codes and unproved layouts retain whole-page DOM fallback.
Known contradictory pairs, reordered known family captions, period/model
conflicts and conflicting captions for one code remain fatal, including after
an earlier unsupported row. Check source-only known pairs before layout fallback.
Unreviewed period text is unsupported; recognizable different literal codes or
reviewed month/year captions remain fatal. The exact literal period and its
reviewed caption may coexist for one code; retain each row's observed display
and reject other conflicting captions after collecting the page's bound aliases.
Preserve original bytes, source fields, selected
scope, pagination, Stop and all detail/export/publication gates.

Native observers read navigation and inspected structure, never business input values, checked state or table body/footer values. Follow the current owned tab binding through one bounded panel wait; keep paginator ownership, page limits and Stop checks. A safely unsupported native attempt falls back as a whole record. Privacy, authorization, known identity contradictions and changed snapshots remain fatal; Stop remains cancellation.

Native Corporate L3-B may traverse backward once when the original owned
paginator has a visible marker and unique visible Previous and Next controls,
with Previous enabled and Next explicitly disabled. Require the complementary
first-page proof on the same owner at the end. Without initial last-page proof,
use the original reset and forward traversal. A failed reverse traversal keeps
the native refusal and applicable whole-record fallback. Retain original
request sequences and response bytes, order projection by verified offsets,
and preserve complete coverage, contradictory snapshots, the response and
page limits, and Stop. GitHub-hosted synthetic evidence and live acceptance
remain independent.

Native listing period binding accepts the exact literal source code or its already reviewed exact caption, after source custody, month bounds and scope-year checks. Preserve inventory/checkpoint metadata without normalization. Corporate annual codes must still be January-to-December. Monthly ranges remain unsupported. Primary-source period codes must also equal a selected literal code even when listing evidence is unavailable; a different code/year is a contradiction, never a caption repair or a successful DOM fallback.

The separately versioned `corporate-l10a-empty-v1` capability admits one
completely captured original zero-row grid with the exact reviewed seven-field
id-ID First=0/Rows=10 request. Require a positive loaded CIT digest equal to the
reviewed configured pin, the exact selected submitted ordinary-Rupiah
`?view=true` route, preceding observed
Induk and capture-owned component lifetime. The declared decoded source root
must be absent, null, an empty object or an empty array; preserve these distinct
presence/type states. Retain original root/container/path/primary sequence and
typed Data/count/Index with the earliest successful exact-query response
sequence. Preserve earlier packet/count/snapshot refusals. Never select
custody by shared offset or packet iterator order.

The existing `corporate-l10a-populated-v1` capability requires the reviewed
loaded CIT/MAIN/VENDOR pins, owned submitted form and complete original page
coverage and same-attempt reference catalog proof. Order rows by verified
request offset and original `Data` order, retaining duplicates. Row `Index`
is metadata. Admit optional numeric page-local positions as before, or an
explicit literal numeric zero on every row of the whole grid. Preserve the
original tokens and the existing null-only `Action` rule. Unsupported index
shapes retain whole-record DOM fallback. Keep typed source custody, reviewed
reference descriptions, zero-digit amount rendering and the existing partial
header mapping. Live acceptance requires separate application-owned evidence. See
[L10-A review](docs/superpowers/specs/2026-11-17-l10a-projection-review.md).

The L9 recap candidate is deliberately partial: project only six recap controls
for the reviewed non-migrated, current-only SUBMITTED/NORMAL ICT_RCIT/ICT_RCITR
profile. Require the positively configured loaded CIT pin, id-ID, the exact
selected `?view=true` route, capture-owned component lifetime and preceding
observed Induk. Require explicit valid original operands, safe integral values,
bounded ordered sums and exact stored recap fixed points; fractions, signed
zero, null/default, migrated and amendment profiles remain unsupported. Retain
the original root and all twelve detail-grid inventories, including duplicate
leaves and metadata. Set `unprojected_grids` for all twelve names and check it
before the reviewed-fields exemption in the native dump gate: recap fields
must not hide unresolved detail rows or suppress whole-record DOM fallback.
Keep `projection_complete=False` and `unprojected_l9_grid_rows` in the mapping
report and visible Audit note. This candidate is not full native L9 or live
acceptance. See [L9 recap boundary](docs/superpowers/reports/2026-11-17-corporate-l9-recap-partial.md).

The loaded Coretax grid shares saved pagination across L9 groups with the
same table family. After a successful multi-page forward traversal, use the
exact enabled First control on the same owned L9 paginator, or its bounded
Previous path when First is absent. Verify the original first marker and
the first-page edge before declaring pagination complete. Keep Stop, the
normal page limit, original request custody, and the count, duplicate
snapshot and contiguous-coverage checks, including for repeated First
responses. A previously saved out-of-range request still fails closed.

The L11-B restricted candidate (`corporate-l11b-v1`) projects only four stable
literal scalar controls and the unconditional Part III borrowing-cost table.
Require the positively configured loaded CIT/MAIN pins, exact selected submitted
route, matching literal model and payload status, preceding observed Induk and
valid explicit predecessor encoding. The manual marker must be literal true or
JSON number token 1; auto/manual-false, malformed and scalar-null/default
profiles remain unsupported. Preserve strict original number/string types, the
15-digit integral operand and ordered-sum limits, and typed
boolean/null/empty-array provenance. Retain all original root leaves and metadata
alongside the reviewed table; never round a month mean into an invented DER
denominator.

The separately evidenced hydrated candidate (`corporate-l11b-hydrated-v2`) may
additionally project the reconciled `Ebitda`/`Ebitda25` controls and, only when
its conditional Part II is independently proven, the ordered debt/equity monthly
tables. A saved row `Average` is a computed mean rather than a rupiah control, so
it is admitted only inside a bounded binary64-exact subset: at most fifteen
coefficient digits, a finite `Decimal(str(float(x)))` round-trip and no signed
zero. The raw Decimal stays the DER operand and the worksheet cell keeps the
reviewed zero-digit display rounding. A non-binary DER ratio is reported
`der_exact=false` and remains unqualified instead of refusing the whole form,
rounding an operand or fabricating a ratio. This representation permission is
recorded, with its approval basis, its named maintainer approval and its
explicit exclusions, in the [L11-B fractional-mean approval](docs/superpowers/specs/2026-11-18-corporate-l11b-fractional-mean-approval.md);
it grants no header/question slot and no live-acceptance claim.

For hydrated L11-B with verified visible Part II, a debt row may carry
`IsTinOrNik` as an explicit JSON null alongside its full reviewed row shape.
Retain the null with its original typed path as non-rendered metadata.
The legacy shape with no selector remains supported. Non-null selectors,
selectors on equity or hidden debt rows, missing required fields and other
extra keys remain unsupported.

Legacy restricted and hydrated descriptors keep their historical unresolved
header/question and lifecycle facts. The separately reviewed #385 v3 controls
profile binds original parent headers and the literal boolean private foreign
debt question only on its exact reviewed provider tuple; it preserves all
original raw tables and source operands. A visible non-exact DER retains
projection_complete=False and unprojected_l11b_der_precision; it does not
change the existing EBITDA/DER arithmetic or der_exact fact. Keep truthful
retained-evidence counts and Audit notes; neither emitted-slot mapping nor
green synthetic tests certifies a complete worksheet or live acceptance. See [L11-B restricted
boundary](docs/superpowers/reports/2026-11-17-corporate-l11b-projection.md).

L10-B remains intentionally absent from new workbooks. The separate
`corporate-l10b-nondisplay-v1` capability validates original-data custody, not
checkbox/radio rendering or worksheet completeness. Admit only the reviewed
ordinary-Rupiah ICT_RCIT/ICT_RCITR submitted Normal/NORMAL profile, preceding
Induk and exact selected `?view=true` route, explicit null predecessors, matching
original outer TIN/PeriodYear and literal numeric 1 on both outer/current
IsTransactionWithRelated owners. Require exactly the fifteen original boolean
Question controls: missing/null, strings, numeric substitutes, extra keys and
unreviewed profiles remain unsupported. Require positive configured equality
for the actual loaded CORPORATE/MAIN/VENDOR providers and an independently
produced, manifest-owned continuous L10-B child history. Preserve every original
boolean, metadata/presence path, sequence/hash/attempt and the unchanged raw dump;
no dummy fields, replacement table or display-filter bypass grants permission.
The provenance-aware dump gate must reconstruct the finite report against its
unique positively typed original primary POST sequence and same-attempt
route/lifetimes. An earlier catalog is not that primary; missing, mixed,
duplicate/conflicting or catalog-rebound evidence still refuses. Both live and
held readers retain strict manifest ownership and descriptor-override refusal.
Historical proof/index/checkpoint namespaces and both B/D sheet exclusions stay
unchanged. See [L10-B custody boundary](docs/superpowers/reports/2026-11-17-corporate-l10b-nondisplay.md).

Final lifetime sealing validates the retained Document/parent and all requested
actual L8/L7/L10-B history handles in one synchronous final browser snapshot.
This may only narrow previously produced candidates, never create or repair a
missing capability. Known changes remain fatal even when a sibling is
unavailable. No browser RPC follows before sealing; only local Stop, binding,
sticky-state, late-response fences and file I/O remain. Request/response counts
do not detect pure DOM replacement, so sequential child samples or a later
parent probe are not equivalent. Any future child capability must prove its own
source-specific custody and join that same final consistency boundary before
admission; B's proof grants no C/D permission. Synthetic exact-head green does
not establish combined-form or application-owned live acceptance.

The Induk identity branch is deliberately partial. `corporate-induk-v1`
projects only the ten reviewed identity controls from primary `MainFormData`:
`TaxYear`, `Status`, `AccountingPeriodStart`, `AccountingPeriodEnd`, `Tin`,
`Name`, `TinAccountant`, `NameAccountant`, `EmailAddress` and `PhoneNumber`.
Emit only present, non-null, nonblank string/number-token controls; never
synthesize an omitted identity or coerce a boolean/container into its value.
Require the admitted loaded CIT proof, exact source route, single reviewed root,
primary binding and matching submitted/model lifecycle. These are literal
identity slots; do not add locale/timezone rendering probes for them. `TaxRate`
is still a tariff code, not the displayed tariff text; frontend-derived captions
remain unprojected until their own rendering is proved. Preserve every original
root leaf and the raw `JSON path / JSON type / Source value` custody table.
The native dump gate exempts reviewed `fields` only within their own projected
section; Induk must not admit a different unprojected section or suppress any
independent unresolved-grid refusal. Keep `projection_complete=False` and
`unprojected_induk_captions`, propagate `derived_complete=False` with its reason,
and retain a visible Audit note and PARTIAL template mapping. Ten identity
slots do not certify a complete Induk/Corporate worksheet or live acceptance.
See [Induk projection design](docs/superpowers/specs/2026-11-16-badan-induk-native-projection.md).

The `corporate-induk-submitted-v2`/`v3` amount branch adds eight submitted
amount slots and, for v3, four inactive slots. A v3 structural claim (the four
inactive controls present and disabled) is **not** permission to emit the
inactive slots: a submitted `?view=true` render disables every control, so v3 is
claimed for every submitted record. Select the inactive projection only when the
original values are the exact fixed point (three selectors and three amounts are
`_CorporateNumber` zero tokens, `UnderpaymentIncomeDueAmended` is explicit
`null`); otherwise keep the normal 18-slot submitted projection and leave the
inactive slots unprojected. Record `inactive_profile` in the projection report.
See [Induk submitted v3 value gate](docs/superpowers/specs/2026-11-18-corporate-induk-submitted-v3-inactive-value-gate.md).

The L7 corporate semantic branch has its own source-proven boundary. Require both loaded corporate/main source pins, the literal selected submitted/non-history route, explicitly present valid `PreviousFormData` encoding, current source and a current-year body row. Preserve duplicate rows, literal year/model strings and raw source provenance. Only the first matching current-year zero profit may use the stable nonnegative captured Induk amount. Require exact integral operands and every ordered partial sum within the 15-digit bound; copy each captured total only after reconciliation. Empty/no-current-year, prior-only, unknown, unsafe-precision and unsupported currency branches remain unsupported. Legacy evidence-leaf bindings remain readable and do not certify template mapping. See [L7 and consolidated verification](docs/superpowers/reports/2026-10-23-corporate-l7-semantic.md).

An **additive, separately versioned** `corporate-l7-stable-negative-v1` capability may admit an exact safe raw negative main only for current-only SUBMITTED/NORMAL ICT_RCIT/ICT_RCITR, with literal-null preceding form references, absent outer carry, and explicit current zero-under/null-sole/one-carry selectors. The first original current-year profit must already equal main; preserve every duplicate, operand, year and captured total, with the same exact ordered-sum checks. Require three positively verified loaded CORPORATE/MAIN/VENDOR pins plus an independent manifest-owned continuous L7 child history (fresh unique owner, no detach/reinsert, relevant-structure bound, rechecked at final drain/held replay). Missing/unavailable optional history preserves the legacy two-pin nonnegative admission, never grants negative permission; malformed/conflicting history is fatal under the existing custody rules. Use separate typed original provenance for Payload and CurrentFormData and an explicit absence fact, never synthesize zero/null. No new loading/timeout/pagination fix or live native acceptance follows from this candidate; see [L7 negative implementation boundary](docs/superpowers/reports/2026-11-11-corporate-l7-stable-negative.md).

The large Corporate DOM pilot page-size guard may read the **same** inspected
paginator label on the held owner via one read-only `evaluate` rather than
`query_selector` followed by remote `inner_text`. A detached/replaced owner
fails closed. Keep the original ASCII decimal and `max_page_size` check:
no undocumented 1000-row selection, no global label fallback, no additional
browser call or timeout change. `table.first_page_timing:pilot_label_lookup`
now covers this single RPC and may report its bounded renderer duration;
`pilot_label_text` is local trimming/validation only.
This is an unverified transport-overhead hypothesis, not an established
speedup; retain the 180-second table budget and PARTIAL behavior.

DOM first-page preparation diagnostics are independent of native admission: the original owner expression, First/size actions, loading-overlay wait, Stop and PARTIAL semantics remain authoritative. Table readiness uses `TABLE_OVERLAY_TIMEOUT_MS` (120 s, above the measured 60.7 s live wait); every non-table caller keeps `TABLE_OVERLAY_LEGACY_TIMEOUT_MS` (45 s) so the unresponsive window is not widened without a measured need. `table.initial_loading` retains fixed stage, bounded request-object counts and timing, without business values or request/response bytes. The optional structural/CDP probe is intentionally removed: overlay scope, first match and original-owner connectivity are always `unavailable`, never a guessed `none` or a ready assertion. No page-side WeakRef, timer, DOM write, CDP attach or CDP detach is permitted in the timeout diagnostic path. With diagnostics OFF, no additional request listeners are installed. Never infer that an observed request caused the timeout without application-owned live evidence.

For the large-table DOM fallback only (`max_page_size >= 250`), resolve
Previous on the original captured owner in **one** read-only `evaluate_handle`
call with the exact enabled selector; `as_element()` returns its original
control (or None). Dispose the returned handle on every path, including Stop,
exceptions and an absent control. Never follow a second probe with a
`query_selector`, use a global replacement or assume the control is actionable.
The original state read, click-time owner/actionability checks, idle wait and
state verification still govern each real Previous click. The independent
final Previous limit check remains, but uses a single owner-bound boolean
`evaluate` rather than constructing an unused missing-control handle.
Smaller-table lookup/limit paths remain unchanged. A detached owner or
disconnected control must still fail closed; the existing `capture_panel`
exception handler marks the record/run non-COMPLETE, reports `capture_failed`
and omits the table, not a retained-rows result. An ordinary bounded
pagination failure after a verified snapshot retains prior verified pages
with `complete=False`. A fast lookup is an *unverified latency hypothesis*:
the shared browser transport can still stall. Preserve Stop, original owner,
the 180-second budget, source totals, native admission and publication gates;
never infer complete capture or a reproducible speedup from a synthetic test.


Optional large-table Previous RPC diagnostic (issue #161) is strictly
**opt-in** via exact process environment `SPT_DIAG_DOM_RPC_PROBE=1` and
an active diagnostic session. Only the literal value `1` passes through
the desktop's *worker-only* environment policy; it is not inherited by
bootstrap/uv or added to the general OS allowlist. It never runs with
the default setting.
When enabled, allow at most two read-only same-owner enabled-Previous
selector probes: the first only if at least **120 seconds** remain in
the original 180-second table budget, and the independent final-stage
probe only if at least **150 seconds** remain. The thresholds exceed the
largest historical **108.80-second** Previous lookup (single observation,
not a safe upper bound) and add extra margin for the late stage.
Each probe reports Python wall duration and page-side
`performance.now()` selector duration. Their nonnegative
difference is an inclusive transport/scheduler/serialization residual,
**not** pure queueing, network time, or causality. The probe returns only
a fixed presence/detached enum and timing; no values, HTML, row data,
request/response or source authority. An extra RPC **consumes the original
budget** and may shift/slow the job, including changing how many pages
remain capturable or whether a table ends PARTIAL. These stage-specific
guards reduce risk **but do not cap an in-flight Playwright evaluate**:
arbitrary renderer/transport stalls can still exhaust the table budget.
The probe result/exception never authorizes a click or overrides the
normal error path, but time consumed can alter the final outcome. Do not
use these runs for benchmark acceptance or presume unchanged row coverage.
Probe exceptions are sanitized without disclosing their messages.
All worker run-boundary events (`session.started`, `operation.started`,
`operation.finished`, `session.closed`) carry an immutable
`table_rpc_probe_enabled` boolean computed from the exact worker
environment, whether or not a table probe was ultimately sent. Compare
operator runs only after checking this run-level flag: `true` is an
**investigative run**, never an unprobed baseline, even if no probe
event appears because the 120s/150s guards skipped both calls.
The diagnostic writer may drop an event if its bounded queue fills,
its record exceeds 4096 bytes, or logging fails. A run whose boundary
records are missing or lack `table_rpc_probe_enabled` is **UNKNOWN**,
never `false`, and **must not** enter an unprobed baseline or
performance/completeness comparison. Absence of individual
`table.browser_rpc_probe` events is not proof that the probe was off.
The flag does not certify data completeness or enter business manifests.
Do not add listeners, CDP attachment, DOM writes, repeated polling,
timer loops or attempts to compensate for the consumed budget.

Passive large-table RPC timing for #161 is **separate from the opt-in
extra-RPC probe**. With the normal diagnostic session active and
`max_page_size >= 250`, only the **existing** Previous lookups,
initial table snapshot, cursor initialization, cursor advance, cursor
poll and cursor snapshot are wrapped with local Python wall-clock and
`time.thread_time()` reads. Emit up to **48**
`table.existing_rpc_timing` records per table, fixed stage/outcome enums,
no values, URLs, selectors, output/capture status or new browser calls.
A returned renderer duration is attached only when the **existing**
browser command already returned it; there is no new JavaScript,
instrumented browser hook or extra network request. `thread_cpu_ms`
counts only the Python calling thread; low CPU vs wall time means
the Python thread waited, **not** proof of Node/IPC/renderer queueing.
`table_rpc_residual_ms` includes all host-vs-JavaScript differences,
not transport time alone. Records may be missing after the 48-event cap
or diagnostic logger drops; never infer that an original RPC did not
run merely because its event is absent. The original 180s deadline,
Stop priority, source evidence, completeness and result publishing
remain the only capture authorities; clocks/logging do not change them.
Do not claim that adding passive logs establishes performance
equivalence or a causal bottleneck. Run-level
`table_rpc_probe_enabled` continues to indicate only the
**additional, invasive opt-in** RPC probe, not passive logging.

Large-table **first-page readiness split timing** (#161) is passive and
unconditional only when a diagnostic worker session is active and
`max_page_size >= 250`. Four original operations, each at most once per
table, emit fixed-stage `table.first_page_timing`: the already-required
pilot page-size label `query_selector`, its original `inner_text`,
the existing global `.p-datatable-loading-overlay:visible,.p-blockui:visible`
`wait_for(hidden, timeout=TABLE_OVERLAY_TIMEOUT_MS)`, and the existing
`page.wait_for_timeout(180)` (only when the overlay wait returns).
Python monotonic wall and calling-thread CPU clocks record returned/raised;
no new browser calls, ownership queries, CDP, timers, polling loops,
DOM mutation or source behavior. The existing page request-object listener
may report a **count of requests finishing during the original global
overlay wait** and the last such local completion time; these are unbound
request objects, not proof of table/backend/overlay ownership. Existing
`first_idle_timeout` is unchanged, and no settling event is fabricated
on a timeout. The ContextVar scope is set only around the original First
`wait_idle(page)` call and always reset, including Stop and exceptions.
No observer scope exists for other idle calls or diagnostics OFF. This
does **not** establish which overlay is visible or why it persists: the
global locator is the production authority and must not be scoped or
replaced in this diagnostic PR. Emit no URLs, selector strings, request
contents, process metadata or taxpayer data. Maintain original 180s
per-table budget, 45s per idle wait, 180ms settle, fail-closed Stop and
PARTIAL behavior. Compare with earlier runs only with build provenance
and unaltered input/source digests; no performance improvement is implied.

Optional local Windows process-CPU observation (follow-up #161) is separate
from both the always-passive RPC wall/thread CPU recorder and
`SPT_DIAG_DOM_RPC_PROBE`. Only exact worker environment
`SPT_DIAG_HOST_CPU=1` enables it: the GUI forwards this fixed literal to
the owned worker, never to bootstrap or the general environment allowlist.
It enumerates *local* process parent relationships under the current worker
PID via Toolhelp, then reads GetProcessTimes cumulative CPU ticks from
descendants at the boundaries of **existing** RPC calls. Never inspect
command line, process names, browser data, resource URLs, source values,
or other user processes. Log only aggregated direct-child and deeper-child
CPU deltas in fixed numeric fields. No Playwright private transport hook,
CDP, browser evaluate, polling thread, endpoint traffic, Python package
or running browser process mutation. Bound to the original pilot-label
lookup, first actual
Previous lookup, and at most three advance and three snapshot calls,
**eight paired samples (16 Win32 snapshots) per large table**.
The pilot sampling wraps the original query_selector without extra
browser RPCs; opt-in diagnostics cannot certify performance acceptance. A
snapshot failure, process churn, PID reuse, inaccessible child, or
unsupported OS causes an explicit `unavailable`/missing metric, never
guessed CPU or inferred idle. Only matching PIDs with unchanged
creation time and parent-depth count as paired. Direct child is not
provably the Node driver, deeper child is not provably Chromium;
CPU consumption cannot identify network/IPC queue wait, and low
CPU does not prove which process stalled. Windows snapshot enumeration
has its own bounded overhead *outside* the measured RPC wall time and
**inside** the original 180s capture budget: host-CPU opt-in runs are
investigative, **not** performance or row-completeness baselines.
The immutable worker boundary `table_host_cpu_enabled` labels that
opt-in; missing boundaries mean UNKNOWN. For issue #307, emit only
`table_host_cpu_gui_start_enabled` at GUI session initialization,
plus `table_host_cpu_gui_at_spawn` and `table_host_cpu_worker_env_enabled`
on GUI worker.spawned as privacy-safe booleans. Never log the raw
environment, process metadata, paths, credentials, or taxpayer content.
Missing markers mean UNKNOWN, not false. Never widen deadlines,
change capture/source authority, hide Stop/errors, or merge these
diagnostics into business manifests. Documented sampling is not a
runtime optimization and cannot satisfy #246's positive-Previous
benchmark.

Every PPN primary, including Normal, must explicitly bind ReturnSheetStatusCode=SUBMITTED before projection or fallback; missing status is ineligible and contradictory status is fatal. PPN AskedTo is a final-lifecycle projection, not a raw field copy. Negative submitted amendments may preserve a choice only when the facility null-write is excluded and calendar assignment is blocked across both initial and final export stages, by the source invoice/uncollected quartet predicate, or by a stable inactive capture-owned interval bound to outer PeriodYear. With calendar blocked, a proven facility null-write clears only the supported raw null/FAST_REFUND/CARRY_FORWARD branch. Exact source facility codes are AS.09-01/AS.09-02. Nonnegative FORWARD_REFUND requires a proved post-raw distinct clear event and stays unsupported. The narrow Normal nonnegative branch additionally reconciles captured output/input operands to the four/six ordered component sums before deriving its final balance; reject missing/mismatched components and unsafe operands/intermediates. Normal choice inputs are integral within fifteen digits. The shared final-balance amount helper retains only binary-exact direct fractions and exact intermediate arithmetic within that bound. Preserve all contributing source paths; do not use stale stored balances, a replay clock, or DOM checked state. Active-calendar, Normal-negative and other unproved branches use whole-record fallback.

For clock-dependent grid catalogs, use only the interval sampled by the same owned capture attempt and require one source version throughout that interval. Preserve optional metadata for old captures; never use the replay machine's clock to resolve missing evidence. Final sampling must retain earlier pending-response counts and refuse late replies as COMPLETE. Native eligibility, mapping, capture/PDF completion and final publication remain separate gates.

The separate L11-C semantic branch requires loaded corporate/main/vendor pins, the exact submitted ordinary-rupiah route, valid parent encodings, one observed offline table and all sixteen exact headers/footer spans. Preserve source rows, duplicates, literal text, distinct Number/Number2 formats and original date strings. Accept only present exact integral monetary inputs and ordered sums within fifteen digits; reconcile all six captured totals before copying them. Explicit empty null/[] bodies need six captured numeric zeros. Dates are limited to validated date-only/UTC millisecond syntax in 1970..2100 (plus the normalized year0001 blank sentinel), under id-ID/Asia/Jakarta. Country descriptions require actual same-attempt original bytes for the exact no-body id-ID COUNTRY_CODE GET, bound sequences and the reviewed stable version selector. Never force a catalog fetch or read browser cache/business state. The capture admits this GET only for verified ICT_RCIT/ICT_RCITR; unused admitted catalogs retain full safety/clock/snapshot checks and raw provenance without breaking L7/legacy leaves. Missing labels, cache-only visits and other unproved branches use whole-record fallback. Other forms, mapping and financial-PDF completion retain independent gates.

## Output contract

Offline CLI `coretax.save_output` must pin SHA-256 for every verified staged
JSON/XLSX and the exact `run.json` manifest, compare these bytes before and
after each publication move, then revalidate the installed workbook set while
rollback backups are still available. Wrong-source identity, changed readable
ZIP bytes and changed manifest must fail with rollback; never mark a changed
publication successful. The verifier may exclude only its own same-parent
`.spt-export-*` staging directory, never an arbitrary folder. This provides
exception/rollback safety, not multi-file process-death atomicity; desktop
native write-ahead recovery remains a separate boundary.

Resume administration uses the approved sanitized `resources/resume_format.xlsx`
presentation: Ringkasan identity/year/basis/status/counts are B2/B3/B5/B6/B7:B8,
type counts start at row14 and move the mapping summary below actual types;
Daftar SPT keeps header row4 with dynamic SPTIndex rows and original links;
Audit has inventory header row3 and freeze A4, followed by dedicated mapping
and PDF headers. Rebuild chart ranges from actual counts at D13; never retain
reference data, cached counts, links, private document properties or opaque
printer settings. Shared `summary_scope` admits only the complete operator or
legacy label/header maps. Keep old workbooks readable without rewriting them;
new coordinates must be used consistently by scope verification/publication.
These presentation changes do not alter form templates or capture completion.

Resume row/column dimensions must belong to the destination worksheet. Copy
geometry separately from workbook-local style IDs and register styled dimensions
through their actual style components; unstyled columns must remain unstyled.
Verify saved/reopened column and row defaults as well as cell borders, including
explicit borders on all six cells of MPN audit message rows with blank counts.
Use the loaded approved Audit body styles even when no SPT audit body exists.
Do not repair excessive borders by applying formatting to entire columns or by
rewriting existing private workbooks during normal export.

Full live CLI jobs require a separate owned Accounting MPN capture after SPT
details and before browser cleanup, including valid empty SPT inventories. The
desktop starts MPN only from Tools and reuses the inspected exact taxpayer
selection and unique submitted link to bind Accounting. It does not enumerate
SPT pages or open details for an MPN job. Desktop SPT, inventory-only CLI, and
offline legacy exports do not acquire new MPN scope.
The inspected same-taxpayer list/listdetail reads remain separate from SPT
native admission. Select Debit in Menampilkan Debit/Kredit, No in Tampilkan
Transaksi yang Dibatalkan, and No in Menampilkan transaksi dengan nilai 0.
Every admitted list query must carry only the three exact predicates:
IsCancelled equals string "0", TransactionType equals "Debit", and Amount
notEquals numeric 0. Verify each original parent is non-cancelled, Debit, and
has a nonzero numeric Amount. Include other parent years in the inventory,
then capture details only for parents whose
header PeriodCode year equals the SPT scope year. The header PeriodCode is the
canonical scope: an out-of-year parent keeps its list evidence but its detail
dialog is never opened, and held custody must re-prove that same header year
before it accepts completeness; a malformed header code is captured, never
skipped. Row qualification then requires strictly negative original detail
Amounts by the header's literal tax period/year; a divergent detail period can
neither rescue an out-of-year header nor condemn an in-year one, but its code
must still be well-formed. Never substitute payment date for the header year.
Same-year ranges need the exact captured PERIOD meaning;
cross-year/malformed/missing meanings remain unresolved. Only original same-
attempt id-ID reference bytes with unique codes and explicit null ValidTo supply
labels; no cache clock/version selection is admitted. The operator-approved
exception permits one adapter-owned GET of the exact four-type id-ID reference
route when missing catalogs explain all parent reference mismatches. It requires
the owned Service-Worker-blocked context, both loaded source pins, retained
Document/attempt/literal ledger, original selected-scope unfiltered list and no
pending admitted source. Keep one five-second transaction, eight MiB body,
zero redirects/retries, Stop and sticky source/identity failures. Never fetch for
empty inventories, already sufficient raw-code bindings or known contradictions.
Acquire before strict parent comparison; do not demote MpnSafetyError. Preserve
original bytes privately with observed-get-v1 versus adapter-get-v1 origins;
legacy missing origin remains readable and unknown explicit origins are refused.
This grants no cache access, token extraction, alternate route/locale, POST,
Detail authorization or capture/publication completion by itself.
Keep loaded Accounting main/vendor pins, committed request-object ownership,
owned pagination, Stop, terminal failures, source/privacy budgets and final drain.
DOM needs complete ordered visible binding and exact decimal validation of all
three amounts/rate; otherwise replace the whole detail with verified JSON.

MPN bootstrap skips a uniquely owned visible filter label already equal to the
required caption; this does not authorize capture without original Search
predicates and parent-row verification. Otherwise use bounded trial readiness
and one actual click per trigger/option, wait for panel closure, then verify the
label again. Keep the original preparation deadline. Filter diagnostics use only
fixed control/step/state categories and bounded renderer/RPC timing; residual
delay suggests scheduling or transport contention, not proof of a renderer stall.
No overlay dismissal, forced clicks, selector text or credential/payload logging.

Fresh CLI runs may use `--mpn-only` to bind the exact taxpayer through the
existing desktop MPN scope helper without collecting SPT inventory or details.
The run records `cli_detail_scope=mpn-only`, zero SPT records, parent tax
period basis and a distinct scope description; COMPLETE depends on MPN capture
and verified publication. Require a new output directory and owned browser;
refuse resume, submission basis, SPT-only options and inventory-only mode.
Offline workbook rebuilding retains the original evidence contract.
Fresh full or MPN-only CLI runs may opt in to `--mpn-direct-api`. Require the existing
owned Accounting Search and one complete inspected Detail Transaksi result,
including its normal dialog close, before issuing direct list continuation
or further detail reads. Retain the reviewed loaded Accounting pins, exact
taxpayer and document, nonzero non-cancelled Debit list query, page size, ordering, locale,
period scope and final drain. Direct list requests change only the reviewed
offset. Direct detail requests use the observed empty-filter detail query and
change only the offset or the parent identifier from the current validated
list page. Keep credentials in the browser using the existing in-page
transport. Each exact same-origin grid POST uses one bounded 15-second
transaction with no redirect or retry. Bind its single observed browser
request and original response to the dispatch. Unavailable evidence stays
PARTIAL and identity contradictions remain fatal. Store the private
`direct-api-v1` transport and `direct-post-v1` evidence origin and re-prove
the observed bootstrap and every direct query in held replay. Ordinary CLI
and desktop MPN continue with their existing UI transport and use the same
three filters. The Accounting capture accepts the reviewed 17 December 2026 `main.f298e8d090419ba2.js` /
`vendor.af967961a4e3aedd.js` pair by exact SHA-256. Both must be loaded in the
same owned document. Mixed pairs grant no capture. Live UI and static
provider inspection do not establish direct capture acceptance.

New MPN captures record `debit-nonzero-v1` in private evidence and the
workbook's physical proof and Audit. Held reconciliation requires the same
three predicates and original parent fields. Historical untagged and
`debit-v1` captures and workbooks retain their original inventory contracts.

MPN_<year>.xlsx has its own physical scope/ordered-row proof and Audit; it never
enters SPT workbook_groups, tax-type counts or model grouping. Keep original
numeric lexemes in proof and unsafe Excel numbers literal with a presentation
audit. Required MPN partial/failure keeps the full job PARTIAL. Publish the
verified workbook and resume link/status under existing consent, collision,
rollback and process-death recovery; preserve unselected existing workbooks.
Original Accounting JSON stays under private mpn/<attempt>/ only, outside public
SPT JSON namespaces. Bind every page to its exact query and scope, reconcile
qualified rows against original held bytes, pin ordinary directories and deny
write/delete sharing during publication. Bounds are 4096 responses, 20MiB per
body, 256MiB raw evidence and 10000/10MiB canonical rows; a reached capture cap
stays PARTIAL. New MPN/resume modules and the sanitized resource belong only to
the explicit worker allowlist; GUI dependencies and native SPT gates are intact.

A narrowly scoped preparation-only short page may authorize the already reviewed
TransactionDate clear action, never inventory: owned list Search/clear action,
First=0, Rows=TotalRecords=10, null Index, 1..9 unique matching taxpayer Debit
nonzero non-cancelled rows, exact ordinary predicates plus one reviewed
TransactionDate between filter. Keep only a control-flow receipt on the action,
not latest or evidence; retain the first diagnostic body separately under
preparation-cardinality. Require one fresh unfiltered Search; never use a stale
clear response as final inventory. The unfiltered Search and every subsequent
page retain strict fixed/frontier count, identity, query and terminal gates.
No new total interpretation is authorized by the dated 7/10 observation.
Emit bounded cardinality for each successfully validated inventory page.

Final inventory cardinality refusals remain terminal. Log only bounded numeric First, Rows,
TotalRecords (valid original integer only), expected and actual row counts and
Index shape. One rejected original body (max MAX_BODY) may be retained under the
current private MPN attempt's rejected-cardinality directory with a digest and
normalized request receipt; require owned request/document state and matching
row owner, exclusive files and pinned ordinary directories. Never admit this
diagnostic into evidence, replay, workbook or Downloads; storage failure cannot
authorize capture. Alternate reference route diagnostics count known and unknown
catalog types and PERIOD presence only; do not admit variants or infer a new
contract without actual original observations.

MPN physical verification reads the fixed header and bounded ordered body in
one worksheet stream and the fixed Audit scope in one bounded stream, including
read-only workbooks. Keep exact dimensions, every value/literal type, empty
normalization, precision, scope, provenance, evidence and status checks. Refuse
missing/extra iterator rows. Do not return to per-cell read-only XML rescans or
treat streaming as new capture, completion or publication permission.

The pure current-only L11-A helper grants no native admission or dispatch.
Require explicit null predecessor, four complete normalized endpoint inventories,
current Facilities/Recapitulation, exact five-table headers with no footers and
independently bound labels. Preserve literal source Index/identifiers/year and
original typed provenance. Null cost inputs stay blank while contributing zero
only to the ordered six-cost calculation; check every intermediate and clamp
only the final sum before reconciling the reported total.
Negative-zero cost operands remain unsupported across their numeric lexemes;
the input control's signed-zero display has not been projected by this helper.
Preserve ordinary PartnerName text despite its source numeric annotation. Keep all twelve IV.B
controls canonical. Under #385 generate their exact identity-bound rows between
the reviewed IV.A and V anchors, using literal text/date and safe whole-Rupiah
values; blank remains blank, no inferred total, no facility or source changes.
Keep unresolved identities and unsafe values in the mapping audit.
Native observation, catalog/packet custody, predecessors, Induk/PDF and live
acceptance retain independent gates.

The pure L3 projector alone grants no native observation, transport or dispatch.
Its bounded Rupiah branch
requires explicit current data, complete normalized B pages, the actual captured
footer payload and independently bound labels. Use active B IncomeTax and plural
WithholdingSlipsNumber/Date fields, page-local row numbers, exact A/B footer spans
and safe ordered integral arithmetic. Final B footers use captured footer data
and model overseas-credit operands, never a sum of B rows or stale saved totals.
Preserve original numeric lexemes, overwritten/unused control provenance and the
two standalone field values. Issue #385 maps only the exact reviewed group,
field name and caption of these controls into generated rows below the L3-A
footer and before the existing spacer, with merged A:I captions and J whole-
Rupiah numeric cells. Preserve blank versus zero; reject duplicate/unknown
identities, unsafe values or changed reference anchors. The bundled resource,
source contracts, original body/footer values and audit custody stay unchanged.
Offline A admits an empty date as blank under its explicit null conversion;
active B admits null as blank but refuses empty-string dates in the bounded subset.
The approved resource and independent native/Induk/PDF gates remain unchanged.

Active L3-B rows admit only the exact legacy eight-key inventory or that entire
inventory plus IncomeTaxUsd, IsManually, TableSource, Index and Action. The added
profile requires safe integral JSON-number zero for Index and IncomeTaxUsd,
literal true for IsManually, and explicit null for TableSource and Action.
Booleans/numeric strings cannot substitute for numeric tokens; missing, partial,
unknown or case-changed keys remain unsupported. Preserve all original leaves,
numeric lexemes, page/Data-row coordinates and response provenance. Retain the
five added leaves as nondisplayed typed metadata, with boolean evidence local
to this reviewed L3 profile rather than widening shared Masa evidence. Index
does not replace page-local display numbering; body sums do not replace the
captured footer. Only the active domestic-B caller opts into the exact ASCII
YYYY-MM-DDT00:00:00+07:00 grammar, valid source calendar years 1970..2100, under
the existing id-ID/Asia/Jakarta proof. Preserve the complete source date string,
legacy date-only/UTC behavior and default-off L3-A/L11-A semantics. No arbitrary
offset/time/fraction parsing, dropped metadata, new transport or mapping scope
follows from this compatibility branch.

Native L3 separately requires the exact submitted Rupiah `?view=true` route,
preceding Induk, valid explicit predecessor encoding, positive fresh owned SPA
lifetime and numeric1 outer/current IsIncomeTaxOverseas flags for legacy proofs.
The optional `visibility_binding=current-induk-enabled-v1` instead permits an
absent outer flag only with current numeric1, preceding Induk and the source-proven
enabled exact form, rechecked with its original tab/panel binding after observation.
Explicit outer null/zero/boolean/string and missing current flags stay unsupported;
unknown explicit markers are refused. Preserve original source fields. Require all three
loaded script providers/pins, both exact grid/ui-grid/p-table/form ancestries,
groups, headers and footer spans; read no DOM business values. Turn only the
owned B paginator. Bind exact observed ten-row Language/LanguageId id-ID,
WithholdingSlipsDate/SortOrder1/empty-filter requests and the selected-ID-only
footer dependency. Retain decoded original page/footer payloads internally with
their event provenance; never reconstruct them from rendered leaf rows. Admit
only the four inspected singleton COUNTRY_CODE/CURRENCY/FOREIGN_INCOME_TYPE_CIT/
TAX_TYPE_BY_OTHER_PARTIES GETs, with exact bound sequences and reviewed cache
ordering/version provenance. Do not fetch missing catalogs. Known B/footer
identity or changed snapshots and catalog locale/snapshot contradictions remain
fatal before fallback even without a semantic binding. Generic corporate grids
retain their existing Index contract. Final drain/Stop, JSON custody, unresolved
fields, Induk/PDF/live and whole-run completion remain independent gates.

Only the separate native L3/L11-A Data/TotalRecords page consumers admit an
optional literal-null envelope Index. Preserve it as unused typed provenance;
nonnull Index, other envelope extras and Result-only payloads stay unsupported.
This does not change any row's Index, local row numbering, ten-row request
contract or generic corporate grid Index requirements.

Unifikasi catalog projection validates the full original catalog, but persists only root markers and all versions of consumed codes in the binding ledger. The versioned reference catalog receipt binds the source packet sequence/hash, canonical full ledger SHA-256, entry counts and vendor proof when present. Unused reference values remain in held original response bytes, not duplicated in every run/checkpoint. Do not change catalogue selection or weaken full source validation to reduce metadata.

New desktop jobs persist `desktop_output_policy=workbooks-pdfs-v1` before export. Downloads contains only selected Excel/PDF deliverables, never a copied `json/` tree. Hold and verify original private `returns/json/` evidence across publication; verify workbook/PDF scope and bytes in staging and final independently. Seals and overwrite journals select the same deliverable set; absent policy remains the historical publication/recovery contract, unknown policies refuse. When a historical Downloads result contains a JSON folder, create a fresh result without deleting or changing old evidence. CLI and private job exports retain their existing JSON evidence contract: JSON-hybrid output retains only selected capture manifests and accepted original response bytes under `json/<SPT name>/<ordinal>/<attempt>/` inside the CLI or private job output folder (and historical desktop results). New exports declare `json_output_layout=tax-kind-v1` and use the fixed names `PPh Badan`, `SPT PPh 21`, `SPT PPh Unifikasi`, `PPN` (unknown literal types use `SPT Lainnya`); retain the original ordinal for record isolation. Missing layout keeps legacy `json/<ordinal>/<attempt>/` readers compatible; reject unknown explicit layouts. Offline reexport reads the source layout and writes the new layout without deleting legacy evidence. Check existing selected paths in both layouts before replacement; duplicate private evidence cannot be hidden across tax namespaces. Keep private `returns/json/` checkpoints compatible; published manifests preserve their original bytes/references and are evidence, not standalone resumable jobs. Declare JSON separately from workbook filenames. Verify scope, record, attempt, privacy, budgets and hashes before copying from held readers, and verify staging/final bytes. Include JSON in consent snapshots, cancellation rollback and process-death recovery. Preserve earlier unselected JSON and reject changed selected evidence or case/reparse aliases. Never copy arbitrary job JSON, credentials, headers, profiles or unrelated attempts. Copying evidence does not certify capture completion or native eligibility; DOM-only jobs create no JSON directory.

`resume.xlsx` contains the global summary/index/audit. Every observed tax type gets a separate workbook per literal source period/year and literal `Model SPT`: Normal, Pembetulan 1, Pembetulan 2 and subsequent amendments must never share one workbook. Periodic types remain under `SPT Masa 21`, `SPT Masa Unifikasi` and `SPT Masa PPN`. Badan uses `SPT_Badan_<period>_<model>.xlsx`; periodic and other type filenames likewise include source period and model. Each workbook contains all observed form-only sheets for its own model. Use simple form names and minimal numeric suffixes only for workbook-local collisions; preserve raw period/model strings and leading zeroes in metadata and physical proof, never group by a display-normalized amendment label. Validate old combined exports before choosing a new final folder; do not silently rewrite or delete old combined workbooks or their PDFs. Preserve the entire folder hierarchy and exact relative links; reject case-insensitive path collisions and verify NPWP/year/basis before replacing outputs. Keep raw source values and duplicates in checkpoints; numeric analysis columns are optional. PPN verified monetary slots use native Excel numbers under strict id-ID syntax and a 15-digit precision guard; period/year, identifiers and invoice columns remain literal text. Malformed or unsafe-precision monetary strings remain text rather than being guessed or rounded. PPh Pasal 21/26 uses the approved sanitized user template for observed Induk/L-IA/L-IB/L-II/L-III forms: preserve cell styles, number formats, merges, dimensions and page layout; grow data rows by copying their original styles. For these observed PPh21 forms, omit the redundant raw/extra-source display block; preserve the entire unchanged checkpoint and report unsupported or ambiguous bindings as unresolved/PARTIAL in the resume mapping audit. Unsupported PPh21 forms continue through the generic renderer. PPN and PPh Unifikasi likewise use the approved clean layouts for observed reference forms only; bind multi-level headers and repeated labels to their visible group, never guess JSON aliases. For PPN, omit the redundant extra/unmapped block from exported forms; keep source captures unchanged and report unresolved bindings in the resume mapping audit. Its observed Period display supplies the month/year header, and Status Penyampaian is not displayed. Other Masa forms retain explicit raw source evidence below the form for incomplete tables unless an approved presentation exception applies. Never ship sample taxpayer values or reference defaults (including a compensation choice) from reference templates.

Financial PDFs are limited to ordinary inspected read-only links or the reviewed existing-document POST exposed by the FinancialStatement grid on the verified selected corporate Induk. POST support requires a verified Service-Worker-blocked owned context, matching loaded source pins, an inspected bound Unduh control, exact same-origin download route, final selected taxpayer identity and a single authenticated request; capture and abort the application request before one bounded stream replay. Do not broaden general POST permissions, guess document identifiers or retain authentication headers in diagnostics/checkpoints. Preserve explicit record/scope declarations, size/signature/hash checks, byte custody, cancellation and relative links; metadata alone is not a downloaded PDF. Publish only declared COMPLETE PDFs, never unrelated files in the job folder. Unsupported controls and failed downloads remain PARTIAL; do not invent API endpoints or remote generation actions. See docs/pdf-keuangan-post.md for the reviewed source contract.

Modern financial discovery is a separate, coupled header/action profile, not
generic tolerance for extra headers or title-or-aria fallback. Require the
unique visible selected main form and exact ui-grid-documents/nui-grid/p-table/
table ownership, two flat three-cell header rows, the NO./FILENAME/TINDAKAN
captions and the blank ng-filterrow with filename-only text-filter host/input
counts [0,1,0]. Read no filter values and grant no action permission to header
controls. Modern POST requires exactly one financially bound recognized table;
multiple PDF rows within that one group remain supported. Its approved caption
must have a proved local heading association; explicit caption/aria references
must agree with it. Transparent wrappers may ascend to the field's direct label,
but headings nested in adjacent fields, including an empty former financial
field, cannot lend permission. Missing, hidden, ambiguous or contradictory local
scope refuses even with an explicit ID reference. The flat PDF body row must
have one visible enabled button[type=button].ng-actbtn.p-button-secondary action,
literal aria-label=Unduh, no title/href, exactly one total i and one sole pi
download icon; preserve the existing inline-handler exclusions. Preserve the
separate legacy single-header/exact-title branch and reject unreviewed hybrids.
Modern recognition does not widen ordinary table-derived GET links; existing
approved direct links remain unchanged. Keep the same descriptors, original-node
WeakMap identity, row/document snapshots and immediate pre-click revalidation.
OtherDocuments, guessed document metadata, generation, retries, new endpoints
and general POST permission remain excluded.

Behavioral changes to these profiles require hosted regressions for closed L3
schema/date/typed provenance and actual observer/adapter/held replay/reopened
workbook, plus modern financial header/action coupling, local-scope loss with
and without explicit IDs, transparent wrappers, duplicate groups versus multiple
rows, extra icons, replaced nodes and the existing bounded POST transaction.
Keep full exact-head CodeQL, Windows shards, coverage, packaging, exact uploaded
artifact readback and packaged bootstrap gates. Source/AST inspection, value-free
operator probes and synthetic CI do not establish live acceptance: application-
owned build-matched native_verified and declared COMPLETE PDF bytes/custody must
be proved separately; neither certifies mapping or whole-run completion alone.

Tab-panel readiness uses one shared 30-second deadline. Each locator read gets at most 1000 ms and the remaining budget, checks Stop first, and must not authorize capture after the final read exceeds the deadline. Keep caption/current control binding, controlled-binding history, unique owning view and actual visibility checks. One separate 1000 ms value-free timeout probe is diagnostic evidence only; it cannot authorize capture or a PDF request.

Corporate DOM capture may select an actually visible numeric page-size option
up to 500 only for a selected `PPh Badan` record, exact `L3` tab and the existing
structure observer's exact `rshshr-citr-l3-grid2` owner with sole group
`B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN`. All other DOM tables, inventory
callers and native observers retain their existing limits. Never synthesize a
size or request; absent larger options keep the available smaller choice and
an already selected maximum causes no reload. Preserve Stop, page limits,
owned pagination, progress checks, row order/duplicates, footer-once capture
and source-count reconciliation. This optimization grants no native eligibility
or capture/PDF/job completion and adds no output metadata fields.

Initial detail-list restoration may repeat its same inspected list navigation
once only for `ListResponseTimeout`, the absent-fresh-response RuntimeError
subtype. Keep each existing 60-second navigation/45-second response bound, a new
sequence marker, Stop checks and the same filter. Recheck authorized taxpayer
and exact list path/query after navigation and around retry; fragments are not
request identity. Never retry navigation errors, unsuccessful responses, known
identity/filter/safety contradictions, detail/View actions or financial POSTs.
All paginator, metadata and selected-record checks still precede View. A second
missing response stays PARTIAL; production panel readiness remains 30 seconds.
For restoration and its subsequent grid waits, require an observed main-frame
commit to that literal list route before admitting actual grid request objects.
Reset admission before each navigation; pre-commit/old-attempt requests and their
late responses cannot satisfy a new marker. Require the selected request
taxpayer, keep at most 128 pending owned grid requests, release references on
response/failure/close, and reject overflow or another main-frame Document.
Retain the first committed Document with a value-free identity handle. Router
replaceState/pushState/fragment notifications are allowed only while the same
actual Document and original authorized path/query remain current. A temporary
route/query/taxpayer contradiction remains fatal after returning to the source.
Veto subsequent main-frame document requests even while the first handle is
being acquired. Keep bounded post-commit grid-request custody during acquisition
but never authorize wait/View before identity is proved. Missing/unreadable
identity stays refused; Stop surrounds identity probes. Dispose handles before
retry and on failure/close. Do not read business values or relax old-request,
fresh-marker, pending-budget, timeout-only retry or selected-record checks.
An identity RPC may remain pending after navigation returns. Only the response
wait may tolerate that pending state, inside its existing deadline and with
Stop/route/request/filter/terminal-error checks intact. Identity expiry or late
completion is a nonretryable ownership refusal; an absent response with identity
already proved retains the timeout-only retry. Keep acquisition pending through
validation and bind its returned handle to an attempt token. Close/reset must
invalidate late callbacks without replacing a newer handle or pending flag.
Recheck the token after validation RPCs before callback failure mutation, also
for repeated notifications. Retire the acquisition deadline after timely
validation; the existing independently bounded loading-overlay wait remains.
Recheck retained identity, attempt, route and refusal state after the RPC, then
reread filter errors. Check every reused record and metadata result, and check
again after JSON preparation immediately before clicking the held inspected
View element. Release that element without masking Stop or an original failure.
The authorized View may navigate the same tab; subsequent detail checks retain
their existing selected-record and lifecycle gates.
Owned HTTP failures are terminal even for HTML; explicit unsuccessful JSON is
terminal before successful-row parsing and cannot be cleared by later traffic.
Keep only fixed failure state, with no new request material in diagnostics.

Accounting source admission requires post-commit main-frame GET script requests
for the exact reviewed providers, or GET xhr/fetch requests for the exact reviewed
reference route. Nonqualifying asset/catalog observations establish no proof and
do not enter source-response custody. Retain admitted URL and resource kind and
reject later ownership changes before reading bytes. Safety refusals are sticky;
later unsupported traffic cannot clear them. Record only the first source refusal
as `mpn.source_rejected`, with a fixed `mpn_source_stage` and sanitized error frames;
never retain an exception, traceback, URL, header or body for deferred logging.
A COMPLETE empty MPN capture requires its owned original zero-row inventory
response and final drain. An iterator yielding no pages remains PARTIAL, and a
capture attempt cannot omit original inventory evidence even when headers are zero.
These rules grant no new source pins, requests, locale or native admission.

Accounting first completes a separate bounded session-preparation navigation
before constructing any capture observer. Only the literal selected ledger,
query-free origin root and `/accounting/id-ID/` root, and exact same-origin
`/accounting/id-ID/auth-callback` path are admitted during preparation; every
fragment, foreign route/origin or selected-identity contradiction stays fatal
after returning. Never read or retain callback queries, tokens or browser
storage. Recheck Stop, refusal, literal ledger and the original 60-second
deadline after readiness reads, and remove the listener on every exit. Begin a
fresh literal navigation and request custody afterward; preparation bytes,
scripts, catalogs and grid responses grant no capture proof or completion.
This is session initialization, never a retry/reset of a rejected capture.

Owned Accounting capture retains the first committed actual Document through a
value-free handle and attempt token. Same-literal-route router notifications
require that identical Document; new main-frame Document requests, temporary
route/query/fragment changes, unreadable identity and late acquisition remain
fatal. Pending identity may only hold bounded request objects inside the
existing deadline; defer source reads until identity is proved. Reset/close
invalidates late callbacks and releases handles. Sticky observer failures stop
UI preparation before another action. The shared 45-second UI-preparation
deadline covers owned component/control/grid readiness and searches. Wait for
zero matching controls to become unique/visible, reject duplicates, and retry
only value-free actionability probes; each actual inspected click occurs once.
The real list grid is created by the first Cari, so bind it only after that
owned original response. Retain at most the existing second Cari to remove
default dates/period filters and require the exact nonzero non-cancelled Debit
query. Source pins, genuine-empty inventory, Stop, budgets and final drain
remain independent completion gates.

After selecting an inspected Accounting preparation dropdown option, wait
for its visible panel to close before the next action. Use value-free structure
and the same shared 45-second deadline, with retained Document, Stop and sticky
source/observer checks before and after each bounded RPC. Multiple panels stay
unsupported; a stuck panel stays PARTIAL. Never repeat an option click, add a
fixed settling sleep, read a selected value or extend preparation's deadline.

For the pinned Accounting initial TransactionDate/between rule alongside only
the supported IsCancelled, Amount, and Debit rules, preparation may clear its inspected calendar
once between the first and second Search. Require one owned ui-grid/p-table,
one p-calendar#filterTransactionDate in its table header with input#TransactionDate,
the direct ui-input-date/div.input-date-container.p-inputgroup ancestry and one
visible enabled button[type=button][aria-label="Clear date"].p-button-secondary
with its sole pi-times icon. Read no input values. Ambiguous or changed present
structure remains unsupported; absent calendar retains the legacy period path.
Drain the original clear response before taking the second Search marker: that
reply can still contain the initial date filter and grants no inventory proof.
Never repeat the clear action or clear after the final Search. Keep the shared
45-second preparation deadline, maximum two Searches, retained Document/Stop/
sticky failures and the exact final nonzero non-cancelled Debit predicates.
Preparation Search/date-Clear waits bind one private token armed immediately
before the actual click to the first newly admitted original list request.
Pre-action pending responses cannot satisfy it; keep its validated snapshot
separate from latest, without changing evidence/output fields. Release request
references on response/failure and invalidate tokens on rejection/reset/close;
old cleanup cannot clear a newer token. Require the calendar in the held
p-table's sole actual table header and grid-wide uniqueness. Refuse an absent
direct container before attribute reads; cap auto-waiting metadata reads at
1000ms and the remaining shared deadline. Reconcile Stop and sticky fatal state
on both successful and exceptional trial/actual click RPC exits. Only trial
actionability timeouts may retry; an actual click still occurs once.

Accounting grid requests preserve either reviewed literal `en-US` or `id-ID`
LanguageId. Bind one language throughout the owned attempt and held original
query reconciliation; a change between known languages is fatal, unknown codes
remain unsupported. The reference GET stays strictly id-ID. Retain the already
verified initial page size for legacy owned pagination. The explicit direct API
transport now requests an initial owned list size of 50 (rollback
SPT_MPN_DIRECT_PAGE_SIZE=10; other values refuse). If the original Search uses
a different size, select the exact numeric option from the single owned
paginator, within the shared preparation deadline, and require its original
offset-zero unfiltered response, unchanged normalized query except Rows,
and matching label. Never force clicks or silently fall back. Keep the
ordinary observed list and completed observed detail bootstrap before direct
reads; the chosen size must stay fixed in capture and held custody. Detail
grid size is not deliberately changed. The live 50-row API contract matched
903/903 original parent identities and content, with 20 list reads including
terminal proof vs 92 for 10. The initial UI picker is a distinct live
acceptance requirement. The pinned read-only detail action may use the exact source-named
`button#ViewButton[type=button]` with `.pi-list` and no HTML title; retain the
legacy exact Detail Transaksi title branch and reject contradictory action
metadata. Bind the selected row first, and require the unique visible Detail
Transaksi dialog/title/grid within one five-second readiness deadline.

The original admitted reference response may finish before the first parent
binding, including after initial UI preparation. Wait at most five seconds for
already owned pending sources before freezing that binding. Only the separately
approved bounded adapter GET above may acquire a missing catalog before the
strict parent comparison; never use browser cache. Retain its original bytes once in private
evidence even if they were unavailable at open. Changed snapshots stay fatal;
first catalogs arriving after binding stay unsupported. Preserve the earlier
pending-reply latch at final sampling, including valid empty inventories.
Sticky source/observer safety failures outrank transport failures and deadlines.
Recoverable grid failures preserve Document custody for classification but admit
no more evidence/actions. After the final Document RPC, recheck local Stop/source/
observer state before every actual action; no callback-pumped refusal may be
masked as a successful click or a new identity contradiction.

The same fatal-state reconciliation applies when observer RPCs/waits raise;
never demote a callback-pumped source safety refusal to recoverable PARTIAL.
After final provider reads and retained-Document validation, recheck local flags,
original pending latch, current pending objects and both sampling sequences.
Freeze admitted catalogs before reading the parent DOM snapshot used for
identity. Parent binding includes the observed accounting type/detail captions
from those same original catalogs (literal codes remain a bound fallback), plus
the existing currency/KAP/KJS/period/transaction columns. Repeated projections
may use the additional Referensi caption only through the pinned helper's
present-string ReferenceType branch with populated classification codes. Start
from literal ReferenceNumber, apply its exact reviewed tax-type/Replacement
caption and TaxNotice/Adjustment-AIP overrides; never copy the raw Reference
link field, follow that link or guess another source alias. Require every
matching peer's caption and a unique selected-record match. Still-identical or
unproved captions remain unsupported; original source fields stay unchanged.

The ordinary Accounting parent detail-caption column may bind blank for a
nonempty literal AccountingTypeDetailCode only when the complete same-attempt
original ACCOUNTING_TYPE_DETAIL code inventory proves that code absent. Retain
all original codes separately from eligible null-ValidTo labels; malformed or
non-string code entries leave absence unproved, and present ineligible codes
never become absent. Default catalog readers remain unchanged. Recompute every
peer's projected caption before uniqueness/reference/numeric binding, so missing
codes that both display blank cannot manufacture identity. Other columns and
fallbacks retain their boundaries; preserve raw metadata/bytes, source/catalog
custody, Document, Stop and all independent completion/publication gates.

The inspected detail dialog may render below a direct body-level
`.p-dialog-mask.p-component-overlay` wrapper. Require the unique selected
`p-dialog#isShowDetail` host, no visible role=dialog before clicking, the owned
selected-parent response, exactly one new visible dialog, the exact Detail
Transaksi host/title with matching aria-labelledby/title id, and its unique
grid. Keep the legacy descendant dialog branch. No pre-existing/ambiguous
overlay, foreign caption or absent title binding authorizes a detail action.

Accounting detail open/close clicks each occur once within a five-second
action bound and no implicit driver navigation wait. Explicit owned-response,
retained Document/route, five-second dialog readiness and hidden-dialog checks
remain required; the single hidden-dialog wait has a five-second bound. Reconcile
Stop and callback-pumped source/observer refusals
after both clicks and the hidden wait, including RPC exceptions. Never retry a
completed or uncertain click or admit a new main-frame Document through this
wait policy.

If the existing seven-column parent identity and supported original Referensi
caption still repeat, the five inspected list number cells may supply a final
bounded identity. Bind CurrencyAmount/CurrencyAmountLeft/ExchangeRate/Amount/
AmountLeft at cells7..11 for every matching peer in the same ordered snapshot.
Require original numeric literals, exact finite integers within fifteen digits
and exact strict id-ID DOM equality. Missing, fractional, unsafe or malformed
proof stays unsupported; known differing values/row order remain fatal. One
RecordId alone must have the selected numeric tuple; equivalent lexemes and
signed zero never manufacture uniqueness. This grants only the already
inspected detail action, adds no source/request or output metadata, and retains
Document/Stop/final-action fences and independent completion/publication gates.
Validate every participating peer's original taxpayer/cancellation ownership
before caption or numeric fallback. Latch unsupported numeric fields/peers while
still checking every independently supported value and visible binding; an
earlier unsupported field/peer cannot hide a later known contradiction.

Accounting original null-Index/full-page totals may declare the bounded
`frontier-v1` continuation contract: the first total must be Rows+1 and every
continuation total First+Rows+1. Bind identical queries, page sizes and languages,
contiguous offsets and previous frontier=next First+1. Query identity fills the
reviewed filter defaults (`CaseSensitive=true`, `AsString=false`) for comparison
only, so a Search request that omits those optional keys and a paginator request
that writes them explicitly are the same query. For the exact reviewed three
nonzero Debit list predicates only, canonicalize order after strict per-rule
name/operator/value-type/default validation; other filter sets remain ordered.
The observed 17 December page-two refusal identified Filters after both scopes
passed, so order is the remaining semantic difference under existing comparison.
Do not infer the exact second-page order from old logs; log the fixed acd/cad/etc
order and six optional-key presence bits on new accepted pages. Direct dispatch
and held direct-origin checks retain literal original order and parameters.
Non-default explicit values and every other field remain exact, and stored raw
requests are never rewritten. Only an original nonempty
terminal page with total=First+row count closes it, including a full terminal
page. A promised continuation followed by an empty page contradicts that proof.
Missing/non-null Index, arbitrary total changes, gaps, changed identities/content,
pending replies and reached caps remain refused/PARTIAL. Derive each list or
parent-detail mode from its first original response; persist literal totals and
an explicit per-page descriptor, never a fabricated final count. Missing mode
retains legacy `fixed-v1` exact-total semantics. Held readers independently
reconcile eligibility, mode consistency, every transition and terminal counts;
unknown/mixed descriptors are fatal. These rules admit no extra route or request
and do not relax selected taxpayer, source pins, privacy or publication gates.

Rounded list frontier extension (17 December 2026 observation): only the
reviewed debit-nonzero-v1 list with Rows=10/25/50, First aligned, previous literal
frontier=First+1 (or First=0 with no previous page), null Index, fewer than Rows
rows and literal TotalRecords=First+Rows may
declare rounded-tail-v1. Validate contiguous prior coverage and unique parent
identities across the entire list, including the tail. Do not reinterpret
detail grids or fixed totals. A tail never proves COMPLETE by itself.
After its detail work, dispatch one same-owned-document read-only POST with
the original list query and First=tail's literal total, under the existing
provider/observer/response-byte and Stop fences. No retries or forced disabled
UI controls. Both API and legacy use this isolated terminal proof, marked
empty-probe-v1 and terminal-probe-v1 (not direct inventory acquisition).
The original response must be successful, null Index and empty Data, with
literal total zero, derived exact count, aligned probe offset, or probe
offset+Rows (rounded, without continuation marker). Other totals, any rows,
scope drift, gaps, duplicates, caps and missing proof refuse. The probe does
not add rows or change any original response metadata. Held replay must check
literal query, unique coverage, ordering, role, original bytes and probe
before accepting the derived count. Do not permit additional evidence after
the probe. Legacy fixed/frontier exact terminal contracts remain unchanged.
The original 10-row live terminal was proved by an empty probe whose total
was probe offset+Rows; the generalized sizes and first-page shapes still
require independent live acceptance. A first-page rounded empty candidate
requires the same independent probe; noninitial empty rounded tails remain
refused. Do not reinterpret exact zero or fixed/detail pagination.

Opt-in CLI --mpn-period-probe requires --mpn-only --mpn-direct-api and a
COMPLETE held baseline. It reopens a fresh owned Accounting Document for each
experimental scan, verifies the exact original PERIOD catalog inventory,
and compares a 50-row all-years scan and a 50-row candidate multi-period
OR-equality scan to baseline parent RecordId and original typed content.
Warm Accounting Search may retain First=10 (observed 17 December 2026)
with zero rows and rounded TotalRecords=20, even during ordinary capture.
For the reviewed Debit nonzero scope only, a positively owned preparation
action at a nonzero aligned offset can yield a diagnostic-only stale receipt.
Validate the exact scope (plus optional reviewed TransactionDate), row count
envelope, unique identities, taxpayer ownership, status and amount. Retain
the first stale response privately under stale-preparation. Never use it
as inventory or as proof of an empty result. Clear the reviewed date filter
when necessary; if Search still starts at a nonzero offset, require a unique
visible enabled first-page button (or numbered page 1) in the owned paginator.
Click at most once, verify the original unfiltered offset-zero response and
unchanged normalized query, then require a fresh Search at First=0 before
admitting any inventory. No forced clicks, storage edits, request rewriting,
or sticky-failure resets. Missing/disabled/ambiguous/ineffective reset controls
must refuse. Retain the same preparation deadline; at most four Search
actions, with the original two-action bound for ordinary filter failures.
For the explicit experiment, use the verified held baseline query with
First=0 and Rows=50 after the same owned diagnostic Search anchor, matching
reviewed source pins and catalog, with no preparation rows admitted.
Safe same-taxpayer rejected experimental pages retain private diagnostic
receipts; foreign-owner or unsafe bodies remain refused. Live availability
and behavior of the first-page control remain to be established; synthetic
tests cover retained offsets 0, 10, 25 (Rows=25), 50 and 900 in both paths.

17 December live operator acceptance (same taxpayer/year): all-years
50 matched 903/903; single equality matched 73/73 (13 nonempty codes
plus one empty test); OR and reversed OR returned only the first candidate
(5 and 8 respectively); IN with 78 catalog-derived codes matched 73/73 in
three original list responses (50, 23, empty probe); endsWith was unsupported.
Production 50-row capture COMPLETE with 145 details, 73 qualified rows and
identical workbook cells to the 10-row baseline. No other taxpayer tested.

Explicit --mpn-year-scoped (requires --mpn-only --mpn-direct-api) adds
guarded-in-v1 production publication mode. Do not enable unguarded scoped
acquisition: original PERIOD catalog cannot establish absence of malformed,
null or uncatalogued parent codes. Retain ordinary complete all-years
original inventory and observed detail bootstrap as independent witness,
derive all year candidates from its held catalog, and require a fresh owned
native IN inventory with matching source pins, original catalog digest,
exact offset-zero query, identities, content fingerprints, contiguous pages
and terminal proof. The original all-years detail provenance remains
unchanged. If any in-scope/malformed parent lacks a catalog candidate, any
native query fails, or original evidence contradicts, never certify COMPLETE.
Keep PARTIAL and private diagnostics; --mpn-all-years is explicit rollback.
During export/replay, hold original native pages in the private attempt
year-scope directory and re-prove the query, catalog, owner, fingerprints,
coverage, hashes and terminal status against held all-years originals;
scope proof fields cannot substitute for the bytes. Keep both sets locked
through publication; no scoped raw archive in public JSON output. This is
a guarded production gate, not a request-count optimization yet. A reduced
guard must separately prove unknown-code coverage before dropping all-years
inventory. Do not assert cross-taxpayer generality.

Native scoped-only opt-in follows the 17 December 2026 live coverage
MATCH at 81a2640: notIn(year) 830/830, notIn(known minus controls) 12/12,
notIn(7,043 known codes) empty, isNull empty; all 24 pages held-replayed.
No positive live null or malformed parent sample exists. Do not make this
mode default or assert cross-taxpayer coverage. --mpn-scoped-only requires
--mpn-only --mpn-direct-api (50-row mode), exclusive with the guarded,
all-years and probe modes. One positively owned initial unfiltered Search
page is retained solely as a bootstrap witness, not inventory. Derive IN,
notIn and isNull from the original catalog; exclude only valid known codes
from the unknown-code predicate. Require the positive control to include
every matching observed bootstrap parent fingerprint; no foreign control
codes. Require complete empty unknown and null inventories with original
terminal proof. All three guards are read-only and separately held.
The native IN query is the only accepted list inventory, tagged
scoped-post-v1; do not promote diagnostic snapshots. Require original
identity, exact query, catalog, uniqueness, rounded terminal proof, and
all observed in-year bootstrap fingerprints. Reconcile all selected-year
positive-control records exactly with IN, including those outside bootstrap.
For nonempty IN, the first parent must match the first observed in-year
parent; preserve one completed observed Detail Transaksi capture and close
before any native inventory read, then reuse that detail exactly once.
If no observed in-year anchor is present and IN has records, refuse rather
than scanning all-years or inventing a direct detail contract. A verified
empty IN may complete without details if positive control is established
from known out-of-year bootstrap parents. A wholly empty bootstrap cannot
establish the positive control and remains PARTIAL. Unknown/null rows,
provider/catalog change, wrong identity, missing control or terminal proof
refuse; no automatic fallback. During replay keep bootstrap and all guard
originals locked through publication, verify their exact queries, byte
hashes, fingerprints, catalog digest, owner and pagination; reconcile main
native list/detail evidence against that context. Audit sheet identifies
scoped acquisition and counts actual scoped parents; payment sheet must
match the all-years baseline. Preserve prior checkpoint/workbook schema
for legacy and guarded modes. Explicit rollback --mpn-year-scoped or
--mpn-all-years. Live scoped-only acceptance is required on the same WP.

Scoped-only investigation follows guarded-in-v1 live acceptance (903
all-years parents, 73 year parents, identical workbook, exit 0).
Opt-in --mpn-coverage-probe requires --mpn-only --mpn-direct-api on
a current COMPLETE all-years baseline; it is incompatible with
--mpn-year-scoped and --mpn-period-probe. No production scope changes.
Reconcile original catalog inventory, preserving malformed/unclassified
catalog values as unknown rather than treating them as valid exclusions.
Probe candidate notIn(year codes) against the original non-null complement;
notIn(all valid catalog codes minus observed positive-control codes) against
the unknown non-null plus control parents; notIn(all valid catalog codes)
against the unknown non-null inventory; candidate isNull with literal null
against original missing/null parents. Exact typed parent fingerprints and
owned pagination/terminal originals are required; an empty response alone
cannot prove operator support. Use one fresh owned Accounting document per
probe, reviewed source pins and the original catalog digest, bounded request,
response and receipt size, no writes, no automatic filter fallback. Retain
private originals and recheck held receipt query, hashes, identity, pagination
and fingerprints independently. A mismatched query is diagnostic-only, never
production evidence; stop on safety refusal. Retain all-years and guarded
production modes until exclusion semantics (including null and unknown
positive examples) and scoped detail bootstrap/replay are proved.
A MATCH on the same taxpayer is not cross-taxpayer evidence and never
authorizes scoped-only. No private identity, code arrays or raw records in
public comments/log summaries.

The 78-code OR experiment returned only the first candidate's five parents
against the 73-parent held year (13 observed codes). Do not enable it.
Investigate on the same authorized taxpayer: single equality for every
nonempty baseline partition and one empty catalog candidate; compare each
RecordId and typed digest to its held partition and require the exact code.
Run reversed OR, candidate IN, and candidate endsWith(year) separately against
the complete held year, not as fallback production queries. Each operator is
unproved on Accounting until live comparison. Single partitions use one
owned document, a bounded fresh offset-zero query each, the same catalog,
a final drain, independent private receipts, and aggregate caps of 256
pages/64 MiB; the entire catalog is not certified by that sampled experiment.
A transport/unsupported operator may be recorded and the next explicit
experiment may open a fresh owned document; any safety refusal ends the
experiment. Do not expose the query or record identifiers. All results
remain diagnostic-only even if they match. One-taxpayer consistency testing
does not establish cross-taxpayer generality.

The OR serializer is known from submitted SPT, not yet established on
Accounting. Candidate codes derive from the current header PeriodCode
year predicate; report malformed/unknown catalog entries and refuse scoped
comparison if any baseline in-scope parent is uncovered. Preserve the normal
production all-years capture and workbook, with separate diagnostic-only
bytes/receipts in mpn-period-probe. No experimental response may enter
capture evidence, custody, or replay. An experiment failure cannot authorize
a new production query. Require independent additional-taxpayer evidence
before enabling server-side filtering. Never publish private responses,
identities, query values, or workbook data in the PR.

MPN source ownership refusals additionally report only the first failed fixed
`mpn_ownership_reason`: navigation, frame, method, page_route, request_url or
resource_kind, in the existing short-circuit order. Keep the original first
refusal event and sticky fatal escalation. Other source stages omit the reason;
never log the compared values or infer a live repair from the new diagnostic.

The approved L7 year header accepts only the exact literal annual `0112YYYY`
source code or the existing exact `Januari - Desember YYYY` caption, reconciled
with the single captured table's complete header set. Monthly/partial-year and
malformed periods do not qualify. Preserve the literal period/model and captured
body/footer values; footer ownership, accounting and PARTIAL gates are unchanged.

The inspected submitted corporate financial-POST detail also supports exactly the literal read-only query `view=true`. Reject duplicate/additional/encoded query variants, fragments and changed complete document URLs. Legacy corporate routes remain query-free. Preserve every existing request/body/authentication/source/selected-identity gate. Financial guard diagnostics expose only allowlisted module/function/line frames, never exception text, request URLs, headers or bodies.

The financial route callback records its first rejection immediately as
`pdf.request_rejected`, with only a fixed `pdf_guard` stage and sanitized error
frames. Later invalid-state checks must not replace that originating evidence.
Do not retain an exception/traceback or request material for later logging.
Stage values and safe frame lines diagnose existing checks; they grant no new
request permissions and do not certify a downloaded PDF.

The temporary captured Authorization value has a finite 65536-character budget,
including its token-type prefix; the earlier 8192-character limit rejected valid
larger interceptor headers. Missing, empty, unsafe and over-budget values remain
unsupported. Preserve the exact captured value through the same one-request
replay; never construct a credential, drop authentication or broaden POST scope.
An accepted envelope may log only `pdf.request_captured` with the fixed
`authorization_budget` category `within_8k`/`above_8k`, without a raw value or
exact length. This category confirms transport-budget diagnosis, not credential
validity, replay, native eligibility, PDF completion or publication.

Corporate presentation exceptions: `resources/corporate_format.xlsx` is the approved sanitized default for its twelve reference appendices; copy only observed forms and do not fabricate an Induk layout. Exclude only literal L10-B/L10-D from new corporate workbooks, never from checkpoints or retained physical proof/index namespaces. Repeated corporate table headers require observed owner/group metadata, not financial values or source order. Keep ambiguous content visible and mapping counts truthful, except the explicitly approved clean L6/L7/L10-A/L10-C presentation: omit their raw appendices while retaining checkpoints and unresolved audit counts. L6 B2:B8 and writable L7 C1:I13 cells use rupiah accounting; preserve merged labels. Corporate footer mapping preserves literal account codes, inspected colspan/label ownership and captured totals, including all three L3 footer rows and the final L1-D total at reference row 101. All observed approved Unifikasi reference forms, including Induk, omit redundant raw display appendices while retaining checkpoints and unresolved counts; DAFTAR-I rates use numeric percentage fractions and preserve the blank spacer. Preserve the blank separator before BPNR and exactly one empty row before the LAMPIRAN-I total, following observed body rows. PPN A-2 cell B15 uses centered alignment. These display rules do not relax capture completion or native eligibility gates.

Additional approved corporate presentation rules: L2/L3/L4/L11-A/L11-B also omit redundant raw display appendices while preserving checkpoints and truthful unresolved counts. L11-C DOM has a narrower reviewed exception: under the exact 16-column header/one-row physical footer structure, a blank A cell plus TOTAL spanning B:F may bind to the reference merged A:F JUMLAH label. No source footer rewrite or unreviewed other-form alias is permitted. Suppress duplicated L11-C page/raw display only if the remaining fields are exactly the recognized HEADER TaxPeriodYear and CollectorTin controls (or neither), with no duplicate owners, and exactly one source table is fully mapped. Record both as reviewed-redundant yet unmapped in Audit; unknown controls and rejected footer/table shape stay visibly raw and PARTIAL. Apply the user-approved accounting ranges and L2 percentage formats without converting identifiers, dates, job titles or headings. Verified percentage points become Excel fractions under strict id-ID and precision checks. In the verified L1-D balance-sheet owner, the exact subtraction caption `Dikurangi: Akumulasi penyusutan aset tetap dan inventaris` displays a safely parsed amount as negative absolute value; retain its literal source value in checkpoints. L9 accepts the observed `KELOMPOK LAINNYA` caption only with its inspected component/outer-group ownership; never infer missing legacy ownership from table order. L11-B DER references the uniquely bound captured debt/capital average totals, follows inserted rows, and divides only valid numeric inputs with nonzero capital. Missing/unsafe/zero operands remain unqualified without invented zero results or fabricated unmapped-source counts. Preserve the requested DER labels and merges.

The observed Corporate DOM L2/L3-A/L11-B TOTAL footer display exception is
independent of L11-C. Only exact capture header sets, one complete source footer,
original physical spans, reviewed form/block/label ownership and the matching
reference JUMLAH target may bind: L2 block 1 [1,5,1,1,1] / A9:F9,
L2 block 2 [1,5,1,2,1,2] / A22:F22, L3-A [1,4,1,1,2,1] /
A4:E4, L11-B debt block [3,1x13] / A13:C13, L11-B capital
block [1x14] / A23 and L11-B borrowing-cost block [1x5] /
A32. L2/L3-A source A prefix must be literally blank before TOTAL;
L11-B has literal TOTAL in its first cell. Do not accept lowercase,
altered colspan/prefix, unapproved form, truncated body, additional footer,
or source mutation. Audit unmapped counts remain truthful. L3-B has a separate
capture-completeness gate and its verified partial rows may not be certified
as a complete table. DER may reference only successfully written, safe
captured debt and capital averages with nonzero capital; never derive from
fabricated zero/default values.

Latest approved corporate clean presentation: Induk now uses the operator-approved two-column layout and L8 the approved three-column table, with only static captions/styles in source. This supersedes the earlier generic-Induk restriction. Induk/L1-D/L8/L9 also omit redundant raw display appendices, retaining checkpoints and truthful unresolved counts. Compact only known template body ranges to populated captured rows (zero and False are content); keep one body slot for an empty table, intentional separators, headers, captured totals, merges and styles. Map before compaction and move verified DER references with both removed and inserted rows. L1-D omits its first three title/identity rows plus the empty row before its first header; metadata remains in checkpoint/proof. All corporate accounting defaults to zero decimal places, including existing reference accounting cells and newly bound monetary cells; retain exact stored numeric values without rounding. DER ratios and percentage displays keep their existing two-decimal formats. These are presentation exceptions only; native eligibility and capture/PDF completion gates are unchanged.

Owned L8 DOM capture records raw body cells, colspans and rowspans atomically under the exact `rshshr-citr-l8-form` / `rsh-citr-l8-form-grid1` owner and observed group. Single-page `[1,2]` heading cells may merge B:C; ordinary cells and footer remain three columns. Reject contradictory/missing span proof, foreign ownership and unsupported rowspans; never pad legacy two-cell rows or infer their columns from labels/positions. Preserve raw captures and unresolved counts. The approved Induk presentation uses populated C/D/E/F section headings and one blank separator after identity, safe numeric monetary slots with zero-decimal accounting, literal identity/choice fields, the tariff caption without its numeric choice prefix, and the reviewed title/borders/width. L6/L8 use the approved thin borders. Resume Audit gives mapping counts a dedicated field/table/row header without changing inventory headings, existing row markers, PDF links or completion semantics.

The reviewed Induk C-section binds its two additional monetary amounts only by
the exact group, blank field name and full captured question caption, separately
from the similarly named radio choices. Keep duplicate/foreign/unsafe bindings
unresolved. Only populated groups receive section headings; the C heading is
unbordered and D/E/F headings use horizontal rules. Keep the approved tariff
position at the end, first captured L9 total bold, and the empty L10-C monetary
body slot in zero-decimal accounting. Reviewed L2/L3/L6/L8/L9/L10-A omissions add
`reviewed_redundant_fields`/`reviewed_redundant_tables` counts to mapping reports
and an Audit note; those counts remain included in unmapped totals and never
promote COMPLETE. New DOM business-field capture excludes actual paginator
descendants. Never classify legacy unnamed values as paginator proof. The three
reviewed-but-unqualified L11-B unnamed controls retain their unresolved counts
until informative source evidence is available; preserve DER availability gates.
Recovery fixtures use a two-second synthetic budget with a slow healthy read,
failed middle panel, later-panel recovery and Stop propagation. Production's
shared 30-second readiness deadline and diagnostic budget are unchanged.

MPN published proof also retains qualified-row original response hashes and
page-local indices, including duplicate occurrences, without private paths or
raw bodies. Reconcile those bindings against held original pages. COMPLETE
requires exact occurrence/coverage reconciliation; PARTIAL may retain only a
proved processed prefix when a capture budget stops processing. Audit reports
requested mode, qualified DOM/JSON rows, excluded/unresolved/duplicate detail
counts separately, plus held details not yet processed at a partial budget.
Preserve absent legacy counters as blank rather than guessing.
Accounting's route owner may mount after DOMContentLoaded: wait inside one
45-second Stop-aware deadline before requiring uniqueness/visibility. Unsupported
detail DOM shape/readiness uses the complete owned JSON detail inventory; dialog,
paginator, source and identity contradictions retain their independent gates.

## Issue #143 diagnostics boundary

A confirmed visible Coretax warning containing the fixed phrase "pola akses
menyerupai bot" at an SPT inventory/detail recovery boundary is a portal block,
not a timeout or user cancellation. Use the trusted origin and visible
non-grid warning controls only; do not infer automation detection from a bare
403/429, navigation failure, or hidden text. Emit only fixed
`portal.access_blocked` reason/point/stage and bounded counters. Stop takes
priority. Unwind capture without fallback or further navigation after
confirmation, preserve durable checkpoints, leave the aggregate incomplete
and report BLOCKED (CLI/worker exit 3); do not publish or seal COMPLETE.
This first scope does not classify every login, MPN, PDF or network failure.
Do not alter automation fingerprints, access limits, or challenge handling.

MPN detail-readiness refusals may report `mpn.detail_readiness_failed` only
from the existing dialog/title/grid `_ready_one` ambiguity/deadline checks.
Use fixed `mpn_ui_stage`, last observed readiness state and refusal categories,
the bounded remaining budget at that call's entry, and elapsed call time.
Reuse only count/visibility results already read by the control gate; pending
Document identity remains unobserved. Do not probe DOM after refusal for logging,
read business values, log selectors/URLs/messages or retain a locator/exception.
Stop and callback-pumped safety failures keep precedence. A final visible
observation after the shared five-second deadline still refuses capture.
Selectors, RPC/action order, dialog ownership, whole-detail JSON fallback,
TLS/catalog/source, PARTIAL and publication gates remain unchanged. Diagnostic
categories do not establish the actual live cause or authorize a repair.

Corporate native refusals may emit only the finite observer-stage enum and a
bounded tab ordinal before the existing whole-record DOM fallback. MPN capture
failures may emit a finite collection-stage enum and sanitized exception
type/frames. Issue #143 follow-up L3 subreason is a second, fixed allowlisted enum on
observer refusal; it must not expose request fields, hashes, labels, DOM content
or asset metadata. The MPN Search action may receive a bounded single-click
timeout (5 seconds maximum within the existing 45-second preparation deadline),
while all other control action budgets remain unchanged; never retry an actual
click after a timeout because dispatch is uncertain.

Post-merge Issue #143 diagnostics split L3 MAIN source digest, VENDOR source
digest and exact two-table count into separate finite `corporate_l3_reason`
categories. Never emit the observed hash, table contents or source identifiers
in logging; on refusal, continue whole-return DOM fallback without weakening
custody. The MPN `accounting_type` mismatch records only catalog-projection
provenance as a fixed enum, not the code/label/DOM value. It is not permission
to replace source labels, repair catalog mappings or click detail under
`MpnSafetyError`.

The general DOM table collector uses a 180-second elapsed budget per table,
checked before each additional page action. Preserve the Stop-first rule,
original owned paginator checks and individual browser timeouts, retain
already captured rows only as PARTIAL, and keep the first failure reason
when row-count reconciliation also disagrees. This is not a hard interrupt
for an in-flight browser action or a reason to increase other timeouts.

Issue #143 follow-up logging preserves the original MPN unfiltered
nonzero non-cancelled Debit source-query predicates. On failed preparation, record only
finite source-request filter categories and the inspected period-clear
control's presence class. Do not log filter names/values, claim that the
clear action succeeded, invent a control, accept a filtered list or
increase the two owned Search attempts. L3 failed two-table count gains
a fixed `zero`/`one`/`more_than_two` classification without changing
its admission rule. Elapsed DOM table budget may log a fixed action-stage
category and already captured page count without retrying a paginator
click, changing elapsed policy, or promoting PARTIAL.

For Issue #143 live follow-up after PR #150, classify only owned original
MPN reference GET readiness as accepted, observed-but-unbound, or not observed.
These diagnostics never trigger a new reference request; only the separately
approved bounded adapter acquisition above may do so. Never infer a catalog from cache or map a
display label to an unproved code. If the sole mismatched field is accounting
type and no original code inventory exists, refuse as MpnUnsupported rather
than claiming a known contradiction; no detail click. Independent identity
contradictions remain MpnSafetyError. After a DOM paginator click, bound the
Playwright table DOM read to 10 seconds and the remaining per-table deadline;
a timeout retains only preceding verified pages as PARTIAL and never retries
the dispatched click. Classify additional L3 form tables against both
source-reviewed grid owners as hidden/visible extra or unproved pair; retain
the exact two-table native admission requirement on every branch.



These fields are diagnostic evidence, not capture proof: preserve
every original source pin, privacy/identity gate, Stop, checkpoint and PARTIAL
outcome. Never log tab captions, URLs, taxpayer values or exception messages.
See `docs/diagnostik.md`; synthetic tests alone do not certify the live case.

## Verification

Capture table/panel/view failures and the inventory catch use only fixed
`capture_timeout`, `capture_safety_refusal` or `capture_failed` messages. Keep
their existing PARTIAL/Stop/filter/PDF behavior and later-panel recovery.
Diagnostic `error=exception` uses the closed type/frame sanitizer; never replace
it with arbitrary exception class names or serialize exception text. Optional
diagnostic root lookup, including RuntimeError and logging OFF, cannot prevent
CLI execution. Keep old private checkpoints readable.

The source-proven full L1-D profit table has35 slots including account5322.
Its approved34-slot reference may grow only at the verified internal account
position after exact component/group, ten-column, account/group sequence and
reference-merge checks. Plan against copied post-growth merge geometry before
mutating the sheet; retain existing totals, subsequent blocks, styles and final
compaction. Do not append5322 after totals or change the sanitized resource.

Optional `component_lifetime` evidence belongs to the capture manifest only.
For the reviewed ordinary corporate SPA branch, start at one visible submitted
list owner before the inspected View, in the owned Service-Worker-blocked
context. Retain the original Document and exactly one selected `?view=true`
main-frame transition; observe the unique corporate owner and recheck before
sealing. Known document/route detours or the exact financial replacement POST
remain fatal. Record only the replacement veto, never its body or headers.
Unavailable evidence leaves the new dependent branch unsupported. Bind each
replayed fact to the attempt, record and literal source/detail URLs; reject
descriptor overrides and mixed packet evidence. Stop checks surround every
probe and final probes stay inside the existing late-response drain fence.
This metadata alone does not enable L1-D or certify source pins, mapping or PDF
completion.

Native L1-D additionally requires all three loaded corporate/main/vendor pins,
the literal submitted current-View route/model, preceding observed Induk and an
explicit boolean IsMigrated. Keep legacy explicit outer BC04 classification;
only an absent outer key may use exact current MainFormData BC04 with the optional
current-induk-enabled-v1 visibility binding, independently rechecked on the owned
enabled L1-D tab/form/panel before and after observation. Explicit outer null,
wrong/malformed classification, conflicting present current classification and
unknown/missing required proof remain unsupported. Preserve the admitted current
classification's original path and optional marker in projection provenance.
Observe the unique visible L1-D form and all three exact table/component/A-B accordion owners;
require script-provider evidence for every pinned asset, not fetch/preload alone,
and validate the actual table's p-table/first-financial-wrapper ancestor chain;
retain their actual source_structure, headers and footer spans without reading
body/footer values or inputs. Require explicit valid PreviousFormData encoding,
the complete current L1dFormData and the reviewed safe code/mask/total projection.
Bind every projected value to its original response sequence/container/path.
The optional body_layout=absent-5322-34x10-v1 admits only the exact reviewed
account set minus5322, with current-induk-enabled-v1 visibility proof and a
stable owned first-table body of34 visible rows, ten visible unspanned cells
each, observed structurally without reading business values. The pinned
lookup/PrimeNG outlet emits no row for that absent node. Emit34 real rows;
never invent a node, account label, placeholder or zero. Preserve all remaining
source leaves, masks, safe ordered arithmetic and seven/four footer/balance
checks. Retain body_layout and omitted_account_codes separately in projection
provenance, not as fake raw leaves. Other/multiple missing codes, a present5322
with omission proof, unknown/null proof, or changed body shape stays unsupported.
Old missing5322 captures without the new proof remain ineligible. The full
31-code/35-row branch and its dynamic template growth remain unchanged.
Missing proof uses whole-record fallback; known lifetime/encoding contradictions
remain fatal. Replay must retain manifest custody. This branch does not certify
Induk mapping, financial PDFs or other corporate forms.


Ordinary PPh21/Unifikasi grid catalogs and corporate COUNTRY_CODE must reproduce
the pinned full-catalog cache order before grouping by Code or selecting a
version. Default to stable ascending literal UTF-16 CodeDescription order. Only
the first raw Details row can trigger parsed ParameterData.DisplayIndex through
the exact `"DisplayIndex":` substring. The supported triggered subset is one
homogeneous family of safe JSON integer literals or literal UTF-16 strings;
malformed, mixed, coercive and unsafe keys remain unsupported. Preserve original
rows, duplicates, candidate evidence order, ParameterData and selected raw paths.
PERIOD/model dropdown uniqueness and the owned attempt-clock stability rules
remain separate. Sorting does not authorize cache reads or extra requests.
Check every explicit catalog/detail language contradiction before unsupported
shape/order fallback, including packets without observed forms. PPh21/Unifikasi
ordinary duplicate-Code catalogs additionally require positive Induk
`reference_order_build` custody for the exact reviewed loaded vendor digest.
Pure projectors only declare the dependency. Observe the optional proof once
through the existing bounded asset reader; never fetch an absent asset. Any
present invalid proof is unsupported, while missing proof preserves legacy
unique-Code compatibility. Retain the verified digest with selected provenance.
For this optional vendor proof, a resource entry must be script-initiated or
the exact script must be connected. Fetch/preload-only entries are insufficient;
keep this stricter check and hashing in one evaluation without changing the
generic source reader's existing contracts.

Submitted corporate L7/L11-C semantic proofs accept only the literal selected
query-free legacy route or that exact route with `?view=true`, matching the
inspected submitted-list View. Keep the proof route exactly equal to the captured
frame; other query spellings, history routes and identity conflicts retain the
existing rejection rules.

Native current-only L11-A uses the separate corporate-l11a-v1 proof, the exact
three loaded provider pins, fresh owned submitted ?view=true lifetime, preceding
Induk and numeric1 IsDeclareEntertainmentExpense in outer/current MainFormData
for legacy proofs. The same optional current-induk-enabled-v1 visibility binding
permits only an absent outer flag with current numeric1 and the independently
rechecked enabled exact L11-A form; all other explicit flag types remain unsupported.
Require explicit PreviousFormData encoding with absent/null L11A predecessor.
Observe all five exact grid/ui-grid/p-table/form and group/header owners before
and after the four owned paginators, including the nested IV/IV.A offline table;
read no DOM business values. Bind the four complete Data/TotalRecords inventories
with the exact inspected seven-field requests, Rows10 and empty SortField.
Closed reference admission adds only the five inspected L11-A singleton GETs
and the literal ordered DEDUCTION_METHOD,TYPE_OF_FULFILLMENT pair. Bind unique
catalog types while preserving original Payload/catalog/detail indices and
ordinary ordering/version proof. Never force-fetch a missing catalog. Preserve
fatal identity/snapshot/query-count checks before fallback, even unbound, and
compare full typed same-kind catalog content across admitted endpoints before
projection, retaining numeric lexemes, metadata and duplicate order. Matching
singleton/pair overlaps may bind all four-to-six original reviewed routes; require
every observed L11-A catalog route and its exact successful sequence set, select
the earliest original sequence per kind and preserve all contributing route
provenance. Failed/unbound secondary sources cannot be hidden behind a matching
catalog. L11-A refusals expose only fixed corporate_l11a_reason categories. The
catalog type must be requested by that exact endpoint; a wrong marker remains
unsupported source shape rather than establishing a new catalog identity.

The separate `corporate-l11a-entertainment-only-v1` proof is offered only when
the owned observer sees no L11-A catalog request. Admission requires zero bound
or captured L11-A catalog packets, explicit original `Facilities: null`, a
nonempty verified Entertainment grid and verified zero totals and empty Data
for the other three active grids. Keep the original provider, route, form
lifetime, query, count and recap checks. Preserve Entertainment duplicates and
order, retain whole-record fallback for incomplete or unsupported evidence,
and leave IV.B unmapped under the existing template contract.

The opt-in CLI `--diag-l11a-catalog-timing` adds one temporary listener in a
fresh Corporate JSON-only run and only with diagnostics active. It counts
exact reviewed, no-body L11-A GETs from top-level frames in the CLI-owned
browser context. The observer attaches before authentication and changes
stage immediately before dispatching the first inspected View. Each stage
reports only a fixed category and a count capped at 10,000. No dispatched
View omits the after-View stage. Unreliable observations report unavailable.
Remove the listener on every exit. Diagnostic counts never bind a source,
trigger a request, or authorize a view or completion.
The opt-in `--diag-l4-catalog-timing` uses the same listener, owned-browser
scope, View boundary and failure behavior. It counts the two reviewed L4
singleton GETs independently by kind and stage. Both flags may share the
single listener. Only the fixed stage, L4 kind and bounded count may be
reported. When `corporate.l4_catalog_acquisition` appears, the timing counts
can include downloader-issued GETs alongside portal-issued GETs.

The separate `corporate-l4-reacquired-v1` capability permits one same-origin
no-body GET per missing canonical id-ID singleton (`TAX_OBJECT_CODE` and
`INCOME_EXCLUDED_FROM_TAX_FOR_CIT`) in one eight-second transaction budget.
Poll a private renderer task with Stop and a host monotonic deadline; attempt
abort and disposal on every exit. The browser timer independently aborts
pending fetches. Individual stalled driver RPCs are not a hard host wall-clock
or instantaneous Stop guarantee.
Require the same owned, Service-Worker-blocked browser context and submitted
Normal L4 form after Induk, the inspected populated row structure, loaded
CIT/MAIN/VENDOR pins, id-ID/Asia/Jakarta, and continuous capture Document and
route. The acquisition reads neither storage nor business DOM values. Never
duplicate an observed request, follow redirects or retry a failed acquisition.
Limit each active original body to eight MiB at both the renderer and collector.
Seal the manifest-owned endpoint and sequence only after retaining the unique
original packet with a successful envelope. Live and held replay require
the single original successful packet for each acquired endpoint and preserve
all existing label, clock, count, identity, full snapshot and final-drain gates.
Keep empty and passive-only proof contracts and whole-record fallback on
unavailable acquisition. L10-A and other consumers retain their own admission
contract. Controlled comparison is sample evidence, independent of live
application acceptance of the implemented capability.

The separate `corporate-l10a-reacquired-v1` capability permits one same-origin
no-body GET per missing `TRANSACTION_TYPE` or `PRICING_METHOD` id-ID singleton
in one eight-second transaction budget with the same host polling, Stop, and
renderer abort/disposal rules as L4. The capture must already retain
a successful original `COUNTRY_CODE` response from the portal or an earlier
independently admitted form. L10-A cannot dispatch `COUNTRY_CODE`. Require a verified loaded CIT/MAIN/VENDOR
provider set, submitted Normal route, preceding Induk, the enabled populated
L10-A owner and its original flat grid structure, id-ID/Asia/Jakarta and the
capture-owned Service-Worker-blocked Document. Never follow redirects, repeat
observed requests, retry a refusal or read browser storage or business DOM
values. Cap each original body at eight MiB. Seal the exact acquired endpoint
and successful sequence with the earlier country sequence in `l10a_acquisition` under the manifest-owned provider
fact. Final drain drops an unsupported tentative receipt. Other forms must
skip retrying an endpoint L10-A attempted. Live projection and held replay
require each claimed endpoint's unique original packet. Keep the passive and
empty capabilities, grid index and
pagination rules, exact source values, and the two unresolved template header
slots. Unsupported acquisition retains whole-record fallback or strict PARTIAL.

Count queries include endpoint and every field except First. Scope L3/L11-A
auxiliary exact-set checks to each form's endpoints without admitting unrelated
responses. Keep all twelve IV.B fields canonical and unresolved; template,
monetary formats, native eligibility/PDF gates and the explicit
`spt_desktop.runtime.WORKER_FILES` allowlist stay intact.

The pure L8 helper alone grants no native admission, observation or transport.
Its supported ICT_RCIT/id-ID branch requires
matching original numeric literal main/outer years 2020..2100, explicit unsigned
nonnegative safe integral operands, turnover at most 4.8 billion and zero main
research. Translate Decimal conversion failures to the same unsupported-input refusal
inside the L8 guard; never broaden that catch to other projections or controls.
Reconcile captured shares with the thousand-masked main taxable input,
captured 11%/zero taxes and the reported total; never replace a mismatch. Keep
eight physical body rows, original spans/captions, one footer and typed source
provenance, including both captured tax operands supporting that footer. Retain
optional numeric/null ExchangeRateValue as unused parent-control evidence only.
Caller must prove unchanged original CurrentFormData.MainFormData operands equal
stable final inputs and that the effective grid rate remains 1. A fresh grid on
an uninterrupted Rupiah route has that conditional source invariant; it is not
proved by the parent's saved exchange control. Native lifetime, dependency-cache
visibility, main recalculation, async readiness and final callback proofs remain
separate. Preserve the approved renderer/template, the explicit
`spt_desktop.runtime.WORKER_FILES` list and PARTIAL gates.

The separate native L8 branch requires loaded corporate/main/vendor script
providers, id-ID/Asia/Jakarta, the literal submitted selected `?view=true` route,
preceding observed Induk and both the existing component lifetime and optional
manifest-owned `corporate_l8_lifetime`. Arm structure-only history before View
with no corporate root or L7/L13A/L13B host anywhere, including hidden nodes.
Retain the unique root identity; any removal, replacement or duplication is
fatal even after reinsertion. Dependent hosts seen transiently remain unsupported.
One bounded 4096 record/node observation budget may refuse proof; it grants no
business-value read. Final history sampling stays inside the late-response fence,
and observers/handles are released on cleanup. Missing proof preserves legacy
fallback; present malformed, unbound or mixed proof remains fatal before fallback.
Keep strong facts on the manifest only, never response descriptors, and retain
their exact attempt/record/source/detail binding during held reads and replay.
The admitted original main/outer subset has exact TX03 rates, numeric literal
annual 1/12 bounds, explicit null PreviousFormData/LastSubmittedFormData and
numeric literal zero on both owners for IsCarriedForward, IsNetIncomeReduction,
IsInvestmentOtherIncome, IsGrossIncomeVocational and IsGrossIncomeResearch.
Current L7/L13A/L13B roots must be absent, not null. Require nonnegative safe
integral net income, identical fiscal net, zero captured reduction/vocational/
carry/research totals and the exact thousand-truncated taxable input. Copy only
reconciled original L8 values and preserve every contributing raw input path.
The fresh Rupiah grid keeps internal rate 1 despite asynchronous parent rate
references; do not fetch references, inspect Angular state or use a quiet timer.
Other source/lifecycle branches retain whole-record DOM fallback. Capture,
mapping, financial PDFs and live acceptance remain independent gates.

Approved compact Masa presentation: bind against original reference coordinates,
then remove only declared empty body capacity. Keep populated rows (including
zero and False), one body slot for an empty table, intentional separators,
captured totals, merges, styles, row dimensions, widths and page layout. PPN
Induk omits original blank rows 8 and 25. PPh21 L-IA/L-IB omit one extra blank
row before the first header; reuse external group/footer separators rather than
adding a duplicate spacer. L-IA verified percentage points become safe numeric
Excel fractions with a 15-digit precision guard; invalid values stay literal
and unresolved. PPN/PPh21 accounting defaults to zero decimals without rounding
stored values. Checkpoints, proof, native eligibility and PARTIAL gates remain
unchanged. Binding tests can isolate original geometry; independent saved export
tests must exercise final compaction without suppressing it.

PPh21 L-IA dan Unifikasi DAFTAR-I memakai parser persentase bersama di
`coretax_template_cells.py`. Blank tetap kosong; hanya angka biasa atau
digit ASCII dengan koma desimal opsional dalam rentang 0–100 yang boleh
menjadi pecahan numerik. Periksa maksimum 15 digit koefisien sumber sebelum
pembagian, kesetaraan desimal setelah konversi float, dan batas minimum
normal Excel untuk hasil nonzero. Underflow, subnormal, dan presisi tidak
aman tetap literal dan unresolved; jangan mengubah checkpoint atau grammar
persentase Badan yang terpisah.

Create a local `.venv` with the production CPython/GIL pin in `spt_desktop.runtime.PYTHON_PROFILES`. Install the resolved test environment using `uv pip sync --python <venv-python> --require-hashes --only-binary :all: locks/test.txt`; use `locks/build.txt` for packaging. Run `python -m pytest tests -q` on Windows with a dedicated scratch `--basetemp` outside the repository. Linux can run the reviewed portable subset through `-p scripts.ci_tests --ci-workload portable`; Windows runs the full suite. Browser tests use isolated local synthetic HTML fixtures and an installed Microsoft Edge; they are not live taxpayer tests. Verify changed behavior, output counts, literal source text and links before committing.

For this user-authorized work, pytest, product imports, native/Tk/browser fixtures, source/frozen self-tests, builds and EXE execution are GitHub-runner-only. Local AST/source checks and artifact hash/metadata inspection are not execution evidence. Do not modify user-owned CI merely to obtain GREEN. Bind claims to exact head/merge tree/run/artifact ID and preserve recovery work.

Use an existing saved JSON capture for offline export/layout checks when appropriate, but keep that capture and its generated files outside version control. Review `git diff --cached --name-only` and staged content for private data before any push. Preserve the existing LICENSE.


## Desktop boundaries

**Coretax KKP Generator is the explicit write exception.** Run a creation
batch from Tools in its own worker using the configured Satu Kemenkeu login
and an owned browser. Since the owner-approved change of 14 Dec 2026 the
worker creates and reconciles rows only through Coretax's own working-paper
API (`spt_desktop/kkp_api.py`); the former click-based Membuat path, its
verifier tab and grid scraping were removed. The decision followed a live
read-only inspection and one owner-authorized live create.

**Binding (`spt_desktop/kkp_browser.py`).** Authenticate before visiting the
exact operator-provided HTTPS Komponen yang Disematkan case route. Bind the
reviewed same-origin closing-conference working-paper iframe to the same case
UUID and component record, and refuse another case, a second iframe or a
changed route. Wait up to 45 seconds for one exact visible and enabled
**Buat Kertas Kerja** action in that iframe as evidence that the component is
ready: accept the reviewed ID and accessible name, or the exact visible caption
on a native non-submit button outside a form beside the visible list grid.
Refuse ambiguous candidates and show an action-specific blocked message when
it cannot be verified. Deletion waits for the unique visible reviewed
overview grid so a closed case can still report its read-only refusal.
Recheck the case route and the iframe
binding before and after every API call. Log only fixed load-step timings and
fixed refusal reasons.

**API calls.** Every call runs in the bound iframe through one fixed page
script limited to the reviewed routes: `generalInformation/view`, reference
data (`RETURN_SHEET_TYPE`, `WORKING_PAPER_TYPE`,
`WORKING_PAPER_TYPE_TAX_OBJECT_TYPE`, and only the requested `PERIOD` codes),
`workingpaper/getByCase`, `casecontext/update` (only the form's default
`WORKING_PAPER_CONTEXT` when the case lacks it), `workingpaper/create` and
`workingpaper/delete` for the selected draft described below. The
script reads the same-origin session bearer token in the page and computes
Coretax's `X-DGT-CODE` body checksum exactly as its interceptor does (verified
against live headers). The token never reaches Python, logs, files or process
arguments; a missing or expiring session blocks before anything is sent. No
other Coretax API write is permitted.

**KKP catalog refresh.** **Update Jenis KKP SPT Coretax** uses the existing
case URL in the KKP window and the same owned login and binding in a read-only mode. The desktop
submits all supported taxes for the current calendar year independently of the
Generator's selections. Build worksheet/object captions from reference data
with the creation form's own filters (tax-return list, worksheet code, valid
dates), whitespace-normalized and unique; skip worksheets without objects and
refuse malformed or ambiguous data. Save only the complete refreshed options and
never request consent or create a working paper. Ship the reviewed generic
captions as a versioned bundled catalog; a successful refresh replaces the
complete list per selected tax in the local cache, missing or unreadable
entries fall back to the bundled list and a failed refresh keeps the previous
choices. Do not put case URLs, taxpayer identities or credentials in either
catalog.

**Read-only inventory.** **List KKP yang Sudah Ada** uses the same case URL
without tax/period choices. Bind the overview, read the case and entire inventory,
refuse a foreign taxpayer or malformed source, and display caption-only rows
including non-deletable drafts. Empty inventory is COMPLETE. The job-specific
private receipt is bound by digest and does not constitute write consent.
Reject inventory packets for a different job mode and write prompts in list mode.
Do not expose source IDs, credentials, case URL or raw inventory in logs/stdout.
Clear failed or stale results. No context update, create or delete.

**Choices and preview.** Choose the worksheet and tax objects upfront in Tools
for selected taxes with catalog entries; open the first checked tax pane when
none is selected and focus an incomplete choice. For a selected tax without
entries, offer the live reference options through the existing worker choice
requests. Warn before starting a worker when no tax type is selected. Resolve
every caption to exact codes from the current reference data; a saved choice
that no longer exists is a stale catalog choice and blocks. Preview one Badan
row for the chosen period range and one row per inclusive month and selected
object for each selected Masa type; period codes are `MMMMYYYY` and must exist
with the exact previewed caption in the active PERIOD reference. For a fiscal
range crossing years, query both year-anchor candidates and require exactly
one matching active code; never split a Badan fiscal range or guess a year
anchor. Inventory/delete previews resolve reversed-month codes by reference
caption, not by inferred year. PPh 21,
Unifikasi and PPN permit any nonempty unique subset, including all objects
offered by the selected worksheet in the current reference catalog. Badan
uses one object. Use Pemeriksaan business process, Audit owner
and blank comment. Require the case business process `AUDIT`, owner `Audit`
and the main case taxpayer; refuse ambiguous client-context entries and the
unreviewed client-context `TIN` taxpayer override. The approved range is at most 12 months. Coretax has no
server-side duplicate check for Audit, so mark existing rows by exact codes
from the complete case inventory and refuse duplicates, rows of another
taxpayer and same-code rows of another business process. A single explicit
confirmation is bound by digest to the displayed batch; distinct approval is
required for another batch.

**Creation.** For each confirmed missing row, re-read the case and require
the confirmed taxpayer identity and AUDIT process, then re-read the complete
inventory and require it unchanged from the reviewed baseline. If the default
working-paper context is missing, initialize it once and revalidate both the
case (including context presence) and complete inventory before creation.
Existing rows share those complete reads. A batch with only existing rows
rechecks the complete list once after confirmation, before reporting
completion. The final successful post-create read covers any trailing
existing rows. Keep Stop checks on the existing-row path and report skipped
rows as verified only after a complete post-confirmation comparison.
The final pre-create `getByCase` read can retry once only when its 30-second
browser timer aborts the request. Each attempt checks Stop, the owned case
frame and the session token, and requires the complete inventory to match the
same reviewed baseline before dispatch. Never retry a write. Send the exact
form payload once with client GUIDs. Accept the row only when
the next inventory differs by exactly one added row with the planned codes,
the case taxpayer and AUDIT. An explicit refusal (HTTP 4xx or
`IsSuccessful=false`) with an unchanged inventory is `create_rejected`; a
server or transport error, an unreadable answer (including a missing or
non-boolean `IsSuccessful` on HTTP 200) or any other inventory change
stops as `result` after a bounded read-only reconciliation window. The server
may replace the base record ID and has kept the owner record ID; neither is
required for acceptance. Stop prevents further writes and does not undo a
request already sent. Record only fixed route/outcome categories, HTTP status,
durations, aggregate inventory counts and whether the owner record ID was
preserved. The case URL and credentials must stay out of logs, process
arguments and source control. This exception grants no additional write,
endpoint or release permissions. Gate runtime with synthetic tests and require
a separately authorized live acceptance on an exact build before treating the
API reconciliation as established live.

**Coba lagi.** Show the action beside the initial preview only after a
confirmed batch exits unsuccessfully and the owned worker signaled it reached
a row's create step. Use the same scope and reviewed worksheet/object
selections in a fresh worker. Read the complete list and validate the same
case, taxpayer and exact ordered plan before requesting new job-bound consent.
Require every row up to the last attempted row to be confirmed present, with
only an explicit create refusal and unchanged inventory allowing that row to
remain absent. A missing row with uncertain disposition holds the batch.
The plan digest and retry scope travel only on private job channels. Stop may
preserve the last create-step marker but may not advance or authorize a write.

**Delete one KKP draft.** In the same owned closing-conference iframe, use
Coretax's reviewed POST `workingpaper/delete` with only
`OwnerDataRecordId` from the selected row's original `OwnerData.RecordId`.
The deployed UI binds that identity to its per-row **Hapus** confirmation.
Admit only a unique, local CREATED Audit draft for the bound taxpayer on an
explicitly open case, with no EWS status or EWS approval and no contradictory
owner status. Require the case's working-paper context and expose separate
refusals for a closed case, EWS approval and absent or invalid context.
Show the selected draft and ask for separate, job-bound consent. A decline
ends the worker as CANCELLED before any further API call.
Re-read case eligibility and reconcile the complete inventory before dispatch,
including an in-memory digest of each original record to detect edited drafts.
Send the delete once, and require an affirmative API response and the complete
inventory to differ by exactly that removed row. Preserve Stop, fail closed on
changed inventory and treat uncertain outcomes as PARTIAL. When only the
selected row is absent and the response did not acknowledge the request, the
terminal and preview state report both facts. Keep private
identifiers and source payloads out of diagnostics and version control. The
read-only source and control inspection did not dispatch a live deletion.

The selection dialog offers All, Pemb. Terakhir, SPT PPh 21, SPT Unifikasi and PPN checkboxes.
They prepare visible selections only and still require explicit confirmation.
The selection reply contains only the confirmed SPT IDs. Tools beside the
result button starts **Unduh MPN** or **Unduh detail faktur** using the validated
NPWP and tax year from the main window. **Coretax KKP Generator** uses its
own case and period fields.
SPT PPh 21 matches exactly PPh Pasal 21/26; SPT Unifikasi matches exactly
PPh Unifikasi (case-insensitive full captions). Both independently combine
with PPN and the latest-model modifier. Rank the whole
inventory before intersecting search results, using bounded recognized original
period/year syntax, never the Tahunan/month display label. Reviewed source codes
and full captions for the same period share a decision key without rewriting
metadata. Badan must be annual January-to-December; Masa must be one month.
Month-only numbers require an explicit valid source year or matching job-snapshot
year. Unsupported periods and contradictory source years stay manual; conflicting
year candidates block automatic ranking for both known groups. Keep tied IDs;
unknown models invalidate automatic ranking for their group and require manual
selection. Filter changes clear presets and selection; manual edits clear preset
indicators, while sorting preserves them. Preserve original-order consent IDs,
Stop/stale-job guards and empty initial selection.

Appportal invoice jobs honor the background setting in a fresh worker-owned
browser. If the background session requires manual login, use a separate owned
visible browser, transfer only cookies applicable to Appportal in worker memory,
close the visible browser, and verify the portal home again before capture. No
CAPTCHA/MFA automation or cookie export is supported. Coretax and Appportal use
separate saved usernames with a single Coretax/Satu password in Windows
Credential Manager. Hapus login removes both entries. Legacy Appportal passwords
are unused. Open Detil e-Faktur CTAS through its inspected portal menu.
For each month and both roles, send one read-only search POST from the owned
portal document using its authenticated same-origin session. Require the loaded
module to offer the selected filters. Encode the six reviewed scope fields
and exactly one empty `kasus` field. Parse only that response's inert HTML and
bind the NPWP, period, ordered headers, and both reviewed CSV controls before
sending either CSV GET. Refuse hidden or unreviewed descendant markup in
bound identity, heading and status text; allow only plain inline formatting
there. For the two populated action cells, the 15 December live diagnostics
showed one nested link per otherwise bound cell. Accept plain formatting or
one inert placeholder anchor (absent/empty href, #, or an exact no-op
javascript literal), containing the entire caption and no other attributes.
Never click the anchor, evaluate its href or derive a request from it.
Foreign targets, hidden content, extra links, nested controls and unknown
attributes remain refusals. Record only the fixed action-markup category.
The actual live href/attributes were not captured; exact-build acceptance
remains required. The seven ordered header captions must match exactly;
only the final Download header may span two columns. Header descendants
may use bounded presentation-only font and typography formatting, but not
hidden content, unknown classes, interactive attributes or layout styles.
Record only bounded header counts, spans, descendant/attribute counts and
fixed refusal reasons on header mismatch, never raw captions or attributes.
The 14 December exact-build live refusal at the header check motivates this
compatibility candidate; actual live markup and acceptance remain unverified.
Use the exact two inspected routes with the original
opaque control tokens. Reject redirects, changed documents or routes, and
recognized filenames that contradict the requested type, NPWP, period, or role.
Recognize only the reviewed attachment filename patterns. Keep the POST and
GETs sequential, check Stop while transfers are pending and while writing
chunks, and enforce the 45-second/1-MiB search and 300-second/256-MiB
download transfer bounds. Use one monotonic download deadline from request
start through chunk extraction, writing and CSV validation; do not publish
a file that exceeds the deadline. No search clicks, download popups, fallback probes,
or cookie export are needed for capture.
Preserve the original bytes of both downloads. Recognize logical CSV
headers with comma, semicolon, tab or pipe, an optional supported `sep=`
directive, and at most one exact title matching the bound download control.
A missing or invalid payload leaves only that file incomplete and still
allows its verified companion. An identity or route refusal remains fatal.
For verified named destinations, build one `Faktur Gabungan.xlsx` workbook
with separate purchase and sales sheets from the held, verified CSV captures in the
same publication transaction. Use the reviewed layout with title at A1, headers
at row 2, frozen header and role-specific widths. Match
`TAX_INVOICE_NUMBER` to `NO_FAKTUR` literally within the same year, month,
and role. Retain each detail row and all unmatched records. Never select among
duplicate invoice candidates, change captured CSV bytes or write source formulas.
For worksheet display, only the reviewed amount columns may receive native
numbers. Require literal ASCII decimal syntax with an optional decimal comma,
at most 15 digits, no signed zero and a lossless decimal round trip. Apply the
reviewed zero-decimal accounting display without rounding the stored value.
The purchase invoice date accepts only a valid day-English-month-two-digit-year
whose year agrees with the capture scope. Both sheets accept valid eight-digit
calendar dates from March 1900 onward for the detail date field. Keep sales
invoice dates, identifiers, unreviewed columns and unsupported number/date values
literal. Reopen the saved workbook and verify sheet order and typed row fingerprints
before suppressing the public invoice/detail CSV copies for COMPLETE captures.
Always publish the audit CSV. PARTIAL jobs keep the verified CSVs eligible for
publication, including on workbook failure.
Audit-only destinations do not receive a workbook.
Never guess opaque download arguments, probe alternate endpoints, or treat an
unknown table as empty. An empty claim requires a verified control-free
`tidak ada data` cell or a reviewed explicit list of other periods with unique
valid months that excludes the requested month. Publish
under `Detail Faktur/<job-id>` within the latest same-NPWP/year SPT result after
checking the held `resume.xlsx`. When no result exists, use the regular SPT
taxpayer/year tree with an invoice-only timestamped run folder. Keep its suffix
outside the SPT overwrite/recovery namespace. If no positively bound name is
available, the explicitly unverified name folder receives only the audit with
PARTIAL status. Keep any captured CSVs private in that case. An incomplete CSV
or interrupted search cannot make the year COMPLETE. Record only fixed failure
stages, bounded structural categories, and sanitized classes in diagnostics.
Keep HTML, tokens, attachment names, and taxpayer values out of logs. Hosted
synthetic tests and exact-build live acceptance must establish their own
evidence for the direct transport. The
Coretax login, selection, workbook, and publication contracts remain separate.

Owned Windows Playwright driver startup temporarily defaults
`NODE_USE_SYSTEM_CA=1` through the stdlib-only `coretax_transport` manager wrapper.
Use existing trusted Windows CAs with the pinned supported Node runtime; do not
disable TLS checks, install/export real certificates, change proxy policy or
mutate machine settings. Preserve every pre-existing explicit value and updates
to a different value; a same-value write during entry is indistinguishable from
the owned default. Serialize nested/concurrent startup and restore the temporary
default on success/error/Stop. Keep CLI/desktop local factory names patchable,
CLI teardown registered before entry, and original context-manager exit
semantics. Register this owner in WORKER_FILES and verify frozen/managed bytes.
The runner's synthetic certificate fixture must remove only its own exact
temporary entries. All source/context/Document/MPN GET and capture/publication
gates remain independent; native trust configuration grants no extra requests.

Literal capture-mode validation belongs to the stdlib-only
`coretax_detail_source` owner. The GUI controller must import without loading
the tax JSON adapter or worker/browser/Excel dependencies. Keep the exact
`str`/`dom`/`json-first` policy, original return value and ValueError text;
`coretax_json.validate_detail_source` remains an explicit same-object export.
Keep controller/App local names and backend call-site namespaces patchable;
re-exporting does not make a later patch propagate to already bound aliases.
Register the common owner in `WORKER_FILES` and verify frozen/managed-worker
resources. This structural boundary is not a measured startup/size improvement
or recovery decoupling; filesystem, source and completion gates are unchanged.

Register the CLI Playwright manager teardown before entering it: initialization
can acquire its driver transport before an error or Stop. Contain early teardown
failures, retain original exit 1/130 and durable checkpoints, and attempt every
later owned cleanup. Never close a reused browser context.

Detail collection records only the existing fixed capture error categories in
run/checkpoint/console messages, never an external exception's text or string
conversion. Retain original safe error type/frame diagnostics, cancellation and
fatal JSON safety semantics. Owned list restoration lives in the same browser
module helper, preserving module hooks, request/page identity, operation order
and all checks before View. Source-only quality inventories use the explicit AST
definitions in `scripts/quality_inventory.py`; their counts are not runtime proof.

Quality tooling is isolated in `locks/quality.txt` from exact
`requirements-quality.txt` pins, checked by the existing all-or-nothing lock
updater and dependency audit. Mypy strictly adopts only the existing stdlib
build identity and UI state owners under Python3.14, without blanket ignores.
TypedDict/TypeGuard describe validated boundaries; runtime JSON/boolean/value
guards stay authoritative and public payloads unchanged. Bandit scans all
root coretax Python and desktop modules; only reviewed source-local rule IDs
may be suppressed with their reason. New subprocess callers, driver cleanup
or source changes need their own review; annotations grant no new permissions.
Keep CodeQL, locked dependency audits, Ruff and full test/build gates independent.

Windows parent-process coverage uses the existing `.coveragerc` and separately
declared line/branch/module/diff floors in `coverage-policy.json`. Before package
build, validate the complete passing serial or explicit two-, four-, six- or eight-shard Windows inventory
for the exact commit/run and each producer's original successful attempt,
and combine only its explicit raw-data slots. A partial Actions rerun may reuse
unchanged successful producer artifacts from an earlier attempt of that **same**
run and commit, but only after binding each slot to its actual originating job
and exact inventory/coverage artifact. Replayed job metadata does not prove
a rerun; a genuinely failed or newly executed producer with missing evidence
cannot fall back to an older successful artifact. Keep exact Python/matrix
mode, source-head, job/attempt, artifact ID, digest, size and expiry constraints;
each original inventory's embedded attempt must match its selected producer.
The package's own build-info and readback remain tied to the **current** attempt.
Never use portable-only, old, unrelated-run, failed or missing-shard data as representative
acceptance. Changed excluded or unmeasured production lines remain refused;
percentages use exact integer ratios.
Pure comment-only files leave the diff budget only after complete non-comment
token equivalence; retain indentation, statement boundaries and all code tokens.
Mixed/new/code-changing files remain conservatively counted. Keep native/browser/Tk
and in-process
worker coverage distinct from unmeasured isolated worker/bootstrap subprocesses
and browser JavaScript. Preserve runtime isolation and all independent security,
source/frozen, bootstrap, inventory and publication gates. Enumerated security
behavior acceptance is documented in docs/audits/2026-10-29-windows-coverage.md;
it is not a claim of all-source100% or live acceptance.

CLI live failure/Stop recovery writes only a normally validated PARTIAL run.json
after the existing checkpoint/physical-workbook scope and selected-JSON checks,
through the existing guarded atomic checkpoint; never retry save_output from
an error handler. Invalid runs and storage failures preserve the last durable
checkpoint and existing workbooks. Keep fixed public/checkpoint error messages
and sanitized diagnostics. Close every CLI-owned page/context/driver in reverse
ownership order, including after failed acquisition; never close reused external
contexts. Ordinary cleanup failures cannot mask an active error or Stop, and a
cleanup failure after normal work cannot report CLI success. Stop during cleanup
or checkpoint recovery retains exit130; ordinary failure retains exit1. These
rules do not weaken capture/custody/publication checks or alter desktop outcomes.

- The bottom-right bug-report contact uses its own 12-point font and retains wrapping and bottom-right placement. Compact windows reserve enough vertical space for the summary and initial inputs; retain existing horizontal wrapping measurements. Source/frozen self-tests verify its effective font size and real geometry; do not enlarge shared caption/status styles to achieve this.
- The SPT selection list uses presentation-only period captions: exact case-insensitive PPh Badan displays `Tahunan`; recognized monthly numbers, same-month period codes and Indonesian month/year captions display the month name. Ambiguous periods remain literal. Preserve original metadata, checkpoint/export periods, identifiers, search by source values, original chronology keys and inventory-order consent IDs.
- The GUI is a thin stdlib/Tkinter launcher. Do not import Playwright/openpyxl into its process; prepare the isolated worker with uv and copy only `spt_desktop.runtime.WORKER_FILES`. Update both that explicit allowlist and `spt_desktop.diagnostics._RUNTIME_RESOURCE_NAMES` when adding worker modules; keep the equality regression test green and never recursively package workspace/profile/output directories.
- The Windows GUI sets the default process-token owner to the token user before creating diagnostics or workspace files. Under the instance lock, normalize only allowlisted generated cache paths with existing WRITE_OWNER/WRITE_DAC access and fully inherited DACLs. Re-submit and verify the exact inherited DACL during file-only ownership changes; never grant privileges, edit ACEs, mutate directory ACLs, follow aliases/hardlinks, or recursively change private workspace/dependency trees. Resource and ready-marker verification remains mandatory before worker execution.
- The GUI owns a **minimal subprocess environment policy** in `spt_desktop.runtime.worker_environment` and `bootstrap_environment`. Do not forward `os.environ.copy()` to the worker, Python probes or uv. Retain only approved Windows OS/profile/temp paths, HTTP(S)/SOCKS proxy, and certificate trust variables; force fixed safe Python startup settings; exclude inherited Node/Playwright/Python debug/preload controls and external uv index/config flags. Synthetic tests must verify unsafe injection denial and supported corporate proxy/CA compatibility. Never log proxy/CA environment values. See [worker environment policy](docs/worker-environment.md).
- Windows Job Objects must contain suspended children **before** resuming them; uv-created virtualenv Python launchers can spawn an interpreter before Python code runs. Preserve start authorization, cooperative cancellation, 15-second forced owned-tree cleanup and main-thread-only UI callbacks. Success requires terminal COMPLETE, matching exit code, verified output and completed owned cleanup—not a zero exit alone.
- Saved credentials belong only to Windows Credential Manager and exact approved origins. Never print fill exceptions, inherit Playwright credential-debug flags, guess login actions or click generic form-submit controls. Require inspected sign-in intent and no unknown challenge/fields; otherwise manual visible login. No MFA/CAPTCHA bypass.
- Application-owned CLI and desktop download contexts explicitly use browser locale `id-ID` and timezone `Asia/Jakarta`, matching the reviewed Indonesian display/date consumers. Keep service workers blocked and native observer environment checks strict. External reused browsers retain their own environment and unsupported environments use explicit whole-record DOM fallback; never infer the browser locale from the workstation or portal URL.
- Exercise both source and frozen GUI self-tests without real accounts. The Windows CI artifact must be read back by exact run/commit/artifact ID before reporting build success. Do not include private diagnostic logs or local test tax output in artifacts. Preserve source-level COMPLETE/PARTIAL checks and relative Excel links when staging/publishing to Known Folder Downloads.

Schema identitas build dimiliki `spt_desktop.build_info.is_valid_build_info`
dan dipakai bersama oleh producer/validator CI serta reader runtime. Tetap
gunakan tepat empat field, schema integer 1, commit heksadesimal kecil 40
digit, run ID positif 1–24 digit ASCII, dan run attempt integer 1–1.000.000;
boolean dan field tambahan tidak valid. Runtime tetap mengembalikan `None`
dan diagnostik unknown untuk metadata tidak sah; CI melempar `ValueError`
sebelum menulis metadata. Pertahankan pemeriksaan file dan pembacaan terbatas;
modul bersama ini hanya boleh bergantung pada standard library.


Issue #143 round 5: the MPN period-clear lookup is scoped to exactly one
ui-grid that owns the single proven list p-table; its clear control may be
a table sibling but never a document-wide query. A clear click is never
proof of unfiltered source: observe the next same-owner POST and require
the original exact nonzero non-cancelled Debit query before any detail. Reject
missing/ambiguous controls. Corporate table cell text uses a read-only
TreeWalker instead of deep-cloning each cell; the old extraction semantics
must be tested on synthetic browser fixtures, including controls and hidden
caption labels. Corporate L3 visible-extra ownership is diagnostic-only
within the owned form and cannot relax native admission or source pins.


Issue #143 overwrite follow-up: classify a time-bounded operator selection
or overwrite request that receives no on-time response as ConsentTimeout
(BLOCKED exit 3), not a tax DOM or network ERROR. Never infer affirmative
overwrite permission, publish without a valid reply, extend the consent
window, or emit private file names/paths. Finite diagnostics distinguish
controller consent.requested, mapped and actually viewable overwrite modal
consent.dialog_presented, confirmed consent.replied, and worker
consent.timeout. A Map event is not proof the operator saw the window;
preserve the existing safe decline focus, cancellation, Stop, checkpoint
and publication guards.


Issue #143 round 6: observe only an exact method/frame/resource/URL
reference GET during owned session *preparation* to distinguish early
request timing; do not bind early bytes, re-fetch, use caches, relax pinned
catalog or source identities, or infer a label. The temporary request
listener must always be removed even on navigation/Stop failure.
MPN parent mismatch diagnostics may report a fixed second category and a
hard-bounded 1..7 mismatch count; never reveal actual values, code labels,
amounts or source payload, and keep all no-click identity gates.
Corporate pagination STATE_JS uses all rows' textContent to avoid
repeated forced layout; TABLE_JS extraction, Stop, action count, timeout,
row/coverage reconciliation and PARTIAL remain unchanged.


Issue #143 round 7: after repeated 500-row L3-B post-pagination
timeout on live build, bound the inspected original Corporate L3-B
paginator option to <=100 instead of 500. Reconcile every row/page,
source total and Stop; never manufacture page queries, retry an
uncertain paginator click, bypass per-table 180s deadline, or promote
PARTIAL to COMPLETE. No unreviewed table/source admission. Passive
MPN reference URL variant telemetry classifies only original GET
xhr/fetch in the owned main frame under the same exact origin and
reviewed reference prefix; a variant is never bound, fetched, logged
as URL/bytes or used as a label. Report a fixed third parent mismatch
category without values and preserve fatal mismatch identity gates.
Except for the separately source-proven overseas-control table below, a visible
third L3 table must refuse native JSON and use the original whole-return DOM
fallback. Use hosted synthetic Edge tests and require
separately authorized live acceptance on an exact matching build.

Issue #143 round 8 (historical): 250-row pagination was not yet live-approved
without build-matched measured evidence. The build then kept Corporate L3-B
at 100 rows and the 180s per-table safety deadline. Emit bounded per-page DOM timings without
source contents; route-shape MPN diagnostics must not admit or replay alternate
reference GETs, relax catalog/script pins, or permit Detail on mismatch.
Only GitHub-hosted CI runs the browser/integration tests.


Issue #143 round 9 (31 Oct live): 100-row L3-B took 182.87s,
verified 41/47 pages and remained PARTIAL. Only the narrowly owned
form L3/grid2/group-B UI paginator may choose inspected <=250
options, never 500. Verify the active limit before capture; absent
bounded options must refuse rather than retain a larger page size.
Other tables remain <=100. Keep original 180s deadline, Stop, one
verified click per page, source-total reconciliation and PARTIAL on
exhaustion. Record privacy-safe click, state-poll, idle, state-check
and DOM-read timings for verified pages; no values/URLs in logs.
Synthetic tests do not establish live acceptance.


Issue #143 round 11 (31 Oct): post-click Corporate paginator `STATE_JS`
polling or revalidation timeouts keep the previous verified page/rows as PARTIAL.
Emit only fixed `table_state_stage=poll|verify` and bounded numeric timing;
do not retry an uncertain paginator action or relax Stop/source-total gates.
The `STATE_JS` full-row text change detector remains intact; the Playwright
locator-evaluation timeout does not bound execution time of `TABLE_JS`.
No claim of live completion follows from synthetic timeout regression tests.
A post-`TABLE_JS` timeout may probe locator attachment for at most 1000 ms;
`table_locator_state` is after-failure diagnostic evidence only, never a
reason to accept rows or retry a click. Preserve original timing before the probe.


Issue #161: after a paginator click, the original table locator may no longer
resolve even when the inspected paginator owner is still connected. Read the
post-click full page state and cells atomically from the *previously bound owner
handle*; accept only exactly one table whose closest paginator owner is the same
connected handle. Missing/ambiguous tables or detached owner fail as PARTIAL
before accepting rows, with fixed diagnostic reasons and no new row or click.
Never search the document for a replacement owner, infer new source/capture
authorization, change page caps, or bypass Stop, deadline, identity and source
totals. A synthetic same-owner wrapper relocation is permitted only through
the existing header/group, page-state and source-total checks; live acceptance
is still required.


Issue #156 (1 Nov 2026): for the owned MPN Accounting period clear
action, count the `#filterPeriodCode` widgets inside the uniquely bound
`ui-grid` before even considering its clear icon. Two period widgets
with one clear button are ambiguous; refuse the action and keep MPN
PARTIAL. Record only fixed `mpn_period_widget_state` categories,
never controls' labels, values or paths. This cannot authorize a
different widget, a filter bypass or unreviewed reference GET.

Classify the availability of the exact original code inventories for
mismatched Accounting parent fields using only fixed
`mpn_mismatch_reference_state` categories. This is diagnostic only;
do not reinterpret missing inventories as successful matching,
downgrade genuine three-field contradictions, or click the Detail
action after any source/display identity mismatch. Source pins,
full-parent filter proof and strict final MpnSafetyError are unchanged.

Corporate L3-B's already admitted 250-cap DOM path retains exact full page
states in a temporary private JSHandle bound to the original paginator owner,
actual Document and literal URL. Combine fresh state/repeat checks and one
inspected Next click; do not copy raw state back to Python or replace it with
a hash. Boolean polling and the same-owner atomic snapshot preserve identity,
all rows/duplicates/footer, source totals and PARTIAL. Only captured data is
JSON-packed for transport and immediately decoded without changing values.
Bind one conservative browser deadline from cursor creation and the original
remaining 180-second table budget; never refresh it per page or click after
expiry. Dispose cursor/owner on every exit without masking Stop or failure.
Generic <=100 tables, native admission, mapping, PDF and MPN gates remain
independent. Hosted synthetic transport/ownership tests and headed live
component timings do not certify full headless live completion.

Successful L3-B cursor advance and packed-snapshot replies may additionally
measure function-local renderer elapsed time. Only accepted advanced-page
diagnostics expose optional `table_advance_renderer_ms` and
`table_dom_renderer_ms` under the existing bounded numeric policy. Missing or
invalid timings never change capture. Wall timings still include dispatch,
scheduling, serialization and transport outside those functions; their
difference is not pure queue time. Do not persist these internal timings in
capture metadata or change terminal/generic reply shapes, caps, deadlines,
identity, Stop or completion gates. These measurements alone prove no speedup.

The pinned corporate L3 observer additionally supports its exact third,
header-only standalone overseas-control p-table beside grid1 inside the same
group-A p-panel and direct form. Require its two exact captions/spans, wrapper,
widths, control names and input IDs, and no body/footer rows; read no input
values. Recheck the structure on both observer passes. Persist only optional
standalone_layout=overseas-controls-v1 in the existing L3 projection proof;
unknown explicit markers are unsupported and absent markers keep legacy
two-table replay. Other extras remain whole-record fallback. Scalar projection,
template mapping remains separately verified under #385; independent
native/capture/PDF gates are intact.

Only the existing 250-cap DOM cursor combines global loading-overlay readiness
and the existing180ms settling interval with its same-owner atomic snapshot.
Return pending after at most1000ms of renderer waiting for Python Stop checks;
retain the loading-overlay budget (`TABLE_OVERLAY_TIMEOUT_MS`) and browser/table deadlines, exact state, Document, URL, rows,
source totals and one click per page. No generic wait or native request changes.
Renderer snapshot timing excludes this waiting; wall snapshot timing includes it.
Recheck the original host table deadline after every snapshot reply, before a
pending retry and after packed-data decoding before accepting rows. A late
final page retains prior verified rows as PARTIAL even if its browser snapshot
finished in time; source-count equality cannot override the host deadline.
RPC reduction alone is not build-matched live speed or completion acceptance.

For the L3-B 500-row candidate only, the guarded owned cursor may bundle one
authorized Next action, a state-change observation (up to 850ms in one browser
slice), and the existing verified owned snapshot in a single RPC. This is
not an alternative source, replay or permission to take multiple Next actions:
the exact page-state set, unique original p-table/Document/route, click guard,
overlay/180ms settling, source count and fixed 180s browser/host deadlines
remain authoritative. If state has not changed within the slice, resume the
existing Python state poll then owned snapshot. Pending overlay snapshots
return for Python Stop checks before another read; Stop and expiration still
take priority before data acceptance, with no retry of a dispatched click.
A source or time inconsistency stays PARTIAL, and unproven live throughput
must not be described as improved. This fusion does not affect <=250 DOM
cursor paths or native JSON selection.

When the same owner-bound 500-row pilot label read also proves that the
exact enabled-First selector is absent, the original separate First lookup
may be omitted. A positive or missing proof retains the original Python
First lookup, guarded click and Stop path. Before accepting any initial
rows on the negative proof, reuse the existing table snapshot RPC to
atomically recheck the *same held* paginator owner, the exact enabled-First
selector (must remain absent) and unchanged admitted page-size label.
Any change must fail closed, not infer first-page state or issue a click.
Never apply this optimization to <=250 row-cap tables or native JSON.

For the fused cursor, record only closed-category readiness outcomes
(ready, late_state, pending_overlay, pending_settle, refused, budget,
idle_timeout, not_advanced or unavailable) on existing passive RPC
events. A pending reply can occur because the global overlay is still
visible or the existing 180ms settling interval is not complete.
Do not extend a single renderer Stop-check slice, the 180s table budget,
the 45s overlay deadline, or the number of browser RPCs for diagnostics.
The new codes contain no page body, state, source IDs or control text. Diagnostics use the fixed cursor_turn
stage and measure bundled wall time inclusively, not separate click/snapshot
durations; do not infer renderer queue time from wall-minus-renderer residual.

The source-proven MPN transaction-date Clear date uses the same5000ms maximum
actual dispatch timeout as Search, always within preparation's original45s
deadline. Trial-only readiness retries remain separate from the single actual
click. Preserve final ownership/Stop/sticky-failure checks, exact clear-response
custody and the second Search's independent unfiltered-query proof.

Corporate L3-B page size is now capped at500 rows via the existing inspected
paginator dropdown (live 5 Nov 2026: the 250 cap exhausted the 180s table budget
on a 2250+ row table at ~20s per server-bound page). `maximize_page_size`
picks the largest offered option within the bound and degrades gracefully when
500 is unoffered; the bound check and DOM cursor trigger at >=250 with the
caller's cap. The 180s budget, renderer custody and source-total proofs are
unchanged; tables still incomplete at the budget stay PARTIAL. Financial PDF
discovery rescans for up to10s while no attachment table/control is observed
at all (lazy grid rendering after tab activation); present-but-unbound tables
remain definitive refusals without polling. Template-mapping entries persist
unmapped field/table identities (form, label, field, group) alongside their
counts so the exact not-mapped subset is inspectable from run data.

## Manual private-job pruning safety

Manual Settings pruning must first present only the count and approximate
bytes of *currently eligible* sealed COMPLETE jobs, then obtain explicit
confirmation with a safe default of No. The preview must not mutate files. An incomplete scan (deadline,
unverifiable or locked candidate) never permits manual confirmation. Keep the
exact verified candidate IDs private in process memory and use only that set
when the user approves; reapply newest-N/exclusion policy at deletion time.
Pin the source directory before eligibility checks and keep the lease until
deleting the verified tree; check deadlines between source/output file chunks.
Automatic and manual sealed-COMPLETE pruning serialize through the same
bounded, identity-checked, no-clobber verification and deletion path. Revalidate
all source bytes and held published Downloads outputs after confirmation.
The separate incomplete-job manual path serializes on the same lock and rechecks
only private-tree evidence: it never touches or validates Downloads for deletion.
`_PRUNE_LOCK` is a **process-local threading lock**, not a cross-process mutex.
The production Windows GUI holds `InstanceLock(workspace)` in `spt_gui._run_gui`,
so a second GUI for the same workspace is rejected (regression coverage in
`tests/test_desktop_windows.py`). Independent CLI processes and external
filesystem writers do not share that lock; an operator must stop them before
manual maintenance. Native directory guards, tree fingerprints and recovery
checks reduce race exposure but do not promise transactional isolation from
an arbitrary outside process. Never present this as cross-process locking.
The sealed-COMPLETE pruning path must never purge historical/unsealed, partial,
active, recovery-bearing, unknown, locked or redirected jobs. A separate
**manual-only** incomplete-job path may delete explicitly selected PARTIAL/failed
jobs with a verified terminal marker, after a read-only complete scan, exact
in-memory job+tree-fingerprint selection, explicit second confirmation and
full revalidation under native source-directory guards. It must never delete a
sealed COMPLETE job, job with publication recovery, active/unknown/redirected
path, changed content, or job lacking a proven terminal marker. A failed or
partially completed deletion is reported incomplete and cannot authorize a
restart retry on a stale snapshot. Automatic cleanup never uses this path.
Prevent GUI export and preference changes during manual housekeeping. Do not
expose taxpayer names, paths or job IDs in aggregate preview, confirmation
or diagnostics; the private picker may show only anonymous row numbers, status,
timestamp and estimated bytes. Storage inspection at startup is read-only and
non-blocking, with no popup and no PARTIAL/failed auto-delete.

## Automatic completed-job pruning (Settings)

Desktop Settings allows 0–100 retained jobs (default 10, 0 disables).
The background pruning path is bounded to jobs explicitly sealed after
verified COMPLETE publication by the version that supports the seal.
A checkpoint or folder age is never a deletion permit. Ten newest run
directories (including failed/partial) are protected; older unsealed,
modified, redirected, in-use or recovery-bearing jobs are always retained.
The seal binds the private source inventory and current published output
hashes, which must be checked again before any removal. When that published
output was already removed by the operator, the seal contract, run hash,
source-tree digest and seal/run fingerprints are checked again instead, and
the fully verified private job remains eligible; present-but-unverifiable
evidence is still always retained. Pre-seal jobs are retained and counted
separately (`no_seal`); verified output-gone eligible candidates are counted
separately (`output_gone`, incremented at verification before removal
completes, so a failed removal still counts and reports
`verification_failed`). Existing output ancestors are pinned under the
caller's directory guard and absence is rechecked after source hashing and
fingerprint verification, then again inside verified deletion after its final
inventory comparison and immediately before the first mutation (revalidating
any newly existing ancestors, bound to the eligibility-time seal fingerprint
and output path); an output recreated or a redirected ancestor
introduced at any point is refused fail-closed and leaves the private tree
intact. Seal refusals and internal seal errors are diagnosed as
`jobs.seal_failed` with fixed reasons and never change the verified export
outcome. Issue #413 shares one fingerprinted run.json reader for sealing,
eligibility and classification. The candidate production run-metadata cap is
128 MiB; the independent 128 KiB seal and 2 KiB terminal-marker bounds remain.
The stdlib streaming reader validates the entire UTF-8 JSON document through
EOF, rejects duplicate decoded keys, non-JSON literals, invalid completion
flags and bounded structural excesses, and retains only the four top-level
fields needed for maintenance (complete, npwp, year, year_basis). It hashes
the exact original bytes under checked custody and checks deadlines between
chunks and at EOF. Limits: 256 KiB read chunks, 128 nesting levels, 8 Mi
string characters, 4096 key/retained-string characters, 1024 number
characters, 16384 keys per object and 2 MiB conservative active-key charge.
These are conservative refusal limits, not an exact process RSS promise.
Classification binds the parsed run/terminal fingerprints (including absence)
to the tree snapshot before manual authorization; no summary grants deletion.
The parser discards split ignored string fragments instead of joining a long
token. A present run with no completion flag is unknown, not a FAILED
deletion candidate. The parser is included in the explicit worker resource
manifest. The benchmark can test a process-local 256 MiB cap, not production. Verify
hosted streaming timing/RSS and strict regression evidence before merge.
The separate `run-metadata-benchmark.yml` hosted workflow measures exact-head
synthetic 2/16/32/80/128/256 MiB files in isolated processes (three untraced
samples per operation and separate traced read/resident-seal samples through
32 MiB; larger stress cases use native RSS without tracing overhead). It
uses an experimental process-local cap only, measures native RSS, and retains
commit/run/attempt-bound JSON and summaries. Linux exercises portable custody,
Windows native custody. Tiny synthetic publication declarations do not prove
live workbook/PDF/packet performance. No normal CI or release gate is replaced.
Published Downloads outputs are not deleted. This does not supply independent
backup or authorize deleting historical, unsealed captures.
Tests must exercise partial, failure, tampering, new files, symlinks,
recovery notices, disabled/invalid limits and GUI persistence.


## Corporate build-pin rotation recovery

When the original CIT filename is retired, a positively measured same-role
overlay candidate has its replacement loaded-script digest rechecked once
within the existing owned Document before atomic persistence and form
observation. A positive contradiction preserves the previous overlay unchanged;
missing loaded evidence permits recording only for a future job. Admission
requires the positive loaded digest, measurement and persisted pin to agree.
A fetch-only resource entry is not loaded-script evidence. Never reload or
replay a taxpayer request to manufacture a proof. Discovery is restricted to
unambiguous same-origin, same-directory filenames of the reviewed roles, from
script providers, bounded shell/runtime reads and exact numeric chunk IDs.
An unobservable or renumbered L1 chunk remains a named refusal; no guessed
replacement or widened role allowlist. Keep the seven-day overlay lifetime,
Stop, route/identity, original response custody, structural/projection and
completeness gates; a retry is not permission to mark the job COMPLETE.
A healthy CIT with a due incomplete active overlay may attempt optional repair
once per 30 minutes across cooperating workers. The separate local cooldown
marker is not pin evidence; unsuccessful attempts neither replace existing
pins nor renew their lifetime. Optional repair must add a reviewed role and
re-measure every existing overlay pin unchanged (exact URL and digest). If a
known role rotates its filename or digest while CIT remains healthy, optional
repair refuses even if another role becomes discoverable; mandatory CIT drift
or recovery after overlay expiry is required. Mandatory CIT drift recovery
is not throttled. Corporate consumers and reference providers resolve the same
current roles
rather than retaining import-time rotated filenames. Hosted synthetic tests
and separate exact-build live acceptance remain required.


# Issue #385 consolidated mapping boundary

L2/L10-A native header extensions consume only the existing exact two projected
header controls (unique names, owner and captions, literal year/identity).
Generate rows before the unchanged form heading; resolve only their exact
historical display-only reason at export, never change saved section facts,
independent source contracts or DOM omissions. Other unresolved tables/fields
continue to block complete mapping. L11-A IV.B uses existing projected scalar
values only. Raw Induk/L11-B evidence table counts may be annotated separately
after exact root/header/typed-row validation; these remain in unresolved
counts and cannot clear unproved semantic controls. L10-C controls use an
additive corporate-l10c-controls-v2 descriptor only on the exact independently
reviewed 2026-12-07 provider tuple; the original v1 descriptor/ledger and
unsupported control-value profiles remain PARTIAL. Bind all three control
values to original typed parent/form evidence and independently require the
same fields and ledger destinations. Emit only the proved Ya/Tidak choices,
not arbitrary coercions, and never manufacture a transaction footer. A pin
rotation is not new semantic proof. L11-B adds
corporate-l11b-hydrated-controls-v3 on the same independently reviewed provider
tuple, with original parent TaxPeriodYear/CollectorTin and boolean
IsDocumentListForm projected independently in producer and source contract.
Generate the two header rows before constructing DER references, so those
references follow the same captured footer amounts; append the question and
the exact conditional instruction only for Ya. Keep legacy facts, raw tables,
DER precision, and all previous gates unchanged. Induk D11 uses an additive
corporate-induk-submitted-rate-v4 descriptor only after the existing v3
structure and loaded exact reviewed providers, owned rate dropdown and
capture-owned reference provider checks. Bind the passive CIT_TAX_RATE
singleton originals from the same attempt, never request a catalogue or
read browser cache/selected values. The frontend sorts by code and prefixes
its option description; admit only unique TX01?TX04 options with explicit
open-ended null validity, safe unprefixed descriptions and exact original
code. Preserve original code, option path, sequences, snapshot hash and
independent field/ledger contract. Missing or unsupported catalog evidence
retains the old partial display; custody contradictions still fail closed.
No tax computation or rate percentage inference. The additive corporate-induk-submitted-dependent-v5 descriptor preserves
the v4 tariff and v3 fixed-point contracts. Under the same exact reviewed
structure and provider tuple, separately admit C2/C3/E16 only when original
typed selectors and nonnegative whole-Rupiah amounts agree with all reviewed
callback operands. An exact zero numeric token (including 0.0) with an
absent/null corresponding attachment and no owner is stable; never infer a
zero from a missing amount. Active C2 requires the strong L4 owner, original
stored total and both admitted footer request profiles where present,
including the unfiltered original Induk callback. Active C3 requires its
nonempty original L4 body and equal saved TotalGrossIncome. Active E16 is
not admitted without a reviewed L13-C owner. No new requests, no calculation
or source completeness relaxation. Preserve v3 inactive profile, original
operand lexemes, absence/null, footer hashes and independent digest checks.
The additive corporate-induk-submitted-fiscal-v6 descriptor requires owned
disabled D7/D9 controls as well as v5 structure. Use the original exact
whole-Rupiah amounts, not newly computed output. D7 requires inactive
L13-A/B selectors, absent/null corresponding roots and zero amounts,
no solely reset, and saved fiscal income equal to before-tax income
less those deductions. D9 additionally requires either inactive absent
L7/zero carried loss or the independently admitted current stable-negative
L7 owner and matching original current-year carried-loss total. Retain
original typed predicates, missing/null roots, operands and independent
field/ledger digest. Validate the submitted thousand truncation and
zero floor, including negative income; never replace a conflicting saved
value. Active L13-A/B, unsupported L7 profiles and other Induk captions
remain unresolved. Preserve v1?v5 checkpoints and source completeness.
The additive corporate-induk-submitted-amendment-v7 descriptor requires
the two owned disabled F18 amounts plus structural absence of the
replacement checkbox/label on the exact reviewed submitted template.
Explicit original false ReplacementPrevious and IsShowReplacementPrevious
are an intentional blank/omission, not a rendered unchecked answer.
Preserve signed exact whole-Rupiah F18a original prior amount, with
Normal restricted to explicit zero. F18b requires original exact
current minus previous on Amendment; Normal requires explicit null,
never numeric zero. Preserve the legacy inactive null slot once, retain
all typed originals and independent field/ledger checks. Unsupported
flags, lifecycle, hidden true values and conflicts remain unresolved.
Do not request previous returns or infer amounts; preserve v1?v6
checkpoint descriptors. Final retained-evidence classification separate.


## #385 final audit disposition

Do not conflate retained JSON custody with worksheet mapping. Exact raw
Induk/L11-B tables may be classified only when one complete original
typed table matches one pending table (apart from its unresolved complete
flag); reject malformed number tokens, duplicate paths/tables, changed
metadata and unexpected footers. Keep historic unmapped counts and
COMPLETE/PARTIAL gates; report the retained subset and other pending
tables/rows separately. For the 27 approved Induk reference slots, record
identity-only rendered, bound_blank, unbound, ambiguous or rejected
dispositions after actual exporter writes. Bound blank does not invent a
choice, unbound optional identity is not automatically a defect, and all
27 bound slots are not certification of every portal control. D11 missing
catalog remains unresolved. Distinguish DER formula availability from
unproved exact DER presentation. Audit only; no source/pin/checkpoint or
financial behavior relaxation. Final live acceptance still required.

## #426 reviewed DOM attachment headers

For L2/L3/L4/L6/L7/L9/L10-A/L10-C/L11-A/L11-B/L11-C, bind the
exact reviewed DOM section and two unique HEADER controls before rendering
text year and 16-digit taxpayer identity above the existing heading. Refuse
unknown source/owner/caption/value/layout or already mapped controls; preserve
source evidence, unrelated unresolved identities and native projection gates.
Shift original cells/merges intact and construct L11-B DER references after
header insertion. No change to capture, excluded forms or source admission.


## #426 reviewed DOM attachment-specific controls

After exact DOM header admission and reviewed complete table mapping, bind
L10-C Question and L11-B IsDocumentListForm only by original unique owner,
selected Ya/Tidak caption and matching string 1/0, plus unique full question
text in the source section. The L11-B conditional instruction requires the
observed matching page text; append after existing DER/formula rows without
changing operands. L11-A IV.B unnamed controls bind only the exact original
group/caption, with no competing named identity. Preserve date strings,
blank expense controls and explicit numeric zero; do not calculate totals.
Reuse the reviewed recap placement and preserve native projection contracts,
all unresolved fields, original tables and source evidence. No live source
access, new admission, or capture behavior changes.


PPh21 native build selection resolves the main and L1 pins at call time in both observer and projection. One drift refresh can remeasure the reviewed roles without a loaded CIT page, but persistence requires matching positively loaded main and L1 bytes. Missing/contradictory loaded evidence refuses native coverage; form, request and table validation still apply.


PPN calendar fixed-point exception (reviewed 2026-12-09): exact positively matched L2 SHA256 b48dfd2818440942e828c260002c35de20842fc31820238e0ac22505f527ea45, setAskedToValue at offset 193567 writes only CARRY_FORWARD. Submitted amendment restores its negative captured amount; the facility validator has an independent null-write. Admit only already-stored CARRY_FORWARD with that null-write excluded and the same-attempt clock entirely after the outer-year/bookkeeping threshold. Keep the clock, year, source fields and exact build digest in provenance. Other choices, unreviewed builds, missing evidence and boundary-crossing intervals remain refused.


Same-tab detail restoration may use browser history only after successful View capture, exact same inventory group, and positive exact Navigation API predecessor evidence. It still requires a fresh document-bound list response, filter/record/metadata checks and inspected View. No cached response reuse; one bounded missing-response probe disables history reuse for the job, and changed ownership remains fatal. Paginator restoration moves from the verified actual offset toward the target, verifying every offset and page size without replaying pages already reached.


Masa template audit (9 December saved-checkpoint replay): PPh21 accepts the exact English TaxPeriod caption with the existing MM-YYYY guard and the Indonesian amendment tooltip only on row 5 of its own Pasal 21/26 block. Unifikasi accepts the exact Indonesian amendment column tooltip on the existing reference header. Preserve original values and template geometry. Known PPN/Unifikasi omitted display identities are separately counted using exact field/group/caption signatures, unique ownership and value-shape guards. Their historical unmapped counts and PARTIAL status remain unchanged; unnamed or unproved controls remain genuinely unresolved. Never convert a retained-evidence or unresolved mapping into COMPLETE merely to improve summary statistics.


PPh21 Branch ID Summary (9 December 2026): the optional sixth tab has a distinct, unpaginated source POST /returnsheet/api/loadarticle2126/branchid-summary-grid with exactly ReturnSheetRecordId. Bind its owned panel, exact 17 headers and body count, and every observed response sequence to the original bytes. Validate Data length against TotalRecords, Index=null, unique literal 22-digit NITKU, string counts and exact supported whole-rupiah amounts. Preserve the original totals rather than infer them from other slips. A display count that cannot prove complete coverage uses whole-record DOM fallback; contradictory response counts or identity remain fatal. Five-tab legacy catalogs without the endpoint remain valid; an unbound summary response does not. Render the reviewed summary using the existing L-IA reference styles and a two-level header, with NITKU text and numeric count/money cells. Unknown layouts retain generic raw presentation and PARTIAL audit; no new sheet is invented when the tab is absent.


Masa build-pin reachability: PPN (main/l2) and Unifikasi (main/l3) now resolve the role URL and digest at call time in observation and projection. One drift refresh uses the existing loaded-role verification and version-3 local overlay, including renamed chunks, without depending on prior CIT/PPh21 work. The reviewed resource still pins the older l2 digest; the exact b48dfd28 carry-forward fixed point only becomes reachable after a verified refresh to that digest (or a future reviewed bundle). A different digest does not gain the special rule. Missing or contradictory required loaded measurements refuse native coverage. The overlay is bundle-bound and expires after seven days. Existing PPh21 five/six-tab catalogs accept any tab order with exact unique form membership, and native output remains in canonical order. Optional history navigation failure may use fresh goto only from the original owned detail or exact owned list, never after contradictory request/document evidence.
Masa checkpoint reuse and offline --from-json publication consume already projected sections and verify original byte/PDF custody, not the current build allowlist. Overlay expiry or rotation must not change an admitted PPh21 workbook on that path. A fresh raw-packet re-adaptation is a new admission and still checks the current verified pins; do not trust arbitrary checkpoint-supplied pin values to expand the allowlist. Corporate checkpoint re-adaptation is separate. Full real-data capture, serialization and publication acceptance remains required.


## Coretax session language boundary

Use the inspected read-only Indonesian taxpayer-search route for CLI and desktop
(including localized home navigation), not a saved account language change.
Check the effective trusted-origin search route before and after the exact NPWP
search, the unique visible enabled Indonesian selection action, and the existing
same-taxpayer submitted-list route and caption. A mismatched language contract
must not certify an empty or complete inventory. Keep fixed privacy-safe
diagnostics and the existing authentication, Stop, JSON catalogue/projection,
checkpoint and Excel contracts. Browser locale is not proof of the portal's
effective application language or number format. Do not guess a preference
endpoint, mutate account settings, translate evidence or relax locale gates.
Synthetic tests cover route redirects and localized controls; English-default
account behavior and independent number-format settings require authorized
live parity before claiming support.


2026-12-10 live follow-up: the current public runtime 6e1a50667bfe5243 maps Article2126 to 353.f9ca123939467939.js (SHA256 116fe7ad2252aa81722cd9ac9d615bddf01152fba434e1bbb690a4af14e44464), not 803. The verified asset contains the Induk and L-IA selectors, Article2126 prefill and grid bindings, and branchid-summary-grid. Treat 353 and 803 as the two reviewed L1 aliases; never guess additional numeric IDs. Ambiguous candidates do not grant refresh authority; require the same origin/directory, hashed filename and loaded-script digest proof as before. Reviewed default resources are unchanged so the previous bundle remains supported; the overlay can follow either reviewed alias.


2026-12-10 same-selection acceptance on e5405e5: 45/45 complete, 25 native and 20 DOM fallback, list restore 767.90 s versus 409.98 s, 13 L1 and six L2 build gates, one Unifikasi request-failed manifest, 21.48 MiB sealed metadata. The older log does not identify the required-loaded-role refusal or failed request endpoint; do not assert a proven cause from those events. Check PPN catalog readiness before the native build probe, log fixed role/refusal categories and a successful refresh separately from structural eligibility, and classify the exact reviewed Unifikasi endpoints on request failure without logging URLs, exception text or values. Failed requests remain incomplete and no new POST retry is authorized. Use owned goto for live list restoration, with history disabled by default pending a controlled comparison; retain verified relative pagination and instrument navigation, response, page-size and paginator costs separately. Do not sum nested timers into worker wall time. A fresh same-selection live run is required to establish coverage and performance gains.


## Faktur encoding, PDF pins and controlled list restoration

Faktur capture and workbook generation share strict encoding and CSV layout
checks. Preserve the portal bytes and their digest. UTF-8 and BOM-bound UTF-16
remain the primary encodings. Windows-1252 is limited to the observed
Detil Objek Faktur layout with an ASCII header and one literal NO_FAKTUR
column. Require no BOM, invalid UTF-8 bytes and no valid UTF-8 multibyte
sequences before considering that legacy layout. Decode every legacy byte
strictly and refuse undefined bytes or forbidden controls. Refusals stay
PARTIAL with fixed diagnostics and the verified companion export remains
eligible. Do not rewrite, substitute or log source text.

Resolve the financial POST CIT and MAIN pin pairs from one effective bundle
snapshot after discovering the inspected control. Hold that mapping through
loaded-script verification, click and replay. A subsequent attempt may see a
new overlay. Pin resolution grants no POST and requests no refresh. Retain
exact loaded resource evidence, document/record binding and the existing
read-only POST gates. Report only fixed failure categories.

Owned goto remains the default for list restoration. Literal
SPT_LIST_RESTORE_HISTORY=1 enables the controlled comparison in the CLI or
owned desktop worker. Only the exact predecessor of a successful same-tab
View in the same list/page/filter group is eligible. Bound navigation and
fresh response waits to three seconds each, reject changed ownership and
disable history after a miss before the normal goto path. Verify the original
filter/page size/offset and selected row as usual. Run-boundary diagnostics
label the opt-in and separate timings record history navigation/response.
Synthetic coverage proves routing and fallback. A same-selection live
comparison is required before claiming a speedup or changing the default.

The storage dashboard reports the number of newest jobs covered by retention
and oversized job metadata encountered during the bounded inventory. The
oversize count is a lower bound when the scan is incomplete. Keep the
128 MiB limit and existing seal, output verification and deletion rules.

## SPT Dilaporkan direct pagination pilot

The fresh, owned CLI `--inventory-only --pilot-direct-pagination` option
replays only the exact reviewed submitted-grid POSTs after the existing
browser traversal reconciles each source partition. Allow only the bound
same-taxpayer submitted document and exact endpoint, effective filter, order,
locale, offsets and page size observed from that traversal. Leave unreviewed
request fields untouched and decline the pilot. Keep credentials in the
owned browser, use bounded same-origin reads without redirects or retries,
and stop on cancellation. Direct requests never enter the browser observer
or filter rewrite as ordinary grid responses.

Require a successful JSON envelope, the same exact total and ordered
RecordIds on each page, and the existing taxpayer/status/period and page
cardinality checks. Record only the result category and count of compared
pages on the inventory audit. Preserve the already verified browser traversal
and its existing DOM metadata fallback on every outcome. Direct responses
never enter checkpoints, worksheet inputs or the detail-restore path.
Matching responses establish pilot parity for that run, not an acceleration
measurement or a change of defaults.

## PPN and Corporate Induk Excel controls (16 December 2026)

PPN DOM Induk renders the exact existing Section X signing and filing-deadline
dates as captured literals after validating their calendar dates. An observed
amendment may also render its unique original Ganti SPT sebelumnya checkbox,
independently of the existing numeric correction amount. Keep the reviewed
identity, declaration and banking display omissions. Missing, duplicate or
unsupported new controls remain unresolved.

An original Corporate DOM Induk with the inspected document-grid ownership may
render the reviewed accounting method, financial-statement controls,
final-tax eligibility choice, H21 transaction controls, and signed declaration
fields. Keep the document grids outside Excel and preserve the separately
verified PDF. Unbound composite companions and undisplayed banking values
remain in the checkpoint. Do not change the L3/L8 reviewed omissions or invent
a ratio when the L11-B denominator is zero.

The Corporate Induk v9 control capability accepts one additional exact
CIT/MAIN/VENDOR tuple. The current CIT consumer is byte-identical to the
original v9 review. The rotated MAIN and VENDOR are limited to Induk v9 and were
checked against the existing reference-catalog, decimal, option and checkbox
consumers. Retain positive loaded-source hashes, exact route and component
lifetime, structural control receipts, original same-attempt rate catalog
and the original amount/choice fixed points. Never let the dynamic build
overlay alone grant these controls or extend this tuple to L10-C, L11-B,
earlier Induk kinds or the existing stable-negative L7 capability. A prior
v3 packet has no v9 receipts even if new software can regenerate its workbook.
Keep its unbound slots and original evidence intact.

### Accelerated CLI pagination using a verified baseline

The optional `--direct-pagination-baseline INVENTORY_JSON` consumes a private
reconciled pilot inventory for the exact NPWP, year, basis, and effective
submitted partition. Require all positions, page size, totals, JSON metadata
and originally browser-verified captions for the partition. Keep a fresh
browser first page and require exact original hash, metadata and source-field
agreement before dispatch. Read only later offsets on the same current
document and request shape. Each response must reproduce the verified raw
browser page bytes and ordered IDs, retain typed scope and count validation,
and regenerate identical metadata under the existing caption rules. Missing,
unreviewed, unsupported or changed evidence keeps the entire partition on
browser pagination. Stage direct pages with a 32 MiB raw-byte bound before
checkpointing any of them.
Retain original bytes and new request/response sequence provenance. The
option leaves browser-only capture, detail restoration, Stop and the
comparison pilot available. A newly discovered or changed inventory uses the
ordinary browser path. Never propagate a prior inventory into published
output without fresh source agreement.


### Windows JSON mode

The Windows **JSON** label keeps internal preference `json-first` and the
existing detail fallback. The SPT worker may reuse a reconciled, matched
multi-page inventory with the same NPWP, period year and source scope from its
own recent job history. Look only at ordinary private job directories and lock
the selected metadata read, with a bounded recent-job window and cumulative
byte limit. Missing, redirected, expired-from-retention or different-scope
evidence remains a normal browser capture. After a partition's complete
multi-page browser capture with verified metadata, compare direct responses to
seed evidence for a future run. Do not compare again after fast-path success or
for a single-page partition. No duplicate baseline file or credentials enter
settings, logs, published exports or a separate profile. DOM and other desktop
operations do not activate inventory acceleration. Detail source selection,
independent View restoration, cancellation and output gates still apply.


## Corporate L3-B direct API comparison

The opt-in `--pilot-l3b-direct-api` is a fresh, owned CLI DOM capture of
`--spt-badan-only`. It compares one table, the submitted Corporate L3-B
domestic withholding grid, against direct read-only requests after the
original DOM table has reconciled. Require the bound document, exact
submitted return route and identity, installed id-ID/Asia/Jakarta display
environment, the observed B component and its original complete DOM
headers, body and footer spans. Arm the passive context observer immediately before the verified View; bind the
first eligible main-frame request to its actual document and the selected detail
page (same tab or owned popup). Refuse navigation or pending source requests.
Log fixed request-gate categories and aggregate coverage counts only. Replay only successful same-document grid
POST queries with unchanged filter, order, period, and page size, plus the
original single-purpose footer POST. Use the observed original tax-type catalog, or one bounded cache-reload GET
via the native L3 reference reacquisition primitive if absent and grid/footer
evidence is complete. The exact singleton endpoint, original document, table,
route, id-ID locale and Jakarta clock interval must remain bound; reject
redirects, wrong metadata, oversized/late bodies or unstable versions. The
reacquired response is temporary comparison evidence, not a native provider
receipt or publication authorization. Log source and outcome only; a prior
resource timing entry is a hint, never cache provenance. The reference GET
has its own 8-second transport budget and 4 MiB limit. Each comparison is bounded to 20 pages, 60 seconds
per request and a total window of 60 seconds per page plus one footer and
5 seconds overhead. Log grid and footer dispatch timings with fixed outcomes,
page ordinal and duration only; never record source identifiers or values. Refuse unsupported or changed shapes and
keep Stop checks between calls. Credentials stay in the browser.

Compare the exact ordered displayed body, source record count, and the two
live footer-callback amounts in the exact reviewed TOTAL (live DOM) or
JUMLAH (native projection) footer label with matching headers and spans.
Never rewrite the source caption or relax exact amount equality.
Record fixed l3b_dom_gate categories for each DOM refusal. A tab eligibility
timeout is not a panel binding timeout; record the fixed panel_failure_stage
and local tab ordinal without changing traversal or retry behavior. Keep the overseas and combined
credit footer lines under existing DOM custody. Store only the fixed pilot
outcome/reason and page count on the captured table. Fixed reasons are
`exact_match`, `dom_unverified`, `request_unverified`, `page_budget_or_shape`,
`catalog_unverified`, `owner_unverified`, `request_failed`, `unverified_response`,
`count_mismatch`, `rows_mismatch`, `totals_mismatch` and `pilot_error`.
An ordinary comparison exception records only `pilot_error`; cancellation
and confirmed access refusal still propagate. Both match and refusal
keep the original DOM table authoritative, including its completeness and
other form/attachment gates. This comparison grants no native publication
authority, alternate request profile, write permission or speed claim.

L3-B mismatch diagnostics report only one-based page, absolute row, column
(0 for unknown shape), and fixed categories. Same-date permutations and
cross-page membership are diagnostic hints, not acceptance or proof of
server ordering. Never sort or normalize rows to obtain a match.

For the L3-B direct parity pilot only, the reviewed l3bcit renderer can show
literal ARTICLE23 while its async caption is unresolved (November 1 renderer
evidence; December 16 checkpoint row 502). Project that exact literal branch
only when the same-position raw API TaxType is ARTICLE23 and the verified
catalog resolves it to PPh Pasal 23. Do not equate the bare Pasal 23 source
alias with the literal branch, accept unknown codes, rewrite DOM, change native
projection, or relax exact comparisons of any other cell, order or footer.
Record only a per-page aggregate literal-branch count.

## Historical checkpoint migration (offline)

Use scripts/migrate_legacy_checkpoint.py only on an inactive private desktop
job. Dry run is the default; explicit --apply requires verified backup outside
the jobs tree before same-directory atomic replacement. Limit the legacy
aggregate to 512 MiB and each record to 64 MiB; the candidate must pass the
existing 128 MiB streaming verifier. Reconcile the saved selection, ordered
identities and each return checkpoint with original manifest/body custody.
Rebuild the full Unifikasi catalogue ledger from held source and use the
existing reference catalogue receipt before removing duplicate provenance.
Preserve all other metadata, original return checkpoints, source packets,
PDFs and selection. Do not create a pruning seal or change deletion rules.
Historical corporate v1 replay alone can select the exact reviewed December 7
CIT/MAIN/VENDOR tuple; current live pins are not widened or persisted.
Retain all current corporate projection and completeness gates. Unknown
versions, changed evidence or unsupported layouts refuse the migration.
See docs/historical-checkpoint-migration.md.

For L3-B row mismatches, compare first mismatched row and its unique visible
TIN/slip-number pair in memory only. The diagnostic evidence event records
8-bit column masks (bit zero is column one), row positions, mismatch counts,
fixed name-format categories and order hints excluding only ordinal/tax-label
presentation. Empty or duplicate identity pairs never authorize alignment.
These hints cannot change the comparison, sort rows, normalize text, or
grant acceptance. No raw values, identity digests or character samples leave
the comparison.

For L3-B direct parity only, project the validated Name field through the
existing CELL_JS text-node whitespace contract: ECMAScript /\s+/g to one
ASCII space, then trim. The transformation is deterministic, independent
of the expected DOM name, and happens before full exact comparison.
Do not apply Python Unicode whitespace rules, Unicode normalization, case
folding, or this projection to other columns, native JSON output or DOM
checkpoints. Log only the count of changed projected names per page.
