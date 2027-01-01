<a id="ci-penggunaan-resource-dan-verifikasi-rilis"></a>
# CI, resource usage, and release verification

Static quality gates use a separate hash-locked environment and remain a
build dependency through the portable job. Mypy adopts two stdlib boundaries in
strict mode; Bandit checks product modules with local triage. Negative probes
must reject type errors and synthetic deserialization. The Windows dependency
audit also checks the quality environment; read the [scope and evidence](audits/2026-10-29-quality-gates.md).

[Back to documentation](README.md)

The configuration source is [windows-build.yml](../.github/workflows/windows-build.yml). CI checks synthetic code and artifacts; it does not use intranet accounts, personal browsers, or taxpayer data.

<a id="pemicu-dan-check-gabungan"></a>
## Triggers and combined check

Pushes to `main`, PRs targeting `main`, and `workflow_dispatch` run the relevant checks. The weekly Monday schedule at **03.17 UTC** checks dependencies on `main` without rerunning GUI tests or building an executable. The old desktop branch is no longer a separate target after consolidation.

The combined check name stays **Windows tests and dependency audit** so branch rules already referencing that name do not need to chase matrix names. This check aggregates the required results for those events and changes. A failed, canceled, or skipped job that should have run must not be reported as success by the aggregator.

Each `main` push uses a concurrency group with its own run ID. Documentation
pushes arriving after a code push do not cancel a running code build or
replace a queued code run. Updates to the same PR still cancel outdated PR
validation. Dispatch and schedule also have their own run identities; turning
off cancellation alone is not enough to protect the `main` queue because one
concurrency group has only one pending slot.

Change selection uses [scripts/ci_route.py](../scripts/ci_route.py). Only documentation changes matching the safe allowlist may skip runtime work. Unknown changes, a diff base that cannot be determined, or classification uncertainty run the full checks. Changes to scripts, locks, requirements, workflows, resources, or test-selector rules still require code gates.

