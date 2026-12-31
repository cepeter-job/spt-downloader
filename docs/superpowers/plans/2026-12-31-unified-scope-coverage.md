# Unified Scope Coverage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add one private v2 scope-coverage manifest for SPT/MPN/Faktur and make verified Faktur coverage a hard KKP Konsolidasi gate.

**Architecture:** A new stdlib-only `scope_coverage.py` owns the locked JSON index. A new `faktur_receipt.py` verifies published Faktur audit/workbook bytes. Existing workers upsert only their tool section; the workspace reader and KKP gate reopen source files and compare digests. Qt renders the resulting bounded blocker codes.

**Tech Stack:** Python 3.14, openpyxl, existing Windows worker/controller/Qt architecture, pytest on GitHub-hosted Windows runners.

**Spec:** `docs/superpowers/specs/2026-12-31-unified-scope-coverage-design.md`

## Global Constraints

- Branch: `feat/unified-scope-coverage` from merged `main` `b2019daa4f53a6b535ed667922403fb015ec5f11`.
- Repository: `cepeter/spt-downloader-pyside6`; use a merge commit only when the operator explicitly says merge.
- No real taxpayer values, captures, credentials, private paths or generated manifests may be committed.
- Committed tests use synthetic NPWP `0000000000000001`, year `2025`, and synthetic folders only.
- GitHub-hosted Windows runners are the only pytest, product-import, frozen self-test, build and EXE execution evidence. Local work is limited to edits, static inspection, `git diff --check`, and optional pinned Ruff/AST checks; never claim local tests passed.
- Keep source custody, publication, projection and PDF completion separate. The manifest is an index, not a source of truth.
- Preserve strict JSON duplicate-key rejection, bounded reads, locked source files, path safety and fail-closed behavior.
- User-visible copy belongs only in `resources/ui/id-ID.xml`; do not edit the ignored generated Python catalog.
- Keep `spt_desktop.runtime.WORKER_FILES` and `spt_desktop.diagnostics._RUNTIME_RESOURCE_NAMES` identical for every new worker-imported module.
- Do not add browser, network, portal or live-taxpayer behavior to the coverage/receipt modules.

## Review Focus

1. A hand-edited, stale or digest-mismatched manifest must never enable KKP; cover this with mutation tests.
2. An all-empty Faktur audit is valid and its workbook may contain only the six fixed headers and zero data rows; do not incorrectly require invoice columns or rows there.
3. A partial or unreadable Faktur workbook must block KKP without deleting or rolling back published Faktur outputs.
4. Old `spt-coverage-v1` JSON must not satisfy v2 SPT, MPN or Faktur coverage; preproduction has no migration.
5. Scope, storage-root and relative-path contradictions must fail closed before the KKP worker writes a workbook.

## File Structure

Create:

- `spt_desktop/scope_coverage.py`: v2 manifest path, strict schema, locked read/update, atomic write.
- `spt_desktop/faktur_receipt.py`: offline Faktur audit/workbook verification and digest receipt.
- `tests/test_scope_coverage.py`: manifest schema/locking/validation tests.
- `tests/test_faktur_receipt.py`: Faktur offline receipt tests.

Modify:

- `spt_desktop/workspace_inventory.py`: v2 SPT writer, MPN/Faktur writers, Faktur status, blockers, reader output.
- `spt_desktop/sedotan_kkp.py`: manifest-backed MPN/Faktur checks and coded gate errors.
- `spt_desktop/worker.py`: MPN/Faktur manifest publication hooks.
- `spt_desktop/controller.py`: result schema, Faktur statuses, blockers and Faktur receipt paths.
- `spt_desktop/qt_workspace.py`: Faktur-aware KKP readiness and blocker tooltip.
- `resources/ui/id-ID.xml`: blocker and updated KKP copy.
- `spt_desktop/runtime.py`, `spt_desktop/diagnostics.py`: new worker resources.
- `docs/contracts/desktop.md`, `docs/contracts/faktur.md`, `docs/peta-kode.md`: behavior contract.
- `tests/test_workspace_inventory.py`, `tests/test_qt_desktop.py`, `tests/test_mpn_job_flow.py`, `tests/test_faktur_worker.py`: updated regressions.

---

### Task 1: Red contract tests and hosted red run

**Files:**

