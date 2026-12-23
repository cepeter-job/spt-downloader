<a id="rencana-implementasi-pemilihan-spt-dan-workbook-per-masa"></a>
# Implementation plan for SPT selection and per-masa workbooks

> **For developer agents:** use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to execute tasks in order. The checklist records status; it does not replace test evidence.

**Full design goal:** implement the ten requested downloader revisions, covering scope-compliant exports, selection/overwrite with explicit consent, safe PDFs, and verifiable Windows behavior.

**Architecture:** extend the existing exporter, browser capture, and desktop worker. Pure layout helpers are shared by export and verifier. Interactive requests are bound to the job; preserve origin/provenance checks and cancellation. Browser/Excel libraries are not imported into the GUI process.

**Toolchain:** the initial design baseline `main e99464a` used production 3.11.17/GIL and candidate 3.14.8; the historical two-profile evidence below is retained. At verified head `3cc500e49764b4daa4ad11fcfbcdf8891ee62377`, GUI/worker production is CPython 3.14.8 x64/GIL. Actual pins follow `PYTHON_PROFILES` and hashed locks; no new production dependencies for Tasks 3–4.

**Spec:** [SPT selection and workbook design](../specs/2026-10-12-period-selection-layout-design.md).

**Latest publication boundary:** PR #6 covers Tasks 1–2. Tasks 3–4 and the PDF follow-up are verified at product head `89a3830d65bae04660f90d75992f06c78003088f` in draft PR #8; the PR is not yet merged. After publication of the initial five documents, Task 5 was reopened for uncovered PDF document base/context findings. The user authorized PDF regression/fixes in PR #8; RED with 5 failures was fixed to GREEN 608 tests. The acceptance report was corrected against the new evidence. There is no merge or pilot publication permission; live portal acceptance is not yet proved. See the [acceptance and artifact matrix](../reports/2026-10-13-feature-acceptance.md).

<a id="batas-umum"></a>
## General constraints

- Preserve NPWP/IDs, source values, and duplicate rows exactly; use synthetic tests only.
- Folders: `SPT Masa 21`, `SPT Masa Unifikasi`, `SPT Masa PPN`; one workbook per source masa, with separate Normal/Amendment sheets.
- Badan forms each have their own sheet. PDF implementation only allows financial/audit reports that are already available and inspected as a read action; their bytes, hash, scope, and publication declaration are verified.
- The three Task 4 texts are implemented and source/frozen-attested: `jalankan proses sedot di background`; `Hasil Sedot berada di folder Downloads Windows`; `Coretax SPT downloader : kalau bisa ribet, kenapa dibikin gampang`. The Downloads text replaces the old hint; the real header is checked separately from the OS caption.
- Do not loosen authentication, guess remote actions, commit private data, perform automatic overwrite, or run the browser on the UI thread.
- The plan's initial requirement asked for separate approval before commit/push. Follow the publication scope the user actually authorized in the related session.

<a id="fokus-review"></a>
## Review focus

- Two masa or tax types that sanitize to the same Windows path must be rejected before writing.
- Long form/Amendment captions still produce unique Excel names and correct resume links. The complete section path distinguishes forms with the same final name.
- Analysis figures must be compared with the source before rounding can remove evidence of differing digits.
- Invalid, duplicate, stale, or cross-job selection replies must not retrieve unselected records.
- A destination that is locked, replaced, or symlink-redirected during consent/publication must preserve the old result and recovery data.
- HTML, foreign-origin redirects, expired sessions, and cancelled PDF downloads must not be presented as valid PDFs or COMPLETE.

<a id="tugas-1-layout-workbook-dan-form-untuk-analisis"></a>
### Task 1: Workbook and form layout for analysis

**Files:** `coretax_exporter.py`, `coretax.py`, `tests/test_split_output.py`, `tests/test_exporter.py`, and `tests/test_period_layout.py`.

**Interfaces:** `workbook_groups(run) -> dict[str, list[dict]]` determines relative XLSX paths. `record_sheet_titles(ordinal, record) -> list[str]` determines sheets per form; `detail_sheet_title(ordinal, record)` returns the first target. Keep `export_split_workbooks(run, folder) -> dict[str, Path]`. The verifier uses the same helpers and still re-reads the generated files.

- [x] Create and run RED tests for January/February/PPN files, amendments within the same masa, Induk/L1-D sheets, Windows collisions, text/duplicates, tables, and links.
- [x] Implement helpers and update the exporter, verification, and nested staging scope. Field/table data is not merged into cells; optional numeric columns require supported format and precision.
- [x] Run exporter/output tests; scope and rollback contracts are preserved. Follow-up review findings must be closed with regression tests before merge.