GitHub ruleset/branch protection settings are separate from the YAML. Maintainers must ensure the combined check and PRs are actually required on `main`. Do not conclude protection is active just because a workflow exists or is green. The [repository rules](#aktivasi-aturan-repository) section holds dated verification; recheck remote metadata before relying on it for current changes.

<a id="menjalankan-dan-membaca-verifikasi"></a>
## Running and reading verification

For the working boundaries in [AGENTS.md](../AGENTS.md#verification), all product
execution, pytest, Qt/browser, self-tests, builds and EXE runs happen on GitHub
runners. The following `gh` commands read or trigger remote jobs; the local
environment is enough to prepare source/docs and check hashes/metadata. The
in-runner step reference is in the [development guide](pengembangan.md#referensi-perintah-pada-runner).

<a id="pr-menuju-main"></a>
### PR targeting main

After the change branch is pushed and a PR targeting `main` is created, the PR
event triggers the workflow. Pushing a feature branch without a PR does not
trigger the build workflow because the `push` trigger covers only `main`. Use a
GitHub CLI that already has repository access. The following PowerShell example
uses a PR number you choose:

```powershell
$SptRepo = "cepeter-job/spt-downloader"
$SptPr = "GANTI_DENGAN_NOMOR_PR"
$SptPrInfo = gh pr view $SptPr --repo $SptRepo --json number,headRefName,headRefOid,baseRefName,url | ConvertFrom-Json
$SptPrInfo
gh pr checks $SptPr --repo $SptRepo --required
gh pr checks $SptPr --repo $SptRepo --required --watch --fail-fast
gh run list --repo $SptRepo --workflow windows-build.yml --event pull_request --branch $SptPrInfo.headRefName --limit 10 --json databaseId,event,headBranch,headSha,attempt,status,conclusion,url
```

`--required` follows repository rules at check time. Make sure the combined
check **Windows tests and dependency audit** and other required checks such as
**CodeQL** are included. A pending status does not mean passed; an empty check
list is also not verification evidence. Options and statuses are described in
the official [gh pr checks](https://cli.github.com/manual/gh_pr_checks) and
[gh run list](https://cli.github.com/manual/gh_run_list) manuals.

Choose the `databaseId` of the run whose event, branch, revision and time match.
Record the attempt being checked; do not choose a run only because it is the
newest. Replace the following two placeholders with identities from the read
results:

```powershell
$SptRunId = "GANTI_DENGAN_RUN_ID"
$SptAttempt = "GANTI_DENGAN_ATTEMPT"
gh run watch $SptRunId --repo $SptRepo --exit-status --interval 20
gh run view $SptRunId --repo $SptRepo --attempt $SptAttempt --json databaseId,event,headBranch,headSha,attempt,status,conclusion,jobs,url
```

`gh run watch` monitors the selected run until it finishes. If `watch` access is
not supported by the available credentials, use `gh run view` to read its
status. Reading with `--attempt` binds the report to the intended attempt;
record its identity again after completion. See
[gh run watch](https://cli.github.com/manual/gh_run_watch) and
[gh run view](https://cli.github.com/manual/gh_run_view).

**The PR head and the tested commit must be recorded separately.** On the
`pull_request` event, the default checkout uses the merge ref; `github.sha`
points to that merge commit, while `headRefOid` points to the change branch
commit. This workflow's inventory and artifact names use `github.sha`. Match
the checkout commit from the log/summary and inventory, rather than assuming it
is always the same as the PR head. This event behavior is described in the
[GitHub documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request).

<a id="dispatch-tambahan-bila-diperlukan"></a>
### Additional dispatch when needed

Ordinary PRs use the automatic checks above. For an additional full check, use
a pushed remote branch and record the expected full SHA. Dispatch always
selects `full` mode, including when the change is documentation only. This
example uses the default twelve shards and cache restore:

```powershell
$SptRepo = "cepeter-job/spt-downloader"
$SptBranch = "GANTI_DENGAN_BRANCH_TERPUSH"
$SptCommit = "GANTI_DENGAN_SHA_BRANCH_40_KARAKTER"
gh workflow run windows-build.yml --repo $SptRepo --ref $SptBranch -f windows_mode=twelve-shards -f cache_mode=restore
gh run list --repo $SptRepo --workflow windows-build.yml --event workflow_dispatch --branch $SptBranch --commit $SptCommit --limit 10 --json databaseId,event,headBranch,headSha,attempt,status,conclusion,url
```

`--ref` selects the remote branch/tag, and the run must be read back to ensure
its SHA matches the commit intended for verification. If the branch moves
before dispatch, a run on another commit does not prove the expected commit.
Choose a run from the list then use `watch`/`view` above. Input syntax comes
from [gh workflow run](https://cli.github.com/manual/gh_workflow_run); input
names and values are set by the [active workflow](../.github/workflows/windows-build.yml).

Use `windows_mode=serial` only for control or diagnosis that needs the suite
on one runner; use `cache_mode=cold` for a cold-cache comparison. Both modes
still go through portable, the full Windows suite, audit, worker bootstrap,
source/frozen self-tests, packaging, inventory and artifact readback. Dispatch
does not publish `main` attestations. The safe documentation path on PR/push
only needs the gates set by the router; there is no need to force a build just
because documentation changed. Comments inside `.py` files still count as code
changes.

<a id="pembagian-pekerjaan"></a>
## Job breakdown

| Job group | Environment and contents | Resource policy |
| --- | --- | --- |
| `route` | Decides safe documentation or full code checks; validates workflows. | Small job, no application stack installation. |
| `portable` | Production CPython 3.14.8 on Linux; logic without browser/Qt/Windows native. | One pytest process on one runner. |
| `windows` | Production CPython 3.14.8 suite; Edge fixtures, Qt GUI, native boundaries, and real worker bootstrap. | Twelve isolated runners, one pytest process per shard; manual dispatch also provides serial, two, four, six and eight shards. |
| `dependency-audit` | Build environment on Windows production Python and an isolated audit tool. | One runner; the weekly schedule runs the audit without a build. |
| `package` | One production 3.14.8 executable after tests/audit; source then frozen self-tests. | One build, artifacts read back and re-verified. |
| Artifact checks | Allowlist files, self-test reports, checksums, and run/commit/artifact identities. | Only the distribution set is uploaded and read back. |
| `attest` | Executable and manifest provenance on trusted `main` pushes after artifacts are verified. | OIDC/attestation permissions available only in this job. |
| `validate` | **Windows tests and dependency audit** check for the results of all required jobs. | Still appears even when the safe documentation path is selected. |
| `cleanup` | Branch cleanup after the combined `main` check succeeds. | Separate job with deletion permission and SHA checks. |

The `route` job downloads actionlint over HTTPS, including every redirect,
and checks the pinned SHA-256 before extraction.

CPython 3.14.8 is now the only production profile; there are no candidate builds or 3.11 matrix jobs. Worker/GUI/packaging failures on 3.14 still block merging. Migration/rollback procedures are described in the [Python policy](python-314.md).

The [scripts/ci_tests.py](../scripts/ci_tests.py) selector chooses the portable subset for early feedback and Linux compatibility. Windows workloads run the **entire suite**, including portable tests that have Windows behavior branches. This repetition is intentional so behavior such as junctions is not lost from coverage. Collection manifests must prove the portable subset is correct, the Windows inventory is complete, and the Python version/commit match. Every selected test must have exactly one `passed` status for setup, call, and teardown. Skips, xfail/xpass, missing phases, duplicate reports, or outcomes for unselected nodes are rejected before packaging even if the pytest exit code is zero. Inventory stores only statuses; skip reasons and failure messages are not copied. New tests are always reached by the Windows suite, then may be added to the portable subset after review.

<a id="batas-waktu-job-windows"></a>
## Windows job time limits

The `windows` job has a **30-minute** limit for all work, including setup, that
shard's portion of the suite, worker bootstrap checks, evidence upload and
cleanup. This limit is not a test-duration target or a speedup claim. The
separate package job still has a 20-minute limit; other jobs are unchanged.

This change responds to [run 39455415374](https://github.com/cepeter-job/spt-downloader/actions/runs/39455415374)
on `3c7f119`: all **3,352 Windows tests passed in 1,172.46 seconds**, but the job
was canceled when the 20-minute limit was reached and packaging did not run.
The saved JUnit and inventory prove the test results, not pipeline or
executable success for that run.

Headroom remains limited: the two-shard split must cover the entire inventory;
there is no test reduction, `continue-on-error`, dependency change, or removal
of artifact checks. Manual serial control uses the same limit. If durations
approach the new limit, use per-phase measurements and test durations to find
the cause; do not keep raising the limit without evidence.

<a id="perbandingan-pipeline-lengkap"></a>
### Full pipeline comparison

The [build workflow](../.github/workflows/windows-build.yml) dispatch accepts
`windows_mode=serial`, `two-shards`, `four-shards`, `six-shards`, `eight-shards`,
or `twelve-shards` and `cache_mode=restore` or `cold`.
Push, PR, and default dispatch use twelve shards. The other manual options run
the same portable, audit, managed worker, source/frozen GUI, build, upload,
artifact readback and combined checks. Manual runs have their own concurrency
group so a pair on one commit can be compared without canceling each other.
Cancellation of outdated PR validation still applies; every `main` push is
retained.

In shard mode, the package job reads all original manifests from a separate
directory. The verifier refuses missing/duplicate shards, wrong partitions,
failed pytest results, commit/Python/run/attempt differences, or a combined
test identity set that differs from the portable collector. Worker bootstrap
runs on serial or shard 0. Each shard stores its own inventory, JUnit and
measurement results.

`cache_mode=cold` skips restore on pipeline jobs without deleting the
repository cache. Manual runs do not write cache; on `main` pushes, only serial
or shard 0 may write the shared integration cache. Record actual hit/miss for
both caches, not only the input choice. Attestation remains `main`-push-only
and is not part of dispatch timing results.

Results and adoption decisions are recorded in the
[21 October evaluation](audits/2026-10-21-windows-shard-evaluation.md).

To compare or diagnose a problem, create a new dispatch on the same commit with
`windows_mode=serial`; this does not change PR/push defaults. If the production
default must be restored, revert the adoption change through a PR and rerun
all gates. Do not skip a failed shard or use old artifacts to continue
packaging.

Artifact names include the attempt so a full rerun does not overwrite previous
evidence. If inventory verification must be repeated, rerun the entire workflow
or create a new dispatch. Partial reruns that mix manifests from old and new
attempts are rejected by provenance checks.

<a id="lint-python-dan-coverage-subset-portable"></a>
## Python lint and portable-subset coverage

The `portable` job runs the Ruff pinned in `requirements-test.txt` and the
test/build locks after a lock-freshness check. Rules in `ruff.toml` reject
undefined names, exports, or local variables (`F821`, `F822`, `F823`), plus the
reviewed `E9`/`W6` families. Violations fail the job and the combined gate.
This gate does not reformat code or impose complexity limits. Mypy2.4.1 and
Bandit1.9.4 use an environment separate from `locks/quality.txt`: strict typing
only on the two adopted stdlib boundaries, while Bandit checks all
coretax/desktop production sources. See
[scope, triage and specific exceptions](audits/2026-10-29-quality-gates.md).

The portable pytest invocation is wrapped in `coverage run` with
`.coveragerc`; test selection, inventory, JUnit, and pytest failure
propagation stay the same. `.coveragerc` pins `core = sysmon`, the fast
`sys.monitoring` core, so a future conflicting setting warns in the job log
instead of silently falling back to the slower `ctrace` core. Coverage
measures application code lines and
branches in the Linux test process along with measured threads. It does not
automatically cover separate worker processes, browsers, or all Windows native
behavior. Low numbers in this report are not a measure of full Windows suite
coverage. The number of tests actually run remains proven by inventory and
per-phase outcomes, not by coverage percentage.

Artifact `test-results-portable-python<versi>-<commit>-attempt<nomor>` also
stores `coverage-portable.xml` and `coverage-portable.json`. Report generation
and upload are still attempted if pytest fails. Both reports are informational
with no percentage threshold; failure to generate a report still appears as a
job failure. Temporary measurement data lives in `RUNNER_TEMP`, while test
code and the virtual environment are excluded from reports. There is no
telemetry or upload to other coverage services.

Ruff and coverage are only locked development dependencies and are included in
the dependency audit; neither is a worker runtime dependency. This change does
not alter Windows suite selection or replace the workbook fixture that is the
independent reference.

The full Windows suite is now also instrumented inside the Python parent
process. Artifact `windows-coverage-<serial/shard>-python<versi>-<commit>-attempt<nomor>`
stores hidden raw data and the original inventory; per-shard JSON/XML reports
are not generated because the package job combines the raw data itself. The
package job checks the passing Windows union from the same run/attempt before
combining explicitly declared slots. `coverage-policy.json` sets global and
per-module line/branch floors and 80% changed executable production lines.
Combined reports and gate results are in artifact `coverage-windows-python...`;
no package is built if the gate fails. `.coveragerc` remains the sole owner of
source, branch and omit; the portable report stays separate and informational.
Coverage excludes Shiboken's embedded `pyscript`, `shibokensupport/` and
`signature_bootstrap.py` sources, which have no on-disk files in the repository.
The Windows coverage floors still apply to application code.
Isolated worker/bootstrap and browser JavaScript are not yet measured by this
Python report, and their independent testing remains mandatory. Baselines,
metric limits and the security behavior matrix are in the
[Windows coverage report](audits/2026-10-29-windows-coverage.md).

<a id="bukti-waktu-dan-kegagalan-tes"></a>
## Timing and test-failure evidence

The portable and production Windows jobs store JUnit `test-results.xml` and a
`test-measurements.json` summary in separate diagnostic artifacts. Inventory
keeps the base names and formats consumed by the packaging gate. Inventory
and diagnostic uploads are still attempted when the pytest step fails,
including assertion, fixture, or collection failures; those failures still
fail the job. Only `push` builds to `refs/heads/main` produce
`dist/update.json` (schema 1, `commit`, `run_id`, `run_attempt`) from a
validated `build-info.json` after the SBOM is created and before checksums are
computed. Artifacts from `main` pushes have eight files including
`update.json`; PR and `workflow_dispatch` artifacts remain only seven files
with no update manifest. Checksum, readback, and CI validators enforce the
allowlist according to event/ref context and refuse manifests inserted into
non-`main` builds. Only `main` pushes that pass all gates and attestation may
be the source of Cloudflare Worker updates. This workflow does **not** perform
Cloudflare deployment or change live `update.json`.

Inventory now records the exit status and duration of each pytest session.
Commit identity, run ID, attempt, and hit/miss for both caches are also stored.
Setup is measured with Unix wall-clock timestamps from after checkout until
the start of the pytest session. The runner's built-in Python and managed
Python may use different Windows monotonic clocks; setup duration must not
subtract across those two clocks. Pytest session duration keeps using one
monotonic clock. System clock changes can affect setup; negative/invalid
durations are refused. This measurement does not include runner queueing,
checkout, upload, post-test worker bootstrap, packaging, or provenance. No
estimated numbers are added for unmeasured time. Missing evidence is shown as
`unavailable`, not treated as success or zero duration.

JUnit comes from synthetic fixtures on GitHub runners; stdout/stderr logging
to JUnit is disabled. The summary contains only test identities, durations,
outcome counts and run metadata, without copying assertion messages or
captured logs. Synthetic tracebacks may still be present in JUnit. No
workspace folders, profiles, cookies, tax outputs, or private application logs
are uploaded. Hard runner termination can prevent writing or upload; there is
no report guarantee for killed processes.

<a id="cache-dan-cpu"></a>
## Cache and CPU

The cache stores `uv` downloads/packages and managed interpreters. Keys separate OS, architecture, Python version, workload role, and lock/requirements contents. The cache is not evidence that the environment is verified: installation still uses locks and hashes, and the runtime checks actual readiness.

[uv 0.13.0 changed the format of some cache entries](https://github.com/astral-sh/uv/releases/tag/0.13.0). After the update, the first downloads may refill entries that cannot be reused; different uv versions can still share a cache directory. An initially cold cache is not a verification failure and does not require relaxing hashes or deleting the user cache.

[uv 0.14.0](https://github.com/astral-sh/uv/releases/tag/0.14.0) uses a content-addressed cache by default: wheel identities are deduplicated across indexes, and identical files can be hardlinked between wheels on supporting filesystems instead of separate copies per index. The upgrade does not require cache deletion; old entries are used as-is and only newly cached wheels are deduplicated, so the old cache directory remains usable with older uv versions. CI still forces the runner-owned `UV_CACHE_DIR` and `uv pip sync --require-hashes`, so a cache hit never replaces hash verification. On Windows/macOS, uv 0.14.0 also switches to the system certificate store (Linux keeps bundled roots); the documented packaged-app bootstrap-only rollback is `UV_SYSTEM_CERTS=false`, because only that variable is passed through by `bootstrap_environment()` — upstream `UV_TLS_CA_STORE=bundled` applies only to the direct uv CLI and is filtered by the launcher. The old `UV_NATIVE_TLS` remains allowlisted but is ignored by uv 0.14.0. See the [worker environment policy](worker-environment.md#supported-settings). Do not expand the bootstrap allowlist or weaken TLS/hash verification to work around trust failures.

PRs may restore the cache, but cache writes are restricted to trusted pushes to `main`. `.venv`, browser profiles/cookies, tax data, checkpoints, test outputs, Downloads, and browser executables are not cached. Do not add the whole workspace to the cache to speed up setup.

On Windows, [scripts/ci_python_cache.py](../scripts/ci_python_cache.py) checks Python minor aliases after cache restore and before `uv python install`. This handling comes from a failure observed on uv 0.12.22: aliases such as `cpython-3.14-windows-x86_64-none` were restored as files or symlinks, while uv expected a directory/junction and failed with `os error 267`. The helper remains part of the bootstrap path at the [production uv pin](python-314.md#versi-yang-didukung); the old version number in the incident note is not the active pin. The stdlib helper runs isolated before `.venv` is available. The root must be exactly `RUNNER_TEMP/uv-python-dir` with no redirection; only minor aliases for pinned versions may be removed as file/symlink entries. Patch interpreter directories, real directories, link targets, and the package cache are not deleted. uv still installs/selects the exact interpreter and package installation still verifies hashes.

Regression tests prove alias files/links can be cleaned without touching interpreters or targets outside the cache. The production 3.14.8 Windows job also tests a fresh install, archive/restore with Git for Windows' GNU tar, then offline reuse of the restored interpreter. Audit and build jobs use the same restore and helper; large-archive testing is not repeated on every job. Diagnostics record only alias names and entry type/attributes, not user data contents or link targets.

Several decisions keep the load measured:

- Documentation changes proven safe do not run all interpreters, browsers, and builds.
- The Linux subset gives portable feedback without browser/GUI; the full Windows suite retains all target behavior.
- One pytest process per runner avoids multiplying browser processes and contention for Qt/Windows Job Object resources.
- The test phases use one portable runner, twelve Windows shard runners by default (one for serial, or the explicitly selected manual shard count), and one audit runner; one build runner starts after those gates. Outdated PR runs are canceled; `main` pushes use a per-run group so code-build evidence is not lost.
- The weekly audit does not rebuild executables or run the browser suite.
- Already-compressed executable artifacts are uploaded without additional compression.
- Job durations and cache state must be compared at equivalent scope before claiming numerical savings.

These work reductions are not a guaranteed speedup percentage. Record total time, CPU if measured, job count, cache hit/miss, and artifact size when evaluating optimizations. Do not speed up CI by removing data-provenance or result-completeness checks.

<a id="dependensi-dan-izin-workflow"></a>
## Dependencies and workflow permissions

Runtime/test/build installation uses `uv pip sync --require-hashes --only-binary :all:` against the role-specific lock. Audit checks the dependency environment used and its audit tool in strict mode; an unavailable advisory service must not be treated as a safe result. The audit toolchain is separated so audit-tool dependencies do not silently become application dependencies. Locks currently use no Python markers that distinguish packages by interpreter version. One Windows 3.14.8 build environment audits production packages; if other profiles/markers are introduced later, audit coverage must be reviewed again.

Actions are pinned to full commit SHAs. Checkout does not store Git credentials. Test/build jobs use a read token. The `attest` job on `main` pushes gets `id-token: write` and `attestations: write`; the `cleanup` job after the gate gets `contents: write` plus PR read access. Publisher signing secrets are not available on PR runs.

The `setup-uv` bootstrap also checks the SHA-256 of the reviewed **uv 0.14.0**
upstream archive, in addition to the action and version pins. Values come from
the [upstream release](https://github.com/astral-sh/uv/releases/tag/0.14.0):

| Runner | Archive | SHA-256 |
| --- | --- | --- |
| Ubuntu x64 | `uv-x86_64-unknown-linux-gnu.tar.gz` | `5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9` |
| Windows x64 | `uv-x86_64-pc-windows-msvc.zip` | `4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f` |

uv updates must review the version and both digests together. The bundled uv
binary still comes from a locked, hashed build package and its version is
checked. `distribution-sbom.json` uses CycloneDX 1.6: final executable hash,
build identity, hash/size of each native binary in the PyInstaller CArchive,
observed CPython/Qt/PySide6/Shiboken/uv versions, PE version if available, and pins/digests
of separately downloaded worker locks. Unavailable native versions are not
guessed. This inventory is **not a native vulnerability audit**; pip-audit
checks Python packages, and Edge is an external prerequisite managed by the
user. The executable hash includes the PyInstaller bootloader; there is no
separate bootloader vulnerability assessment claim.

No captures, profiles, private logs, or taxpayer results are in artifacts. Self-test reports contain only non-secret facts about the interpreter, resources, GUI, and whether credential/live-scrape access occurred.

<a id="kebijakan-metadata-distribusi"></a>
## Distribution metadata policy

SPT Downloader is distributed as a Windows EXE application, not as a Python
package installed with `pip install .`. `pyproject.toml` only configures
tooling; that file does not declare a PEP517 build backend, dynamic version
source, or application semantic version number. Development/worker
environments are still installed from reviewed locks.

Distribution identity remains owned by `build-info.json`: schema, full commit,
run ID and run attempt. Artifact names, SBOM, self-tests and bootstrap
verification follow that identity. Do not replace it with setuptools fallback
versions or treat the Python version as the application version. Setuptools in
the build lock is still required by the PyInstaller toolchain; removing the
package declaration does not remove or change those dependencies. A future
Python package policy requires its own design, dependency lock and
verification.

<a id="memverifikasi-artifact"></a>
## Verifying artifacts

Artifact names include the full commit and interpreter version:

```text
SPTDownloader-Windows-x64-<commit>-python<versi>-attempt<nomor>
```

Production uses `python3.14.8` only. The 3.11.17 artifact from an earlier run may still be stored separately as a verified rollback option, not as a new production artifact. The promotion workflow requests `source_python_version` explicitly according to the original build/receipt; that version is not automatically replaced by the current production pin. Managed promotion still requires the seven-file format and all provenance described in the [promotion and rollback guide](promosi-dan-rollback.md).

1. Open the intended workflow run. Match the repository, event, branch, full commit, and the conclusion of all gates. For a production release, use an approved `main` commit.
2. Record the **run ID, attempt, PR/branch head, tested checkout commit, artifact ID, artifact name, and Python profile**. On PRs, the checkout commit may be a merge commit as described in the [verification flow](#menjalankan-dan-membaca-verifikasi). Download artifacts by that ID/run; do not choose only by name or newest time.
3. Ensure the file set is only `SPTDownloader.exe`, `LICENSE.txt`, `README.txt`, `build-selftest.json`, `build-info.json`, `distribution-sbom.json`, and `SHA256SUMS.txt`. Internal build folders, source captures, profiles, and private logs are not part of the distribution.
4. Compute SHA-256 for each file named in the manifest and match all values. Any difference means the artifact is not yet fit to use.
5. Read `build-selftest.json`: `ok` and `frozen` must be true, bitness 64, profile/interpreter matching the build, resources complete, and `credentials_accessed` and `live_scrape` false. `build-info.json` must record schema 1, full commit, run ID and the same attempt; the SBOM must bind that identity and the executable hash. The source self-test report is separate from the distributed frozen report.
6. GUI opening and acceptance on a target Windows machine follow the authorized operator's scope. For AGENTS-restricted work, EXE execution stays on the runner. Distinguish synthetic self-test results from [actual Coretax/Excel acceptance](penerimaan-manual.md); explicitly mark acceptance that has not been performed.

Example manual checks in PowerShell from the extraction directory:

```powershell
Get-Content -LiteralPath .\SHA256SUMS.txt
Get-FileHash -Algorithm SHA256 -LiteralPath .\SPTDownloader.exe, .\LICENSE.txt, .\README.txt, .\build-selftest.json, .\build-info.json, .\distribution-sbom.json
Get-Content -LiteralPath .\build-selftest.json | ConvertFrom-Json
Get-AuthenticodeSignature -LiteralPath .\SPTDownloader.exe | Select-Object Status, SignerCertificate
```

Match hashes by filename, not display order. The PowerShell commands above read
files/metadata without running the EXE. The following repository verifier is a
**runner-step reference** from the matching commit checkout: its module imports
the product runtime, so it remains subject to AGENTS execution limits.

```powershell
.venv/Scripts/python.exe -m scripts.ci_artifact verify "$env:RUNNER_TEMP/artifact-readback" --python-version 3.14.8
```

Each CI package job downloads the upload results again using the **exact artifact ID**, checks the seven files, hashes, build identity, SBOM and frozen report. The readback executable then runs cold worker bootstrap, reuse and synthetic cancellation with the bundled uv, without uv from PATH. The `packaged-bootstrap.json` report binds the EXE hash to artifact ID/run/attempt/commit and is stored separately. Those smoke failures fail packaging; an uploaded artifact is not automatically release-ready. Test collection manifests, audit reports and bootstrap reports are diagnostic artifacts separate from the seven distribution files.

Checksums in the same archive do not alone prove publisher identity. Success statements on PRs/releases must name the run, commit, and artifact actually read back.

### Qt Windows package

**Build Windows app** uses `spt_qt.py` as the single-file `SPTDownloader.exe`
entry point. It installs and audits the hash-locked Qt wheels. The SBOM
requires Qt Core, GUI, Widgets, the Windows platform plugin and Shiboken.
File names and main-push provenance stay the same.
The package `README.txt` links to the exact source commit in the repository
that ran the build. Builds outside GitHub Actions default to the upstream
repository URL when `GITHUB_REPOSITORY` is absent.
For new frozen Qt builds, `build-selftest.json` records whether the EXE has the
upstream update marker. It must be `true` for an upstream `main` push and
`false` for PR, dispatch and fork builds. The self-test reads the marker offline.

The package job opens the real Qt workspace at source, frozen build, and
exact artifact readback. The checks verify wide Layout B, compact reflow,
visible Stop, selection sorting and safe diagnostic logs with synthetic data.
The build requires the source and frozen reports to match except for frozen
mode and the bundled uv binary.
The `qt-workspace-python<version>-<commit>-attempt<attempt>` artifact retains
the source and readback reports. The separate worker bootstrap report still
binds the EXE hash and artifact ID to cold setup, reuse and owned cancellation.
**Windows Qt desktop** captures the source previews at 100% and forced 200%.
Previously attested historical artifacts remain valid under the recorded
rollback verification path when their own retained evidence verifies.

<a id="sha-256-provenance-dan-authenticode"></a>
## SHA-256, provenance, and Authenticode

| Mechanism | Function | Limit |
| --- | --- | --- |
| `SHA256SUMS.txt` | Proves bytes match the manifest being compared. | Manifest and executable can be replaced together if the download source is untrusted. |
| Build provenance/attestation | Binds the artifact digest to the workflow, repository, and originating commit when verified. | Not the same as a Windows publisher signature and does not state the application underwent real acceptance. |
| Authenticode | Enables publisher identity and executable integrity verification through a code-signing certificate. | Requires identity, certificate, private key, timestamp policy, and a signing process managed by the maintainer. |

The executable is currently not signed with a trusted publisher certificate. Do not call a manifest or attestation Authenticode, use a self-made certificate as a replacement for a trusted identity, or suggest disabling Defender/TLS to make the application run.

On code pushes to `main`, the `attest` job reads back the same run's artifacts,
checks their contents without executing them, then creates attestations for the
executable, manifest, build-info and SBOM. The fifth attestation binds the
original ZIP digest from the `upload-artifact` output, so rollback can prove
the original archive bytes after Actions artifacts expire. PR/manual dispatch
builds do not publish `main` attestations. Example verification of the
executable and manifest with a commit matched on the run:

```powershell
$SptVerifiedCommit = "GANTI_DENGAN_SHA_MAIN_40_KARAKTER"
gh attestation verify .\SPTDownloader.exe --repo cepeter-job/spt-downloader --signer-workflow cepeter-job/spt-downloader/.github/workflows/windows-build.yml --source-ref refs/heads/main --source-digest $SptVerifiedCommit --signer-digest $SptVerifiedCommit --deny-self-hosted-runners
gh attestation verify .\SHA256SUMS.txt --repo cepeter-job/spt-downloader --signer-workflow cepeter-job/spt-downloader/.github/workflows/windows-build.yml --source-ref refs/heads/main --source-digest $SptVerifiedCommit --signer-digest $SptVerifiedCommit --deny-self-hosted-runners
```

The commands bind repo/workflow identity, ref, source commit, and artifact digest; see the [official GitHub CLI manual](https://cli.github.com/manual/gh_attestation_verify). An actual successful run report is still required to state that attestations are available and pass verification.

[Promotion and rollback](promosi-dan-rollback.md) uses a separate dispatch that
by default only verifies the candidate. The original ZIP and all five
provenance bundles are retained as release assets after explicit publication.
The 14-day Actions artifact retention remains for temporary CI evidence; it is
not a distribution channel or long-term rollback storage.

Before production signing is enabled, maintainers must establish certificate
ownership, key storage, trusted job access, a timestamp service, and
post-signing signature verification. The sequence must produce
checksums/provenance for the **final bytes after signing**. Self-tests must
keep checking the executable that is actually distributed. Procuring a signing
identity and distribution policy are prerequisites outside ordinary code
changes.

<a id="aktivasi-aturan-repository"></a>
## Repository rules activation

The `.github/rulesets/main.json` template is prepared as reviewable configuration, not proof that remote rules are active. Its target is `main`, required PRs, required combined CI and CodeQL checks, and a ban on force-push/deletion of main. The required human approval count is **1** with stale-review dismissal; PRs, approvals and checks are required.

An authenticated repository admin can open **Settings → Rulesets → New ruleset → Import a ruleset**, choose the JSON, review targets/checks/bypasses, then create and activate the rule. Match check names exactly to registered check runs before activation. Verify enforcement status and effective rules after saving. Official steps are in the [GitHub ruleset import guide](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/managing-rulesets-for-a-repository#importing-a-ruleset).

On **12 October 2026**, [main ruleset ID 24914050](https://github.com/cepeter-job/spt-downloader/rules/24914050) was read back through the API: enforcement `active`, target `refs/heads/main`, no bypass, and deletion and force-push forbidden. PRs are required with 0 human approvals; `Windows tests and dependency audit` from GitHub Actions and `CodeQL` from GitHub Advanced Security must pass. The strict policy requires PR branches to be up to date with latest main. Branch metadata also states `protected: true`. This is a verification note as of that date, not a guarantee the configuration will not change.

<a id="pembersihan-branch-selesai"></a>
## Completed branch cleanup

The `cleanup` job runs only on `main` pushes after the combined check succeeds. [scripts/cleanup_branches.py](../scripts/cleanup_branches.py) by default only creates a preview. For manual inspection, use a tested main SHA:

```powershell
.venv/Scripts/python.exe scripts/cleanup_branches.py --repository cepeter-job/spt-downloader --base main --expected-base SHA_MAIN_YANG_TELAH_DIUJI
```

Candidates must come from closed PRs in the same repo, not default/protected branches or the head or base of an open PR, and the current branch SHA must equal the PR head. Base protection also applies to PRs from forks. History must prove that head is an ancestor of the tested main. Squash/rebase result branches without ancestry evidence are retained. A changing main makes cleanup stop.

If the API returns another valid `main` SHA, cleanup stops with exit code 0 and
result `status: stopped`, `reason: base_changed`. That result still records
deletions confirmed before the change was observed; there is no further
deletion. A new push therefore does not turn an old verified build into a
failed run just because cleanup is no longer current. Missing/invalid SHA,
API/authentication failures and deletion-lease refusal still produce exit
code 1; this safe stop is not error suppression.

The `--apply` option enables deletion and requires `GH_TOKEN` with `contents: write`. Do not write token values into commands, files, or logs. The script rechecks metadata and uses Git `--force-with-lease=<ref>:<sha>` on deletion, so a new push to the same branch is refused by the server instead of being deleted as well. There is no branch deletion based on age or closed-PR status alone.

<a id="menutup-tindak-lanjut-audit"></a>
## Closing audit follow-up

Audit follow-up must reference a new commit, run, artifact and inspection scope.
The [historical notes index](README.md#catatan-teknis-dan-bukti-historis) keeps
the origin of decisions; old results do not replace re-verification. Follow
[artifact verification](#memverifikasi-artifact) and separate synthetic evidence,
signing and live acceptance.

<a id="kontrak-struktur-workflow"></a>
## Workflow structure contract

`tests/test_workflow_contracts.py` checks the YAML structure through the PyYAML
parser locked in the test/build environment, not through whole-file text
search. The application runtime does not depend on that parser. The checks bind
the correct jobs, packaging dependencies, self-test/checksum/upload/readback
order, artifact IDs, per-job permissions, the always-running combined check,
and every diagnostic upload when pytest fails. Comments cannot replace build
commands.

Mutation cases prove missing dependencies, wrong order, excessive permissions,
incomplete shard matrices, and evidence upload without a failure guard are
still rejected. Flow/block YAML forms, `needs` order, and equivalent expression
wrappers are accepted. The `on` key remains event names and duplicate keys are
rejected. This helper is not a Bash/PowerShell interpreter or an Actions
expression evaluator; actionlint and runner results remain required for syntax,
execution, and artifact verification.


<a id="hasil-evaluasi-optimasi-16-oktober-2026"></a>
## Optimization evaluation results, 16 October 2026

Full results and measurement limits remain in the
[optimization report](audits/2026-10-16-optimization-completion.md).

