# Verification, CI and live acceptance

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Windows CI timing

- Full PR/main-push validation uses 12 isolated Windows shards and restored caches. Manual dispatch defaults to 12; keeps serial, 2, 4, 6, 8 as explicit alternatives. 4 is rollback benchmark. Docs-only and scheduled audit-only routing unchanged. 6/8/12 use reviewed local median timing seed; 2/4 keep fixed routing. Every selected mode needs complete Windows inventory/coverage/package gates. Per-node timing is diagnostic synthetic metadata, not pass evidence. Refresh timing weights only with complete reviewed measurements.

## Isolated worker and bootstrap verification

Windows parent-coverage threshold does not measure isolated Python process branches. Review synthetic checks below separately from parent coverage percentage. Source and frozen execution reports are authority for process boundaries they exercise.

| Scenario | Existing evidence to check |
| --- | --- |
| Cold setup and ready-runtime reuse | tests/test_desktop_runtime.py: managed hashed dependency setup and re-verification, no reinstall |
| Setup failure and no ready marker | tests/test_desktop_runtime.py: failed dependency setup and import-verification failure |
| Worker Stop before browser/capture | tests/test_desktop_worker.py: cancel before capture; no checkpoint written |
| Owned process-tree cancellation and cleanup | tests/test_packaged_runtime.py: packaged cancellation probe closes real owned process tree |
| Exact runtime-report identity | tests/test_packaged_runtime.py: matching report required; stale bytes and incomplete execution refused |

These checks are not isolated-child branch coverage percentage.

## Change and merge discipline

- Tool config has one owner per policy: pytest/mypy in `pyproject.toml`, lint in `ruff.toml`, coverage in `.coveragerc`. Keep CI explicit `--rcfile=.coveragerc`, required `RUNNER_TEMP` data path, branch settings, existing thresholds/omissions. Do not recreate incomplete alternate coverage policy in TOML.
- Distribution is verified Windows EXE with commit/run/attempt build-info. `pyproject.toml` owns tool config only; no Python package or semantic-version release promise. Keep locked setuptools dependency used by existing build toolchain. Preserve build-info/SBOM identities.
- F401 applies repository-wide. Preserve fixture registration and compatibility names with explicit same-name re-exports; do not bulk-remove imports from lint alone. Adopted Bugbear subset: B006/B012/B016/B018/B020. Remaining findings need contract-specific triage before enabling more rules.
- User-visible UI copy source is `resources/ui/id-ID.xml`. Developer source runs load this catalog. Windows packaging compiles it into `spt_desktop/_ui_copy_generated.py` (ignored build output). Frozen EXEs must never read editable external XML. Preserve approved text IDs, placeholders, locked labels, `copy_text()` contract. No user text editor or runtime override. Keep schema validation and UI-copy tests in gates. Catalog also owns Tk presentation copy in app.py, ui_views.py, and spt_gui.py, and Qt Widgets presentation copy in spt_qt.py and spt_desktop/qt_*.py, including Settings, cleanup confirmations, update notices, case identity, and KKP deletion counts. AST guards reject hardcoded prose in widget text arguments in both UI stacks. Source-domain parsing labels, exact portal option values, persisted enums, worker event messages stay separate from editable copy as protocol/diagnostic data. Classify all reviewed worker and local controller presentation messages at producer boundaries into fixed allowlisted codes in event_messages.py. Bound typed counters and setup version. GUI resolves only catalog keys, never arbitrary worker text for newly coded events. Legacy uncoded events stay compatible. Unknown producer messages use generic catalog key; refuse unknown wire codes. Worker and CLI keep fixed fallback prose; editable text never controls status, progress, consent, or capture. Non-count UI templates use reviewed DISPLAY_PARAMETERS and format_text(); packaging rejects missing literal IDs.
- The source loader and packaging compiler share one bounded XML validator. Catalog tests verify that the complete checked-in catalog loads, the compiled mapping matches it, and both paths reject a catalog over the entry limit.
- Frozen GUI `--self-test` is a release gate. Always use explicit `require(condition, fixed_description)` checks in `spt_desktop.qt_self_test`, never Python `assert` (which disappears under `-O` / `PYTHONOPTIMIZE`). Failure must exit nonzero without a dialog or raw exception details. The test uses synthetic inputs without account or browser access. `build_desktop.py` runs it before upload and again from the exact downloaded EXE.
- Understand existing functions and repository contracts before changing behavior.
- Keep generated Corporate attachment header rows for reviewed year/period and taxpayer identity controls present with literal text values, but hidden in both native and DOM exports. Do not hide business questions or table headings. Do not change bundled reference workbook to achieve this.
- Before merging PR, review preceding PRs merged by other sessions and latest `main`. Read their changed functions, tests, contracts. Preserve their changes. Verify interactions with merge candidate.
- Update this `AGENTS.md` when making significant behavior or architecture changes. Record actual supported boundaries; do not infer new permissions.

