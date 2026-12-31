# Unified scope coverage manifest design

Date: 2026-12-31
Operation: desktop workspace evidence and **Buat KKP Konsolidasi**
Scope: SPT, MPN and Faktur coverage for one taxpayer-year

## Intent

Replace split coverage behavior with one private per-taxpayer/year coverage
index. The index records bounded job identity, state, relative artifact paths,
counts and SHA-256 digests for SPT, MPN and Faktur. Source workbooks, audit
CSV files, resume data and embedded workbook proofs remain authoritative. The
JSON manifest is an index, never an editable completion authority.

The operator selected approach **A: one unified manifest with source
revalidation**. The operator also decided that verified Faktur coverage is a
hard gate for **Buat KKP Konsolidasi**.

Faktur rows are not added to the KKP workbook. Faktur is an eligibility gate;
its audit/workbook digests are bound into the consolidation evidence digest.
KKP projection still consumes SPT, resume and MPN data only.

## Release compatibility decision

This is a preproduction build. There is no released-user data migration
obligation. Therefore:

- The new file is `scope-coverage-<NPWP>-<YEAR>.json`, schema version `2`.
- The old `spt-coverage-<NPWP>-<YEAR>.json` is not read, migrated, deleted or
  reinterpreted as MPN/Faktur proof.
- No background reconciliation or offline backfill worker is added.
- Existing MPN/Faktur/SPT output folders from older builds do not satisfy the
  new gate by themselves. A current-build SPT inventory run, MPN run and Faktur
  run write the v2 sections.
- The strict Faktur offline verifier is still required because the worker and
  reader must verify published Faktur bytes rather than trusting a job flag or
  folder name.

PR #3 was merged first as merge commit
`b2019daa4f53a6b535ed667922403fb015ec5f11`. This design is implemented on a
focused follow-up PR from current `main`.

## Current evidence boundaries

- SPT inventory writes `spt-coverage-<NPWP>-<YEAR>.json` with schema version 1
  on the merged PR #3 code. It contains required latest returns selected from
  the complete **SPT Dilaporkan** inventory.
- MPN completion is proven by the embedded `spt-downloader-mpn` workbook proof
  in `MPN_<YEAR>.xlsx` and optional scoped task monitors. MPN does not write a
  coverage JSON file.
- Faktur writes `Audit_Faktur.csv` and `Faktur Gabungan.xlsx` under
  `Detail Faktur/`. Faktur checkpoints are private resume evidence only;
  published audits and workbooks currently make the UI badge `unverified`.
- KKP consolidation currently verifies SPT coverage, SPT workbooks, resume
  index rows and MPN proof. It does not verify Faktur.
- The workspace reader is read-only with respect to taxpayer output files.

## Unified manifest

New private file:

```text
<workspace>/scope-coverage-<NPWP>-<YEAR>.json
```

The workspace is `%LOCALAPPDATA%\SPTDownloader` in the installed Windows
application. The manifest is never written to the taxpayer Downloads folder or
Git.

Top-level schema:

```json
{
  "version": 2,
  "scope": ["0000000000000001", "2025", "period"],
  "tools": {
    "spt": {},
    "mpn": {},
    "faktur": {}
  }
}
```

Rules:

- Top-level keys are exactly `version`, `scope`, `tools`; `version` is integer
  `2`; scope is `[NPWP, YEAR, "period"]`.
- `tools` may contain only `spt`, `mpn`, `faktur`. A missing tool key means no
  current-build coverage for that tool.
- The manifest is bounded to 1 MiB and parsed with strict duplicate-key
  rejection.
- Writes are atomic. Read-modify-write updates take a scope-specific private
  lock and preserve the other tool sections.
- Every artifact path is a POSIX-style relative path inside the selected
  taxpayer-year folder. Absolute paths, drive paths, backslashes and `..`
  traversal are rejected.
- Digests are lowercase SHA-256 hexadecimal strings; byte counts are positive
  integers.
- A manifest section alone never enables a result. The reader reopens and
  revalidates every named source artifact and compares current bytes with the
  stored digest.
- A malformed manifest, wrong scope, unknown field, duplicate key, digest
  mismatch or source validation failure fails closed for the affected gate.

### SPT section

