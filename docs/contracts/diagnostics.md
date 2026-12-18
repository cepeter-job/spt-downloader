# Capture diagnostics, ownership and DOM pagination

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Large Corporate tables: readiness, RPC timing and opt-ins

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
[approved bounded MPN adapter acquisition](mpn.md#scope-catalog-acquisition-and-output-verification) may do so. Never infer a catalog from cache or map a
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

## Privacy-safe failure categories

Capture table/panel/view failures and the inventory catch use only fixed
`capture_timeout`, `capture_safety_refusal` or `capture_failed` messages. Keep
their existing PARTIAL/Stop/filter/PDF behavior and later-panel recovery.
Diagnostic `error=exception` uses the closed type/frame sanitizer; never replace
it with arbitrary exception class names or serialize exception text. Optional
diagnostic root lookup, including RuntimeError and logging OFF, cannot prevent
CLI execution. Keep old private checkpoints readable.

## L11-A catalog timing opt-in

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

## Detail failure reporting

Detail collection records only the existing fixed capture error categories in
run/checkpoint/console messages, never an external exception's text or string
conversion. Retain original safe error type/frame diagnostics, cancellation and
fatal JSON safety semantics. Owned list restoration lives in the same browser
module helper, preserving module hooks, request/page identity, operation order
and all checks before View. Source-only quality inventories use the explicit AST
definitions in `scripts/quality_inventory.py`; their counts are not runtime proof.

## Issue #143 round 5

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

## Issue #143 rounds 6–11 and issue #161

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
Except for the separately [source-proven overseas-control table](native-corporate.md#l3-standalone-overseas-controls), a visible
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

## MPN code inventory diagnostics

Classify the availability of the exact original code inventories for
mismatched Accounting parent fields using only fixed
`mpn_mismatch_reference_state` categories. This is diagnostic only;
do not reinterpret missing inventories as successful matching,
downgrade genuine three-field contradictions, or click the Detail
action after any source/display identity mismatch. Source pins,
full-parent filter proof and strict final MpnSafetyError are unchanged.

## Corporate DOM cursor and pagination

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

## Bounded readiness, fused cursor and current page cap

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

## KKP runtime pressure

KKP runtime pressure diagnostics are observation-only: no new portal RPC,
automatic retry, dispatch decision, or process termination. Only with the
exact opt-in SPT_DIAG_KKP_RUNTIME=1 propagated to the worker (not bootstrap),
sample native Windows host RAM/commit, CPU, paging and bounded owned process aggregates
on a separate thread; never log PIDs, process names or raw command lines.
Treat incomplete samples and cleanup identity checks as unavailable. Match
GUI worker.finished with worker cleanup by job reference; do not infer a
global absence of orphans from observed descendants. Renderer gap is a
heuristic, not proof of server or host causation.
