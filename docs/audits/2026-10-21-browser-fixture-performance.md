<a id="prioritas-4--pengukuran-dan-optimasi-fixture-browser-sintetis"></a>
<a id="prioritas-4-pengukuran-dan-optimasi-fixture-browser-sintetis"></a>
# Priority 4 — synthetic browser fixture measurement and optimization

Measurement date: 21 October 2026. Changes discussed in
[PR #69](https://github.com/cepeter-job/spt-downloader/pull/69).

<a id="keputusan-dan-batas-perubahan"></a>
## Decision and change scope

The first priority-4 batch uses one Edge process per module in `test_browser.py` and `test_pagination_actionability.py`. Each case still gets a new context; the context is closed in `finally`, including popup pages when a case fails. These two modules contain 20 cases. All identities, parametrization, and 46 old assertions are retained. The deliberately tested timeouts are also retained.

The Masa `observed()` helper replaces the fixed 200 ms wait with a signal that the initial prefill request has completed, with a 5-second bound. The `.finally()` signal covers both 200 and 403 responses. Capture is installed before waiting on the signal and stays active for subsequent grid requests. This signal proves the fetch has completed and its status is available; body completion and capture evidence are still checked by `capture.drain()` and each case's assertions.

Five new cases check the four PPN/Unifikasi and success/403 combinations, plus context/popup closure and isolation of cookies, local storage, session storage, and routes after synthetic failure. The readiness regression deliberately delays the request 750 ms. This delay is a regression control that is retained.

Production code, production deadlines, dependencies, shard split, and Windows package gates are unchanged. Workflows and profiling plugins were only used for measurement in the PR history, then removed from the final result. All pytest, browser, and build execution happened on GitHub runners; local checks are limited to source and artifact metadata/hash/JSON/XML.

<a id="revisi-lingkungan-dan-workload"></a>
## Revision, environment, and workload

| Evidence binding | Value |
| --- | --- |
| Baseline `main` | `766dd3e79b4077fa1ae86a7c32161dc77248cb6c` |
| Baseline tree | `23dda52c59451c7c2f847090af6bcc0320b18955` |
| Measured candidate head | `781ffbf3e9a5fa13c52e5dcbfc74403dfa0001a9` |
| Executed candidate merge checkout | `2baaeb010b8649131728eb0f6bdf40f61ae16137` |
| Measured candidate tree | `7b682ec02141c08ca040ff890cfda87449d1df30` |
| Comparison run, attempt 1 | [39605685020](https://github.com/cepeter-job/spt-downloader/actions/runs/39605685020) |
| Runner and runtime | Windows 2022, CPython/GIL 3.14.8, Edge 155.0.4283.45 |
| Dependencies | Playwright 1.64.0, pytest 9.1.1, uv 0.13.4; `locks/test.txt` install with hashes |
| Test lock SHA-256 | `71a0daa44473eeb882e73dd8f5902840956c111281c75952f302af7987bdb82f` |
| SHA-256 of the same profiler for both variants | `f246fd9766603b86e090860ec1144ffbf09a78465b4d81d977f97fa629c6a5fc` |
| SHA-256 of the sorted list of 107 node IDs | `74ee391b88c8670d4c32985c214f2f97fc9c301d218195f1ceb4d93c5e3c9899` |

The shared workload covers eight modules: `test_browser` (10 cases), `test_pagination_actionability` (10), `test_masa_json_observer` (26), `test_masa_json_field_observation` (21), `test_ppn_json_build_budget` (12), `test_ppn_json_surface` (16), `test_ppn_json_replacement_control` (9), and `test_unifikasi_json_browser` (3). All 107 identities match the baseline inventory retrieved from [run 39601237898](https://github.com/cepeter-job/spt-downloader/actions/runs/39601237898), artifact `12346511034`: 3.590 Windows cases and 568 portable cases.

Three independent jobs ran baseline and candidate on the same runner for each pair. Pair 2 reversed the order. The five new regressions were run separately after the comparison so the 107-case workload stayed identical. There were no retries or re-selection of results. Total 3 × (107 + 107 + 5) = **657 executions**.

The profiler records setup, call, teardown, session duration, and Playwright public operation durations. No API arguments, tax values, request URLs, storage, or capture contents are recorded. The verifier checks inventory, three phases per case, JUnit, commit/tree/run/attempt, runtime/browser versions, lock/profiler hashes, and result recount. Artifacts are downloaded and rechecked by ID, size, ZIP digest, and the seven allowed files.

<a id="hasil-tiga-perbandingan"></a>
## Three comparison results

The following durations are full pytest sessions for the same 107 cases, in seconds.

| Pair | Order | Baseline | Candidate | Decrease | Reduction |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Baseline → candidate | 194,366 | 138,244 | 56,121 | 28,874% |
| 2 | Candidate → baseline | 185,578 | 159,487 | 26,091 | 14,059% |
| 3 | Baseline → candidate | 170,986 | 123,197 | 47,789 | 27,949% |
| Median of paired results | | | | **47,789** | **27,949%** |

All 657 executions passed, with no failure, error, or skip. The median is computed from each pair's difference/percentage; the figure is not a percentage of the difference between two separate medians. The size of the reduction varies. Pair 2 used reversed order; this experiment does not separate order effects from runner variation. Three observations support adopting this batch, but long-term flake rates have not yet been measured.

The separate five-regression session took 9,186 / 17,294 / 7,790 seconds for pairs 1 / 2 / 3, with a median of 9,186 seconds. This extra cost is not included in the shared workload comparison. The results above are savings on the 107 selected tests; percentage reduction of the full Windows pipeline has not been measured by this experiment.

<a id="apa-yang-berkurang"></a>
## What was reduced

In every pair, the number of Playwright starts and browser launches for the 107-case workload dropped from 26 to 8. For the two changed modules specifically, the count dropped from 20 to 2 in this serial execution. The production pipeline uses two shards; if both modules appear on both shards, the browser fixture is created once per module per shard, so the serial 20 → 2 reduction must not be equated with the process count in the whole pipeline.

Combined setup + call + teardown duration for those 20 cases was 55,224 → 19,287 / 58,262 → 31,075 / 49,700 → 17,279 seconds. Paired-difference median 32,421 seconds and reduction median 65,076%. Measuring call alone would be misleading because some lifecycle work moved into fixture setup.

| Operation in the 107-case workload | Baseline median (seconds) | Candidate median (seconds) | Paired-difference median (seconds) |
| --- | ---: | ---: | ---: |
| Closing browser | 17,753 | 2,046 | 15,706 |
| Starting Playwright | 8,799 | 2,746 | 5,891 |
| Launching Edge | 5,497 | 1,591 | 3,713 |
| Stopping Playwright | 0,325 | 0,120 | 0,211 |

Operation durations are inside phase/session durations, so they must not be summed again as additional savings. The baseline `Browser.new_page()` API creates both context and page. The change to `new_context()` and `context.new_page()` moves that cost category; that category metric does not show pure context cost.

The Masa helper was called 49 times in this workload. Removing 49 waits × 200 ms removes the 9,8-second fixed-wait budget. The condition-based replacement took 1,203 / 2,110 / 0,813 seconds total per pair, with a median of 1,203 seconds. The 9,8-second budget is not a separately measured wall-time saving: asynchronous work can overlap and there are still driver waits. The total fixed-wait counts changed 445 → 374, 425 → 396, and 444 → 374 calls. Only the 49 removals are directly attributable to the helper change; the net change also follows driver/event behavior during execution. Production fixed waits and timeout controls remain.

<a id="bukti-regresi-sebelum-perbaikan"></a>
## Regression evidence before the fix

[Diagnostic run 39604626898](https://github.com/cepeter-job/spt-downloader/actions/runs/39604626898), attempt 1, used head `0b08dac8e9d0b9a07b05643420b893beb938dcd6`, checkout `ce09a858e18f4eece5b0cc8da6b6a148c15b08f2`, and tree `cb70f1fc3691428f1fb46fc232dbbd5bb8b5fbf0`. The baseline 107 cases passed. The four new readiness cases failed exactly at the check that prefill should have been observed before the fixture yields control: the metadata count was still zero. Setup and teardown passed; the failure was not caused by imports or profiling tools. All four regressions then passed on all three candidate pairs.

The baseline diagnostic profile recorded 57,390 combined phase seconds for the 20 browser cases, including 18,345 seconds for browser closing and 13,175 seconds for Playwright start and Edge launch. This baseline cost guided the choice of changes; adoption results are taken from the three pairs above.

<a id="rantai-artifact"></a>
## Artifact chain

| Observation | Artifact ID | ZIP size (bytes) | ZIP SHA-256 |
| --- | ---: | ---: | --- |
| Baseline full inventory | [12346511034](https://github.com/cepeter-job/spt-downloader/actions/runs/39601237898/artifacts/12346511034) | 64128 | `b00f4b25133c314c2ddc2890b90afdda12a4995957e57999982522a91aa04966` |
| Diagnostic | [12348266550](https://github.com/cepeter-job/spt-downloader/actions/runs/39604626898/artifacts/12348266550) | 25513 | `ea5016a3d9a378eabf9758be31fb2b1d38e1377f0e92cffd19cf92d79452515e` |
| Pair 1 | [12349145045](https://github.com/cepeter-job/spt-downloader/actions/runs/39605685020/artifacts/12349145045) | 48030 | `53bb9dbcf1332a1ea3ac94e58bea69215e5508596d20153a6d6699a59496e60d` |
| Pair 2 | [12347924913](https://github.com/cepeter-job/spt-downloader/actions/runs/39605685020/artifacts/12347924913) | 47929 | `6e0bd5d13436f8e309c225bbd860e323e247ada7938c6b2a643c4ad6f4bf6c6f` |
| Pair 3 | [12348094157](https://github.com/cepeter-job/spt-downloader/actions/runs/39605685020/artifacts/12348094157) | 47916 | `d874e5ac5e57cc47722fed279dd334b4744dd541331014206f1da0a19d78bba5` |

Each pair artifact contains `comparison.json` and `profile.json`/`results.xml` for baseline, candidate, and the five candidate regressions. The diagnostic artifact retains the four deliberate failures. The final result after removing temporary tools and adding this report must be bound to head/checkout/run and the final package artifact in PR #69. The final inventory target is all 3.590 old identities plus exactly five new cases, with the same 568 portable identities. Measurement evidence does not replace suite gates, dependency audit, source/frozen self-tests, checksums, and re-reading the final package.

<a id="kandidat-batch-berikutnya"></a>
## Next batch candidates

Start with the eight cases in `test_ppn_requested_choice.py`, which still launch a browser per case. Profile the lifecycle first and keep a new context for each case. The readiness/recovery capture modules and shared listing helpers have wider scope and require checking routes, IndexedDB, timezone, and teardown before the same pattern is adopted.

One literal 100 ms fixture wait remains in `test_inventory_list_binding.py` after the auxiliary fetch; the readiness event can be investigated, with a possible wait budget of only 0,1 seconds. Do not remove delays that deliberately prove timeout, late request, authorization rejection, or process cleanup. Savings for further candidates have not been measured and are not included in this PR's results.