```json
{
  "job_id": "32-hex-job-id",
  "state": "complete",
  "inventory_complete": true,
  "required": [
    {"record_id": "...", "meta": {}}
  ]
}
```

- `state` is `complete` or `partial`.
- `required` keeps the existing bounded latest-return identity records. This is
  inventory coverage metadata, not invoice or payment row data.
- A complete inventory has non-empty `required`; an incomplete inventory keeps
  `inventory_complete: false`, `state: "partial"` and `required: []`.
- The existing SPT record validation and 256-record bound remain unchanged.

### MPN section

```json
{
  "job_id": "32-hex-job-id",
  "state": "complete",
  "workbook": {
    "path": "MPN_2025.xlsx",
    "sha256": "...",
    "bytes": 12345
  },
  "proof_status": "COMPLETE",
  "row_count": 10
}
```

- `proof_status` is the embedded MPN proof status.
- `state` is `complete` only for a scoped `COMPLETE` proof; `PARTIAL` maps to
  `partial`.
- The reader still calls `read_mpn_proof` / `checked_mpn_rows`; the manifest
  does not replace MPN proof validation.

### Faktur section

```json
{
  "job_id": "32-hex-job-id",
  "state": "complete",
  "audit": {
    "path": "Detail Faktur/Audit_Faktur.csv",
    "sha256": "...",
    "bytes": 1234
  },
  "workbook": {
    "path": "Detail Faktur/Faktur Gabungan.xlsx",
    "sha256": "...",
    "bytes": 56789
  },
  "audit_complete": true,
  "month_role_rows": 24,
  "complete_rows": 20,
  "empty_rows": 4,
  "partial_rows": 0
}
```

- A partial audit may have `"workbook": null` and `state: "partial"`.
- A complete Faktur section requires all 24 month/role audit rows to be
  `LENGKAP` or `KOSONG`, a valid workbook, and matching digests.
- The manifest stores no invoice numbers, buyer/seller values or invoice rows.

## Faktur offline receipt

Add a strict published-output verifier in
`spt_desktop/faktur_receipt.py`, with no browser or network access.

Audit checks:

- Open `Detail Faktur/Audit_Faktur.csv` as UTF-8 BOM CSV.
- Require the exact eight-column header.
- Require exactly 24 data rows: 12 months × two roles.
- Require exact NPWP and year, month `01`–`12`, roles `Penjual` and `Pembeli`,
  unique month/role pairs and no extra rows.
- Accept only the existing status vocabulary: `LENGKAP`, `KOSONG`, `PARTIAL`,
  `BELUM DIPROSES`.
- For `LENGKAP`, validate the two exact CSV filenames for that year/month/role.
- For `KOSONG`, require both filename fields empty.
- Bound the free-text keterangan field.
- Complete means every row is `LENGKAP` or `KOSONG`.

Workbook checks for a complete audit:

- Require `Detail Faktur/Faktur Gabungan.xlsx`.
- Run the existing package safety check and open it read-only.
- Require sheet order `Faktur Pembelian`, `Faktur Penjualan`.
- Require the title row and the first six fixed source headers in row 2.
- Require unique headers. If dynamic invoice/detail columns exist, require
  `TAX_INVOICE_NUMBER` and `NO_FAKTUR`; an all-empty audit may have only the
  six fixed source columns and zero data rows.
- Validate that source scope and CSV filename columns in every data row are
  bounded and consistent with the year/month/role and filename pattern.
- Reject malformed cells, invalid ZIP/Excel structure and unexpected source
  paths.

The verifier proves audit completeness and workbook consistency for the
published bytes. It does not prove portal authenticity independently and does
not use private Faktur checkpoints as published-output proof. The manifest
digest binds the verified bytes so later replacement or corruption is detected.

## Writers

### SPT

`remember_consolidation_inventory` keeps its worker call site and inventory
rules, but writes the v2 SPT section through the scope coverage store instead
of the v1 file.

### MPN

After `publish_workbooks` succeeds, `_publish_export` verifies
`MPN_<YEAR>.xlsx`, reads its embedded proof and writes the MPN section with
workbook digest, proof status and row count.

### Faktur

After `publish_faktur` succeeds, `run_faktur` calls the Faktur receipt
verifier on the published folder and writes the Faktur section. A worker's own
`complete` flag is not enough; the verifier must agree before writing
`state: "complete"`.

