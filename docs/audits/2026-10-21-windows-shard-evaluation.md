<a id="evaluasi-dua-shard-windows-setelah-optimasi-fixture"></a>
# Evaluation of two Windows shards after fixture optimization

<a id="keputusan"></a>
## Decision

Adopt **two isolated Windows shards** as the default for PRs, code pushes, and dispatch.
Five complete pipeline pairs on one commit met the evaluation target: the
median reduction in time to the aggregate check was **40,54%**, exceeding the
20% target. All ten runs passed on the first attempt, with a full inventory,
JUnit without failure/error/skip, and a re-verified package.

Runner usage is reported separately: the median change in total Windows runner
time per pair was **+8,16%**.
This figure measures runner capacity usage; billing calculations are outside
the evaluation. The serial control remains
available through dispatch for diagnosis and later comparison.

Priorities 1 and 2 already entered `main` through PR #63/#65. PR #66 completes
priority 3; browser reuse and replacement of fixture sleeps in priority 4 remain
separate work.

<a id="identitas-dan-metode"></a>
## Identity and method

- Application baseline: `a7d742ea887dffe7c37af04a2bd6cfcbfe69af63`.
- Frozen pilot commit for all pairs: `a6afdb97eeef26f38e4f8f2c7969b42e1438c27d`.
- Pilot tree: `c597b4463864051a3b9b3058b51066fa6ccc95cf`.
- Workflow: `.github/workflows/windows-build.yml`; event `workflow_dispatch`,
  attempt `1`, production CPython/GIL `3.14.8`, runner `windows-2022`.
- Three `restore` pairs and two `cold` pairs, with alternating start order:
  serial first on pairs 1/3/5; two shards first on pairs 2/4.

Metric definitions:

- Primary endpoint: `completed_at` of the **Windows tests and dependency audit**
  job minus `created_at` of the workflow run. The value includes queueing, routing, setup,
  portable/audit, all shards, managed worker, build, upload, artifact readback,
  and the aggregate check; parallel work is not summed into this endpoint.
- Pair reduction: `(serial - two_shard) / serial × 100%`. The target uses the
  median of the five pair percentages, not the ratio of two different medians.
- Windows runner time: the sum of `completed_at - started_at` across all jobs labeled
  `windows-2022` (integration, audit, package), excluding queueing. This is measured time,
  not billed minute rounding or an estimate of monetary cost.

The pilot kept the serial default until evidence collection finished. The adoption
delta changes the default and the related routing contract; application fixtures and the
partition algorithm did not change. Four CI contract case identities were renamed to match
the new default; final PR validation must recollect the full inventory.
PR #64 (`58d1c2227f87ad10c84db9fd6e473b10bbd1f570`) was later consolidated
into PR #66: SSO callback fixes, financial-report PDF discovery, maximum-size
pagination, and table diagnostics. Those application changes were absent
from the frozen measurement commit and add their own regressions. The CI results of the final merged
commit are recorded on the PR, separate from these pilot measurements; the pilot
figures must not be claimed as a full-application remeasurement of the consolidated result.

Scheduling was limited to six active-campaign Windows integration jobs, with a
maximum of two new pairs per batch. This limit was adjusted from two unfinished
pairs before the first pair had results. Supporting PR/benchmark runs
ran concurrently in the early part of the campaign. Dispatches within a pair could be
minutes apart due to capacity limits; this is not an experiment on identical
hardware with queues eliminated. Every attempt remains recorded; there were no
hidden retries or campaign cancellations.

<a id="hasil-pipeline-lengkap"></a>
## Full pipeline results

Durations use minutes:seconds format. Each link points to the measured run.

