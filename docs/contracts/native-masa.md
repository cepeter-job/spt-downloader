# Masa native source, catalogs and build pins

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## PPN status and final choice lifecycle

Every PPN primary, including Normal, must explicitly bind ReturnSheetStatusCode=SUBMITTED before projection or fallback; missing status is ineligible and contradictory status is fatal. PPN AskedTo is a final-lifecycle projection, not a raw field copy. Negative submitted amendments may preserve a choice only when the facility null-write is excluded and calendar assignment is blocked across both initial and final export stages, by the source invoice/uncollected quartet predicate, or by a stable inactive capture-owned interval bound to outer PeriodYear. With calendar blocked, a proven facility null-write clears only the supported raw null/FAST_REFUND/CARRY_FORWARD branch. Exact source facility codes are AS.09-01/AS.09-02. Nonnegative FORWARD_REFUND requires a proved post-raw distinct clear event and stays unsupported. The narrow Normal nonnegative branch additionally reconciles captured output/input operands to the four/six ordered component sums before deriving its final balance; reject missing/mismatched components and unsafe operands/intermediates. Normal choice inputs are integral within fifteen digits. The shared final-balance amount helper retains only binary-exact direct fractions and exact intermediate arithmetic within that bound. Preserve all contributing source paths; do not use stale stored balances, a replay clock, or DOM checked state. The reviewed active-calendar exception is described below. Other active-calendar and unproved branches use whole-record fallback.

## Owned clock and catalog stability

For clock-dependent grid catalogs, use only the interval sampled by the same owned capture attempt and require one source version throughout that interval. Preserve optional metadata for old captures; never use the replay machine's clock to resolve missing evidence. Final sampling must retain earlier pending-response counts and refuse late replies as COMPLETE. Native eligibility, mapping, capture/PDF completion and final publication remain separate gates.

## Unifikasi catalog evidence

Unifikasi catalog projection validates the full original catalog, but persists only root markers and all versions of consumed codes in the binding ledger. The versioned reference catalog receipt binds the source packet sequence/hash, canonical full ledger SHA-256, entry counts and vendor proof when present. Unused reference values remain in held original response bytes, not duplicated in every run/checkpoint. Do not change catalogue selection or weaken full source validation to reduce metadata.

## PPh21 build selection and PPN calendar exception

PPh21 native build selection resolves the main and L1 pins at call time in both observer and projection. One drift refresh can remeasure the reviewed roles without a loaded CIT page, but persistence requires matching positively loaded main and L1 bytes. Missing/contradictory loaded evidence refuses native coverage; form, request and table validation still apply.


The PPN active-calendar fixed point accepts these exact positively matched L2 SHA-256 digests.

- `b48dfd2818440942e828c260002c35de20842fc31820238e0ac22505f527ea45` (reviewed 2026-12-09). The `setAskedToValue` method at byte 193567 writes only `CARRY_FORWARD`.
- `4ef7ccc65e5cc7beaecb6df3fcdbdbeeaa32b3c7ad0779fc27e60ff9a63a8093` (reviewed 2026-12-19). The Brotli-decoded `640.7b42caa8d7799323.js` matches the saved browser measurement. The method at byte 193281 still writes only `CARRY_FORWARD`. The submitted amendment calculation restores the original balance at byte 191457, and the facility validator retains its independent null-write at byte 165692.

For either digest, require an already-stored `CARRY_FORWARD` on a submitted amendment with a negative saved balance, exclude the independent facility null-write, and require the entire same-attempt clock to be after the outer-year/bookkeeping threshold. Preserve the clock, year, source fields and the **actual observed L2 digest** in provenance. Other choices, unreviewed builds, missing evidence and boundary-crossing intervals remain refused.

## PPh21 Branch ID Summary and Masa build reachability

