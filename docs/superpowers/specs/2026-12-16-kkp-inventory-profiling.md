<a id="optimisasi-inventory-bersama-generator-dan-penghapusan-kkp"></a>
# Shared inventory optimization for generator and KKP deletion

Status: implementation separated from PR #460, based on main 866dbe4.
Scope: timing profiling and local optimization that do not reduce verification
bounds, not a change to write-permission semantics.

<a id="bukti-awal"></a>
## Initial evidence

Live deletion 43/43: 1.200,74 s after confirmation, 43 case reads
(199,81 s), 86 list reads (404,45 s), 43 deletes (205,92 s), and
390,56 s outside the API evaluation duration. The guard and parsing
share is not yet known. PR #456 removed redundant reads for existing
generate rows, not pre/post reads for new create rows.

<a id="p1-dan-p3---pengukuran"></a>
<a id="p1-dan-p3-pengukuran"></a>
## P1 and P3 - measurement

Add a `kkp.profile` aggregate event at the guard before/after each
route, `JSON.parse` of the response inside the iframe, `parse_rows` in
Python, and canonical serialization + hash of all deletion rows (one
aggregate per inventory). It does not record payload values or hashes.
See docs/diagnostik.md for the nested-duration relationship and how to
read it.

Synthetic local benchmark on the operator laptop (30 iterations per
size, `server_row` fixture data, no Coretax access, no active login session):

| Rows | Parse create median (ms) | Parse delete median (ms) | Fingerprint only median (ms) |
| ---: | ---: | ---: | ---: |
| 43 | 0,131 | 0,534 | 0,321 |
| 150 | 0,471 | 2,076 | 1,300 |
| 500 | 1,742 | 6,959 | 4,157 |

Small fixtures are not live payload sizes and do not infer server or
live guard cost. Repeat the measurements on PR artifacts with generate
and delete batches that the operator has already authorized.

<a id="p2---redundansi-dan-keputusan-keselamatan"></a>
<a id="p2-redundansi-dan-keputusan-keselamatan"></a>
## P2 - redundancy and safety decision

For N changes, each pre-write and post-write read is still required
(2N, excluding preview and polling if any). The candidate to reuse the
previous post-read would reduce this to N+1; at N=43 it saves 42 list
reads, about 197,4 s of API time at the 4,70 s average, *if* safe. But a
post-read is only a snapshot at that moment, not a guarantee that no
change happened before the next write. The pre-read catches changes
after callback/progress or other user activity, including draft
status/content changes. Mutation tests after the first create and
before the second delete ensure there is no second dispatch. Removing
the pre-read widens the TOCTOU window that already exists between the
check and the write; a post-read cannot cancel a delete. No server
conditional-write, revision/ETag, or transaction contract was found
that binds a snapshot to the next action. Therefore this PR does not
reduce network checks.

Local optimization: deletion uses the observed Counter from the
reconciliation result exactly matching expected, without recomputing
Counter subtraction. After review, the generator again uses the
baseline as the single source of truth; a separate set index is not
worth the benefit at a maximum of 500 rows. There is no change to
fingerprint, dispatch order, retry, guard or authorization.

<a id="p4---bukti-api-bulk"></a>
<a id="p4-bukti-api-bulk"></a>
## P4 - bulk API evidence

AGENTS.md, spt_desktop/kkp_api.py (_ROUTES and delete), and source
contract tests document one POST workingpaper/delete per row with the
scalar OwnerDataRecordId from the per-row Hapus control. No bulk contract
is verified in the examined repo source. This is not proof that the
server lacks one. The intranet was not tested with guessed routes, and
there is no live UI asset inspection in this PR yet. Next step: the
operator opens the same UI through normal authentication, and does a
read-only inspection of loaded controls and frontend assets to find a
bulk contract, without sending writes. If one exists, verify identity
selection, eligibility conditions, per-row results, atomicity/partial
failure, Stop and reconciliation in a separate design before live use.
Do not try to send an array to a scalar endpoint.

## Acceptance

Synthetic browser tests exercise the actual JSONL events for
create/delete lists, numeric timing and count, with no identity/token
and one request. Concurrency tests check that the next write is blocked
after the inventory changes. CI and live profiling still need
verification on the latest head.


<a id="follow-up-review-dan-bukti-live-16-desember"></a>
## Follow-up review and live evidence, 16 December

Generate COMPLETE 61/61, 121,026 s after confirmation, total guard
2,623 s (2,17%), list API 21,057 s and create API 89,182 s.
Delete snapshot 16:22:32 WIB: 4/61 already reconciled, the fifth delete
HTTP 200 and the post-delete read already got HTTP 200 but the following
guard was not yet recorded. Average of 4 cycles 120,33 s; case API
20,33 s, list 19,68 s, delete 18,63 s; before/after guard about
4,73/4,76 s per call; fingerprint average 2,07 ms.
This evidence does not show a hang or retry, but API and browser RPC
latency is much higher than the generate session. The specific
transport/server/host cause is not yet known. Do not change the running
live process or reduce checks to work around that latency.