| Pair | Cache | Serial / duration | Two shards / duration | Reduction |
| --- | --- | --- | --- | --- |
| 1 | restore | [39581693950](https://github.com/cepeter-job/spt-downloader/actions/runs/39581693950) — 18:39 | [39581842960](https://github.com/cepeter-job/spt-downloader/actions/runs/39581842960) — 11:23 | 38,96% |
| 2 | cold | [39582068250](https://github.com/cepeter-job/spt-downloader/actions/runs/39582068250) — 18:30 | [39581965232](https://github.com/cepeter-job/spt-downloader/actions/runs/39581965232) — 11:00 | 40,54% |
| 3 | restore | [39583259921](https://github.com/cepeter-job/spt-downloader/actions/runs/39583259921) — 20:04 | [39583430139](https://github.com/cepeter-job/spt-downloader/actions/runs/39583430139) — 11:19 | 43,60% |
| 4 | cold | [39584725889](https://github.com/cepeter-job/spt-downloader/actions/runs/39584725889) — 20:36 | [39584008276](https://github.com/cepeter-job/spt-downloader/actions/runs/39584008276) — 10:44 | 47,90% |
| 5 | restore | [39584857915](https://github.com/cepeter-job/spt-downloader/actions/runs/39584857915) — 17:55 | [39585431388](https://github.com/cepeter-job/spt-downloader/actions/runs/39585431388) — 10:53 | 39,26% |

| Cache condition | Pairs | Median pair reduction |
| --- | --- | --- |
| restore | 3 | 39,26% |
| cold | 2 | 44,22% |

`restore` mode was verified through the actual logs and manifests; both the uv/wheel and
managed Python caches hit on the measured jobs. `cold` mode disables restore in
portable, integration, audit, and package, rather than deleting repository caches.
The cold manifest stores `cache_hit: null` and `python_cache_hit: "false"`; `null`
is not labeled as a cache miss. All dispatches use `save-cache: false`.
The queue for executed jobs was in the 2–4 second range according to
`started_at - created_at` for each job. Overlapping queues are not
summed as additional pipeline time.

<a id="waktu-runner-windows"></a>
### Windows runner time

| Pair | Serial (seconds) | Two shards (seconds) | Change |
| --- | --- | --- | --- |
| 1 | 1120 | 1260 | +12,50% |
| 2 | 1111 | 1237 | +11,34% |
| 3 | 1207 | 1151 | -4,64% |
| 4 | 1230 | 1145 | -6,91% |
| 5 | 1078 | 1166 | +8,16% |

The total across all five serial runs was 5746 Windows runner-seconds;
the five two-shard runs totaled 5959, or
+3,71% cumulatively. This ratio of totals
differs from the median per-pair change of +8,16%;
both are shown so that run-to-run variation remains visible.

<a id="pemisahan-fase"></a>
### Phase breakdown

All figures below are in seconds. Number pairs in the setup/pytest columns are
shard 0 then shard 1; serial has only one number. Manifest setup is measured from the marker
after checkout until the pytest session starts. Pytest duration comes from the
manifest monotonic clock; job/step durations come from Actions API timestamps with
second resolution. Package includes the inventory gate, installation, source/frozen self-test,
build, checksum, upload/readback and cleanup; the upload/readback columns are already included
in it. These columns must not be summed to compute the primary endpoint.

| Pair / mode | Setup | Pytest | Worker | Package | Upload | Readback |
| --- | --- | --- | --- | --- | --- | --- |
| 1 / serial | 5,77 | 1016,73 | 5 | 48 | 3 | 2 |
| 1 / 2 shard | 6,11 / 5,73 | 547,13 / 582,90 | 4 | 50 | 2 | 3 |
| 2 / serial | 4,75 | 1015,37 | 4 | 38 | 2 | 2 |
| 2 / 2 shard | 5,10 / 5,23 | 555,50 / 561,23 | 5 | 48 | 2 | 4 |
| 3 / serial | 6,61 | 1106,87 | 5 | 43 | 1 | 2 |
| 3 / 2 shard | 4,84 / 4,67 | 586,10 / 448,87 | 5 | 40 | 1 | 1 |
| 4 / serial | 5,18 | 1134,09 | 5 | 48 | 3 | 3 |
| 4 / 2 shard | 5,31 / 4,23 | 549,62 / 479,54 | 4 | 40 | 1 | 2 |
| 5 / serial | 6,45 | 979,53 | 4 | 40 | 2 | 1 |
| 5 / 2 shard | 4,92 / 4,77 | 560,94 / 491,66 | 5 | 41 | 1 | 1 |

<a id="kelengkapan-dan-pemeriksaan-package"></a>
## Completeness and package checks

Each collector observes the same **3.521 test identities**; serial selects
all of them, the shards select **1.791 + 1.730**, and portable selects **568**. Compared with the
3.409 baseline identities, there are 123 new IDs and 11 changed old IDs in
`test_ci_routing.py`, `test_ci_sharding.py`, and `test_workflow_contracts.py`
(net +112 cases). All identities outside those three CI contract files remain.
No new test filtering was added to reduce the Windows load.

Before the build, the verifier reads the original portable and serial manifests, or both
shard manifests, in separate directories. It checks commit, Python version, run ID,
attempt, platform/workload, zero integer exit status, identities without duplicates,
shard order/index/count, and the deterministic SHA-256 partition. The shard union must
match the entire portable collection exactly; portable selection still follows the
existing portable rules. The artificial combined manifest does not replace the original evidence.
JUnit is also matched to the selected identities, with zero failure/error/skip.

The campaign's full-inventory SHA-256 is
`9676a7aae9a66228f4365dc00a8e2ed68e17051b2d3da85586ef2840aff57c4d`; the encoding used is UTF-8 of the sorted identities,
LF-separated, with one trailing LF. These figures/hashes bind the pilot; they are not a
replacement for a fresh collection on the adoption commit.

Managed worker fresh setup and verified reuse ran once on serial or
shard 0. Dependency audit, source GUI self-test, frozen GUI/build, the five-file
allowlist, checksum, and artifact download and verification by **exact ID**
remain mandatory. The source self-test passed according to the steps and commands in the runner log;
source report bytes stayed local on the runner and were not uploaded. The frozen
report is in the artifact and was checked together with the payload bytes. This evidence contains no real accounts,
credentials, taxpayer data, or live scrape.

<a id="artifact-inventory-dan-junit"></a>
### Artifact inventory and JUnit

The ID order per column is portable, then Windows serial or shard 0 and shard 1.
All artifacts bind to the run in the second column, the pilot commit, Python 3.14.8, and
attempt 1. Downloaded ZIP sizes and digests matched GitHub metadata; the identities
in the manifest and JUnit were rechecked offline.

| Pair / mode | Run | Inventory artifact ID | JUnit/measurements artifact ID |
| --- | --- | --- | --- |
| 1 / serial | [39581693950](https://github.com/cepeter-job/spt-downloader/actions/runs/39581693950) | 12336811610, 12338966537 | 12336816608, 12338991647 |
| 1 / 2 shard | [39581842960](https://github.com/cepeter-job/spt-downloader/actions/runs/39581842960) | 12336477467, 12339095300, 12337841826 | 12336696953, 12339225225, 12337986811 |
| 2 / serial | [39582068250](https://github.com/cepeter-job/spt-downloader/actions/runs/39582068250) | 12336802173, 12339121906 | 12337171520, 12338537214 |
| 2 / 2 shard | [39581965232](https://github.com/cepeter-job/spt-downloader/actions/runs/39581965232) | 12336707093, 12337876961, 12339425384 | 12336802039, 12338091825, 12339030514 |
| 3 / serial | [39583259921](https://github.com/cepeter-job/spt-downloader/actions/runs/39583259921) | 12338630920, 12338713957 | 12338865916, 12339338870 |
| 3 / 2 shard | [39583430139](https://github.com/cepeter-job/spt-downloader/actions/runs/39583430139) | 12337912201, 12339032555, 12339412242 | 12338396828, 12339047916, 12338822352 |
| 4 / serial | [39584725889](https://github.com/cepeter-job/spt-downloader/actions/runs/39584725889) | 12338843170, 12339866629 | 12339462631, 12339936460 |
| 4 / 2 shard | [39584008276](https://github.com/cepeter-job/spt-downloader/actions/runs/39584008276) | 12338052869, 12338638775, 12339048459 | 12338367623, 12338738410, 12338938286 |
| 5 / serial | [39584857915](https://github.com/cepeter-job/spt-downloader/actions/runs/39584857915) | 12338908153, 12339826376 | 12339147970, 12340001172 |
| 5 / 2 shard | [39585431388](https://github.com/cepeter-job/spt-downloader/actions/runs/39585431388) | 12339058998, 12341005177, 12340660152 | 12339228654, 12340715488, 12340685233 |

<a id="artifact-distribusi"></a>
### Distribution artifacts

All names have the form
`SPTDownloader-Windows-x64-<commit-pilot>-python3.14.8-attempt1`. Each ZIP
contains exactly `SPTDownloader.exe`, `LICENSE.txt`, `README.txt`,
`build-selftest.json`, and `SHA256SUMS.txt`; the checksums of the four payload files matched.
The hashes below are GitHub ZIP hashes, separate from the hashes of the files inside the ZIP.

| Run | Artifact ID | ZIP bytes | SHA-256 ZIP |
| --- | --- | --- | --- |
| [39581693950](https://github.com/cepeter-job/spt-downloader/actions/runs/39581693950) | 12338012848 | 28489440 | `994ca87a7329ff5f0a63d7200aa0d261c86d6ad77689467fc3c4250fa8928f03` |
| [39581842960](https://github.com/cepeter-job/spt-downloader/actions/runs/39581842960) | 12337946908 | 28489996 | `aafbcf9a16f9636561ddb5b25ee7d4e1bc6420d2812a3f15360a80e45f75bc94` |
| [39582068250](https://github.com/cepeter-job/spt-downloader/actions/runs/39582068250) | 12339167202 | 28487326 | `c25939ee5ee00fed008bb6d749ccdba7ed04af074205980e52fb2b660602de49` |
| [39581965232](https://github.com/cepeter-job/spt-downloader/actions/runs/39581965232) | 12339310560 | 28490553 | `05392ada8446bd2e707453e605511b8684c75009cdc6f34cbaa87dcb0d630f6f` |
| [39583259921](https://github.com/cepeter-job/spt-downloader/actions/runs/39583259921) | 12338294820 | 28490136 | `4bbb497dec9a333843d56f41733cfa5dde541bbd89029b945f9945db89c83394` |
| [39583430139](https://github.com/cepeter-job/spt-downloader/actions/runs/39583430139) | 12338188828 | 28487496 | `206a58e7ecf8a899a2b04d9524c0f00e1150692c4a9b3585855b492b2164ef6b` |
| [39584725889](https://github.com/cepeter-job/spt-downloader/actions/runs/39584725889) | 12340841085 | 28490547 | `ae55f43265a44dbecf4877bc61e41529ed636785b7feac92898a0848e288715d` |
| [39584008276](https://github.com/cepeter-job/spt-downloader/actions/runs/39584008276) | 12338109272 | 28490872 | `3dea4bb9b8f67e3c6cd3c3c982988fbc93e8365bd36beb390558dfc1267dfb82` |
| [39584857915](https://github.com/cepeter-job/spt-downloader/actions/runs/39584857915) | 12339801644 | 28490067 | `8854a8d6afe0556faf895adb1fbc24ba6008ff9a9afff59d352ec95e1b7ba59d` |
| [39585431388](https://github.com/cepeter-job/spt-downloader/actions/runs/39585431388) | 12339961032 | 28489868 | `b1fc1d0479d56f8a36846bba6e1faa437ad4fd90bced21766bb816fd6cfef39a` |

<a id="bukti-pendukung-dan-batas-klaim"></a>
## Supporting evidence and limits of the claims

The baseline benchmark [39579737580](https://github.com/cepeter-job/spt-downloader/actions/runs/39579737580) on application commit `a7d742e` passed:
3.409 serial tests in 1.075,820 seconds versus a shard critical path of 585,155 seconds,
or a 45,61% reduction in the pytest phase. Pilot PR run [39581470149](https://github.com/cepeter-job/spt-downloader/actions/runs/39581470149) and
benchmark [39581470159](https://github.com/cepeter-job/spt-downloader/actions/runs/39581470159) also passed on the pilot head, using merge
commit `8f1a9ae5196793077f6539e2aea366f0ac945015`. The pilot benchmark recorded
1.110,493 versus 552,965 seconds (50,20% of the pytest phase). All three are **not included**
in the five full pipeline pairs above.

The first local download of supporting distribution artifact `12339061685` was truncated.
A repeat download with the same ID matched the GitHub size of 28.489.850 bytes and
SHA-256 `6de64595b2bb6217337f2cdc9dfe595a4f14a498ca7d5965ed29defa86396aa3`.
Runner checks passed from the start; this was a resolved local evidence transfer
failure, not a build failure or a payload change.

Historical production run [39570265038](https://github.com/cepeter-job/spt-downloader/actions/runs/39570265038) recorded 21 minutes 1 second, including
work specific to a `main` push; that figure is not used as the denominator for
dispatch comparison. Trusted attestation and branch cleanup run only
on events that meet the original rules. These dispatch/PR runs do not prove
`main` push attestation execution; a post-merge run must verify it.

The five pairs provide operational evidence for adoption, not a duration guarantee or
proof that flakes are impossible. Windows runners share GitHub infrastructure; real
cache conditions and shard balance can change as tests are added. No
pytest, product import, browser fixture, build, self-test, or EXE was run
locally; local checks were limited to source/AST and artifact metadata/hash/contents.

<a id="operasi-berikutnya"></a>
## Next operations

Validate the adoption commit through all PR checks, including the two production shards,
portable, audit, source/frozen package and exact-ID readback, before marking the PR
ready. After merge, check the `main` push run and its attestation. For diagnosis,
create a serial dispatch on the same commit; to roll back the default, revert the adoption
delta through a PR and rerun all gates. Do not skip a failed shard,
use an old-attempt inventory, or reduce the suite to obtain GREEN.

Priority 4 starts with measuring browser startup per fixture, then testing
process reuse appropriate to a fresh context for each test. After that, replace sleeps
that do not test timing with explicit readiness signals. Startup savings
have not been measured; total testcase duration is not browser startup time.

