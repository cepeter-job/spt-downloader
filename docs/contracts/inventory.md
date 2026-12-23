# Submitted inventory, capture and list restoration

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Data and access safety

- Commit source, documentation and clearly synthetic tests only. Never commit real taxpayer identifiers/records, captured JSON, Excel/PDF outputs, cookies, credentials, browser profiles or local virtual environments.
- Preserve NPWP, year, return identifiers and source values exactly. Use only authorized browser access; never bypass login, CAPTCHA, MFA or taxpayer permissions.
- Authentication session reuse stays inside the dedicated application-owned persistent browser profile. Do not export/import standalone browser cookies or storage-state credentials, or introduce a parallel replay lifecycle without a separately reviewed security design and synthetic integration evidence. A session discovered while waiting for the sign-in form may be reused in manual account mode only after normal search-page readiness verification; a selected saved account with unproved identity must remain blocked. Stop takes priority before reuse.
- Click only inspected read-only navigation/View controls. KKP creation and
  selected-draft deletion use the explicitly confirmed working-paper API actions in the [KKP contract](kkp.md). Never guess row actions,
  submit or cancel returns, generate other remote documents, or send emails.
- Stop requests take precedence over running capture. Delayed process notifications must not restart a stopped job. Keep limited or failed runs explicitly PARTIAL.
- Do not fabricate missing tax data, simulate live API output, or create files for tax types absent from the captured scope.
- New live inventories collect only the inspected same-taxpayer SPT Dilaporkan list. Do not scan archived or other status lists, reinterpret old all-status checkpoints as submitted-only evidence, or certify a missing/ambiguous submitted link as an empty inventory.

## Single-type CLI scope

The consolidated `--spt-only {badan,pph21,unifikasi,ppn}` selector (with
`--spt-badan-only` retained as the deprecated `badan` alias and its
`spt-badan-only` resume key) is an exact literal detail selection for one
tax type, not a filter on submitted-list inventory acquisition. Keep the
original full inventory and persisted hash-bound `selection.json` intact;
only the identified records of the selected `Jenis Pajak` may receive
View/detail capture, and MPN must not run for this explicitly selected
scope. No matching records must fail closed. The scope is persisted
atomically with the selected IDs in `selection.json` and mirrored to
`run.json`; resume must explicitly retain the same scope before browser
startup, and a flag-less or different-scope resume is refused. A matching
resume continues only that subset and still skips MPN. Ordinary CLI
behavior, desktop selections without a CLI scope, and other taxes remain
unchanged; legacy manifests without the selection scope key keep their
prior behavior. Source/Excel COMPLETE refers only to the explicitly
selected type scope, never to unrelated SPT or MPN. Preserve exact year,
NPWP, original record identity, DOM-only opt-in, Stop, and PARTIAL
contracts.

## Submitted inventory metadata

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

## Tab and panel readiness

Tab eligibility, caption, click resolution, click dispatch, overlay and panel readiness use one shared 180-second deadline per tab. Panel readiness starts its own duration clock for `capture.panel_timeout` without extending that deadline. Each locator read gets at most 1000 ms locator-resolution slice and the remaining budget, checks Stop first, and must not authorize capture after the final read exceeds the deadline. A successful read or overlay wait that returns after expiry is rejected before its result is used. Playwright's `locator.evaluate(timeout=...)` bounds locator resolution, not JS execution; the post-read Stop/deadline check is the acceptance gate. Click resolution may retry read-only bounded locator resolution until a validated current tab element is available, then dispatches exactly one click; an uncertain dispatched click is not retried. Keep caption/current control binding, controlled-binding history, unique owning view and actual visibility checks. One separate 1000 ms value-free timeout probe is diagnostic evidence only; it cannot authorize capture or a PDF request.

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

## Initial detail-list restoration

For a submitted return at verified offset zero, a visually enabled Previous
button is a contradiction unless the same owned response remains current
and every row in the single owned visible table has a unique, nonempty
receipt number matching the response exactly in order. The control is
never clicked for this exception. Missing or ambiguous evidence still
refuses capture; filter, row identity, metadata and View checks still apply.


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

## Same-tab history eligibility

Same-tab detail restoration may use browser history only after successful View capture, exact same inventory group, and positive exact Navigation API predecessor evidence. It still requires a fresh document-bound list response, filter/record/metadata checks and inspected View. No cached response reuse; one bounded missing-response probe disables history reuse for the job, and changed ownership remains fatal. Paginator restoration moves from the verified actual offset toward the target, verifying every offset and page size without replaying pages already reached.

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

## Historical same-selection acceptance

2026-12-10 same-selection acceptance on e5405e5: 45/45 complete, 25 native and 20 DOM fallback, list restore 767.90 s versus 409.98 s, 13 L1 and six L2 build gates, one Unifikasi request-failed manifest, 21.48 MiB sealed metadata. The older log does not identify the required-loaded-role refusal or failed request endpoint; do not assert a proven cause from those events. Check PPN catalog readiness before the native build probe, log fixed role/refusal categories and a successful refresh separately from structural eligibility, and classify the exact reviewed Unifikasi endpoints on request failure without logging URLs, exception text or values. Failed requests remain incomplete and no synthetic POST retry is authorized; the sole exception is one fresh natural Masa/PPh21 grid seed after tab re-entry under [native-masa](native-masa.md#masa-and-pph21-direct-grid-page-acquisition). Use owned goto for live list restoration, with history disabled by default pending a controlled comparison; retain verified relative pagination and instrument navigation, response, page-size and paginator costs separately. Do not sum nested timers into worker wall time. A fresh same-selection live run is required to establish coverage and performance gains.

## Controlled list restoration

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

## Accelerated CLI pagination using a verified baseline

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


## Windows JSON mode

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