## CLI-first live testing (scraping and export development)

For live investigation of shared capture/export behavior (DOM pagination, native JSON/DOM fallback, mapping, checkpoints, Excel/PDF output), prefer **source-run CLI smoke test** from exact checked-out change before waiting for rebuilt Windows EXE. This shortens iteration but is **additional pre-acceptance evidence**, never substitute for required GitHub-hosted CI checks, peer review, frozen-EXE build/self-test, or final Windows application acceptance. Follow [Windows CLI usage](../../README.md#memakai-cli-di-windows) and [private manual acceptance checklist](../penerimaan-manual.md).

1. On authorized Windows machine, identify tested source commit with `git rev-parse HEAD`. Prepare pinned environment with `setup.cmd` if needed; actual CLI entry point is `.venv\Scripts\python.exe coretax.py`. Do not treat test of one commit as evidence for another commit.
2. Use only authorized NPWP/year scope, **dedicated CLI browser profile**, and **fresh private output folder outside the repository**. Let CLI own its browser; do not implicitly attach to running desktop/personal session or run concurrent CLI/GUI jobs against shared profile. Perform CAPTCHA/MFA manually. Never put real NPWP, passwords, cookies, captures, workbook contents, or private paths in public issues, PRs, commits, or logs.
3. Select `--detail-source dom` for DOM baseline, or `--detail-source json-first` for JSON-hybrid with whole-record DOM fallback. For strict JSON-only test of Corporate return details, use `--detail-source json-only --spt-badan-only`. Incomplete/unverified JSON MUST remain PARTIAL without DOM detail-value fallback. Inventory, UI form binding verification, financial PDF capture stay read-only. `--detail-limit N` is short **first-N inventory** smoke test, not selection of specific SPT IDs/forms; `--inventory-only` checks listing only. Limited runs are PARTIAL (CLI exit code 2) when records remain, not COMPLETE. Remove limits for full-scope comparison and verify output independently.
4. Examine private run checkpoint, `resume.xlsx` Audit, sheet mapping, complete/partial counts, privacy-safe diagnostic stage/timing/reason categories. For fallback fixes, compare equivalent authorized DOM and JSON-first runs in separate output folders; do not infer native JSON success only because JSON-first produced Excel file. To test rendering only, `--from-json` rebuilds Excel offline and does **not** prove live capture.
5. Record exact source SHA, mode, bounded test scope, terminal status (COMPLETE/PARTIAL/blocked), observed fallback category, remaining gaps in privacy-safe PR summary. Do not describe partial/failed run as full live acceptance. Do not bypass existing CI/release checks to save build time.

PowerShell example from the repository root (private values stay local):

```powershell
$npwp = Read-Host "Authorized NPWP (16 digits)"
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
& ".\.venv\Scripts\python.exe" ".\coretax.py" `
  --npwp $npwp --year 2025 --detail-source json-first --detail-limit 2 `
  --output "$env:LOCALAPPDATA\SPTDownloader-CLI\json-first-$runId" `
  --profile "$env:LOCALAPPDATA\SPTDownloader-CLI\profile"
```

CLI path **does not** verify desktop-specific authentication/credential handling, user SPT selection and consent, worker/controller/Stop behavior, job cleanup, settings/XML copy, publication to Downloads, update notifications, or frozen-runtime packaging. Exercise these with Windows application tests and exact-build EXE during integration/release acceptance. Required PR CI, Windows build gates, existing release safety contract stay unchanged.

## Corporate #382 verification and acceptance

### Issue #382 consolidated implementation (7 December 2026)

After accepted L6/L10-A/L3, maintainer requests one draft PR with all remaining completeness slices in focused commits. Preserve each reviewed form's independent source-derived requirements, synthetic mutation tests, existing admission/mapping boundaries, and pre-merge live acceptance below. Do not merge incomplete registry enforcement. Do not treat checksum of projected output as independently source-derived contract. Keep unknown profiles explicitly blocked once reviewed registry is complete. Resolve held/resume compatibility without silently grandfathering historical DTOs. Keep #382 open until full registry, hosted checks, review, authorized Normal/Amendment acceptance, and final main checks succeed.

### Issue #382 pre-merge live acceptance (7 December 2026)

For remaining completeness slices starting with L3/#416, maintainer requires live acceptance before merge. This is scoped exception to earlier main-only manual acceptance sequence, not to runner-only automated test/build requirements. Use hosted PR merge-candidate Windows artifact only after exact-head CI, CodeQL, packaging, and review pass. Record PR head, base, tested merge-candidate SHA/tree, workflow run/attempt, artifact ID, SHA-256. Verify archive and build-info before authorized operator manually launches it from separate Downloads directory. Preserve private scope, consent, capture custody, recovery protections.

Validate required original operands/ledger/worksheet parity, earlier accepted contracts, valid job sealing, comparable phase timings. Missing or failed acceptance blocks merge. Recheck exact head/base/candidate tree, CI, review before maintainer-authorized merge. If tested tree changed, reassess and repeat affected acceptance. Verify identical merged source tree and green main CI/packaging afterwards. Identical tested tree with equivalent relevant build/runtime behavior does not routinely need second full live test; repeat when evidence or relevant behavior differs. Never infer global, Amendment, or strict-mode acceptance from single Normal workload. Historical L6/L10-A main-build acceptance unchanged. No local automated product execution.

## Test environments and evidence

Commands below describe pinned test environment and runner workloads. GitHub-runner-only rule in [AGENTS.md](../../AGENTS.md#verification) controls where they may run.

Create local `.venv` with production CPython/GIL pin in `spt_desktop.runtime.PYTHON_PROFILES`. Install resolved test environment with `uv pip sync --python <venv-python> --require-hashes --only-binary :all: locks/test.txt`; use `locks/build.txt` for packaging. Run `python -m pytest tests -q` on Windows with dedicated scratch `--basetemp` outside repository. Linux runs reviewed portable subset through `-p scripts.ci_tests --ci-workload portable`; Windows runs full suite. Browser tests use isolated local synthetic HTML fixtures and installed Microsoft Edge; they are not live taxpayer tests. Verify changed behavior, output counts, literal source text, links before committing.

For this user-authorized work, pytest, product imports, native/Tk/browser fixtures, source/frozen self-tests, builds and EXE execution are GitHub-runner-only. Local AST/source checks and artifact hash/metadata inspection are not execution evidence. Do not modify user-owned CI merely to obtain GREEN. Bind claims to exact head/merge tree/run/artifact ID and preserve recovery work.

Use existing saved JSON capture for offline export/layout checks when appropriate, but keep that capture and its generated files outside version control. Review `git diff --cached --name-only` and staged content for private data before any push. Preserve existing LICENSE.

## Quality gates and coverage

Source inventory resolves the selected Git revision as an operand after
`--end-of-options` and reads only the resulting commit.

The fork's Windows integration partitions install the locked Qt wheels and
require Qt widget tests to execute. The dependency audit includes those
wheels. The separate Layout B preview workflow does not supply coverage
toward the Windows union.

Quality tooling is isolated in `locks/quality.txt` from exact `requirements-quality.txt` pins, checked by existing all-or-nothing lock updater and dependency audit. Mypy strictly adopts only existing stdlib build identity and UI state owners under Python3.14, without blanket ignores. TypedDict/TypeGuard describe validated boundaries; runtime JSON/boolean/value guards stay authoritative and public payloads unchanged. Bandit scans all root coretax Python and desktop modules. Only reviewed source-local rule IDs may be suppressed with reason. New subprocess callers, driver cleanup, or source changes need own review; annotations grant no new permissions. Keep CodeQL, locked dependency audits, Ruff, and full test/build gates independent.

Unit-length ratchet (`tests/test_length_ratchet.py`, `tests/length_ratchet_baseline.json`) blocks new function/method/class AST units longer than 200 lines. It reads immutable committed bytes through `scripts.quality_inventory`, which invokes Git subprocesses (`git ls-tree`, `git show`) for inventory; ratchet comparison helper is pure. Inventory must return both `functions` and `classes` fields; missing field is hard error, not silent stale class-key set. Module is in reviewed portable subset (`scripts/ci_tests.py` `PORTABLE_FILES`); Windows runs it in full suite. Baseline keys are exact `file::kind::qualified-name` with legacy long-definition `count` and observed `lines`. Candidate fails when key has more long definitions than baseline count (new long unit, including duplicate qualified name such as conditional implementations). Growth of existing grandfathered definition, fewer current definitions (shrunk/renamed/removed stale keys), and grandfathered long test fixtures remain allowed. Regenerate baseline only from committed bytes with reviewed approval: measure long units via `scripts.quality_inventory` at recorded `baseline_revision`. Never hand-edit baseline or widen it to admit new long unit. Intentional limitations: whole-unit grandfathering (no-growth and function-level ratchets plus stale-baseline cleanup are follow-up), module-level file length not gated, synthetic Git-byte regression covers class, nested method, sync/async function, exact 200/201 boundary, and new-vs-grandfathered multiplicity. `tests/length_ratchet_baseline.json` and `tests/complexity_ratchet_baseline.json` are exact `.gitignore` negations under `tests/`; global `*.json` data-safety ignore still blocks captured taxpayer/run JSON.

Complexity ratchet (`tests/test_complexity_ratchet.py`, `tests/complexity_ratchet_baseline.json`) replaces 162 per-file C901 ignores in `ruff.toml`. C901 is not selected in `ruff.toml`; ratchet runs Ruff with `--isolated --select C901`, explicit `lint.mccabe.max-complexity=10` config, `--ignore-noqa`, JSON output, and Ruff version pinned in `requirements-test.txt` (0.17.8). Missing, unusable, or differently versioned Ruff binary fails test instead of skipping. Report must be non-empty valid JSON list whose exit status matches diagnostics, containing only C901 entries with reported threshold 10; missing output, non-C901 reports, threshold mismatches, count mismatches fail closed. Baseline keys are exact `file::qualified-name` identities mapped from Ruff diagnostic locations to lexical AST definitions (for example `file::Class.method` or `file::outer.inner`), with occurrence `count` and maximum observed complexity. Candidate fails on new over-threshold function, second definition sharing grandfathered qualified name, or higher complexity than that qualified key's baseline maximum; same-named definitions in different scopes keep separate ceilings. Growth of source length inside existing definition is allowed only while complexity stays at or below baseline maximum; stale keys are not failures. Module is in reviewed portable subset (`scripts/ci_tests.py` `PORTABLE_FILES`); Windows runs it in full suite. Regenerate baseline only from committed bytes with reviewed approval using pinned Ruff version, record `baseline_revision` and `ruff_version`, and never hand-edit it or widen it to admit new violation; reconcile growth already merged on `main` explicitly before regenerating.

Windows parent-process coverage uses existing `.coveragerc` and separately declared line/branch/module/diff floors in `coverage-policy.json`. Before package build, validate complete passing serial or explicit two-, four-, six-, eight-, or twelve-shard Windows inventory for exact commit/run and each producer's original successful attempt, and combine only its explicit raw-data slots. Partial Actions rerun may reuse unchanged successful producer artifacts from earlier attempt of that **same** run and commit, but only after binding each slot to its actual originating job and exact inventory/coverage artifact. Replayed job metadata does not prove rerun; genuinely failed or newly executed producer with missing evidence cannot fall back to older successful artifact. Keep exact Python/matrix mode, source-head, job/attempt, artifact ID, digest, size and expiry constraints; each original inventory's embedded attempt must match its selected producer. Package's own build-info and readback remain tied to **current** attempt. Never use portable-only, old, unrelated-run, failed or missing-shard data as representative acceptance. Changed excluded or unmeasured production lines remain refused; percentages use exact integer ratios. Pure comment-only files leave diff budget only after complete non-comment token equivalence; retain indentation, statement boundaries, and all code tokens. Mixed/new/code-changing files remain conservatively counted. Keep native/browser/Tk and in-process worker coverage distinct from unmeasured isolated worker/bootstrap subprocesses and browser JavaScript. Preserve runtime isolation and all independent security, source/frozen, bootstrap, inventory and publication gates. Enumerated security behavior acceptance is documented in docs/audits/2026-10-29-windows-coverage.md; it is not a claim of all-source100% or live acceptance.

## Build identity schema

Build identity schema is owned by `spt_desktop.build_info.is_valid_build_info` and shared by CI producer/validator and runtime reader. Keep exactly 4 fields: schema integer 1, 40-digit lowercase hexadecimal commit, positive run ID of 1–24 ASCII digits, run attempt integer 1–1,000,000. Booleans and extra fields are invalid. Runtime still returns `None` and unknown diagnostic for invalid metadata; CI raises `ValueError` before writing metadata. Keep file checks and bounded reads. This shared module may depend only on standard library.