PPh21 Branch ID Summary (9 December 2026): the optional sixth tab has a distinct, unpaginated source POST /returnsheet/api/loadarticle2126/branchid-summary-grid with exactly ReturnSheetRecordId. Bind its owned panel, exact 17 headers and body count, and every observed response sequence to the original bytes. Validate Data length against TotalRecords, Index=null, unique literal 22-digit NITKU, string counts and exact supported whole-rupiah amounts. Preserve the original totals rather than infer them from other slips. A display count that cannot prove complete coverage uses whole-record DOM fallback; contradictory response counts or identity remain fatal. Five-tab legacy catalogs without the endpoint remain valid; an unbound summary response does not. Render the reviewed summary using the existing L-IA reference styles and a two-level header, with NITKU text and numeric count/money cells. Unknown layouts retain generic raw presentation and PARTIAL audit; no new sheet is invented when the tab is absent.


Masa build-pin reachability: PPN (main/l2) and Unifikasi (main/l3) now resolve the role URL and digest at call time in observation and projection. One drift refresh uses the existing loaded-role verification and version-3 local overlay, including renamed chunks, without depending on prior CIT/PPh21 work. The reviewed resource still pins the older l2 digest; the carry-forward fixed point requires the observer to positively match the loaded L2 to a configured reviewed digest. The verified role overlay can supply that pin when the bundled resource differs. Other digests do not gain the special rule. Missing or contradictory required loaded measurements refuse native coverage. The overlay is bundle-bound and expires after seven days. Existing PPh21 five/six-tab catalogs accept any tab order with exact unique form membership, and native output remains in canonical order. Optional history navigation failure may use fresh goto only from the original owned detail or exact owned list, never after contradictory request/document evidence.
Masa checkpoint reuse and offline --from-json publication consume already projected sections and verify original byte/PDF custody, not the current build allowlist. Overlay expiry or rotation must not change an admitted PPh21 workbook on that path. A fresh raw-packet re-adaptation is a new admission and still checks the current verified pins; do not trust arbitrary checkpoint-supplied pin values to expand the allowlist. Corporate checkpoint re-adaptation is separate. Full real-data capture, serialization and publication acceptance remains required.

## Historical Article2126 runtime evidence

2026-12-10 live follow-up: the current public runtime 6e1a50667bfe5243 maps Article2126 to 353.f9ca123939467939.js (SHA256 116fe7ad2252aa81722cd9ac9d615bddf01152fba434e1bbb690a4af14e44464), not 803. The verified asset contains the Induk and L-IA selectors, Article2126 prefill and grid bindings, and branchid-summary-grid. Treat 353 and 803 as the two reviewed L1 aliases; never guess additional numeric IDs. Ambiguous candidates do not grant refresh authority; require the same origin/directory, hashed filename and loaded-script digest proof as before. Reviewed default resources are unchanged so the previous bundle remains supported; the overlay can follow either reviewed alias.

## Masa and PPh21 direct grid page acquisition

A fresh owned CLI `--detail-source json-first` run (without `--spt-badan-only`, `--mpn-only`, `--inventory-only`, `--resume`,
`--from-json`, `--reuse-browser` or `--reset-build-pins`) defaults to direct
missing-page acquisition for all three families. Fresh owned Desktop GUI
`json-first` jobs use the same default; Desktop DOM jobs remain passive.
`--masa-api-first [ppn|unifikasi|pph21|all]` may still narrow the CLI families,
and `--no-masa-api-first` restores passive CLI `json-first`. Only these fresh
runs may acquire missing
pages for the eighteen reviewed online paginated grids: six PPN `loadndvat`
grids (`la1`, `la2`, `lb1`, `lb2`, `lb3`, `lc`), five Unifikasi `loadwtr` grids
(`list-i-bpu`, `list-i-bpnr`, `list-ii-sp`, `list-ii-cy`, `attachment-i`) and
seven PPh 21/26 `loadarticle2126` attachment grids (`l1a`, `l1b-bpa1`, `l1b-bpa2`,
`l2-bpa1`, `l2-bpa2`, `l3-bp21`, `l3-bp26`). PPN Induk layout tables, PPN `C`
footer (`lc-grid/footer`), Unifikasi Induk `income-taxes` tree, PPh 21/26 Induk
prefill (`onManualClick=false`) and unpaginated `Branch ID Summary` remain unchanged.