Profiling stays at INFO for acceptance without extra configuration.
Review raised the bounded-queue risk: the complete generate log had
1.432 ordered events with none dropped, and the following deletion
snapshot (16:23:08 WIB, 5 verified) had 151 ordered events with none
dropped. There is no evidence of queue pressure in either session; the
risk if logger load differs remains. Check sequence/dropped on every
run. New tests cover the before and after guard paths for a refusing
API. Generate consent records the confirmed planned row count including
Sudah ada rows (0 if refused), not the number of create requests.


<a id="follow-up-pemisahan-latensi-p1-p5"></a>
## Follow-up on P1-P5 latency separation

Live snapshot at 16:27:12 WIB showed 7/61 deletions verified with all
completed API calls having ok status. Host at measurement time: free
RAM 1.334 of 7.937 MB, CPU load 13%, 8 logical cores. A single snapshot
does not prove RAM/CPU pressure as the cause. Do not change process,
browser or network priority while the job is running.

P1/P2: measure ElementHandle.evaluate round-trip in Python, binding
function time in the renderer, residual, route/Stop checks, and frame
status/URL checks. Sub-step readings are recorded on existing guard
events, without extra RPC. All checks and short-circuit refusals are
retained.

P3: measure Frame.evaluate round-trip in Python; in the same script
measure total script, fetch up to headers, body read, and total fetch
including failure. Residual is the elapsed difference, not pure IPC.
Do not sum nested components; see docs/diagnostik.md.

P4: renewed source-contract search, KKP commit history, and
KKP/workingpaper/Coretax JS/HAR asset names in Downloads found no new
bulk evidence. Do not open or attach a debugger to the live browser
that is deleting KKP. No live frontend asset has been inspected yet;
read-only inspection is needed in a separate session after the job
finishes. Do not guess endpoints, send arrays to scalar routes, or
test writes to discover a contract.

P5: with 61 changes, removing the pre-read after the first row would
hypothetically reduce 122 to 62 list reads; based on the 19,68 s/list
snapshot, 60 list reads equal about 1.181 s of API time alone. However,
the pre-read detects concurrent changes before the second dispatch;
existing create/delete tests prove this need. Without a verified
conditional write/revision, keep 2N pre/post reads. Do not remove the
guard that binds every API call. The next safe optimization must be
based on new profiling results, not on sacrificing revalidation or
assuming bulk support.

Acceptance: run a new build on authorized generate/delete batches
after the current job finishes; match API and guard events, compare
p50/p95/total residual versus fetch, and check dropped and sequence.
Old artifacts do not contain the new granular measurements.


<a id="follow-up-penjadwalan-chromium-konsolidasi-rpc-dan-http-body"></a>
## Follow-up on Chromium scheduling, RPC consolidation and HTTP body

Live build 870c653 was stopped at 16:56:01 WIB, CANCELLED 3/51,
with no timeout or API refusal on this run. Three verified cycles
72,767 / 117,967 / 74,846 s. After confirmation, 13 APIs completed
(4 case, 6 list, 3 delete), 26 guards completed: guard residual
93,371 s, renderer guard 0,0036 s; API residual 45,688 s, fetch
144,166 s, body await 95,209 s.
48 of 51 selections were not yet deleted based on 3 verified results;
a new preview remains mandatory before confirmation.

P1: the bundled Playwright runtime loads the default chromiumSwitches
--disable-background-timer-throttling,
--disable-backgrounding-occluded-windows, --disable-renderer-backgrounding.
Do not duplicate flags or turn off the sandbox. Local synthetic Edge
benchmark (venv Playwright 1.65.2, n=5 per mode, all routes fulfilled by
local fixtures, sandbox on): guard median 1,42 ms headless and
1,62 ms headed; 3 RPC 8,26/9,18 ms, 1-RPC prototype
5,48/6,33 ms. Both documents visible/focused. Synthetic CDP window
tests request normal/minimized; guard median 1,40/0,95 ms (n=10).
Both still report visible/focused; real minimization/occlusion is not
proven by these tests. It does not reproduce live second-scale latency;
the production environment and runtime differ. Add passive visibility
and focus observation at API start/end, without changing process
priority, launch flags or user focus.

