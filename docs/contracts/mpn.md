# MPN capture and workbook proof

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Scope, catalog acquisition and output verification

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
cross-year/malformed/missing meanings remain unresolved. Fresh direct-list-first
captures with the reviewed current provider pair record a blank-classification
policy for held replay when a qualifying negative detail exports blank accounting
classification cells when both original detail codes are explicit JSON null and
both echoed header codes exactly match the nonempty literals on its independently
held parent. The workbook preserves the payment and the original source retains
both nulls. Positive and zero details remain excluded. Captures with no recorded
policy, single nulls, absent keys, and missing or contradictory echoes retain the
original qualification rules. Only original same-
attempt id-ID reference bytes with unique codes and explicit null ValidTo supply
labels; no cache clock/version selection is admitted. The operator-approved
exception permits one adapter-owned GET of the exact four-type id-ID reference
route when missing catalogs explain all parent reference mismatches. It requires
the owned Service-Worker-blocked context, both loaded source pins, retained
Document/attempt/literal ledger, original selected-scope unfiltered list and no
pending admitted source. Read the current Document identity and connected
provider script URLs in one bounded page evaluation using the retained
Document handle. Recheck ownership and the deadline around the read.
Keep one five-second transaction, eight MiB body,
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
The standalone MPN tool in Windows uses direct API pagination. Fresh full or
MPN-only CLI runs may opt in with `--mpn-direct-api`. Ordinary all-years
startup still requires the owned Accounting Search at offset zero.
The Windows **Unduh MPN** dialog uses [scoped-only mode](../mpn-period-probe.md#native-scoped-only)
for the entered year. CLI users can select this mode with `--mpn-scoped-only`
together with `--mpn-direct-api`. This applies to standalone `--mpn-only` and
fresh combined SPT+MPN CLI runs; combined runs keep the ordinary all-years
default unless both flags are explicit.
This mode verifies coverage with independent guards before publishing; if a
guard fails, the result stays PARTIAL with no automatic all-years retry.
Fresh scoped-only startup can use one owned 50-row list POST at offset zero
after verifying the current source pair, provided there have been no other
list requests on the retained document. The separate scoped-only receipt
preserves that POST and its original response for held replay.
Page two and later use the verified list request with only the offset changed;
no UI Next click or prior detail response is required. If an eligible parent is
on the observed first page, retain the inspected detail dialog and use its
completed original query as the detail template. If the first eligible parent
is on a later API page, the reviewed current provider pair alone permits a fixed
10-row, empty-filter TransactionDate-descending detail query under the same
language and validated parent. Unsupported provider pairs stay PARTIAL there. Retain the reviewed loaded Accounting pins, exact
taxpayer and document, nonzero non-cancelled Debit list query, page size, ordering, locale,
period scope and final drain. Direct list requests change only the reviewed
offset. Direct detail requests use the completed observed empty-filter query
when available, otherwise the fixed reviewed list-first query, and change
only the offset or the parent identifier from the current validated list page.
If no original reference catalog is held when the first eligible detail is
on a direct list page, use the existing bounded, owned reference GET once
before requesting details. Retain its original bytes; a missing or refused
catalog cannot authorize unproved multi-month period labels. Keep credentials in the browser using the existing in-page
transport. Each exact same-origin grid POST uses one bounded 15-second
transaction with no redirect or retry. Bind its single observed browser
request and original response to the dispatch. Unavailable evidence stays
PARTIAL and identity contradictions remain fatal. Store the private
versioned `direct-list-first-v1` transport and `direct-post-v1` evidence origin and re-prove
the observed bootstrap and every direct query in held replay. Historical
`direct-api-v1` checkpoints still require their completed observed detail before
direct continuation. CLI MPN without the opt-in keeps UI transport. Both
transports use the same three filters. The Windows tool retains its detail
source preference and does not automatically retry a refused capture in UI mode. The Accounting capture accepts the reviewed 17 December 2026 `main.f298e8d090419ba2.js` /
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

## Owned Accounting preparation and response custody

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
and matching label. Allow the label to settle within the original shared
preparation deadline without repeating the selection. A missing/late label
keeps the run PARTIAL; a changed original query remains fatal. Never force
clicks or silently fall back. Keep the ordinary observed list before direct continuation;
the chosen size must stay fixed in capture and held custody. Detail
grid size is not deliberately changed. The live 50-row API contract matched
903/903 original parent identities and content, with 20 list reads including
terminal proof vs 92 for 10. The initial UI picker is a distinct live
acceptance requirement. The pinned read-only detail action may use the exact
source-named `button#ViewButton[type=button]` with `.pi-list` and no HTML title; retain the
legacy exact Detail Transaksi title branch and reject contradictory action
metadata. Bind the selected row first, and require the unique visible Detail
Transaksi dialog/title/grid within one five-second readiness deadline.

The original admitted reference response may finish before the first parent
binding, including after initial UI preparation. Wait at most five seconds for
already owned pending or in-flight source processing before freezing that
binding. Only the separately
approved bounded adapter GET above may acquire a missing catalog before the
strict parent comparison; never use browser cache. Retain its original bytes once in private
evidence even if they were unavailable at open. Changed snapshots stay fatal;
first catalogs arriving after binding stay unsupported. Preserve the earlier
pending-reply and in-flight source latches at final sampling, including valid
empty inventories.
Sticky source/observer safety failures outrank transport failures and deadlines.
Recoverable grid failures preserve Document custody for classification but admit
no more evidence/actions. After the final Document RPC, recheck local Stop/source/
observer state before every actual action; no callback-pumped refusal may be
masked as a successful click or a new identity contradiction.

## Parent and detail binding, pagination and safety refusals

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
rows and literal TotalRecords=First+Rows may declare rounded-tail-v1. Validate contiguous prior coverage and unique parent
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
For callback-aware scans, check Stop before starting a private page write.
Keep the body and receipt checkpoint together once the write starts. Recheck
Stop after baseline partition reads before setting up the single-period probe.
For held coverage probes and scoped-only proof replay, recheck Stop after
baseline custody closes, before deciding coverage or starting UI setup, and
after UI teardown, before interpreting the scan or reading proof.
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

The transitional `--mpn-year-scoped` / `guarded-in-v1` production gate was
removed after scoped-only live acceptance (21 December 2026, one authorized
taxpayer/year: COMPLETE, `scoped-only-in-v3`, 114 parents, empty unknown/null
partitions with a positive complement control; see the PR #500 acceptance
note). Its all-years-witness role is superseded by the scoped-only
complement, unknown-code and null guards plus the held v3 proof;
`--mpn-scoped-only` is the desktop default and `--mpn-all-years` remains the
explicit rollback. The safety principle is unchanged: a PERIOD catalog alone
cannot prove absence of malformed, null or uncatalogued parent codes, so
scoped-only must keep its independent partitions, positive control,
exact-query/bootstrap custody and held replay. Nonempty unknown/null
partitions, identity or snapshot contradictions, or missing/changed original
bytes refuse COMPLETE and stay PARTIAL with no automatic all-years retry.
No scoped raw archive is published to public JSON output, and one-taxpayer
live evidence does not establish cross-taxpayer generality. Old
`guarded-in-v1` private receipts no longer validate through the strict reader
and fail closed as an unsupported scope mode; already-published workbooks and
retained raw evidence on disk are preserved. The read-only
`--mpn-period-probe` and `--mpn-coverage-probe` diagnostics and the ordinary
all-years capture are unchanged.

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
before considering removal of the all-years witness. Never publish private responses,
identities, query values, or workbook data in the PR.

MPN source ownership refusals additionally report only the first failed fixed
`mpn_ownership_reason`: navigation, frame, method, page_route, request_url or
resource_kind, in the existing short-circuit order. Keep the original first
refusal event and sticky fatal escalation. Other source stages omit the reason;
never log the compared values or infer a live repair from the new diagnostic.

## Qualified-row occurrence and partial coverage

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

## Scoped period clear

Issue #156 (1 Nov 2026): for the owned MPN Accounting period clear
action, count the `#filterPeriodCode` widgets inside the uniquely bound
`ui-grid` before even considering its clear icon. Two period widgets
with one clear button are ambiguous; refuse the action and keep MPN
PARTIAL. Record only fixed `mpn_period_widget_state` categories,
never controls' labels, values or paths. This cannot authorize a
different widget, a filter bypass or unreviewed reference GET.

## Date clear dispatch bound

The source-proven MPN transaction-date Clear date uses the same5000ms maximum
actual dispatch timeout as Search, always within preparation's original45s
deadline. Trial-only readiness retries remain separate from the single actual
click. Preserve final ownership/Stop/sticky-failure checks, exact clear-response
custody and the second Search's independent unfiltered-query proof.
