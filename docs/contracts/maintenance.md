# Private job maintenance

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Manual private-job pruning safety

Manual Settings pruning must first show only count and approximate
bytes of *currently eligible* sealed COMPLETE jobs, then obtain explicit
confirmation defaulting to No. Preview must not mutate files. Incomplete scan (deadline,
unverifiable or locked candidate) never permits manual confirmation. Keep
exact verified candidate IDs private in process memory. Use only that set
on approval. Reapply newest-N/exclusion policy at deletion.
Pin source directory before eligibility checks and hold lease through
verified tree deletion. Check deadlines between source/output file chunks.
Automatic and manual sealed-COMPLETE pruning serialize through same
bounded, identity-checked, no-clobber verification and deletion path. Revalidate
all source bytes and held published Downloads outputs after confirmation.
Separate incomplete-job manual path serializes on same lock and rechecks
only private-tree evidence. Never touch or validate Downloads for deletion.
`_PRUNE_LOCK` is a **process-local threading lock**, not a cross-process mutex.
Production Windows GUI holds `InstanceLock(workspace)` in `spt_gui._run_gui`,
rejecting second GUI for same workspace (regression coverage in
`tests/test_desktop_windows.py`). Independent CLI processes and external
filesystem writers don't share lock. Operator must stop them before
manual maintenance. Native directory guards, tree fingerprints and recovery
checks reduce races but can't guarantee transactional isolation from
arbitrary outside processes. Never present this as cross-process locking.
Sealed-COMPLETE pruning must never purge historical/unsealed, partial,
active, recovery-bearing, unknown, locked or redirected jobs. Separate
**manual-only** incomplete-job path may delete explicitly selected PARTIAL/failed
jobs with verified terminal marker after complete read-only scan, exact
in-memory job+tree-fingerprint selection, explicit second confirmation and
full revalidation under native source-directory guards. Never delete
sealed COMPLETE jobs, jobs with publication recovery, active/unknown/redirected
paths, changed content or jobs lacking proven terminal marker. Report failed or
partial deletion as incomplete. Never authorize restart retry on stale
snapshot. Automatic cleanup never uses this path.
Prevent GUI export and preference changes during manual housekeeping. Don't
expose taxpayer names, paths or job IDs in aggregate preview, confirmation
or diagnostics. Private picker may show only anonymous row numbers, status,
timestamp and estimated bytes. Keep startup storage inspection read-only and
non-blocking. Show no popup. Never auto-delete PARTIAL/failed jobs.

## Automatic completed-job pruning (Settings)

Desktop Settings allows 0–100 retained jobs (default 30, 0 disables).
The normal Qt launcher schedules one background pass at startup and excludes
the controller's active job. Injected controllers and self-tests do not
schedule it. Closing the window does not wait for the pass on the UI thread;
an in-flight pass finishes under the existing per-job fences.
Limit background pruning to jobs explicitly sealed after
verified COMPLETE publication by seal-supporting version.
Checkpoint or folder age never permits deletion. Protect the configured number
of newest run directories (default 30, including failed/partial). Always retain
older unsealed, modified, redirected, in-use or recovery-bearing jobs.
Seal binds private source inventory and current published output
hashes. Recheck both before removal. If operator already removed published
output, recheck seal contract, run hash,
source-tree digest and seal/run fingerprints instead. Fully verified
private job remains eligible. Always retain present-but-unverifiable
evidence. Retain and count pre-seal jobs separately
(`no_seal`). Count verified output-gone eligible candidates
separately (`output_gone`, incremented at verification before removal
completes, so failed removal still counts and reports
`verification_failed`). Pin existing output ancestors under
caller's directory guard. Recheck absence after source hashing and
fingerprint verification, then again inside verified deletion after final
inventory comparison immediately before first mutation (revalidate
newly existing ancestors against eligibility-time seal fingerprint
and output path). If output reappears or redirected ancestor
appears at any point, fail closed and leave private tree
intact. Diagnose seal refusals and internal seal errors as
`jobs.seal_failed` with fixed reasons. Never change verified export
outcome. Issue #413 shares one fingerprinted run.json reader across sealing,
eligibility and classification. Cap production candidate run metadata at
128 MiB. Keep independent 128 KiB seal and 2 KiB terminal-marker bounds.
Issue #509 shares 128 MiB bound across all `run.json` writers and
readers, including publication recovery. Oversized files fail closed with
same fixed error (see [output](output.md#bounded-runjson-checkpoints)).
Stdlib streaming reader validates entire UTF-8 JSON document through
EOF, rejects duplicate decoded keys, non-JSON literals, invalid completion
flags and structural limit violations, and retains only four top-level
maintenance fields (complete, npwp, year, year_basis). It hashes
exact original bytes under checked custody and checks deadlines between
chunks and at EOF. Enforce limits of 256 KiB read chunks, 128 nesting levels, 8 Mi
string characters, 4096 key/retained-string characters, 1024 number
characters, 16384 keys per object and 2 MiB conservative active-key charge.
Conservative refusal limits don't guarantee exact process RSS.
Classification binds parsed run/terminal fingerprints (including absence)
to tree snapshot before manual authorization. No summary grants deletion.
Parser discards split ignored string fragments without joining long
tokens. Classify present run lacking completion flag as unknown. Never treat
it as FAILED deletion candidate. Explicit worker resource manifest
includes parser. Benchmark can test process-local 256 MiB cap outside production. Verify
hosted streaming timing/RSS and strict regression evidence before merge.
Separate `run-metadata-benchmark.yml` hosted workflow measures exact-head
synthetic 2/16/32/80/128/256 MiB files in isolated processes (three untraced
samples per operation and separate traced read/resident-seal samples through
32 MiB. Larger stress cases use native RSS without tracing overhead). It
uses only experimental process-local cap, measures native RSS and retains
commit/run/attempt-bound JSON and summaries. Linux exercises portable custody,
Windows exercises native custody. Tiny synthetic publication declarations don't prove
live workbook/PDF/packet performance. Keep all normal CI and release gates.
Never delete published Downloads outputs. Pruning supplies no independent
backup and never authorizes deleting historical, unsealed captures.
Tests must cover partial, failure, tampering, new files, symlinks,
recovery notices, disabled/invalid limits and GUI persistence.

## Storage dashboard

Storage dashboard reports count of newest jobs covered by retention
and count of oversized job metadata encountered during bounded inventory.
Treat oversize count as lower bound when scan incomplete. Keep
128 MiB limit and existing seal, output verification and deletion rules.

The opt-in Qt Settings dashboard inspects private storage in the background
when opened. Qt requires a complete scan before offering either cleanup
confirmation. The incomplete-job picker shows only anonymous row numbers,
status, timestamp and estimated size. Manual cleanup holds Settings and the
workspace idle through preview, consent and revalidation.
