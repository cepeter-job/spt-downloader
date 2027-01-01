# Development instructions

Start at the [task index](docs/peta-kode.md#task-index). Read the applicable sections selected by the [contract index](docs/contracts/README.md) before changing behavior. The indexes grant no extra authority. Use the [lookup and follow-up procedure](docs/peta-kode.md#focused-lookup-and-follow-ups) to reuse verified findings.

Keep changes small, explicit and covered by behavior tests. For new files, see [file placement](docs/pengembangan.md#repository-structure-and-file-placement). Update the owning guide when behavior, architecture, output or verification changes. Keep profiles, measurements and issue history out of this file. [Contributor docs](docs/README.md).

## Data and access safety

- Stay within authorized taxpayer/year scope and the owned browser. Never bypass login, CAPTCHA, MFA or permissions. Keep identifiers and source values literal. Commit only source, docs and synthetic tests. Keep real taxpayer data, captures, outputs, credentials, sessions and private paths out of Git, logs and public reports.
- Use only inspected, read-only routes and controls. No guessed actions, submitted-return changes, remote document generation or email. The only write exceptions are [explicitly confirmed KKP](docs/contracts/kkp.md#authorized-kkp-workflows), [reviewed Audit Program Simpan and Lampiran upload](docs/contracts/audit-program.md#authorized-simpan-and-lampiran-upload-workflow), and [operator-confirmed KKP EWS upload](docs/contracts/kkp-ews.md#upload-kkp-ews), each limited to its own routes and jobs.
- Check live portal behavior, copy, selectors and fingerprints first through authorized, owned, read-only inspection of the real DOM and served JS. Report missing evidence; never guess or claim live acceptance without it. Follow the [CLI smoke-test and acceptance protocol](docs/contracts/verification.md#cli-first-live-testing-scraping-and-export-development).
- Inventory comes only from the inspected same-taxpayer **SPT Dilaporkan** list. Missing or ambiguous evidence is neither empty nor COMPLETE. Honor Stop first; keep limited or incomplete captures PARTIAL. Unsupported JSON falls back by whole record in `json-first`, never in `json-only`. Identity, authorization, privacy and source contradictions forbid fallback.

## Verification

- **GitHub runners only** for pytest, product imports, native GUI/browser fixtures, source/frozen self-tests, builds and automated EXE execution. Local source/AST and artifact hash/metadata checks provide no execution evidence. Authorized manual live acceptance is separate. Never bypass CI or use real accounts in automated tests.
- Preserve exact-head CI, review, coverage, Windows packaging, offline source/frozen GUI self-tests and uploaded artifact readback. Bind evidence to the exact head, merge tree, run, attempt and artifact. GUI self-tests use `require(condition, fixed_description)`, never `assert`. See [verification](docs/contracts/verification.md) and [CI and release](docs/ci-dan-rilis.md).
- Keep tool policy in `pyproject.toml` (pytest/mypy), `ruff.toml` (lint) and `.coveragerc` (coverage). Preserve locked dependencies, explicit CI gates and compatible re-exports.

## Merge readiness

Before merging, verify latest `main` and review how the preceding merged PR's functions, tests and contracts interact with the change. Report purpose, changes, tests, review fixes, expected behavior and CI impact, and residual risks. Include exact head/base, review state, required checks, exact-head hosted evidence, unresolved blockers and threads, and a merge recommendation.

## Output contract

Keep source custody, projection, mapping, PDF completion and publication as separate gates. Preserve private checkpoints and original evidence. Never fabricate values, promote PARTIAL or rewrite historical results to pass verification. Follow [output and recovery](docs/contracts/output.md) and applicable capture and mapping contracts.

- Faktur checkpoints: follow [same-account and scope continuation](docs/contracts/faktur.md#automatic-continuation) and keep its fresh-capture and publication gates.
- MPN: follow [scoped-only startup, Stop and replay](docs/mpn-period-probe.md#native-scoped-only) and [direct API startup, workbook proof and null classifications](docs/contracts/mpn.md#scope-catalog-acquisition-and-output-verification). Refuse retired v1 receipts and unproofed workbooks under the [clean-break cutoff](docs/contracts/output.md#output-contract).

## Desktop boundaries

Use PySide6 Qt Widgets. Isolate Playwright/openpyxl in the owned worker. Follow [desktop isolation](docs/contracts/desktop.md#gui-and-worker-isolation) and [consent](docs/contracts/desktop.md#selection-and-consent) for credentials, cleanup and minimal subprocess environments; sync `spt_desktop.runtime.WORKER_FILES` with `spt_desktop.diagnostics._RUNTIME_RESOURCE_NAMES`. Freeze presentation copy from `resources/ui/id-ID.xml` into the EXE. Never load editable runtime overrides. Keep protocol and diagnostic codes separate.

## Agent skills

### Issue tracker

Use `gh` for [issues and specs](docs/agents/issue-tracker.md) in `cepeter-job/spt-downloader`.

### Triage labels

Use the [triage labels](docs/agents/triage-labels.md). Use `deferred` for postponed work, not `wontfix`.

### Domain docs

Single-context: root [glossary](GLOSSARY.md) and ADRs in `docs/adr/`. See [domain docs](docs/agents/domain.md).