- Create: `tests/test_scope_coverage.py`
- Create: `tests/test_faktur_receipt.py`

**Interfaces:**

- Planned store: `spt_desktop.scope_coverage`
- Planned receipt: `spt_desktop.faktur_receipt`

- [ ] **Step 1: Write manifest store contract tests**

Create `tests/test_scope_coverage.py` with these exact test names and assertions:

```python
NPWP = '0000000000000001'
YEAR = 2025

def mpn_section():
    return {
        'job_id': 'a' * 32,
        'state': 'complete',
        'workbook': {'path': 'MPN_2025.xlsx', 'sha256': 'a' * 64, 'bytes': 123},
        'proof_status': 'COMPLETE',
        'row_count': 3,
    }

def test_update_creates_v2_manifest_and_preserves_other_sections(tmp_path):
    ...

def test_read_missing_manifest_returns_none(tmp_path):
    ...

def test_update_rejects_wrong_scope(tmp_path):
    ...

def test_update_rejects_unknown_top_level_or_tool_key(tmp_path):
    ...

def test_duplicate_manifest_key_is_rejected(tmp_path):
    ...

def test_malformed_existing_manifest_blocks_update(tmp_path):
    ...

def test_manifest_rejects_invalid_digest_path_and_job_id(tmp_path):
    ...

def test_manifest_enforces_byte_budget(tmp_path, monkeypatch):
    ...
```

Assertions:

- Saved file name is `scope-coverage-0000000000000001-2025.json`.
- Top-level value is exactly `{'version': 2, 'scope': [NPWP, '2025', 'period'], 'tools': ...}` after serialization.
- Updating `mpn` then `faktur` preserves both sections.
- Wrong scope, unknown key, duplicate JSON key, bad digest, absolute path, `..` path and invalid job ID raise `scope_coverage.ScopeCoverageError` or `ValueError`.
- A malformed existing manifest is not overwritten.

- [ ] **Step 2: Write Faktur receipt contract tests**

Create `tests/test_faktur_receipt.py` with helpers:

```python
HEADER = ('NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
          'Faktur', 'Detil Objek Faktur', 'Keterangan')

def write_audit(path, *, status='KOSONG', tamper=None):
    ...

def write_empty_workbook(path):
    ...
```

Use `faktur_excel._SHEET_ORDER` and `_SOURCE_COLUMNS` where practical, but do not depend on private row hashes.

Exact test names:

```python
def test_all_empty_audit_and_six_column_workbook_is_complete(tmp_path):
    ...

def test_complete_audit_with_matching_workbook_rows_returns_digests(tmp_path):
    ...

def test_partial_audit_returns_partial_receipt_without_workbook(tmp_path):
    ...

def test_audit_requires_exact_24_unique_month_role_rows(tmp_path):
    ...

def test_audit_rejects_wrong_scope_status_or_filename(tmp_path):
    ...

def test_complete_audit_requires_valid_workbook(tmp_path):
    ...

def test_workbook_rejects_wrong_sheet_order_header_or_scope_filename(tmp_path):
    ...

def test_receipt_digests_match_exact_published_bytes(tmp_path):
    ...
```

Assertions:

- Complete empty matrix returns `audit_complete is True`, `month_role_rows == 24`, `empty_rows == 24`, `complete_rows == 0`, `partial_rows == 0`, and a 64-character audit digest.
- Partial matrix returns `audit_complete is False`, `partial_rows == 1`, and `workbook_sha256 is None` when no workbook exists.
- Missing/duplicate month-role, wrong NPWP/year, bad status, bad filename, missing workbook, wrong sheet order, wrong fixed header, and inconsistent row scope/filename raise `ValueError`.
- Returned digests equal `hashlib.sha256(path.read_bytes()).hexdigest()`.

- [ ] **Step 3: Static check and commit red tests**

Run only static checks available locally:

```powershell
git diff --check
```

Commit:

```text
test: define unified scope coverage contracts
```

- [ ] **Step 4: Push and obtain hosted red evidence**

```powershell
$env:HTTPS_PROXY='socks5://127.0.0.1:1080'
$env:HTTP_PROXY='socks5://127.0.0.1:1080'
git push -u origin feat/unified-scope-coverage
gh pr create --draft -R cepeter/spt-downloader-pyside6 `
  --title "Unified SPT/MPN/Faktur scope coverage" `
  --body "Draft red contract tests for unified scope coverage. Synthetic data only."
```