Each opted-in grid requires the owned browser context (`service_workers_blocked`),
retained detail document (`doc === document`, exact route, `id-ID` / `Asia/Jakarta`),
exact owned form/grid/`p-table` (and `ui-grid` group ordinal for PPh 21/26) chain,
stable rendered headers/group/footer spans before and after acquisition, exactly one
natural unfiltered default-order seed POST (`Rows` in `10/25/50/100/250/500`, aligned
in-range `First`, empty `Filters`, empty `SortField` and `SortOrder=1` when present,
`LanguageId='id-ID'` when present), non-null list `Data` with canonical cardinality,
and agreement between `.p-paginator-current` total and seed `TotalRecords` before
dispatching any missing offset. Retain the observed seed once (including zero-record,
single-page or non-zero initial offsets) and derive only `First` for missing offsets.
Never click or mutate a paginator, invent a query, retry an uncertain driver error,
or combine partial sources. One failed natural grid seed is the sole exception to
whole-capture poisoning: quarantine only that Masa/PPh21 grid observation
(no global `request-failed` reason), re-enter its tab once through the inspected
tab control, and require one fresh natural portal seed before resuming direct
acquisition from it. The failed observation never enters bindings, page
inventory, or projection; a second failure poisons the capture as before, and
no fresh seed inside the existing grid/tab budgets falls back whole-record.
Primary, footer, reference, passive-capture, and corporate failures are not
quarantined.

PPN `loadndvat` grid seeds additionally carry the portal boolean `IsNormalVAT`.
The direct query admission accepts that key only for PPN `loadndvat` endpoints,
only as literal `true` (the reviewed Normal-VAT kind already required by the
observer and `lc-grid/footer` projection), and replays the observed value
verbatim with the seed; `false`, non-boolean values, and the key on Unifikasi or
PPh 21/26 endpoints remain unsupported and use whole-return DOM fallback.

Bound each grid to 120 s under a shared 240 s tab ceiling, 8 s/request, 4 MiB response,
existing capture response/byte limits and `min(max_pages, 1000)`. Every direct reply
must match its unique captured Playwright response byte-for-byte, and final observed
requests for the endpoint must equal the exact canonical offset set (method, frame,
status and body) before passing through `_pages()` and the unchanged native projection
and checkpoint replay contracts. Stop, authorization (`401`/`403`), foreign
`ReturnSheetRecordId`, changed `TotalRecords` within one query, and original-byte
contradictions are fatal, not DOM fallback. Ordinary evidence refusals use whole-return
`json-first` DOM fallback. Diagnostics record only fixed gate enums (including distinct
endpoint-role, opt-in, identity, binding, document, route-policy, locale, timezone,
budget and stale-document refusals), a fixed role token, table ordinal, status,
page/total counts and duration; an unresolved endpoint emits the neutral
`masa.direct_acquisition_refused` event. When Masa direct acquisition is enabled, the capture manifest stores `masa_direct` and `detail.source` diagnostics include fixed summary fields (`masa_direct_gate`, quarantined/reacquired/completed endpoint counts); no URLs, values, or payloads. The shared paginator-total parser now
accepts locale-grouped totals (`1.234`/`1,234`) in both passive and direct paths;
only former refusals become accepted. Default DOM, CLI passive `json-first` with
`--no-masa-api-first`, and Desktop DOM behavior are unchanged.

PPN `No.` column contract: PPN component grids render the page-local `Data`
index (`1..len(Data)`) exactly as the existing projection does; Unifikasi grids
render the global ordinal (`First + index + 1`). Direct acquisition may use a
larger API page size than the passive 10-row DOM grid, so the PPN `No.` column
is page-local and can differ from passive DOM numbering while tax fields, row
order and row counts match. Do not describe cross-page-size output as universal
cell-for-cell parity, and do not rewrite historical checkpoints to normalize
numbering.