<a id="tugas-2-capture-sesuai-pilihan-dan-dialog-overwrite"></a>
### Task 2: Selection-driven capture and overwrite dialog

**Files:** modules `spt_desktop/interaction.py`, `app.py`, `controller.py`, `worker.py`, `output.py`, `output_windows.py`, `runtime.py`; plus selection, GUI, lifecycle, output, and worker tests.

**Interfaces:** events `selection_required` and `overwrite_required` carry `job_id`/`request_id`; list data and replies live in the job's private JSON. The GUI uses `read_request(event)` and `respond(kind, request_id, payload)`. `publish_workbooks(..., overwrite=False, expected_outputs=...)` binds consent to inspected folders/files; the default still refuses replacement.

- [x] Create/run RED tests for selection-driven details, empty selection, wrong/duplicate IDs, cross-job replies, Stop while waiting, overwrite refusal/consent, and files outside the selection staying intact.
- [x] Implement bounded request/reply and Tk dialogs on the main thread; fetch details only for confirmed IDs and record scope. Show replacement folders/files, re-check destination and old workbooks, and keep a recovery copy when publication fails.
- [x] Complete lifecycle, worker, selection, and output suites, including workbook verification regression under Python `-O`, plus source/frozen self-tests at the implementation commit; record the exact run and artifacts.

**RED evidence on the Windows runner:**