Wait for the Windows run and record its run ID/URL in the PR body. Expected red: collection/import failure for `spt_desktop.scope_coverage` or `spt_desktop.faktur_receipt`, or assertion failures against missing behavior. A local pytest run is not evidence.

---

### Task 2: Implement the scope coverage store

**Files:**

- Create: `spt_desktop/scope_coverage.py`
- Test: `tests/test_scope_coverage.py`

**Interfaces:**

```python
COVERAGE_VERSION: int
COVERAGE_MAX_BYTES: int
TOOL_NAMES: tuple[str, str, str]

class ScopeCoverageError(ValueError): ...

def coverage_path(workspace: Path | str, npwp: str, year: int | str) -> Path: ...
def read_scope_coverage(workspace: Path | str, npwp: str, year: int | str) -> dict | None: ...
def read_scope_coverage_locked(stack: ExitStack, workspace: Path | str,
                               npwp: str, year: int | str) -> tuple[dict, bytes]: ...
def update_tool_section(workspace: Path | str, npwp: str, year: int | str,
                        tool: str, section: dict) -> dict: ...
```

- [ ] **Step 1: Implement path and strict parser**

Use `coretax_exporter.validate_scope` for NPWP/year. File name is exactly:

```python
f'scope-coverage-{npwp}-{year}.json'
```

Parse with `json.loads(raw, object_pairs_hook=...)` and `spt_desktop.json_policy.strict_object_pairs`. Reject raw payloads over `COVERAGE_MAX_BYTES` (1 MiB).

- [ ] **Step 2: Implement schema validation**

Require top-level keys exactly `{'version', 'scope', 'tools'}`. Require `version == 2`, scope `[npwp, str(year), 'period']`, and `tools` a dict containing only `spt`, `mpn`, `faktur`.

Common section rules:

- `job_id`: string matching `[A-Za-z0-9_-]{1,64}`.
- `state`: `complete` or `partial`.
- Artifact objects contain exactly `path`, `sha256`, `bytes`.
- `path` is relative POSIX, no absolute/drive/backslash/`..`; allowed paths are the exact MPN filename and Faktur paths under `Detail Faktur/`.
- Digest regex `[0-9a-f]{64}`; bytes positive integer.

Tool-specific required keys:

- SPT: `job_id`, `state`, `inventory_complete`, `required`.
- MPN: `job_id`, `state`, `workbook`, `proof_status`, `row_count`.
- Faktur: `job_id`, `state`, `audit`, `workbook`, `audit_complete`, `month_role_rows`, `complete_rows`, `empty_rows`, `partial_rows`; `workbook` may be `None` only for partial state.

- [ ] **Step 3: Implement locked atomic update**

Follow the lock-file pattern in `spt_desktop/faktur_checkpoint.py`: private `.lock` sidecar, `profile_lifecycle._open_record` and `_lock`, retry only the existing Windows sharing pattern if needed. Read existing JSON if present; reject malformed existing JSON. Replace only the selected tool key, validate the complete packet, then write with `coretax_browser._atomic_checkpoint`.

`read_scope_coverage_locked` enters `output_windows.locked_file(coverage_path(...))`, reads the bounded payload, parses it, and returns `(packet, raw)`.

- [ ] **Step 4: Static review and commit**

Run `git diff --check`. Inspect that no taxpayer row fields are accepted by the schema. Commit:

```text
feat: add unified scope coverage store
```

---

### Task 3: Implement Faktur offline receipt verification

**Files:**

- Create: `spt_desktop/faktur_receipt.py`
- Test: `tests/test_faktur_receipt.py`

**Interfaces:**

```python
@dataclass(frozen=True)
class FakturReceipt:
    audit_sha256: str
    audit_bytes: int
    workbook_sha256: str | None
    workbook_bytes: int | None
    audit_complete: bool
    month_role_rows: int
    complete_rows: int
    empty_rows: int
    partial_rows: int

def verify_faktur_folder(faktur_folder: Path | str,
                         npwp: str, year: int | str) -> FakturReceipt: ...
```

- [ ] **Step 1: Verify audit CSV**