P2: a TEST-ONLY prototype on synthetic fixtures checks the original
ElementHandle, parent route, child URL and binding before/after the
child fetch in one RPC. Tests refuse duplicate iframes and route
changes before the request. The theoretical potential is 2 fewer
guard RPC per API (8 per 4-API cycle), but changes to the execution
realm, cancellation and post-dispatch refusal must be reviewed. Not
enabled in production yet, even for read routes; do not claim the
Coretax contract is verified. Production still uses before/after
guards and frame.evaluate as before.

P3: distinguish body transfer from scheduling delay or text
decoding. Add passive Resource Timing observation with unique
correlation of internal URL candidates, fetch initiator and time
ranges, without response URLs/content in logs. responseChars is not
bytes; encoded/decoded bytes only when available. TTFB is not
identical to server time; bodyAwaitResidual is not pure CPU. If a
resource entry is unavailable/ambiguous, report the status without
fabricated numbers. No extra request or RPC.

P4: source, the scalar OwnerDataRecordId contract and history still
give no bulk evidence. The live session is closed; there is no
authenticated frontend for read-only inspection yet. Do not guess
endpoints, test writes or resend old data.
P5: fingerprint/parsing is still milliseconds; no worthwhile
optimization or reconciliation change.

Next acceptance: new preview, select the intended batch; compare
visibility/focus, resource_state, network body vs body-await residual,
guard residual and API residual; evaluate whether the pattern changes
between browser conditions. Explicitly record incomplete or unmatched
resource timing.


<a id="pilot-konsolidasi-read-only"></a>
## Read-only consolidation pilot

Syncing main e75f71a (#459) moved the browser transport to
coretax_portal_request.py. Profiling conflicts were resolved with one
shared script; profiling runs only when request.profile is exactly
true, SPT rawResponse still uses the #459 contract.

The SPT_KKP_COMBINED_READ_RPC=1 pilot defaults OFF, only four read-only
routes (case/list/reference/period). It still uses the original
ElementHandle; Python checks Stop, cached parent/URL/detached before
and after the RPC. The renderer checks parent route and binding as
well as child URL, preserves document identity, runs the shared
transport with child-window primitives and re-checks before accepting
the response. There is no dynamic eval, script-element injection or
token leaving the browser. Write/context stays on the old path and
there is no automatic fallback when the pilot refuses. Inventory/case
revalidation and batch reconciliation are unchanged.

Synthetic real Edge tests compare method, body, authorization,
request_from, languageid, checksum, Origin/Referer and results on all
seven routes; ensure the three write routes do not select the pilot;
refuse duplicate/route change before/after RPC, missing/expired token,
Stop and bounded list retry. No live requests are made. Before live
opt-in, test read-only preview/catalog without deletion confirmation.
The combined_read log mode separates measurement results from legacy.
For normal deletion, the pilot stays OFF until read-only acceptance is
verified.


<a id="acceptance-dan-default-combined-read"></a>
## Acceptance and combined-read default

Live exact build f2262898 (PR head bf35664), headless, 45/45 deleted
COMPLETE, inventory 0, exit 0, 27,192 s after consent.
183 API HTTP200/ok, 180 after consent: 135 combined read,
45 legacy delete; no retries, no dropped events or sequence gaps.
Legacy delete guards were also fast, so cross-session comparison does
not isolate the consolidation effect.

Synthetic A/B benchmark on an office laptop with production runtime
Python 3.14.8, Playwright 1.66.0, Edge 159.0.4402.55, sandbox on,
headless, visibility visible, focus false. Three independent browsers;
in each browser, same context/page/iframe and fixtures, 3 warmup pairs
per route, then 20 pairs per route with alternating AB/BA order,
60 pairs per route (240 total, 480 measured APIs). All requests were
fulfilled by fixtures or blocked; service workers blocked. No live
requests. Fixture chars: case 51410, list 58535 (45 rows),
reference 155567, period 895. Measure end-to-end _call including guard;
check method, body, Authorization/request_from/languageid/X-DGT-CODE/
Origin/Referer headers and identical results per pair. Median
legacy/combined (ms): case 9,495/7,559 (-20,40%), list
16,515/13,130 (-20,49%), reference 15,555/13,015 (-16,32%), period
6,831/4,764 (-30,26%). P95 legacy/combined (ms): 12,683/9,669;
23,111/16,069; 19,272/15,640; 9,098/6,771. Combined won 224/240 pairs.
All per-route medians improved on every round. This benchmark does not
reproduce the slow live throttle and is not an A/B against the Coretax
server.

Enable combined read by default after the live evidence and
benchmark above. Override SPT_KKP_COMBINED_READ_RPC=0 selects legacy,
=1 selects combined; other values are not passed through by
worker_environment and do not change the default.
There is no automatic fallback, no combining of writes or reduction
of inventory reads, and no change to consent/retry.

