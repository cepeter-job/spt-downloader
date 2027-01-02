<a id="pengembangan-dan-kontribusi"></a>
# Development and contribution

[Back to documentation](README.md)

This guide describes the contribution workflow and the command reference used by the runner.
Start with the [code map](peta-kode.md) to find the owner of the behavior you want to change.
Version/lock policy is in the [Python policy](python-314.md); distribution
verification is in [CI and release](ci-dan-rilis.md#memverifikasi-artifact).

**For the authorized work mentioned in [AGENTS.md](../AGENTS.md#verification),
pytest, product imports, native GUI/browser fixtures, source/frozen self-tests, builds and EXE execution run only on GitHub runners.** Local machines are used for editing and checking
source/docs/AST and hashes/metadata. Those checks do not prove runtime
behavior. The runner command examples below do not change this execution boundary.

<a id="prasyarat-dan-checkout"></a>
## Prerequisites and checkout

To prepare changes, use an editor, Git, and repository access. The GitHub CLI
`gh` with repository access can be used to read PRs/runs and request dispatches.
The Windows x64 runner verifies Qt, Edge, Credential Manager, Known Folders, Job Objects,
and the frozen executable; the Linux runner runs the portable subset. Intranet
access or a Coretax account is not needed for synthetic development.

Use the `production` CPython x64/GIL profile and the uv pin in the [version table](python-314.md#versi-yang-didukung). The command examples below follow that pin; when upgrading the toolchain, match the examples to `runtime.py`. Do not use `latest`, a minor-only version, or system Python in place of the pin.

Clone the repository and create a change branch from an updated `main`. Names like `fix/checkpoint-scope` or `feat/export-layout` explain the intent well enough. Do not move browser profiles, JSON captures, real workbooks, or credentials into the checkout. Keep data and test workspaces in separate directories.

## Repository structure and file placement

Keep existing paths and entry points stable. Use this tree to choose a home for
new work and the [task index](peta-kode.md#task-index) to find an existing owner.

```text
repository/
  AGENTS.md, README.md, GLOSSARY.md    Repository rules, setup, and terminology
  run.cmd, coretax.py                CLI launcher and entry point
  spt_qt.py, build_desktop.py         Default desktop launcher and Windows build
  coretax_mpn_export.py              Domain and role naming for shared product code
  spt_desktop/
    qt_app.py, qt_workspace.py       Qt orchestration and widgets
    desktop_preferences.py          Shared desktop defaults, loading, and saving
    controller.py, worker.py        Job lifecycle and owned worker dispatch
    faktur_checkpoint.py            Feature and role naming for desktop code
    worker_resources.py              Worker resource allowlist shared with diagnostics
  resources/ui/id-ID.xml             Desktop presentation copy compiled into the EXE
  resources/ui/themes/              Developer QSS themes compiled into the EXE
  tests/
    test_corporate_l7_projection.py  Discoverable domain behavior test
    support/
      pph21_projection_fixture.py   Shared synthetic builder
    fixtures/
      pph21_format.xlsx              Static synthetic input
  scripts/                          CI helpers, maintenance, and benchmarks
  .github/workflows/                 Hosted workflow entry points
  locks/                            Locked dependencies
  pyproject.toml, ruff.toml, .coveragerc  Pytest/mypy, lint, and coverage owners
  docs/
    peta-kode.md                     Task lookup
    contracts/, agents/             Current rules and contributor procedures
    audits/, superpowers/           Historical evidence and plans
```

### Extend an owner or extract one responsibility

Extend the existing module when the same rules and callers change together.
Use domain and role names such as `coretax_mpn_export.py` or
`faktur_checkpoint.py`. Keep the public entry point easy to find and group
private helpers with the types and refusal paths they serve. Avoid generic
`utils.py`, splits based on line count, empty packages, and forwarding layers
that add no boundary.

Match source and test vocabulary. For example, add an L7 projection case to
[`tests/test_corporate_l7_projection.py`](../tests/test_corporate_l7_projection.py),
which covers
[`coretax_corporate_projection_l7.py:project_l7`](../coretax_corporate_projection_l7.py).
Use the [shared test fixture guidance](#shared-test-fixtures) when the case needs
reusable synthetic inputs.

Extract a sibling module when it owns a distinct responsibility with inputs
and results you can test independently. For example, a future EWS proposal
could put local file eligibility and fingerprint checks in
`spt_desktop/kkp_ews_preflight.py`. Keep verified case binding, consent, Stop,
revalidation, and dispatch order in the
[`run_kkp_ews_upload`](../spt_desktop/kkp_ews.py) workflow. Follow the
[EWS upload contract](contracts/kkp-ews.md#upload-kkp-ews) for those boundaries.

Keep orchestration in the entry point or owned worker. Keep browser I/O and
GUI objects out of projection, and preserve the separate
[output gates](contracts/output.md#output-contract). For import changes, trace
the CLI and Qt launchers through package initializers. Preserve lazy imports and keep
Playwright and openpyxl in the owned worker under the
[desktop isolation contract](contracts/desktop.md#gui-and-worker-isolation).
Verify the Qt and shared controller roots with
[`test_desktop_import_boundary.py`](../tests/test_desktop_import_boundary.py),
then verify the packaged chain through the
[hosted Qt package checks](ci-dan-rilis.md#qt-windows-package).

### Evidence required before proposing a move

[#605](https://github.com/cepeter-job/spt-downloader/issues/605) stopped the
relocation pilots and left the remaining modules flat. Before proposing any
move, measure **three real maintenance tasks** against a recorded `main`
revision. For each task, record files read and changed together, owners
inspected, import fan-in and cycles, dynamic imports, duplicated rules, and
path-dependent resources. Compare leaving the files in place, extracting one
responsibility, and creating a domain package. Consider a package such as
`spt_desktop/ews/` only when several responsibilities evolve independently
and the measurements favor it. Never put a package beside a module with the
same import name. A repository-wide `src/` layout needs a separate design for
`run.cmd`, source launches, worker bootstrap, and frozen builds.

Get separate approval for any move. Limit each move PR to one responsibility
and keep behavior changes separate.
The proposal must cover:

- **Compatibility and rollback:** Map old paths and symbols to new ones.
  Check public imports, re-exports, dynamic imports, monkeypatch targets,
  entry points, `__file__`-relative resources, and Windows paths. Explain how
  callers stay compatible and how to revert the move.
- **Path-sensitive checks:** Use the
  [consumer table](peta-kode.md#ownership-index-script-catalog-and-path-sensitive-consumers)
  to check `WORKER_FILES`, `_RUNTIME_RESOURCE_NAMES`, `build_desktop.BUILD_DATA`,
  `scripts/ci_runtime.py`, packaged resource paths, and self-test fingerprints.
  Map test node IDs, portable membership, shard inventory and
  weights, offline selectors, coverage floors, ratchet keys, mypy paths, and
  documentation links. Account for every remap without weakening thresholds.
- **Hosted parity:** Compare test inventory and outcomes, import checks, Windows
  packaging, source/frozen self-tests, and artifact readback for the exact
  before/after revisions. Repeat the same maintenance tasks against the proposed
  layout. Reject or revert a move that loses a gate, breaks compatibility, or
  fails to show a maintenance benefit.

<a id="pemilik-konfigurasi-tooling"></a>
## Tooling configuration owners

The pytest/mypy configuration is in `pyproject.toml`; lint choices
are in `ruff.toml`. Coverage uses only `.coveragerc`, with the explicit
`--rcfile=.coveragerc` option on every CI run/XML/JSON command.
`RUNNER_TEMP` must be available so data files stay in the runner scratch;
the configuration keeps branch coverage, the existing omits and `fail_under=0`.
Portable reports do not yet represent Windows/browser/native/worker coverage.
Do not add a `[tool.coverage.*]` copy that bypasses this contract.

The application distribution remains an EXE, with commit/run/attempt identity.
`pyproject.toml` does not declare a PEP517 package or a Python release version;
development installation uses the lock, not `pip install .`. Read the
[distribution metadata policy](ci-dan-rilis.md#kebijakan-metadata-distribusi).

Ruff checks F401 across the whole repository. Pytest fixture imports used
through injection and compatibility names remain explicitly exported with
same-name aliases. Do not use autofix to remove them. The Bugbear subset
B006/B012/B016/B018/B020 was added after baseline/triage; other rules still
require a contract decision, especially `zip` pair lengths and callback lifetime.

Mypy uses a limited stdlib scope in `pyproject.toml`; Bandit checks product
modules with reviewed local rule exceptions. Both use the separate
`locks/quality.txt` environment, also audited as a dependency. Read
[scope, triage and negative gates](audits/2026-10-29-quality-gates.md) before
expanding them. This does not replace runtime validation or the full Windows gate.

<a id="alur-verifikasi-melalui-github-actions"></a>
## Verification workflow through GitHub Actions

1. Identify the relevant modules, contracts and tests through the [code map](peta-kode.md) and
   [architecture](arsitektur.md). For behavior changes, prepare a synthetic reproduction.
2. Make the edits, check the diff and links, then record the full SHA from `git rev-parse HEAD`
   after committing. AST can compare code structure for comment-only changes;
   do not import the product just to read constants or count tests.
3. Open a PR targeting `main`. The workflow runs on PR events; pushing to a change
   branch without a PR does not automatically trigger the build workflow. Read results with
   the [PR/run commands](ci-dan-rilis.md#menjalankan-dan-membaca-verifikasi).
4. Match the PR head, the commit actually tested, run ID, attempt, and required gates.
   Changes to `.py`, including comments, still run the full code path.
   Safe documentation-only paths may skip runtime according to the CI selector.
5. For changes that produce an executable, continue until the
   [artifact is read back and verified](ci-dan-rilis.md#memverifikasi-artifact).
   Record the proven scope and keep it separate from live portal acceptance.

Normal CI runs the full Windows suite across twelve shards, plus the portable
subset, audit, worker bootstrap, source/frozen self-tests, build, and artifact
verification. Manual dispatch is available for additional checks or serial control;
do not change workflows or selectors to make results green.

<a id="laporan-kontrak-sumber-offline"></a>
## Offline source contract report

[PR #441](https://github.com/cepeter-job/spt-downloader/pull/441) adds `scripts/offline_source_contracts.py` to check drift in the fixed synthetic pytest selectors, including the Induk Badan identity declaration parity and the PPh 21 Branch ID Summary form. On a Windows runner prepared according to the verification policy, run from the checkout root:

```powershell
.\.venv\Scripts\python.exe -m scripts.offline_source_contracts
```

The report separates DOM, native, mapping and publication contracts, records evidence fingerprints and fixed categories. Do not feed live captures, credentials, user preference files, or runtime pins as inputs. The result is not proof of a currently active portal build, grants no new admission permission, and does not replace the full suite or live acceptance.

<a id="referensi-perintah-pada-runner"></a>
## Runner command reference

This section helps read or diagnose CI steps. Run them through the GitHub runner
job that matches the change scope. The complete source, including collection
manifests, JUnit, cache, and failure guards, remains
[windows-build.yml](../.github/workflows/windows-build.yml). Running one reference
command does not replace the full workflow gate.

<a id="setup-windows-dengan-powershell"></a>
### Windows setup with PowerShell

The workflow prepares a pinned `uv` from the official distribution. The following example uses
the checkout root on a Windows runner; make sure the `uv` version matches policy:

```powershell
uv --version
uv python install cpython-3.14.8-windows-x86_64-none --no-bin --no-registry
uv venv --python 3.14.8+gil --managed-python .venv
uv pip sync --python .venv/Scripts/python.exe --require-hashes --only-binary :all: locks/test.txt locks/desktop-qt-windows.txt
.venv/Scripts/python.exe --version
```

Managed Python avoids dependence on the old Windows Python installer. `--no-bin` and `--no-registry` prevent this installation step from registering interpreters/global executables. `uv pip sync` makes the environment packages match the lock, including transitive dependencies and hashes. Do not add `--trusted-host` or disable TLS verification when downloads fail.

`setup.cmd` is the user CLI setup path and installs runtime dependencies. That script checks the exact `uv` version and then rebuilds the checkout-specific `.venv`; do not store work or data inside `.venv`. For development use `locks/test.txt`, plus `locks/desktop-qt-windows.txt` on Windows. For Windows packaging, use `locks/build.txt` with the Qt lock. Lock changes are described in the [Python policy](python-314.md#memperbarui-dependensi-dan-lock).

`locks/desktop-qt-windows.txt` is hand-maintained: it is not one of the `scripts/update_locks` inputs, so pin or update its entries (currently `pyside6-essentials`, `shiboken6`, `qt-material`, `jinja2`, `markupsafe`) with sha256 hashes by hand, exactly like `uv pip compile --generate-hashes` would. It is the GUI stack only — the worker never installs it, and the qt-material pins exist for the desktop theme applied by `spt_desktop.ui_style.apply_theme`.

### Add a desktop theme

Add one UTF-8 Qt stylesheet to [`resources/ui/themes/`](../resources/ui/themes/).
For example, `forest-green.qss` appears as **Forest Green** in **Pengaturan →
Tema**. Use lowercase letters, digits, and hyphens in the filename. Keep the
filename stable because the app saves it without the `.qss` extension.

```css
/* base: dark */
QWidget#workspaceShell[workspaceTheme="dark"] {
    background-color: #213a2b;
}
QDialog {
    background-color: #244a3a;
}
```

The optional first comment, `/* base: light */` or `/* base: dark */`, selects
which bundled theme supplies colors, icons, and rules your file doesn't
override. If omitted, the theme uses `light`. The rest is standard
[Qt Style Sheets](https://doc.qt.io/qt-6/stylesheet.html). To override an
existing workspace rule, match its selector from
[`workspace.qss`](../resources/ui/workspace.qss). Keep card sizing, compact
spacing, and status meanings intact.

Restart a developer source run to preview the file, or rebuild the Windows EXE
to ship it. Both paths use the same discovery rules. The EXE embeds theme names
and styles during packaging; extra files beside an installed EXE have no effect.
No picker registration or dependency change is needed.

Automated desktop checks use synthetic fixtures. See the
[source/frozen self-test](#membuat-executable-windows) for packaging.

<a id="pengujian-lokal"></a>

<a id="pengujian-pada-runner"></a>
### Testing on the runner

`--basetemp` must point to a dedicated scratch directory outside the repository. Pytest may
empty that directory; do not point it at a profile folder, Downloads, or
checkpoints. The example uses the Windows job's `RUNNER_TEMP`:

```powershell
$SptTestTemp = Join-Path $env:RUNNER_TEMP "spt-pytest-reference"
.venv/Scripts/python.exe -m pytest tests -p scripts.ci_tests --ci-workload portable -q --basetemp "$SptTestTemp/portable"
$env:SPT_QT_TEST_REQUIRED = '1'
.venv/Scripts/python.exe -m pytest tests -p scripts.ci_tests --ci-workload windows -q --basetemp "$SptTestTemp/windows"
```

The portable workload gives early feedback. The Windows workload without `--ci-shard`
runs the full suite, including portable logic, then real browser/GUI/native where
the tests require it; fixtures and payloads remain synthetic.
`SPT_QT_TEST_REQUIRED=1` makes missing PySide6 fail the Qt fixture instead of
skipping it.
The Windows example above is the serial form. Regular CI gives each
runner its own `--ci-shard` position (`0/12` through `11/12`), together with `--ci-manifest`, then
verifies the combined inventory before packaging. Do not run multiple
GUI/Job Object tests at once on the same workspace or profile.

The `windows` workload command above covers the full suite in serial mode;
there is no need to rerun the suite without selectors to duplicate results.
Passing that command alone does not replace inventory, artifact, and
full workflow gate evidence.

For targeted diagnosis on a runner prepared for those checks,
an export-case selection example follows. The CI gate still requires the
full suite:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_export_safety.py tests/test_output_safety.py tests/test_split_output.py -q --basetemp "$SptTestTemp/export"
```

<a id="apa-yang-dibuktikan-tiap-lapisan"></a>
#### What each layer proves

| Layer | Proves | Evidence limit |
| --- | --- | --- |
| Portable tests | Scope, literal values, export, protocol, synthetic runtime, and logic with no native requirement. | Does not prove Edge, native GUI, Credential Manager, or actual Windows processes. |
| Browser fixture | Playwright drives Edge on controlled local HTML/responses; selectors, pagination and binding are tested. | Does not prove the current intranet portal layout. |
| Windows GUI/native | Qt behavior, Known Folders, junctions, locks, child processes, and lifecycle per the test cases. | Does not prove real credentials/accounts. |
| Source self-test | The GUI and source resources open, controls are available, Known Folders resolve. | Does not install the worker or fetch real Coretax data. |
| Frozen self-test | The packaged executable opens and contains the required resources and `uv`. | Does not replace runtime/bootstrap and live portal acceptance. |
| Authorized manual acceptance | The flow on the actual machine, browser, portal and Excel within the agreed scope. | Applies to the inspected build, time, account and scope. |

Tests skipped because of the platform are not failures, but they are also not passing evidence for that platform. Record the environment and verification limits in the PR. New tests always run in the full Windows suite; add them to the portable subset only after their dependencies/fixtures and platform needs are reviewed.

<a id="merawat-kontrak-tes"></a>
#### Maintaining test contracts

UI catalog expectations are stored as reviewed literal values in `tests/test_desktop_ui_copy.py`, not read from design-document tables or chapter numbers. Documents explain decisions; Markdown formatting changes must not change product test results. Intentional wording changes must update the implementation, test expectations and related documentation in the same PR. Do not generate expectations at test runtime from the application's `COPY`, because that does not detect regressions.

Consolidate only truly identical cases: state in the PR which tests were removed, their successor tests, and the matching inputs, setup and assertions. One successful source self-test invocation may check several report sections without running the same GUI again. Keep negative cases, real-widget tests, credential/process isolation and frozen executable self-tests separate. Test counts may decrease; behavior contracts and CI gates must not weaken.

<a id="linux-atau-container"></a>
### Linux or container

The Linux runner gives evidence for portable logic. Install the production interpreter and
test lock into `.venv`, then run the portable workload from the checkout root:

```bash
uv python install cpython-3.14.8-linux-x86_64-gnu --no-bin --no-registry
uv venv --python 3.14.8+gil --managed-python .venv
uv pip sync --python .venv/bin/python --require-hashes --only-binary :all: locks/test.txt
.venv/bin/python -m pytest tests -p scripts.ci_tests --ci-workload portable -q --basetemp "$RUNNER_TEMP/spt-pytest-portable"
```

Directories under `RUNNER_TEMP` are only for that job's tests. Do not clear
test failures by changing selectors or mocks merely because Edge/display
is unavailable. The Windows layer is still run by the Windows job on CI.

<a id="membuat-executable-windows"></a>
### Building the Windows executable

On the production Windows runner, sync the build locks, record build identity,
check the source GUI, then build the executable. `PYTHON_VERSION` comes from the
workflow matrix:

```powershell
uv pip sync --python .venv/Scripts/python.exe --require-hashes --only-binary :all: locks/build.txt locks/desktop-qt-windows.txt
.venv/Scripts/python.exe -m scripts.ci_artifact build-info . --python-version "$env:PYTHON_VERSION"
.venv/Scripts/python.exe spt_qt.py --self-test --report "$env:RUNNER_TEMP/source-selftest.json"
.venv/Scripts/python.exe build_desktop.py --python-profile production --output dist --source-report "$env:RUNNER_TEMP/source-selftest.json"
```

`build_desktop.py` checks the platform/interpreter/toolchain, builds the windowed executable, and runs the frozen `--self-test`. The build must fail if the GUI, worker resources, `uv` bundle, or self-test checks do not match. Tests/build do not use real accounts. The `dist` folder and temporary output do not enter version control.

Build output is not yet a verified distribution artifact until the workflow
adds the checksum manifest, uploads the correct file set, and reads back the
bytes from that artifact ID. Follow [CI and release](ci-dan-rilis.md) for
the checks. Do not recursively package the whole `dist`, workspace, or capture-output
folder.

The production executable and worker must meet the same production pin. See [production verification](python-314.md#verifikasi-produksi) and [recovery steps](python-314.md#batas-dan-langkah-kembali).

<a id="kontribusi-dan-review"></a>
## Contribution and review

One PR should resolve one verifiable issue. Explain the problem and its impact, the behavior change, design reasons, verification evidence, and remaining limits. If the UI changes only text or layout, do not expand capture scope or the worker protocol without a clear need.

For behavior bugs, create a synthetic reproduction that shows the previous failure and tests the expected result. Choose assertions on the contract: NPWP stays text, amendment IDs differ, old result bytes recover after failure, Stop does not restart the worker, or COMPLETE status is correct. Avoid tests that only copy the implementation. Simple documentation/comment changes only need diff, link, and logic-equivalence checks where relevant.

<a id="komentar-kode-dalam-bahasa-indonesia"></a>
### Code comments in Indonesian

Use `#` comments to explain the reason for a decision, rules that must stay
true, or process/data-source limits that are easy to miss. Place them near the guard or
step that depends on that reason. Example: `# Periksa ulang scope karena folder
dapat berubah setelah persetujuan pengguna.` Comments like `# Tambah satu` above
`count += 1` do not help the reader understand the contract.

Keep API names, identifiers, protocol keys, and literal statuses such as
`COMPLETE` and `PARTIAL`. Update comments when behavior changes and link
cross-module explanations to the [code map](peta-kode.md) or the owning contract guide.
For comment-only changes, preserve program statements, signatures, and string
values; compare AST if needed and report that check as source evidence.
CI still selects workloads based on changed paths.

<a id="checklist-pr"></a>
### PR checklist

Before asking for a PR merge:

1. Read the [architecture](arsitektur.md) in the changed area and preserve the [LICENSE](../LICENSE).
2. Run verification through CI; browser/GUI/native changes require Windows evidence. Toolchain changes require the production-profile suite and build, plus evidence of new/reused worker installation. Wait for the combined **Windows tests and dependency audit** check, other required checks such as **CodeQL**, and the required review on the PR revision to be merged. Save the run link and relevant head/merge identity, attempt, and artifact.
3. Update documentation if commands, output, runtime, resources, or contracts change.
4. Run `git diff --check`, `git status --short`, and review the diff. Also review `git diff --cached --name-only` and the staged content before pushing.
5. Make sure no real NPWP, capture JSON, workbook/PDF, cookies, secret logs, profiles, environments, private certificates, or tokens are in the change.
6. When an owner, behavior test, contract heading, or condition for expanding
   the search changes, update the affected [task route](peta-kode.md#task-index)
   and check its links and symbols.

`main` is the integration branch for CLI and desktop. After a PR merges and the intended commit/artifact is verified, delete only change branches that are integrated and no longer used. Do not delete branches with unique commits, that are the base of an active PR, or that hold someone else's work. Branch protection status is a separate GitHub setting; the presence of a workflow does not automatically enable rulesets.

<a id="menganalisis-kinerja"></a>
## Analyzing performance

Separate setup/download time, browser navigation, capture, Excel verification, and publication. Use the same synthetic fixtures, the same toolchain version, and the same number of SPT/pages for comparison. Record times, CPU/memory load if measured, and the result status.

Avoid parallelizing browsers that share a session or raising pytest worker counts without measuring the impact. Progress optimization must not remove final checks on checkpoints, scope, or files. Document work reductions that actually occur; do not claim speedup percentages without comparable before/after benchmarks.


<a id="fixture-pengujian-bersama"></a>
## Shared test fixtures

Keep single-use fixtures in their test module. Put new shared synthetic builders
in `tests/support/` after checking their consumers' imports. Extend an existing
`tests/support_*.py` owner in place when it already owns the same behavior.
Use `tests/fixtures/` for static synthetic inputs. Keep `test_*.py` filenames
unique and avoid new imports between test modules. Support modules contain no
collected tests and open no browser, connection, or window on import.
When moving a helper without behavior optimization, preserve the original scope and teardown;
do not move local autouse guards to the whole suite. Data modules must not
pull in GUI or Playwright dependencies just because a GUI helper uses the same
data.

For synthetic browser optimization, measure setup, execution and teardown together.
`support_isolated_browser` uses one Edge process per module, but creates a
new context for each case and closes it through `finally`, including popups
when a case fails. Use this pattern for modules that do not test browser-process
termination itself. Fixture readiness can be awaited through completed-request
signals; failed responses must still reach the appropriate rejection
checks. Deliberate delays that test timeouts or late conditions remain necessary.

Register the `browser` fixture and other fixture dependencies explicitly in
every consumer module; importing a helper function or the `page` fixture alone does
not register all its dependencies. Request a browser only in tests that use it,
so data and export tests do not open browser processes. Helpers that create
their own context must receive the browser explicitly and close the context in
`finally`. Preserve special options such as timezone, page/context route level,
timeout, and per-use metrics. Playwright class monkeypatching stays function-scoped;
if one test opens several helpers, bound the patch with
`monkeypatch.context()` and close the browser context before the patch is restored.

When moving ownership, preserve class identity and monkeypatch direction. Example:
`support_browser_protocol.META` and `View` must be used by the same simulator;
patching old test modules must not become a compatibility mechanism.
Do not merge different PDF bytes or template constants just because
their variable names are the same. Prove that node IDs, parameters, assertions and
teardown fixtures stay the same through the full Windows suite and CI inventory.