Resolve `Audit_Faktur.csv` under the supplied `faktur_folder`. Read with `utf-8-sig` and `csv.reader`; enforce a bounded file size and the exact eight-column header. Build the expected 24 keys from months `01`–`12` and roles `Penjual`, `Pembeli`. Reject duplicates, missing keys, extra rows, wrong NPWP/year, invalid month/role/status, invalid filename patterns, and overlong keterangan.

For `LENGKAP`, require both filename fields to match:

```python
f'{year}-{month}-{role}-Faktur.csv'
f'{year}-{month}-{role}-Detail.csv'
```

For `KOSONG`, require both filename fields empty. Count statuses into `complete_rows`, `empty_rows`, and `partial_rows`; `BELUM DIPROSES` counts as incomplete.

- [ ] **Step 2: Verify workbook**

For complete audits, require `Faktur Gabungan.xlsx`. Use `sedotan_kkp_package.check_package` on the locked stream, then `openpyxl.load_workbook(..., read_only=True, keep_links=False)`.

Require:

- sheet names exactly `['Faktur Pembelian', 'Faktur Penjualan']`;
- row 1 title and row 2 first six values equal `_SOURCE_COLUMNS`;
- unique header cells;
- if more than six headers exist, both `TAX_INVOICE_NUMBER` and `NO_FAKTUR` occur;
- each data row's year/month/role and non-empty source filename columns agree with the filename regex and row scope.

Hash audit and workbook bytes with `hashlib.file_digest` under `locked_file`. For incomplete audits, workbook absence is allowed; if a workbook exists, it may be structurally checked but must not make the receipt complete.

- [ ] **Step 3: Static review and commit**

Run `git diff --check`. Confirm the module imports no browser, network, worker or Qt module. Commit:

```text
feat: verify published faktur coverage
```

---

### Task 4: Write SPT, MPN and Faktur sections from workers

**Files:**

- Modify: `spt_desktop/workspace_inventory.py`
- Modify: `spt_desktop/worker.py`
- Test: `tests/test_workspace_inventory.py`
- Test: `tests/test_mpn_job_flow.py`
- Test: `tests/test_faktur_worker.py`

**Interfaces:**

```python
def remember_consolidation_inventory(workspace, run, job_id, check_cancel) -> None: ...
def remember_mpn_coverage(workspace, year_folder, npwp, year, job_id, check_cancel) -> None: ...
def remember_faktur_coverage(workspace, faktur_folder, npwp, year, job_id, check_cancel) -> None: ...
```

- [ ] **Step 1: Convert SPT writer to v2**

Replace the v1 packet write in `remember_consolidation_inventory` with an SPT section:

```python
section = {
    'job_id': job_id,
    'state': 'complete' if run.get('inventory_complete') is True and required else 'partial',
    'inventory_complete': run.get('inventory_complete') is True,
    'required': required,
}
scope_coverage.update_tool_section(workspace, npwp, year, 'spt', section)
```

Keep the existing `_latest_required_returns` and 1 MiB behavior. If the serialized SPT payload exceeds the manifest budget, use empty `required` and `state: partial`, matching the current fail-closed inventory behavior.

- [ ] **Step 2: Add MPN section writer**

Implement `remember_mpn_coverage`:

1. Resolve `year_folder / f'MPN_{year}.xlsx'`.
2. Use the existing `_mpn_proof` helper to read and validate the embedded proof.
3. Hash the workbook bytes.
4. Build the MPN section from proof `status` and `len(proof['rows'])`.
5. Call `update_tool_section(..., 'mpn', section)`.

In `worker._publish_export`, after `publish_workbooks` returns `final`, call this only when `isinstance(run.get('mpn'), dict)`. Catch `(OSError, ValueError)` and record a sanitized `operation.failed`/warning diagnostic; do not roll back the published workbook.

- [ ] **Step 3: Add Faktur section writer**

Implement `remember_faktur_coverage`:

1. Call `faktur_receipt.verify_faktur_folder(faktur_folder, npwp, year)`.
2. Build the Faktur section from the receipt.
3. Set `state` to `complete` only when `receipt.audit_complete` is true and `workbook_sha256` is present.
4. Call `update_tool_section(..., 'faktur', section)`.

In `worker.run_faktur`, after `publish_faktur` returns `final`, call:

```python
remember_faktur_coverage(root, final, npwp, year, job_id, check_cancel)
```

Catch `(OSError, ValueError)` around the coverage write, log a sanitized warning/error, and preserve the existing terminal status and published files.

