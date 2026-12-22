# Verification, CI and live acceptance

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Windows CI timing

- Full PR/main-push validation uses eight isolated Windows shards and restored caches. Manual dispatch defaults to eight and retains serial, two, four and six as explicit alternatives; four is the rollback benchmark. Docs-only and scheduled audit-only routing remain unchanged. Six/eight use the reviewed local median timing seed; two/four retain their fixed routing. Every selected mode requires complete Windows inventory/coverage/package gates. Per-node timing is diagnostic synthetic metadata, not evidence of a pass. Refresh timing weights only with complete reviewed measurements.

## Isolated worker and bootstrap verification

The Windows parent-coverage threshold is not a measurement of isolated Python
process branches. Review the following synthetic checks separately from the
parent coverage percentage; the source and frozen execution reports are the
authority for the process boundaries they exercise.

| Scenario | Existing evidence to check |
| --- | --- |
| Cold setup and ready-runtime reuse | tests/test_desktop_runtime.py: managed hashed dependency setup and re-verification without reinstall |
| Setup failure and no ready marker | tests/test_desktop_runtime.py: failed dependency setup and import-verification failure |
| Worker Stop before browser/capture | tests/test_desktop_worker.py: cancel before capture; no checkpoint written |
| Owned process-tree cancellation and cleanup | tests/test_packaged_runtime.py: packaged cancellation probe closes the real owned process tree |
| Exact runtime-report identity | tests/test_packaged_runtime.py: matching report required; stale bytes and incomplete execution refused |

These checks are not an isolated-child branch coverage percentage.

## Change and merge discipline

- Tool configuration has one owner per policy: pytest/mypy settings
  use `pyproject.toml`, lint uses `ruff.toml`, and coverage uses `.coveragerc`.
  Keep CI's explicit `--rcfile=.coveragerc`, required `RUNNER_TEMP` data path,
  branch settings and existing thresholds/omissions. Do not recreate an
  incomplete alternate coverage policy in TOML.
- Distribution is the verified Windows EXE with commit/run/attempt build-info;
  `pyproject.toml` owns tool configuration only, with no Python package or
  semantic-version release promise. Keep the locked setuptools dependency used
  by the existing build toolchain and preserve build-info/SBOM identities.
- F401 applies repository-wide. Preserve fixture registration and compatibility
  names with explicit same-name re-exports; do not bulk-remove imports based on
  lint alone. The adopted Bugbear subset is B006/B012/B016/B018/B020; remaining
  findings require contract-specific triage before enabling additional rules.
- The source of user-visible UI copy is `resources/ui/id-ID.xml`. Developer source
  runs load this catalog; Windows packaging compiles it into
  `spt_desktop/_ui_copy_generated.py` (ignored build output). Frozen EXEs must
  never read editable external XML; preserve approved text IDs, placeholders,
  locked labels and the `copy_text()` contract. No user text editor or runtime
  override is supported. Keep schema validation and UI-copy tests in the gates.
  The catalog also owns Tk presentation copy in app.py, ui_views.py, and
  spt_gui.py, including Settings, cleanup confirmations and update notices.
  Source-domain parsing labels, persisted enums, and worker event messages
  remain separate from editable copy as protocol/diagnostic data. All reviewed
  worker and local controller presentation messages are classified at producer
  boundaries into fixed allowlisted codes in event_messages.py; typed counters
  and setup version are bounded. GUI resolves only catalog keys, never arbitrary
  worker text for newly coded events. Legacy uncoded events remain compatible.
  Unknown producer messages use a generic catalog key; unknown wire codes are
  refused. Worker and CLI retain fixed fallback prose; editable text never
  controls status, progress, consent, or capture. Non-count UI templates use reviewed
  DISPLAY_PARAMETERS and format_text(); packaging rejects missing literal IDs.
- The frozen GUI `--self-test` is a release gate: always use explicit `require(condition, fixed_description)` checks within `spt_gui.self_test`, never Python `assert` (which disappears under `-O` / `PYTHONOPTIMIZE`). A failure must exit nonzero and disclose only its fixed synthetic check label; keep the self-test offline and free of account/browser access. The existing `build_desktop.py` EXE invocation and report validation remain mandatory.
- Understand the existing functions and repository contracts before changing behavior.
- Generated Corporate attachment header rows for the reviewed year/period and
  taxpayer identity controls remain present with literal text values, but are
  hidden in both native and DOM exports. Do not hide the business questions,
  table headings or change the bundled reference workbook to achieve this.