| Run | PR head | Reproduced failure |
| --- | --- | --- |
| [38229426598](https://github.com/cepeter-job/spt-downloader/actions/runs/38229426598) | `9b49bb1f1d45ba3eda8f381d0aeaabb70cd5b1a7` | Selection/replacement dialog not yet available. |
| [38234647737](https://github.com/cepeter-job/spt-downloader/actions/runs/38234647737) | `4079ace06d3efbfc916f30a17df00bc9f36d1df4` | Additional selection, lifecycle, and overwrite regressions before integration. |
| [38236203384](https://github.com/cepeter-job/spt-downloader/actions/runs/38236203384) | `28d2b0db9fc3f593f12287a3b424684efa806552` | Four output-mutation failures during publication. |
| [38238540703](https://github.com/cepeter-job/spt-downloader/actions/runs/38238540703) | `3c8f57da41e7d70e9dc150a32040486130c0be05` | 26 early Windows publication failures due to directory sharing mode. |

**Task 2 GREEN evidence:** [38239213602](https://github.com/cepeter-job/spt-downloader/actions/runs/38239213602). CI tested merge commit `6b188802eb1a859dba654c1601a487110ba3a8e7`, with tree `091ebdad6d2626483a8d9bc1a9ab9605610074c6` identical to PR head `92e4af8e275c6ba4228374f4fadc48b1e22628a6`.

| Profile | Windows suite | Portable suite |
| --- | --- | --- |
| Production — CPython 3.11.17 | 492 passed (112,23 seconds) | 339 passed; 153 deselected |
| Candidate — CPython 3.14.8 | 491 passed, 1 skipped (107,35 seconds) | 339 passed; 153 deselected |

One shared native tar cache test is skipped on the candidate and run on production. New worker preparation, runtime reuse, source/frozen self-tests, packaging, and exact-ID artifact readback passed on both profiles.

| Profile | Artifact ID | Artifact name |
| --- | --- | --- |
| Production — CPython 3.11.17 | [11742506238](https://github.com/cepeter-job/spt-downloader/actions/runs/38239213602/artifacts/11742506238) | `SPTDownloader-Windows-x64-6b188802eb1a859dba654c1601a487110ba3a8e7-python3.11.17` |
| Candidate — CPython 3.14.8 | [11741819154](https://github.com/cepeter-job/spt-downloader/actions/runs/38239213602/artifacts/11741819154) | `SPTDownloader-Windows-x64-6b188802eb1a859dba654c1601a487110ba3a8e7-python3.14.8` |

Both artifacts were also re-downloaded and independently checked: GitHub ZIP digest, all payload checksums, exactly five distribution files, and matching frozen, resource, and README checks. [Audit report 11742525416](https://github.com/cepeter-job/spt-downloader/actions/runs/38239213602/artifacts/11742525416) was read back: 45 dependencies, 0 vulnerabilities, 0 skipped. The run above applies to the stated implementation commits. Documentation closing-commit status and latest head are recorded in the [PR #6 checks](https://github.com/cepeter-job/spt-downloader/pull/6/checks).

The desktop does not select all SPT automatically. Closing selection or pressing Stop cancels the job; stale/duplicate/cross-job replies do not validate a selection. The overwrite dialog shows the previous export folder and conflicting files; consent replaces those Excel files, while other-masa workbooks stay intact. The new `resume.xlsx` indexes the current selection. The CLI keeps an argument/checkpoint flow separate from the desktop dialog.

<a id="tugas-3-capture-pdf-laporan-keuangan-yang-sudah-tersedia"></a>
### Task 3: Capture of already-available financial report PDFs

**Files:** planned `coretax_attachments.py`, `coretax_browser.py`, exporter link rendering, worker manifest, `WORKER_FILES` allowlist, and `tests/test_financial_attachments.py`.

**Interfaces:** `download_financial_attachments(page, record, folder, check_cancel=None) -> list[dict]` stores validated PDFs and label/relative path/status/byte/hash metadata. Integration happens before the inspected Badan detail page is closed. The publisher includes only declared, validated PDFs alongside the XLSX.

- [x] Create/run synthetic browser/HTTP tests for observed hrefs, unavailable controls, foreign origin/redirect/HTML, size limits, cancellation, and output paths.
- [x] Implement GET downloads from existing links; do not guess URLs or click document generation/submission. Keep PARTIAL for unsupported controls or failures.
- [x] Verify PDF bytes/hash and relative links; update resource allowlist and build tests. Exact GREEN `a6d76eb7fca24be80c438efd2b1e456bceacf9b5`, run `38338852350`, 563 Windows tests; the latest suite again runs all PDF contracts. Full evidence is in the acceptance report.

PDF base/context follow-up: test-only `925d29c184e5690e3dc50db940906443ffc9d244`, run `38359524325`, reproduced five failures before the fix. The one-module fix was reviewed and published at `89a3830d65bae04660f90d75992f06c78003088f`; run `38360875900` passed 608 Windows tests and 367 portable/241 deselected. Capture uses native browser hrefs while preserving raw guards, selected-record checks before GET, and location binding on JS pre-fetch.

<a id="tugas-4-pengenalan-autentikasi-dan-teks-ui"></a>
### Task 4: Authentication recognition and UI text

**Files:** `spt_desktop/auth.py`, `app.py`, `spt_gui.py`, `build_desktop.py`; plus authentication/branding/GUI tests.

**Interfaces:** preserve `_login_fields`, control bindings, exact origin, and credential ownership. Sanitized reason diagnostics and condition waits are added only when supported by evidence; no credential data in diagnostics.

- [x] Create/run RED fixtures for async form readiness and known captions/fields, while still rejecting challenges, extra fields, and unsafe actions.
- [x] Implement the narrow recognition fix and approved text; update source/frozen self-test assertions. Four additional real-header/hint/mutation contracts proved RED at `02a0d5e016900010e11efb7bf14d79f4eacba91d`, run `38352112259`.
- [x] Run authentication/binding/cancellation and GUI suites. Head `3cc500e49764b4daa4ad11fcfbcdf8891ee62377`, run `38353364106`, passed 600 Windows tests/367 portable; source/frozen and artifact `11791354479` verified. Live portal recognition remains unverified until actually inspected.

<a id="tugas-5-penerimaan-fitur-lengkap-review-dan-artifact"></a>
### Task 5: Full feature acceptance, review, and artifacts

**Files:** output contracts `AGENTS.md`, `README.md`, test expectations, artifacts outside the repo, and the acceptance report.

- [x] Map all ten requirements to inventory nodes of the executed suite; documentation updated as a local draft per the approved contract.
- [x] Run all pytest on the GitHub runner with basetemp outside the repo; the contract writes/reopens synthetic XLSX and checks links/file counts. No local pytest/product import/Tk/browser/build/EXE for this verification.
- [x] Initial review of 12 production modules was done, but missed P2 base/context notes. Those findings were reproduced with eight regressions, fixed after RED, and the fix was reviewed `deleg_f9e2a38f` before GREEN. The differing dot-segment suspicion remains NotBug. Server ACL/PDF content authenticity is not guaranteed by the downloader.
- [x] Build the Windows executable on the runner, run source/frozen self-tests, verify artifact ID `11794902211`, five files/four manifest checksums/17 explicit resources, then report live acceptance limits in the acceptance report. Latest head/merge tree are the same: `6f4e913372904b9142d40e84bf017df0063c79fa`.
- [x] Independent documentation review PASS (`deleg_8c9b98c1`), diff presented, and the user approved commit/push of only the five Task 5 documents. Do not merge/auto-merge. This permission does not cover JSON-first pilot publication; pilot implementation as a DOM alternative still follows the sequence after Task 5 closes.