- [ ] **Step 4: Add worker regression tests**

In `tests/test_mpn_job_flow.py::test_mpn_tool_collects_then_closes_browser`, after the existing workbook assertion, load:

```python
manifest = json.loads((tmp_path / 'root' / 'scope-coverage-0000000000000001-2025.json').read_text())
assert manifest['tools']['mpn']['proof_status'] == ('COMPLETE' if mpn_complete else 'PARTIAL')
```

In `tests/test_faktur_worker.py`, add `test_faktur_worker_writes_manifest_after_verified_publication`. Use a valid 24-row audit and the existing invoice CSV; assert the manifest Faktur digest equals the published audit/workbook digests. Keep the existing minimal-audit worker test and assert it still returns its existing terminal code while coverage writing is best-effort.

Update any direct `remember_consolidation_inventory` assertions in `tests/test_workspace_inventory.py` to read the v2 manifest.

- [ ] **Step 5: Static review and commit**

Run `git diff --check`. Commit:

```text
feat: record tool sections in scope coverage
```

---

### Task 5: Reader statuses, receipts and controller schema

**Files:**

- Modify: `spt_desktop/workspace_inventory.py`
- Modify: `spt_desktop/controller.py`
- Test: `tests/test_workspace_inventory.py`

**Interfaces:**

```python
@dataclass(frozen=True)
class WorkspaceInventory:
    ...
    blockers: tuple[str, ...] = ()
```

- [ ] **Step 1: Add Faktur source/manifest status**

Change `_inspect_year` to accept `workspace`. Add `_faktur_evidence(folder, workspace, npwp, year)`:

- Missing `Detail Faktur` folder: `('missing', (), None)`.
- `verify_faktur_folder` raises: `('unverified', (), None)`.
- Receipt incomplete: `('partial', audit_path, receipt)`.
- Receipt complete but no matching v2 Faktur section/digest: `('unverified', receipts, receipt)`.
- Receipt complete and manifest section matches audit/workbook digests: `('complete', receipts, receipt)`.

Append verified Faktur audit path for partial/complete and workbook path for complete to `WorkspaceInventory.receipts`.

- [ ] **Step 2: Return blockers from inspection**

Initialize blockers in `inspect_workspace`. Before calling the consolidation gate, add source blockers:

- SPT not `receipt`: `spt_receipt_missing`.
- MPN `missing`: `mpn_missing`; MPN `partial` or invalid proof: `mpn_proof_incomplete`.
- Faktur `missing`: `faktur_missing`; Faktur `partial`: `faktur_audit_incomplete`; Faktur `unverified`: `faktur_workbook_invalid` or `faktur_coverage_missing` after manifest comparison.

Change `_consolidation_proof` to return `(proof, blockers)`. Keep the actual gate call as the authority; reader blockers are bounded diagnostics, not a second security decision.

Print `blockers` in `read_workspace_inventory`.

- [ ] **Step 3: Update controller validation**

In `controller._validate_workspace_results`:

- Add `blockers` to the exact top-level key set.
- Allow Faktur statuses `missing`, `unverified`, `partial`, `complete`.
- Validate `blockers` is a list of at most 18 strings from the fixed code set in the spec.
- Require `blockers == []` when `consolidation` is a valid proof.
- Update `_validate_consolidation_proof` to require `faktur == 'complete'`.
- In `_validate_workspace_receipts`, separate exact Faktur paths from SPT paths. Allow only:

```text
Detail Faktur/Audit_Faktur.csv
Detail Faktur/Faktur Gabungan.xlsx
```

Require the audit path for Faktur `partial`/`complete`, and the workbook path only for `complete`.

- [ ] **Step 4: Update reader fixture expectations**

Update `test_owned_reader_accepts_results_only_from_its_pinned_storage` expected dict to include `'blockers': []`. Add direct controller tests for:

- Faktur `complete` accepted;
- Faktur `partial` accepted;
- Faktur `receipt` rejected;
- unknown blocker rejected;
- non-empty blockers with a consolidation proof rejected;
- Faktur receipt path mismatch rejected.

- [ ] **Step 5: Static review and commit**

Run `git diff --check`. Commit:

```text
feat: expose verified faktur workspace status
```

---

### Task 6: Enforce the unified KKP gate