Coverage index write failures are sanitized diagnostics. They do not delete or
roll back already published taxpayer outputs, but KKP remains blocked until a
later successful current-build job writes valid coverage.

## Reader and UI contract

`WorkspaceInventory` gains a bounded `blockers` tuple. The reader result gains
`blockers`; controller validation is updated for the new key and for Faktur
statuses `partial` and `complete`.

Status behavior:

- SPT badge remains receipt-based; annual inventory completeness remains a
  separate KKP coverage requirement.
- MPN badge remains based on embedded workbook proof.
- Faktur badge is:
  - `missing` when the folder is absent;
  - `unverified` when present but audit/workbook verification fails;
  - `partial` when the audit is structurally valid but not complete;
  - `complete` only when audit/workbook verification and the manifest digest
    match.
- Verified Faktur audit/workbook relative paths are added to the existing
  receipts list and controller path validation.

KKP readiness requires all of:

- SPT receipt and valid SPT coverage;
- complete MPN proof and matching MPN manifest digest;
- complete Faktur receipt and matching Faktur manifest digest;
- existing resume-index and SPT workbook checks;
- existing SPT and MPN monitor fail-closed behavior.

`hold_consolidation_sources` validates the v2 manifest, checks the MPN and
Faktur sections against current bytes, and includes the canonical manifest
bytes plus Faktur audit/workbook digests in the returned consolidation proof
digest. The KKP worker re-runs this check before writing.

Blocker codes are fixed protocol values, not raw exception text:

- `spt_receipt_missing`
- `spt_coverage_missing`
- `spt_coverage_invalid`
- `spt_monitor_incomplete`
- `spt_required_return_changed`
- `resume_index_mismatch`
- `mpn_missing`
- `mpn_coverage_missing`
- `mpn_coverage_digest_mismatch`
- `mpn_proof_incomplete`
- `mpn_monitor_incomplete`
- `faktur_missing`
- `faktur_coverage_missing`
- `faktur_coverage_digest_mismatch`
- `faktur_audit_incomplete`
- `faktur_workbook_invalid`
- `consolidation_evidence_changed`
- `consolidation_unavailable`

Qt shows the existing red disabled KKP state and sets a tooltip from fixed
catalog copy for the returned blocker code. Unknown codes map to a generic
blocked message. The KKP description and hint are updated to mention verified
Faktur coverage.

## Test and CI plan

Write the new tests first and obtain a hosted Windows red run before
implementation. Local checks are limited to static/AST/Ruff-style inspection;
they are not pytest or product-execution evidence.

Synthetic test coverage:

- Scope coverage schema, scope, strict keys, duplicate keys, byte bound, locked
  section update, preservation of other tools and atomic replacement.
- Faktur receipt complete/empty/partial matrices, missing or duplicate
  month/role, wrong scope, bad header/status/filename, missing workbook, wrong
  sheet/header, tampered bytes and path traversal.
- Workspace inventory: all three valid sections enable consolidation; missing,
  partial or digest-mismatched Faktur blocks; MPN manifest mismatch blocks
  despite a valid embedded proof; old v1 coverage cannot satisfy the v2 gate;
  blocker codes and receipts are returned.
- Worker wiring: SPT/MPN/Faktur writers update only their section and preserve
  the others; partial Faktur never writes complete; verification failure fails
  closed.
- Controller schema accepts Faktur `partial`/`complete`, validates blockers and
  keeps the reader packet bounded.
- Qt: KKP remains disabled until Faktur is complete, blocker tooltip uses
  catalog copy, and Faktur complete/partial badges render correctly.
- Runtime resource lists include every new worker-imported module.

Required hosted evidence for the follow-up PR:

1. Red Windows run for the new tests before implementation.
2. Green exact-head Windows shard/inventory/coverage run.
3. CodeQL.
4. Full Windows package build, artifact ID and digest.
5. Artifact ZIP/EXE digest readback and `ci_artifact verify`.
6. Frozen Qt self-test and EXE bootstrap evidence.
7. Exact-head review and all review threads resolved.

Manual acceptance uses the authorized taxpayer/year scope only. After the new
build, run **Download SPT**, **Download MPN** and **Unduh detail faktur** to
terminal `COMPLETE`, then confirm the private manifest and KKP state.
