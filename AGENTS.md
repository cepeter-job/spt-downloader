# Development instructions

Keep changes small, explicit and covered by behavior tests. Before merging a PR, verify the latest `main` and review how the preceding merged PR's functions, tests and contracts interact with your change.

Start with the [code map](docs/peta-kode.md) and read **only the relevant sections** of the [development contract index](docs/contracts/README.md) before changing behavior. These contracts still apply; the index is not permission to broaden them. Update the owning guide when behavior, architecture, output or verification changes. Keep detailed profiles, measurements and issue history out of this file. Contributor guide: [docs/README.md](docs/README.md).

## Data and access safety

- Use only authorized taxpayer/year scope and the owned browser. Never bypass login, CAPTCHA, MFA or permissions. Keep identifiers and source values literal. Commit only source, docs and synthetic tests; never expose real taxpayer data, captures, outputs, credentials, sessions or private paths in Git, logs or public reports.
- The downloader is read-only: use only inspected routes and controls. No guessed actions, submitted-return changes, remote document generation or email. The sole write exceptions are the [explicitly confirmed KKP workflow](docs/contracts/kkp.md), the narrowly scoped [Audit Program Simpan and Lampiran upload workflow](docs/contracts/audit-program.md), and the [operator-confirmed KKP EWS upload workflow](docs/contracts/kkp-ews.md#upload-kkp-ews); their authority does not extend to other routes or jobs.
- For portal behavior, rendered copy, selectors or fingerprints, check the live page first using authorized, owned, read-only inspection of the real DOM and served JS. If that evidence is unavailable, report the gap; do not guess or claim live acceptance. Follow the [CLI smoke-test and acceptance protocol](docs/contracts/verification.md#cli-first-live-testing-scraping-and-export-development).
- Inventory is the inspected same-taxpayer **SPT Dilaporkan** list only. Missing or ambiguous evidence is not empty or COMPLETE. Honor Stop first. Keep limited or incomplete captures PARTIAL; unsupported JSON falls back as a whole record in `json-first`, not in `json-only`. Identity, authorization, privacy and source contradictions are not fallback conditions.

## Verification

- **GitHub runners only** for pytest, product imports, native GUI/browser fixtures, source/frozen self-tests, builds and automated EXE execution. Local source/AST and artifact hash/metadata checks are not execution evidence. Authorized manual live acceptance is separate; never bypass CI or use real accounts in automated tests.
- Keep exact-head CI, review, coverage, Windows packaging, offline source/frozen GUI self-tests and uploaded artifact readback. Bind evidence to the exact head/merge tree/run/attempt/artifact. In GUI self-tests, use explicit `require(condition, fixed_description)`, never `assert`. See [verification contracts](docs/contracts/verification.md) and [CI/rilis](docs/ci-dan-rilis.md).
- Keep one owner per tool policy: `pyproject.toml` (pytest/mypy), `ruff.toml` (lint), `.coveragerc` (coverage). Preserve locked dependencies, explicit CI gates and compatible re-exports.

## Merge readiness

When a PR is ready to merge, give a conclusion report about the PR before merging: what the PR does, what has been done in the PR (changes, tests, review fixes), and the expected result (behavior and CI impact, residual risks), with exact head and base, review state, required checks and exact-head hosted evidence, unresolved blockers (including unresolved review threads), and a clear merge recommendation.

## Output contract

Keep source custody, projection, mapping, PDF completion and publication as separate gates. Preserve private checkpoints and original evidence; do not fabricate values, promote PARTIAL, or rewrite historical results to pass verification. Follow the [output and recovery contracts](docs/contracts/output.md) and the applicable mapping/capture contracts in the index.

Faktur automatically resumes verified private CSV pairs from interrupted jobs for the same authenticated account and search scope. Preserve fresh capture when checkpoint proof is unavailable and keep all publication gates. See the [Faktur contract](docs/contracts/faktur.md#automatic-continuation).

The [desktop MPN default](docs/mpn-period-probe.md#native-scoped-only) is
scoped-only and requires held bootstrap, guard and scoped inventory evidence before COMPLETE.
The pinned first-page POST belongs to fresh scoped-only startup and fresh
production direct API Rows=100 startup on a fresh owned document with no prior
list traffic. Its v3 receipt binds the exact request and original response. A
refused dispatch stays PARTIAL.
Preserve current receipt replay and workbook verification, refuse retired
v1 receipts and unproofed workbooks at the clean-break cutoff, and honor Stop
before writing additional probe evidence. Fresh pinned direct captures can retain
negative payments with explicitly null accounting classifications under the
[MPN projection contract](docs/contracts/mpn.md#scope-catalog-acquisition-and-output-verification).

## Desktop boundaries

Use PySide6 Qt Widgets for the fork's desktop. Isolate Playwright/openpyxl in the owned worker. Follow the [desktop contract](docs/contracts/desktop.md) for credentials, consent, process cleanup and minimal subprocess environments. Keep `spt_desktop.runtime.WORKER_FILES` and `spt_desktop.diagnostics._RUNTIME_RESOURCE_NAMES` in sync. `resources/ui/id-ID.xml` owns presentation copy; freeze compiled copy into the EXE, never load editable runtime overrides, and keep protocol/diagnostic codes separate.

## Agent skills

### Issue tracker

Issues and specs live as GitHub issues in `cepeter-job/spt-downloader`, managed with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default canonical triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`, plus repo-local `deferred` for intentionally postponed work (not `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` at the repo root and ADRs in `docs/adr/`. See `docs/agents/domain.md`.