**Files:**

- Modify: `spt_desktop/sedotan_kkp.py`
- Modify: `spt_desktop/workspace_inventory.py`
- Test: `tests/test_workspace_inventory.py`

**Interfaces:**

```python
class ConsolidationGateError(ValueError):
    def __init__(self, code: str, message: str): ...
```

`hold_consolidation_sources(...)` keeps its public context-manager signature and yielded tuple `(proof, sources, rows)`.

- [ ] **Step 1: Read the v2 manifest under lock**

Replace `read_consolidation_inventory`'s direct v1 read with `scope_coverage.read_scope_coverage_locked`. Validate the SPT section and its `required` records with the existing `_coverage_records` logic. Keep the `inventory_job` comparison against `completed_download_monitor(..., 'spt')`.

The old `spt-coverage-*.json` file is not read.

- [ ] **Step 2: Validate MPN and Faktur sections**

Inside `hold_consolidation_sources`:

1. Call `completed_download_monitor(..., 'mpn')` and retain its job ID.
2. Require the MPN manifest section to be `complete`; if the monitor returns a job ID, require the section job ID to match.
3. Hash/open `MPN_<YEAR>.xlsx`, compare its digest with the MPN section, then call `checked_mpn_rows`.
4. Require the Faktur manifest section to be `complete`.
5. Call `faktur_receipt.verify_faktur_folder(folder / FAKTUR_OUTPUT_FOLDER, npwp, year)`.
6. Compare receipt digests/counts with the Faktur section.

Raise `ConsolidationGateError` with the matching spec code for missing/invalid coverage, digest mismatch, incomplete proof/audit, invalid workbook, or monitor failure. Preserve existing `ValueError` messages where current tests match them by passing the same message to `ConsolidationGateError`.

- [ ] **Step 3: Bind Faktur and manifest bytes into proof**

Update the proof digest sequence:

- hash canonical raw manifest bytes instead of old SPT coverage raw bytes;
- keep resume and MPN file digest updates;
- add Faktur audit and workbook digest bytes from the verified receipt;
- keep all SPT workbook digest updates and final expected-proof comparison.

- [ ] **Step 4: Update consolidation fixtures and add gate tests**

In `test_workspace_inventory.py::test_consolidation_requires_fresh_full_inventory_and_its_latest_returns`:

- After MPN export, call `inventory.remember_mpn_coverage(...)`.
- Create a valid complete Faktur folder and call `inventory.remember_faktur_coverage(...)`.
- After the mutated MPN re-export, call `remember_mpn_coverage` again before expecting the old proof to differ.

Add focused tests:

```python
def test_consolidation_requires_faktur_manifest(tmp_path, ...): ...
def test_consolidation_rejects_faktur_digest_mismatch(tmp_path, ...): ...
def test_consolidation_rejects_mpn_manifest_digest_mismatch(tmp_path, ...): ...
def test_old_spt_v1_coverage_does_not_satisfy_v2_gate(tmp_path, ...): ...
def test_gate_returns_fixed_blocker_code_for_missing_faktur(...): ...
```

Assert the KKP proof remains `None` in `inspect_workspace` for each failure and that `blockers` contains the exact code. Assert direct `hold_consolidation_sources` raises the coded exception.

- [ ] **Step 5: Static review and commit**

Run `git diff --check`. Commit:

```text
feat: require unified coverage for kkp consolidation
```

---

### Task 7: Qt readiness, blocker tooltip and copy

**Files:**

- Modify: `spt_desktop/qt_workspace.py`
- Modify: `resources/ui/id-ID.xml`
- Test: `tests/test_qt_desktop.py`

- [ ] **Step 1: Require Faktur in consolidation readiness**

In `_render_results`, change readiness to require:

```python
statuses.get('spt') == 'receipt'
and statuses.get('mpn') == 'complete'
and statuses.get('faktur') == 'complete'
and bool(statuses.get('consolidation'))
```

Add `_consolidation_tooltip(statuses) -> str`. Use the first blocker code to look up:

```python
copy_text(f'workspace.consolidation.reason.{code}')
```

Fall back to `workspace.consolidation.blocked` for missing/unknown codes. Set the tooltip on both `tool_buttons['consolidation']` and `badges['consolidation']`. When ready, use `workspace.consolidation.ready`.

- [ ] **Step 2: Update XML copy**

