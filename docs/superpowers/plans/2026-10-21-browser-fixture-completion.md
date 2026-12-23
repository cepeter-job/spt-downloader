<a id="penyelesaian-prioritas-4--fixture-browser-sintetis"></a>
<a id="penyelesaian-prioritas-4-fixture-browser-sintetis"></a>
# Priority 4 completion — synthetic browser fixtures

Baseline: `e8624a8414a20e3edad8d87c80df8393d77d8f1e`, merge result of PR #69.
Goal: complete browser-process reuse opportunities that reduce launches
on the two Windows shards, while preserving a fresh context per case and all
capture, identity, pagination, cancellation, and package contracts.

<a id="cakupan-yang-diperiksa"></a>
## Reviewed scope

| Group | Old browser cases | Modules |
| --- | ---: | ---: |
| PPN requested choice, capture readiness, recovery | 18 | 3 |
| PPN DOM context and layout | 6 | 2 |
| Inventory browser and listing, including all consumers | 61 | 8 |
| Total | 85 | 13 |

All these modules contain 208 cases, including non-browser controls. Browser
fixtures remain non-autouse and are requested only by browser cases. Two
inventory helpers must be migrated together because two consumer modules use both.

<a id="langkah-dan-kontrak-penerimaan"></a>
## Steps and acceptance contracts

1. Preserve the 208 existing workload identities and all old assertions.
   Use the browser from `support_isolated_browser`, with a fresh context
   closed via `finally` for each use. Do not move state,
   routes, monkeypatch, metrics, or IndexedDB to module scope.
2. Keep timezone `Asia/Jakarta` only on the listing helper, the context default
   on the inventory helper, page/context route levels, timeouts, all fixture data,
   and the `test_json_inventory.context()` data function. Register fixture dependencies
   explicitly on each consumer module.
3. Replace one 100 ms auxiliary wait with a completion event for the POST request whose
   URL and payload match exactly, with a 5-second bound. Keep assertions that
   auxiliary responses do not change observer sequence or binding. Add
   one regression specifically for IndexedDB/route isolation between the two helpers in the same process.
4. Run three baseline/candidate pairs on Windows with the same lock/runtime and
   workload; reverse the order of the second pair. Check full session timing,
   browser lifecycle, all phases/JUnit, hashes, commit/tree/run/attempt, and
   artifacts. Run the isolation regression separately so workloads stay comparable.
5. Remove temporary profiling tools, document the results and limits, verify the
   full suite and package on the final head, merge after required gates pass,
   then check the main run and merge-result artifact.

All pytest, browser, product, self-test, and build execution is on GitHub
runners. Local checks only read source, AST, metadata, and artifacts.
Changes do not cover production code, dependencies, cache/shard policy, or
CI gate reductions.

<a id="keputusan-untuk-kasus-yang-dipertahankan"></a>
## Decisions for retained cases

Two browser variants in `test_json_capture.py` are on different shards; per-module
reuse does not reduce launches on the current two-shard pipeline. One browser
case in `test_pr20_residual_contracts.py` has no partner for
reuse. Keep all three. Every other real browser launch already uses
module-scoped fixtures or deliberately tests process/profile ownership.

Login delays, late prefill, readiness/cancellation polling, and synthetic child
processes are necessary behavior controls. Keep all those
controls. Savings are established from measurement results, not from
estimated launch counts or the number of sleep milliseconds removed.

