<a id="prioritas-4--penyelesaian-reuse-browser-dan-readiness-fixture"></a>
<a id="prioritas-4-penyelesaian-reuse-browser-dan-readiness-fixture"></a>
# Priority 4 — completing browser reuse and fixture readiness

Measurement date: 21 October 2026. The change is discussed in
[PR #70](https://github.com/cepeter-job/spt-downloader/pull/70), after the merge of
[PR #69](https://github.com/cepeter-job/spt-downloader/pull/69).
The [first batch audit](2026-10-21-browser-fixture-performance.md) remains the
source of its own results; the percentages of the two workloads are not summed.

<a id="keputusan-dan-kontrak-yang-dipertahankan"></a>
## Decisions and retained contracts

Complete Edge process reuse for the 85 browser cases that still opened a process
per case. All use the already available module-scoped browser fixture; every use
still gets a new context, closed in `finally`. No route, page, storage, catalog,
metric, or monkeypatch is shared between cases.

| Module | All old cases | Old browser cases |
| --- | ---: | ---: |
| `test_ppn_requested_choice.py` | 12 | 8 |
| `test_ppn_capture_readiness.py` | 5 | 5 |
| `test_capture_recovery.py` | 5 | 5 |
| `test_ppn_dom_context.py` | 3 | 3 |
| `test_ppn_dom_layout.py` | 9 | 3 |
| `test_inventory_year_browser.py` | 5 | 5 |
| `test_json_inventory.py` | 90 | 8 |
| `test_inventory_year_collection.py` | 8 | 7 |
| `test_inventory_readiness.py` | 10 | 5 |
| `test_period_cache_readiness.py` | 10 | 10 |
| `test_period_metadata_conflict.py` | 7 | 7 |
| `test_inventory_list_binding.py` | 21 | 9 |
| `test_period_cache_diagnostics.py` | 23 | 10 |
| Total | **208** | **85** |

All identities, parametrization, old assertions, payloads, HTML, fixture choices,
and readiness/cancellation controls are retained. The two inventory helpers and
all consumers were migrated together so as not to leave a nested sync Playwright
manager in modules that use both. Every consumer registers the browser fixture
explicitly; data/export tests still do not request it.

The listing helper keeps the `Asia/Jakarta` timezone, context-level routing for
popups, and the 5000 ms page timeout. The inventory helper keeps the default
context, page-level routing, and the same timeout. The data function
`test_json_inventory.context()` is unchanged. The `Locator.evaluate` monkeypatch
remains function-scoped; the context is closed before the patch is restored.

One 100 ms auxiliary wait was replaced with
`page.expect_request_finished(predicate=..., timeout=5000)`, installed before
dispatch and matching the exact URL, POST method, and JSON payload. The assertion
that the auxiliary does not change observer sequence/binding remains. The
[Playwright contract](https://playwright.dev/python/docs/api/class-page#page-expect-request-finished)
places `requestfinished` after the response and body completion. In the reviewed
observer handler, this identity-only payload is rejected before body reading.

One new regression, `test_inventory_helpers_isolate_catalog_routes_and_metrics`,
checks the IndexedDB catalog, timezone, routed popups, context closure, new
metrics, and rejection of old helper routes on the next context in the same
browser process. The generic regression from PR69 still checks cleanup on failure
and cookie/local storage/session storage isolation. Production code, production
deadlines, dependencies, shard split, and all package gates are unchanged.

<a id="revisi-dan-lingkungan-pengukuran"></a>
## Revisions and measurement environment

| Evidence binding | Value |
| --- | --- |
| PR69 merge-result baseline | `e8624a8414a20e3edad8d87c80df8393d77d8f1e` |
| Baseline tree | `96139da638ee7cb9b7a2b40ca056aa0ea1368d9d` |
| Measured candidate head | `306f8969796f2d363c1a5e546df21e5a92dd0f95` |
| Executed merge checkout | `5612a743eb1db9cddce1e095caa0b19b6314435c` |
| Measured candidate tree | `559842e29a7e2cfb90939871b7e771f0556de6fe` |
| Comparison run, attempt 1 | [39624130220](https://github.com/cepeter-job/spt-downloader/actions/runs/39624130220) |
| Runner and runtime | Windows 2022, CPython/GIL 3.14.8, Edge 155.0.4283.45 |
| Dependencies | Playwright 1.64.0, pytest 9.1.1, uv 0.13.4; locked install with hashes |
| Test lock SHA-256 | `71a0daa44473eeb882e73dd8f5902840956c111281c75952f302af7987bdb82f` |
| Profiler SHA-256 | `f246fd9766603b86e090860ec1144ffbf09a78465b4d81d977f97fa629c6a5fc` |
| SHA-256 of the sorted list of 208 node IDs | `30efb4976301fdaba110afb0cb4b2503193c32ed46d9312ce63a1c47cbae8ade` |

The comparison inventory comes from PR69 run
[39607973554](https://github.com/cepeter-job/spt-downloader/actions/runs/39607973554),
attempt 1, checkout `3a02401a636ec1762d9a9810db856b52573f5645`, artifact
`12349077203`. That inventory covers 3.595 complete identities and 568 portable
ones. The PR checkout tree is identical to the merge-result baseline tree, and the
208 identities were re-selected exactly from its original manifest. This
inventory source is still recorded as a `pull_request` event; tree equality does
not prove a main push run or main69 attestation.

The comparison inventory ZIP is 64.221 bytes, SHA-256
`11031e13a42d951e29ef4f0f87a752e6c06da3e35e112b632ecab4c296381d96`.
The SHA-256 of the original manifest bytes is
`9d22c764013b290b9707615bd1585dd490fab6230426658d049d31ebf3d9314c`.

<a id="tiga-pasangan-pada-workload-yang-sama"></a>
## Three pairs on the same workload

Each job uses the same lock environment for baseline and candidate. Pair 2
reverses the order. The two isolation regressions were run separately after the
comparison so the 208 old cases remain comparable; only one regression is new.
There is no retry or result selection. Total **3 × (208 + 208 + 2) = 1.254 executions**,
all passing without failure, error, or skip. All 3.762 setup/call/teardown phases
match the JUnit and selected identities.

The following durations are pytest session intervals recorded by the profiler, in seconds.

| Pair | Order | Baseline | Candidate | Decrease | Reduction |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Baseline → candidate | 296,269 | 160,445 | 135,824 | 45,845% |
| 2 | Candidate → baseline | 299,144 | 173,854 | 125,290 | 41,883% |
| 3 | Baseline → candidate | 330,888 | 188,085 | 142,803 | 43,158% |
| Median of paired results | | | | **135,824** | **43,158%** |

The median is computed from the differences/percentages of each pair, not a
percentage of the difference between two separate medians. The reduction appears
in both orders. These three observations do not separate order effects from
runner variation and do not yet measure long-term flakiness.

Combining all phases for the 208 cases gives a median paired reduction of
135,435 seconds (43,272%). All 123 non-browser controls remain
included. The figure for the 85 browser-case subset alone is not used as the
headline, because pytest can charge module browser teardown to the last control test.

The separate two-regression sessions took 4,780 / 6,601 / 5,422 seconds on pairs
1 / 2 / 3; median 5,422 seconds. This cost is not included in the 208-case comparison.
Session measurement does not include runner provisioning, environment
installation, total interpreter time from start to exit, or the entire Windows pipeline.

<a id="biaya-lifecycle-yang-berkurang"></a>
## Reduced lifecycle cost

Each pair observes **85 → 13** Playwright starts, Edge launches, browser closures,
and Playwright stops on the shared workload. All 85 uses still create a new
context. The baseline created 31 implicit contexts via `Browser.new_page()` and
54 explicitly; the candidate creates 85 explicit contexts. This counter-category
change is not an addition of cases or a reduction of isolation.

| Operation, exclusive time | Baseline median (s) | Candidate median (s) | Paired-difference median (s) |
| --- | ---: | ---: | ---: |
| Closing browser | 53,043 | 3,908 | 48,973 |
| Starting Playwright | 29,544 | 4,483 | 25,062 |
| Launching Edge | 17,765 | 2,886 | 15,128 |
| Stopping Playwright | 1,034 | 0,163 | 0,872 |

Operation durations are already inside the phase/session times. Do not add them
again as separate savings. Exclusive time avoids double-counting nested wrappers.
Context/page cost changes also move API categories, so each category does not
isolate a single cause of savings.

The regular pipeline uses two shards. All 13 modules have browser cases on both
shards; the fixture structure means **26 launches** for those 85 cases in that
pipeline. The 26 figure is a calculation from inventory/shards, not a full-pipeline
instrumentation result. The serial 85 → 13 reduction must not be used as the
process count for the whole two-shard pipeline.

The auxiliary change only removes the fixed **0,1 second** budget per use. The same
profiler gives `expect_request_finished` no separate category; its cost remains in
call/session time. Total fixed-wait counts changed 689 → 628, 694 → 650, and
689 → 664. That net difference also follows product polling and events, so it is
not attributed entirely to one removed wait. Production fixed waits and deliberate
timing controls remain.

<a id="rantai-artifact-dan-verifikasi"></a>
## Artifact chain and verification

Each ZIP was downloaded again by ID and checked against size and GitHub API
digest. Each contains exactly seven files: JSON profile and JUnit for baseline,
candidate, and regressions; plus `comparison.json`. Independent checks matched
commit/tree/parents/run/attempt, inventory source, runtime, lock, profiler, Edge
version, session order, identities, every phase, and recomputation of all figures.
The profiler does not record API arguments, request URLs, storage, tax values,
exception text, or capture contents.

| Pair | Artifact ID | ZIP size (bytes) | ZIP SHA-256 |
| --- | --- | ---: | --- |
| 1 | `12357175273` | 59519 | `1c9d7947412efbf2be1190cfbf27b4a0ab5dc729e80f0a92dc19593e32bc7410` |
| 2 | `12357055591` | 59462 | `89bcd9c1aac5bad7ec5cf484305044657cfce8eb885bd58b4b25c41b3e6e5d03` |
| 3 | `12356696883` | 59823 | `49052425ff62776097837c097a7670994bb9d5cb76594ce13665c4b25e3c3ef4` |

All pytest, browser, self-test, and build execution ran on GitHub runners. Local
checks only read source/AST/Git and artifact metadata/hash/JSON/XML. Temporary
profiling workflows and plugins were removed before final revision verification.
Full suite results, source/frozen self-tests, package checksums, exact-ID artifact
readback, and post-merge main status are recorded on
[PR #70](https://github.com/cepeter-job/spt-downloader/pull/70) with its
revisions/runs; this benchmark alone does not replace those gates.

<a id="disposisi-peluang-tersisa"></a>
## Disposition of remaining opportunities

The two `test_json_capture.py` browser variants are on different shards. Per-module
reuse does not reduce launches in the current two-shard pipeline. One case in
`test_pr20_residual_contracts.py` has no pair for reuse. All three are retained.
Other real browser launches already use module scope or deliberately test
process/profile ownership.

Late login/prefill waits, readiness/cancellation, and synthetic child processes
are necessary behavior controls. There is no removal of production timeouts,
reduction of pagination/identity, reduction of package gates, or parallelization
of GUI/Job Object tests within one runner. With this batch and PR69, all reviewed
reuse opportunities that reduce launches on the two shards now have
implementation, measurement, and isolation contracts; whole-pipeline figures must
be measured separately if ever needed.