Update existing strings:

- `workspace.tool.consolidation.description`: mention SPT terbaru, MPN lengkap, faktur terverifikasi.
- `workspace.tool.consolidation.hint`: name all three required downloads.

Add one `workspace.consolidation.reason.<code>` string for every blocker code in the spec. Keep each sentence Indonesian, direct and free of paths, NPWP values or exception text.

- [ ] **Step 3: Update Qt tests**

Update `test_consolidation_waits_for_scoped_evidence_and_pinned_overwrite_consent` result fixture to include:

```python
'faktur': 'complete', 'blockers': []
```

Add a Qt test that renders `faktur: 'partial'` with blocker `faktur_audit_incomplete`, asserts the KKP button stays disabled, and asserts its tooltip equals the XML copy for that code. Add a missing-Faktur case and an unknown-code fallback case.

- [ ] **Step 4: Static review and commit**

Run `git diff --check`. Do not edit `spt_desktop/_ui_copy_generated.py`. Commit:

```text
feat: show consolidation coverage blockers
```

---

### Task 8: Runtime registry, contracts and hosted green evidence

**Files:**

- Modify: `spt_desktop/runtime.py`
- Modify: `spt_desktop/diagnostics.py`
- Modify: `docs/contracts/desktop.md`
- Modify: `docs/contracts/faktur.md`
- Modify: `docs/peta-kode.md`

- [ ] **Step 1: Register new worker resources**

Add both paths to `WORKER_FILES` and `_RUNTIME_RESOURCE_NAMES`, in the same order:

```text
spt_desktop/scope_coverage.py
spt_desktop/faktur_receipt.py
```

- [ ] **Step 2: Update contracts**

Update `docs/contracts/desktop.md`:

- Replace the statement that existing Faktur folders remain unverified until a future receipt with the v2 manifest/receipt rule.
- State KKP requires SPT coverage, MPN proof/manifest, Faktur receipt/manifest, resume and SPT workbook checks.
- Document blocker codes as protocol data and tooltip-only presentation.
- State old v1 SPT coverage is not migrated in preproduction.

Update `docs/contracts/faktur.md`:

- Add the offline audit/workbook receipt and manifest digest binding.
- State checkpoints remain resume-only and are not published-output coverage proof.

Update `docs/peta-kode.md` KKP/coverage row to name `scope_coverage.py`, `faktur_receipt.py`, and the v2 manifest.

- [ ] **Step 3: Final static review**

Run:

```powershell
git diff --check
git status --short
```

Inspect the diff for accidental taxpayer data, generated catalog edits, unrelated files, or missing runtime entries.

Commit:

```text
docs: describe unified scope coverage gate
```

- [ ] **Step 4: Push and obtain green exact-head evidence**

Push all commits. Wait for the PR checks to finish. Required evidence:

- all Windows integration shards pass;
- Qt desktop behavior passes;
- portable tests and dependency audit pass;
- CodeQL passes;
- Windows package build succeeds;
- package artifact ID, ZIP digest and EXE SHA-256 are recorded;
- artifact readback/verification passes;
- frozen Qt self-test and EXE bootstrap pass.

If a hosted test fails, fix on the branch, push a new exact head, and rerun/re-record all required evidence for that head. Do not reuse a failed or older head as green evidence.

- [ ] **Step 5: Update PR and request review**

Update the PR body with:

- final head and base;
- red run ID and green run IDs;
- artifact ID/digests;
- Qt/bootstrap evidence;
- tests added;
- residual manual acceptance;
- privacy statement.

Request review from the existing reviewer. Do not merge until all review threads are resolved, exact-head checks are green, and the operator explicitly says to merge.

---

## Self-Review Notes

- Spec coverage: manifest schema, no legacy migration, Faktur receipt, worker writers, reader/controller, KKP gate, Qt blockers, runtime packaging, docs and hosted evidence each have a task.
- Type consistency: `remember_mpn_coverage` uses the year folder; `remember_faktur_coverage` uses the `Detail Faktur` folder; gate and reader use the same `FakturReceipt` fields and blocker codes.
- Security focus: digest mismatch, malformed manifest, old v1 file, all-empty Faktur matrix and partial Faktur are explicitly tested.
- Execution constraint: no local pytest or EXE claim; hosted Windows runs are the execution evidence.