- Before merging a PR, review preceding PRs merged by other sessions and the latest `main`. Read their changed functions, tests and contracts, preserve their changes, and verify interactions with the candidate being merged.
- Update this `AGENTS.md` when making significant behavior or architecture changes, recording the actual supported boundaries rather than inferring new permissions.

## CLI-first live testing (scraping and export development)

For live investigation of shared capture/export behavior (DOM pagination, native
JSON/DOM fallback, mapping, checkpoints and Excel/PDF output), prefer a
**source-run CLI smoke test** from the exact checked-out change before waiting
for a rebuilt Windows EXE. This shortens iteration but is **additional
pre-acceptance evidence**, never a substitute for the project's required
GitHub-hosted CI checks, peer review, frozen-EXE build/self-test or final
Windows application acceptance. Follow
[Windows CLI usage](../../README.md#memakai-cli-di-windows) and the
[private manual acceptance checklist](../penerimaan-manual.md).

1. On an authorized Windows machine, identify the tested source commit with
   `git rev-parse HEAD`. Prepare the project's pinned environment with
   `setup.cmd` if needed; the actual CLI entry point is
   `.venv\Scripts\python.exe coretax.py`. Do not treat a test of one commit as
   evidence for another commit.
2. Use only authorized NPWP/year scope, a **dedicated CLI browser profile** and
   a **fresh private output folder outside the repository**. Let the CLI own
   its browser; do not implicitly attach to a running desktop/personal session
   or run concurrent CLI/GUI jobs against a shared profile. Perform any
   CAPTCHA/MFA manually. Never put real NPWP, passwords, cookies, captures,
   workbook contents or private paths in public issues, PRs, commits or logs.
3. Select `--detail-source dom` for a DOM baseline, or
   `--detail-source json-first` to exercise JSON-hybrid with whole-record DOM
   fallback. For a strict JSON-only test of Corporate return details, use
   `--detail-source json-only --spt-badan-only`. Incomplete/unverified JSON
   MUST remain PARTIAL without DOM detail-value fallback. Inventory, UI form
   binding verification, and financial PDF capture remain read-only.
   `--detail-limit N` is a short **first-N inventory** smoke test,
   not a choice of specific SPT IDs/forms; `--inventory-only` checks listing
   only. Limited runs are PARTIAL (CLI exit code 2) when records remain, not
   COMPLETE. Remove limits for a full-scope comparison and verify the output
   independently.
4. Examine the private run checkpoint, `resume.xlsx` Audit, sheet mapping,
   complete/partial counts and privacy-safe diagnostic stage/timing/reason
   categories. For fallback fixes, compare equivalent authorized DOM and
   JSON-first runs in separate output folders; do not infer native JSON success
   merely because JSON-first produced an Excel file. To test rendering only,
   `--from-json` rebuilds Excel offline and does **not** prove live capture.
5. Record the exact source SHA, mode, bounded test scope, terminal status
   (COMPLETE/PARTIAL/blocked), observed fallback category and remaining gaps
   in a privacy-safe PR summary. A partial/failed run must not be described as
   full live acceptance. Do not bypass any existing CI/release checks to save
   build time.

PowerShell example from the repository root (private values stay local):

```powershell
$npwp = Read-Host "Authorized NPWP (16 digits)"
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
& ".\.venv\Scripts\python.exe" ".\coretax.py" `
  --npwp $npwp --year 2025 --detail-source json-first --detail-limit 2 `
  --output "$env:LOCALAPPDATA\SPTDownloader-CLI\json-first-$runId" `
  --profile "$env:LOCALAPPDATA\SPTDownloader-CLI\profile"
```

This CLI path **does not** verify desktop-specific authentication/credential
handling, user SPT selection and consent, worker/controller/Stop behavior, job
cleanup, settings/XML copy, publication to Downloads, update notifications or
frozen-runtime packaging. Exercise these with Windows application tests and
an exact-build EXE during integration/release acceptance. Required PR CI,
Windows build gates and the existing release safety contract remain unchanged.

## Corporate #382 verification and acceptance

### Issue #382 consolidated implementation (7 December 2026)

After accepted L6/L10-A/L3, the maintainer requests one draft PR containing
all remaining completeness slices in focused commits. Preserve each reviewed
form's independent source-derived requirements, synthetic mutation tests,
existing admission/mapping boundaries and the pre-merge live acceptance
below. Do not merge incomplete registry enforcement or treat a checksum of
projected output as an independently source-derived contract. Keep unknown
profiles explicitly blocked once the reviewed registry is complete; resolve
held/resume compatibility without silently grandfathering historical DTOs.
Keep #382 open until the full registry, hosted checks, review, authorized
Normal/Amendment acceptance and final main checks succeed.

### Issue #382 pre-merge live acceptance (7 December 2026)

For remaining completeness slices starting with L3/#416, the maintainer
requires live acceptance before merge. This is a scoped exception to the
earlier main-only manual acceptance sequence, not to runner-only automated
test/build requirements. Use the hosted PR merge-candidate Windows artifact
only after exact-head CI, CodeQL, packaging and review pass. Record PR head,
base, tested merge-candidate SHA/tree, workflow run/attempt, artifact ID and
SHA-256; verify archive and build-info before the authorized operator manually
launches it from a separate Downloads directory. Preserve private scope,
consent, capture custody and recovery protections.

Validate required original operands/ledger/worksheet parity, earlier accepted
contracts, valid job sealing and comparable phase timings. Missing or failed
acceptance blocks merge. Recheck exact head/base/candidate tree, CI and review
before maintainer-authorized merge; if the tested tree changed, reassess and
repeat affected acceptance. Verify identical merged source tree and green main
CI/packaging afterwards. An identical tested tree with equivalent relevant
build/runtime behavior does not routinely need a second full live test; repeat
when evidence or relevant behavior differs. Never infer global, Amendment or
strict-mode acceptance from a single Normal workload. Historical L6/L10-A
main-build acceptance is unchanged. No local automated product execution.

## Test environments and evidence

The commands below describe the pinned test environment and runner workloads; the GitHub-runner-only rule in [AGENTS.md](../../AGENTS.md#verification) controls where they may run.

Create a local `.venv` with the production CPython/GIL pin in `spt_desktop.runtime.PYTHON_PROFILES`. Install the resolved test environment using `uv pip sync --python <venv-python> --require-hashes --only-binary :all: locks/test.txt`; use `locks/build.txt` for packaging. Run `python -m pytest tests -q` on Windows with a dedicated scratch `--basetemp` outside the repository. Linux can run the reviewed portable subset through `-p scripts.ci_tests --ci-workload portable`; Windows runs the full suite. Browser tests use isolated local synthetic HTML fixtures and an installed Microsoft Edge; they are not live taxpayer tests. Verify changed behavior, output counts, literal source text and links before committing.

For this user-authorized work, pytest, product imports, native/Tk/browser fixtures, source/frozen self-tests, builds and EXE execution are GitHub-runner-only. Local AST/source checks and artifact hash/metadata inspection are not execution evidence. Do not modify user-owned CI merely to obtain GREEN. Bind claims to exact head/merge tree/run/artifact ID and preserve recovery work.

Use an existing saved JSON capture for offline export/layout checks when appropriate, but keep that capture and its generated files outside version control. Review `git diff --cached --name-only` and staged content for private data before any push. Preserve the existing LICENSE.

## Quality gates and coverage

Quality tooling is isolated in `locks/quality.txt` from exact
`requirements-quality.txt` pins, checked by the existing all-or-nothing lock
updater and dependency audit. Mypy strictly adopts only the existing stdlib
build identity and UI state owners under Python3.14, without blanket ignores.
TypedDict/TypeGuard describe validated boundaries; runtime JSON/boolean/value
guards stay authoritative and public payloads unchanged. Bandit scans all
root coretax Python and desktop modules; only reviewed source-local rule IDs
may be suppressed with their reason. New subprocess callers, driver cleanup
or source changes need their own review; annotations grant no new permissions.
Keep CodeQL, locked dependency audits, Ruff and full test/build gates independent.

The unit-length ratchet (`tests/test_length_ratchet.py`,
`tests/length_ratchet_baseline.json`) blocks new function/method/class AST units
longer than 200 lines. It reads immutable committed bytes through
`scripts.quality_inventory`, which invokes Git subprocesses (`git ls-tree`,
`git show`) for the inventory while the ratchet comparison helper is pure. The
inventory must return both the `functions` and `classes` fields; a missing field
is a hard error, not a silent set of stale class keys. The module is in the
reviewed portable subset (`scripts/ci_tests.py` `PORTABLE_FILES`); Windows runs
it in the full suite. Baseline keys are exact `file::kind::qualified-name` with
the legacy long-definition `count` and observed `lines`; a candidate fails when
a key has more long definitions than its baseline count (a new long unit,
including a duplicate qualified name such as conditional implementations).
Growth of an existing grandfathered definition, fewer current definitions
(shrunk/renamed/removed stale keys) and grandfathered long test fixtures remain
allowed. Regenerate the baseline only from committed bytes with reviewed
approval: measure long units via `scripts.quality_inventory` at the recorded
`baseline_revision`, never hand-edit it or widen it to admit a new long unit.
Intentional limitations: whole-unit grandfathering (no-growth and function-level
ratchets plus stale-baseline cleanup are follow-up), module-level file length is
not gated, and the synthetic Git-byte regression covers class, nested method,
sync/async function, the exact 200/201 boundary and new-vs-grandfathered
multiplicity. `tests/length_ratchet_baseline.json` and
`tests/complexity_ratchet_baseline.json` are the exact `.gitignore` negations
under `tests/`; the global `*.json` data-safety ignore still blocks captured
taxpayer/run JSON.

The complexity ratchet (`tests/test_complexity_ratchet.py`,
`tests/complexity_ratchet_baseline.json`) replaces the 162 per-file C901 ignores
in `ruff.toml`. C901 is not selected in `ruff.toml`; the ratchet runs Ruff with
`--isolated --select C901`, an explicit `lint.mccabe.max-complexity=10` config,
`--ignore-noqa`, JSON output and the Ruff version pinned in
`requirements-test.txt` (0.17.8). A missing, unusable or differently versioned
Ruff binary fails the test instead of skipping. The report must be a non-empty
valid JSON list whose exit status matches its diagnostics, containing only C901
entries whose reported threshold is 10; missing output, non-C901 reports,
threshold mismatches and count mismatches fail closed. Baseline keys are exact
`file::qualified-name` identities mapped from Ruff diagnostic locations to
lexical AST definitions (for example `file::Class.method` or
`file::outer.inner`), with occurrence `count` and maximum observed complexity.
A candidate fails on a new over-threshold function, a second definition sharing
a grandfathered qualified name, or a higher complexity than that qualified key's
baseline maximum; same-named definitions in different scopes keep separate
ceilings. Growth of source length inside an existing definition is allowed only
while its complexity stays at or below the baseline maximum; stale keys are not
failures. The module is in the reviewed portable subset (`scripts/ci_tests.py`
`PORTABLE_FILES`); Windows runs it in the full suite. Regenerate the baseline
only from committed bytes with reviewed approval using the pinned Ruff version,
record `baseline_revision` and `ruff_version`, and never hand-edit it or widen it
to admit a new violation; reconcile growth already merged on `main` explicitly
before regenerating.

Windows parent-process coverage uses the existing `.coveragerc` and separately
declared line/branch/module/diff floors in `coverage-policy.json`. Before package
build, validate the complete passing serial or explicit two-, four-, six- or eight-shard Windows inventory
for the exact commit/run and each producer's original successful attempt,
and combine only its explicit raw-data slots. A partial Actions rerun may reuse
unchanged successful producer artifacts from an earlier attempt of that **same**
run and commit, but only after binding each slot to its actual originating job
and exact inventory/coverage artifact. Replayed job metadata does not prove
a rerun; a genuinely failed or newly executed producer with missing evidence
cannot fall back to an older successful artifact. Keep exact Python/matrix
mode, source-head, job/attempt, artifact ID, digest, size and expiry constraints;
each original inventory's embedded attempt must match its selected producer.
The package's own build-info and readback remain tied to the **current** attempt.
Never use portable-only, old, unrelated-run, failed or missing-shard data as representative
acceptance. Changed excluded or unmeasured production lines remain refused;
percentages use exact integer ratios.
Pure comment-only files leave the diff budget only after complete non-comment
token equivalence; retain indentation, statement boundaries and all code tokens.
Mixed/new/code-changing files remain conservatively counted. Keep native/browser/Tk
and in-process
worker coverage distinct from unmeasured isolated worker/bootstrap subprocesses
and browser JavaScript. Preserve runtime isolation and all independent security,
source/frozen, bootstrap, inventory and publication gates. Enumerated security
behavior acceptance is documented in docs/audits/2026-10-29-windows-coverage.md;
it is not a claim of all-source100% or live acceptance.

## Build identity schema

Schema identitas build dimiliki `spt_desktop.build_info.is_valid_build_info`
dan dipakai bersama oleh producer/validator CI serta reader runtime. Tetap
gunakan tepat empat field, schema integer 1, commit heksadesimal kecil 40
digit, run ID positif 1–24 digit ASCII, dan run attempt integer 1–1.000.000;
boolean dan field tambahan tidak valid. Runtime tetap mengembalikan `None`
dan diagnostik unknown untuk metadata tidak sah; CI melempar `ValueError`
sebelum menulis metadata. Pertahankan pemeriksaan file dan pembacaan terbatas;
modul bersama ini hanya boleh bergantung pada standard library.
