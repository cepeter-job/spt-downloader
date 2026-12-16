# Offline historical checkpoint migration

The developer-only script repairs oversized historical desktop aggregate
checkpoints generated before the catalogue receipt compaction. It never
contacts Coretax and never modifies the original return checkpoints,
inventory, selection, source packets, PDFs, published outputs or pin overlay.

## Usage

Stop the desktop and any worker or CLI accessing the target job. A separate
CLI using an isolated output root is not a target job. Use the project's
existing Python environment from the repository root.

```powershell
python scripts/migrate_legacy_checkpoint.py "$env:LOCALAPPDATA\SPTDownloader"
python scripts/migrate_legacy_checkpoint.py "$env:LOCALAPPDATA\SPTDownloader" --apply
```

Use `--job JOB_ID` to restrict either invocation to one private 32-character
job ID. Dry run is the default. Apply is explicit. The scan considers only
ordinary private desktop job directories with aggregate metadata over 128 MiB.
Legacy files over 512 MiB, records over 64 MiB, nonmatching layouts,
sealed/recovering jobs or incomplete evidence are refused.

The original is copied to the private `migration-backups` directory outside
the jobs tree and read back against the original digest before atomic
same-directory replacement. Retain that backup until the operator has
independently confirmed the repaired job. A refusal does not authorize a
replacement or deletion. The script reports only fixed statuses and aggregate
counts and sizes; do not copy private paths or data into issues.

## Compatibility and evidence

The original reference-provider validator in 84f054d and later build-pin
rotation can reject already-captured Corporate v1 evidence. Replay alone may
use the exact previously reviewed December 7 provider tuple documented in
the corporate control-mapping report. Current projection/completeness checks
and manifest and PDF custody remain necessary. No arbitrary old tuple is
accepted, and live admission/overlay persistence is unchanged. The exact
historical vendor hash can also verify Unifikasi catalogue ordering during
migration. Reconstruct every legacy catalogue entry, compare the full ledger,
and use the existing _unifikasi_catalog_receipt mechanism. All non-catalogue
bindings and record identities remain unchanged.

This is an aggregate metadata repair, not a new scrape, a new source
admission, or a pruning seal. Existing original detail checkpoints may
remain large. Normal storage deletion eligibility rules are unchanged.

## Interrupted operation recovery

Ctrl+C stops the entire scan (exit 130), not just the current job.
`migration_marker_present` means the fixed `.run-migration.lock` marker
already exists; its age in seconds is informational, not proof of staleness.
Stop all processes that could access the target job and confirm independently
that no migration is active before manually moving the marker to a private
recovery folder outside the jobs tree. Preserve any staged candidate for
inspection; do not publish it manually. Then run a new dry run.

A previous ordinary backup is reused only if its byte count and SHA-256 match
the current original. `existing_backup_unverified` means that backup cannot
be reused. Preserve it outside the jobs tree (move it to a distinct private
recovery name after checking no migration is active) and retry the dry run.
Never delete or overwrite an unverified original or backup.
`invalid_jobs_root` means the supplied root lacks a safe, readable jobs tree.
