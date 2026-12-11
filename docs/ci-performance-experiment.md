# CI performance experiment (stacked on #446)

Baseline: [48707003537](https://github.com/cepeter-job/spt-downloader/actions/runs/48707003537) on `7aebd23`: 23m27s full workflow; Windows shard 0–3: 1139, 1230, 1306, 1268s. No production behavior changes. Four shards remain the automatic default.

## Five-stage validation plan

1. **Shard scaling:** on the exact same branch SHA, manually dispatch Build Windows app with `windows_mode=four-shards`, then `six-shards`, then `eight-shards`, cache mode restore. Repeat each three times; never count cancelled or reused producer jobs. Compare workflow elapsed time, queue time, max shard duration, spread, total runner time and all required gates. Optional cold-cache comparison is separate.
2. **Timing-based scheduling:** experimental six/eight modes use deterministic LPT over the complete collected inventory, using the pinned median setup/call/teardown measurements from the two full successful runs listed below. The manifest stores SHA-256 node IDs and integer milliseconds; unknown nodes receive an explicitly estimated 0.75s weight with stable tie ordering. Four-/two-way routing is unchanged. Use the newly retained exact node/phase durations from successful complete attempts to review and refresh weights; no network-derived routing or automatic unreviewed update. Test duplicate/missing partition rejection and coverage/provenance gates.
3. **KKP browser profiling:** use exact node durations (setup/call/teardown), and investigate navigation, grid stability and creation verification waits. Preserve live production timeout and ownership/confirmation semantics; add deterministic fixtures and boundary regressions in a subsequent commit only once the dominant wait is proven. Do not shorten production deadlines or remove cases.
4. **Synthetic timing and portable workload audit:** rank repeat slow tests by median phase duration; distinguish intentional delayed-response assertions from avoidable waits. Evaluate Linux portability separately with no Windows exclusions, because current coverage policy requires the complete suite on Windows. Any Windows workload migration requires independent evidence and reviewed policy changes. No migration or timeout changes in the initial commit.
5. **Packaging and adoption:** measure inventory/download/coverage, packaging and final gate times; retain all exact producer and payload checks. Do not parallelize build across the coverage gate or adopt larger paid runners before measurements. Choose the lowest stable wall-clock mode that passes all checks, with no missing/duplicate tests, no increased flakiness and documented runner cost. Keep default four until a reviewed follow-up.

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
