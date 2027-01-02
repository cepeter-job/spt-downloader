# CI performance experiment (stacked on #446)

Baseline: [48707003537](https://github.com/cepeter-job/spt-downloader/actions/runs/48707003537) on `7aebd23`: 23m27s full workflow; Windows shard 0–3: 1139, 1230, 1306, 1268s. No production behavior changes in the baseline. The initial default was four shards; see the adoption decision below.

## Five-stage validation plan

1. **Shard scaling:** on the exact same branch SHA, manually dispatch Build Windows app with `windows_mode=four-shards`, then `six-shards`, then `eight-shards`, cache mode restore. Repeat each three times; never count cancelled or reused producer jobs. Compare workflow elapsed time, queue time, max shard duration, spread, total runner time and all required gates. Optional cold-cache comparison is separate.
2. **Timing-based scheduling:** experimental six/eight modes use deterministic LPT over the complete collected inventory, using the pinned median setup/call/teardown measurements from the two full successful runs listed below. The manifest stores SHA-256 node IDs and integer milliseconds; unknown nodes receive an explicitly estimated 0.75s weight with stable tie ordering. Four-/two-way routing is unchanged. Use the newly retained exact node/phase durations from successful complete attempts to review and refresh weights; no network-derived routing or automatic unreviewed update. Test duplicate/missing partition rejection and coverage/provenance gates.
3. **KKP browser profiling:** use exact node durations (setup/call/teardown), and investigate navigation, grid stability and creation verification waits. Preserve live production timeout and ownership/confirmation semantics; add deterministic fixtures and boundary regressions in a subsequent commit only once the dominant wait is proven. Do not shorten production deadlines or remove cases.
4. **Synthetic timing and portable workload audit:** rank repeat slow tests by median phase duration; distinguish intentional delayed-response assertions from avoidable waits. Evaluate Linux portability separately with no Windows exclusions, because current coverage policy requires the complete suite on Windows. Any Windows workload migration requires independent evidence and reviewed policy changes. No migration or timeout changes in the initial commit.
5. **Packaging and adoption:** measure inventory/download/coverage, packaging and final gate times; retain all exact producer and payload checks. Do not parallelize build across the coverage gate or adopt larger paid runners before measurements. Choose the lowest stable wall-clock mode that passes all checks, with no missing/duplicate tests, no increased flakiness and documented runner cost. Keep default four until a reviewed follow-up (see adoption decision below).

Run links, attempt-specific job timestamps, synthetic timings and gate evidence must be recorded before marking any stage accepted. Manual dispatch uses the workflow on the experiment branch; do not create real-account artifacts or attach assertion text. Estimated targets: six shards 16–18m, eight shards 13–15m; these are hypotheses, not measured results.


## Measured experimental routing update

At `b0bc347`, [six shards](https://github.com/cepeter-job/spt-downloader/actions/runs/48722942047) passed in 18m13s and [eight shards](https://github.com/cepeter-job/spt-downloader/actions/runs/48725498508) passed in 15m09s, with all package, coverage and inventory gates. The six/eight runs independently contain the identical complete collection of 13,166 nodes, disjoint selected partitions and exactly one successful setup/call/teardown per node. Their total median phase time is 5,012.9s. The new `scripts/ci_experimental_weights.json` is a reviewed, local, immutable seed, not a runtime network dependency. All node weights are rounded median milliseconds, with a 1ms minimum. Missing or malformed seed evidence refuses experimental execution.

| Mode | Previous median replay (min–max, s) | LPT median replay (s) | Held-out previous (max/spread, s) | Held-out LPT (max/spread, s) |
|---|---:|---:|---:|---:|
| 6 | 755.3–914.3 | ~835.5 | 937.7 / 219.5 | 839.1 / 33.8 |
| 8 | 554.3–692.3 | ~626.6 | 708.6 / 177.0 | 662.7 / 54.6 |

Held-out replay assigns from one run and evaluates using the other run's measured phase durations. These are retrospective simulations (before rounding to milliseconds), not successful CI elapsed-time forecasts; fixture sharing, runner overhead and scheduling may change. Revalidate independently on the new exact commit, then profile the nine KKP cases (~744s total median runner time). Automatic four-shard routing remains unchanged. No production timeout, test removal or coverage migration.


## Phase 3: keep the synthetic interactive tab foreground

Before optimizing, synchronize the stacked PR with #446 at `13a33c9`, including the latest owned case-action signature/readiness fixes. A source-run profile on Windows, Python 3.14.9, used the exact #446 snapshot, synthetic routed Edge and instrumented real Playwright methods. The declined-consent case passed with 28 locator clicks totaling 51.47s (53.67s call); grid snapshots took 0.52s. Enlarging the synthetic iframe did not resolve the click cost (the verified case still used 147.21s for 78 clicks). Restoring the original fixture and activating the interactive tab after the verification tab was created preserved all 28 clicks, reduced click time to 1.43s and call time to 3.52s (93.4% reduction). The evidence is local and specific to the representative case; hosted full-suite measurements are still required.

The test-only foreground activation preserves real Playwright actionability, the separate verification page, exact expected consent digest, zero-write refusal branches, one-write uncertain branches, duplicate suppression, and overlay interception. No production browser focus, deadlines, grid settling, identity/readiness or submission logic changed. Re-measure all nine modes on the next hosted run and refresh the experimental timing seed only from successful full evidence; the old seed intentionally remains pinned until then.


## Phase 4: refresh routing evidence and isolate static refusal waits

[48732123707](https://github.com/cepeter-job/spt-downloader/actions/runs/48732123707) at `4e8cfdb` passed the complete workflow in 12m28s. All 8 inventories reconcile to 13,190 distinct successful nodes with exact phase outcomes and one timing per phase. Total phase time was 4,424.57s; the nine KKP batch cases now total 52.98s (all phases), versus ~744s previously. The prior seed overweights those cases. The replacement seed is a **provisional single successful-run measurement**, not a repeatability claim or a median. The parser accepts one or more nonempty run references; the coverage and exact-inventory gates remain unchanged. On the source inventory, previous assignment phase loads ranged from 461.61–595.39s; the new LPT replay is ~553.08s per shard. This is an in-sample prediction, not a held-out result.

The slowest remaining tests include real 80MiB metadata validation (28.33s), whole-record DOM fallback with deliberately missing grid identity (26.09s and 25.39s), and genuine live-shaped corporate source/export replay (12–15s). Retain their full fixture size, safety checks and real end-to-end work. Static financial negative controls spend ~10–11s per case waiting for an intentionally absent recognized attachment table; use a named default-10-second discovery budget with a test-only one-second override for five static cases (unrecognized table headers, foreign content link, unsupported/absent Induk control). Retain actual scans, cancellation, scope checks and no-request/no-file assertions. Leave the dedicated full-budget absence test and delayed-rendering test at the real default. No Windows test is removed or migrated; investigate further portability only with reviewed evidence.

Stacked branch synchronized to #446 `08722b9` (including real multi-panel dropdown exit animation regression); the new test gets the existing explicit unknown-node weight until measured. Revalidate the complete eight-shard workflow independently, refresh timing evidence again only after successful full coverage. The production discovery deadline remains exactly ten seconds.


## Phase 5: repeatability and median timing seed

Three independent full eight-shard workflows on `1ce1126` with restore caches completed successfully; all package and coverage gates passed.

| Run | Full CI | Slowest shard | Spread | Package |
|---|---:|---:|---:|---:|
| [48734930453](https://github.com/cepeter-job/spt-downloader/actions/runs/48734930453) | 14m01s | 702s | 214s | 106s |
| [48738232857](https://github.com/cepeter-job/spt-downloader/actions/runs/48738232857) | 13m19s | 688s | 168s | 78s |
| [48740512072](https://github.com/cepeter-job/spt-downloader/actions/runs/48740512072) | 14m03s | 698s | 118s | 102s |

Each of the 24 original-attempt inventories matches the exact source commit and run, has one passing setup/call/teardown per selected node, and reconciles to the identical complete collection of 13,192 nodes with no duplicate assignments. The new seed is the median of each node's total phase duration across these three runs, rounded to integer milliseconds (minimum 1ms), with SHA-256 node keys. Total median phase time is 4,521.81s. Shard 0 carries 634.46s of median phase work versus ~565.22s per shard under new LPT. The predicted assignment moves 11,604 nodes; 1,445 leave and 1,445 enter shard 0. This is a full experimental redistribution, not a small four-shard override.

Leave-one-run-out replay trains on the other two runs and evaluates the actual held-out phase durations, preserving the exact deterministic integer LPT algorithm.

| Held-out run | Previous max / spread (s) | Revised max / spread (s) |
|---|---:|---:|
| 48734930453 | 639.51 / 187.44 | 577.48 / 33.40 |
| 48738232857 | 629.83 / 148.70 | 551.85 / 23.56 |
| 48740512072 | 635.29 / 102.53 | 605.33 / 32.13 |

The median held-out critical phase workload falls from 635.29s to 577.48s (~9.1%), and median spread from 148.70s to 32.13s (~78.4%). This is a retrospective simulation, not a hosted job duration prediction; shared module setup, runner performance and the changed grouping can affect timings. The 14m01s median complete workflow exceeds the proposed sub-13-minute target, so retain automatic four-shard routing and every package/coverage gate. Revalidate the new eight-way assignment independently before proposing adoption. The branch is synchronized to green #446 `14f8048` (exact PPh 21 tax option); its new regression receives the existing unknown-node fallback until measured. The timing seed is from the earlier exact commit, not the synchronized branch's unmeasured inventory.


## Phase 5 adoption decision

All three independent restore-cache eight-shard workflows on `facd618` passed the complete Windows/portable inventory, coverage, locked dependency audit, verified package readback, bootstrap and final gate.

| Run | Full CI | Slowest shard | Spread | Package |
|---|---:|---:|---:|---:|
| [48743107240](https://github.com/cepeter-job/spt-downloader/actions/runs/48743107240) | 13m01s | 666s | 100s | 90s |
| [48745210232](https://github.com/cepeter-job/spt-downloader/actions/runs/48745210232) | 13m07s | 669s | 178s | 85s |
| [48749862837](https://github.com/cepeter-job/spt-downloader/actions/runs/48749862837) | 13m07s | 637s | 118s | 117s |

Median 13m07s is 54s faster than the preceding 14m01s median and 44.1% faster than the original 23m27s baseline. The 6s full-workflow range is stable across these repeats. The proposed sub-13m median and sub-90s median spread targets were missed by 7s and 28s respectively; the maintainer approved moving to eight despite these misses. The adoption change intentionally retains the exact validated three-run seed rather than combining promotion with another redistribution. New or renamed nodes retain the explicit 750ms fallback until reviewed measurements exist.

Synchronize with green #446 `39edcae` (catalog refresh, upfront Unifikasi choices and verifier recovery). Full automatic PR/main-push routing now selects eight isolated shards with restored caches, as does an unspecified manual dispatch. Manual serial, two, four and six remain available; explicitly choose four for fallback. Docs-only and main schedule audit-only routing are unchanged. No coverage, provenance, artifact readback, security, dependency or bootstrap checks are removed. The final gate rejects a forged four-shard or incomplete/duplicate eight-shard automatic matrix. Run the full default-input dispatch on the synchronized adoption commit and validate the actual eight producers; run automatic PR validation after #446 merges and #449 targets main. No claim of automatic main-push acceptance until the corresponding event is actually tested.


## Seed refresh from post-KKP-EWS main runs

The adopted seed was pinned to `1ce1126` (13,192 nodes). Since then the suite grew to 15,348 nodes; 2,268 of them ran on the explicit 750ms unknown-node fallback, and measured phase totals rose from 4,521.81s to ~6.3–7.0ks per run. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint eight-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [51615865822](https://github.com/cepeter-job/spt-downloader/actions/runs/51615865822) | `8f3ac85` | 15,265 | 6,981.3s |
| [51626634693](https://github.com/cepeter-job/spt-downloader/actions/runs/51626634693) | `8357124` | 15,273 | 6,715.6s |
| [51635560433](https://github.com/cepeter-job/spt-downloader/actions/runs/51635560433) | `9994dd6` | 15,348 | 6,333.5s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; no node relies on the fallback. Replay assigns with the deterministic integer LPT over each run's own collection and evaluates per-shard load from that run's measured phase durations:

| Run | Old seed max / spread (s) | New seed max / spread (s) |
|---|---:|---:|
| 51615865822 | 949 / 135 | 897 / 41 |
| 51626634693 | 898 / 167 | 848 / 22 |
| 51635560433 | 911 / 228 | 811 / 39 |

The held-out critical phase workload falls by 50–100s per run and spread collapses from 135–228s to 22–41s. This is a retrospective simulation, not a hosted job duration prediction; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.

## Twelve-shard automatic routing (R4)

The automatic PR/main-push/default-dispatch mode moves from eight to twelve shards. The LPT assignment is generic over the shard count, so the same reviewed seed (15,348 measured weights, no fallback) partitions the collection into twelve bins. Replay over the three source runs, evaluated with each run's measured phase durations:

| Run | Eight-shard max / spread (s) | Twelve-shard max / spread (s) |
|---|---:|---:|
| 51615865822 | 897 / 41 | 611 / 40 |
| 51626634693 | 848 / 22 | 565 / 20 |
| 51635560433 | 811 / 39 | 540 / 28 |

The held-out critical phase workload falls by roughly 250-290s per run and spread stays at 20-40s. With per-job overhead of roughly 50-90s observed on eight-shard runs, the predicted slowest shard wall clock is roughly 600-700s versus roughly 900s today.

Concurrency headroom: the repository is public on the organization Free plan, whose GitHub-hosted runner limit is 20 concurrent jobs. One full workflow peaks at about 18 (12 shards + 2 portable + package + 2 CodeQL + route). Two simultaneous full workflows can exceed the limit and queue; this was already possible at eight shards (about 14 jobs each) and is a known residual risk, not a regression introduced here.

Manual serial, two, four, six and eight-shard dispatches remain available and unchanged. The final gate still rejects incomplete, duplicate or forged automatic matrices; the validators pin the twelve-shard plan. No coverage, provenance, artifact readback, security, dependency or bootstrap checks are removed. The twelve-shard plan must be validated by a full default-input dispatch on the adoption commit before any claim of automatic main-push acceptance.

## Seed refresh from twelve-shard main runs

The adopted seed was pinned to `9994dd6` (15,348 nodes, eight-shard era). After the twelve-shard adoption the suite grew to 15,487 nodes and 142 of them ran on the explicit 750ms unknown-node fallback. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint twelve-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [51722949365](https://github.com/cepeter-job/spt-downloader/actions/runs/51722949365) | `4eec2ab` | 15,446 | 7,132.6s |
| [51728683180](https://github.com/cepeter-job/spt-downloader/actions/runs/51728683180) | `899c7a7` | 15,451 | 6,878.3s |
| [51737651853](https://github.com/cepeter-job/spt-downloader/actions/runs/51737651853) | `493f1ab` | 15,487 | 6,996.9s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; no node relies on the fallback. Replay assigns with the deterministic integer LPT over twelve bins and evaluates per-shard load from each run's measured phase durations:

| Run | Previous seed max / spread (s) | Refreshed seed max / spread (s) |
|---|---:|---:|
| 51722949365 | 661 / 139 | 608 / 22 |
| 51728683180 | 648 / 119 | 586 / 28 |
| 51737651853 | 684 / 208 | 593 / 20 |

The in-sample critical phase workload falls by 53–91s per run and spread collapses from 119–208s to 20–28s. Because the seed is the median across these same three runs, this replay evaluates the runs that trained the seed and is not a held-out result; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.

## Seed refresh from December 26 twelve-shard main runs

The seed pinned to `493f1ab` (15,487 nodes) aged as the suite grew to 15,588 nodes, with 121 of them back on the explicit 750ms unknown-node fallback. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint twelve-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [51813276053](https://github.com/cepeter-job/spt-downloader/actions/runs/51813276053) | `7fbe15e` | 15,585 | 7,307.9s |
| [51875196881](https://github.com/cepeter-job/spt-downloader/actions/runs/51875196881) | `5a40710` | 15,588 | 6,838.5s |
| [51878264498](https://github.com/cepeter-job/spt-downloader/actions/runs/51878264498) | `ddb46af` | 15,588 | 7,138.7s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; no node relies on the fallback. Replay assigns with the deterministic integer LPT over twelve bins and evaluates per-shard load from each run's measured phase durations:

| Run | Previous seed max / spread (s) | Refreshed seed max / spread (s) |
|---|---:|---:|
| 51813276053 | 749 / 198 | 633 / 40 |
| 51875196881 | 652 / 174 | 585 / 31 |
| 51878264498 | 683 / 203 | 602 / 12 |

The in-sample critical phase workload falls by 50–116s per run and spread collapses from 174–203s to 12–40s. Because the seed is the median across these same three runs, this replay evaluates the runs that trained the seed and is not a held-out result; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.

## Seed refresh from December 27 twelve-shard main runs

The seed pinned to `ddb46af` (15,588 nodes) aged as the suite grew to 15,789 nodes, with 201 of them back on the explicit 750ms unknown-node fallback. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint twelve-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [52057008743](https://github.com/cepeter-job/spt-downloader/actions/runs/52057008743) | `bb30ac6` | 15,789 | 7,291.1s |
| [52061943496](https://github.com/cepeter-job/spt-downloader/actions/runs/52061943496) | `3da7b7e` | 15,789 | 7,270.5s |
| [52067144617](https://github.com/cepeter-job/spt-downloader/actions/runs/52067144617) | `5eec776` | 15,789 | 7,136.8s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; no node relies on the fallback. Replay assigns with the deterministic integer LPT over twelve bins and evaluates per-shard load from each run's measured phase durations:

| Run | Previous seed max / spread (s) | Refreshed seed max / spread (s) |
|---|---:|---:|
| 52057008743 | 721 / 225 | 630 / 36 |
| 52061943496 | 704 / 196 | 628 / 36 |
| 52067144617 | 664 / 190 | 603 / 31 |

The in-sample critical phase workload falls by 34–118s per run and spread collapses from 190–225s to 31–36s. Because the seed is the median across these same three runs, this replay evaluates the runs that trained the seed and is not a held-out result; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.

## Seed refresh from December 29 twelve-shard main runs

The seed pinned to `5eec776` (15,789 nodes) aged as the suite grew to 15,983 nodes, with 214 of them back on the explicit 750ms unknown-node fallback. The previous manifest also carried 20 digests absent from the latest collection. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint twelve-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [52424272078](https://github.com/cepeter-job/spt-downloader/actions/runs/52424272078) | `a6f402bc` | 15,943 | 7,244.3s |
| [52428188353](https://github.com/cepeter-job/spt-downloader/actions/runs/52428188353) | `5db1517d` | 15,969 | 7,262.3s |
| [52450906573](https://github.com/cepeter-job/spt-downloader/actions/runs/52450906573) | `3cbd8d7f` | 15,983 | 7,411.6s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; no node relies on the fallback. Fourteen latest-collection node IDs are absent from both earlier selected runs, so their median is the single latest measurement; all other latest nodes have at least two selected measurements. Replay assigns with the deterministic integer LPT over twelve bins and evaluates per-shard load from each run's measured phase durations:

| Run | Previous seed max / spread (s) | Refreshed seed max / spread (s) |
|---|---:|---:|
| 52424272078 | 646 / 128 | 623 / 33 |
| 52428188353 | 662 / 124 | 617 / 26 |
| 52450906573 | 734 / 185 | 639 / 36 |

The replayed slowest shard phase load falls by 23–96s per run and spread collapses from 124–185s to 26–36s. Because the seed is the median across these same three runs, this replay evaluates the runs that trained the seed and is not a held-out result; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.

## Seed refresh from December 31 twelve-shard main runs

The seed pinned to `3cbd8d7f` (15,983 nodes) aged as the suite grew to 17,081 nodes, with 1,318 of them back on the explicit 750ms unknown-node fallback. The previous manifest also carried 220 digests absent from the latest collection. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint twelve-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [52991264905](https://github.com/cepeter-job/spt-downloader/actions/runs/52991264905) | `1e8f2fb4` | 16,872 | 7,973.6s |
| [52998116835](https://github.com/cepeter-job/spt-downloader/actions/runs/52998116835) | `9d2fc32e` | 16,873 | 7,923.0s |
| [53012561380](https://github.com/cepeter-job/spt-downloader/actions/runs/53012561380) | `38a900a6` | 17,081 | 8,142.0s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; no node relies on the fallback. Two hundred and eight latest-collection node IDs (the PySide6 integration tests from #698) are absent from both earlier selected runs, so their median is the single latest measurement; all other latest nodes have at least two selected measurements. Replay assigns with the deterministic integer LPT over twelve bins and evaluates per-shard load from each run's measured phase durations:

| Run | Previous seed max / spread (s) | Refreshed seed max / spread (s) |
|---|---:|---:|
| 52991264905 | 707 / 128 | 678 / 27 |
| 52998116835 | 732 / 177 | 675 / 30 |
| 53012561380 | 764 / 188 | 697 / 37 |

The replayed slowest shard phase load falls by 29–67s per run and spread collapses from 128–188s to 27–37s. Because the seed is the median across these same three runs, this replay evaluates the runs that trained the seed and is not a held-out result; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.

## Seed refresh from January 2 twelve-shard main runs

The previous seed was pinned to `38a900a6` (17,081 nodes). After the Qt-only desktop changes, the suite moved to 16,621 nodes: 16,434 digests are shared, 647 are previous-only, and 187 are new. The seed was refreshed from the `test-inventory.json` artifacts of three successful complete `main` workflows, each reconciling to one complete disjoint twelve-shard collection with exactly one passing setup/call/teardown per selected node:

| Run | Commit | Nodes | Total phase time |
|---|---|---:|---:|
| [53170449535](https://github.com/cepeter-job/spt-downloader/actions/runs/53170449535) | `28f71e9c` | 16,621 | 5,488.6s |
| [53163461846](https://github.com/cepeter-job/spt-downloader/actions/runs/53163461846) | `0df930b5` | 16,617 | 5,597.5s |
| [53160403238](https://github.com/cepeter-job/spt-downloader/actions/runs/53160403238) | `1f1ef312` | 17,196 | 7,585.9s |

The new seed is the per-node median total phase duration across the runs that contain the node, rounded to integer milliseconds (minimum 1ms), keyed by SHA-256 node digest; `source_commit` is the latest run's merge commit. Every node of the latest collection has a measured weight; 16,582 nodes have three measurements, 35 have two, and 4 have one. Replay assigns with the deterministic integer LPT over twelve bins and evaluates per-shard load from each run's measured phase durations:

| Run | Previous seed max / spread (s) | Refreshed seed max / spread (s) |
|---|---:|---:|
| 53170449535 | 523.4 / 162.3 | 470.8 / 29.2 |
| 53163461846 | 540.9 / 164.6 | 481.0 / 26.2 |
| 53160403238 | 690.2 / 169.9 | 652.5 / 37.3 |

The third run is replayed over all 17,196 nodes; nodes absent from the latest collection use the 750 ms fallback. The replayed slowest shard phase load falls by 37.7–59.9s per run and spread collapses to 26.2–37.3s. Bin loads sum to the full measured phase total for each run. Because the seed is the median across these same three runs, this replay evaluates the runs that trained the seed and is not a held-out result; shared module setup, fixture grouping and runner variance still apply. The manifest update is reviewed evidence, not an automatic refresh; future refreshes repeat this procedure from successful full runs.
