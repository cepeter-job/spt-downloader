# Private job maintenance

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Manual private-job pruning safety

Manual Settings pruning must first present only the count and approximate
bytes of *currently eligible* sealed COMPLETE jobs, then obtain explicit
confirmation with a safe default of No. The preview must not mutate files. An incomplete scan (deadline,
unverifiable or locked candidate) never permits manual confirmation. Keep the
exact verified candidate IDs private in process memory and use only that set
when the user approves; reapply newest-N/exclusion policy at deletion time.
Pin the source directory before eligibility checks and keep the lease until
deleting the verified tree; check deadlines between source/output file chunks.
Automatic and manual sealed-COMPLETE pruning serialize through the same
bounded, identity-checked, no-clobber verification and deletion path. Revalidate
all source bytes and held published Downloads outputs after confirmation.
The separate incomplete-job manual path serializes on the same lock and rechecks
only private-tree evidence: it never touches or validates Downloads for deletion.
`_PRUNE_LOCK` is a **process-local threading lock**, not a cross-process mutex.
The production Windows GUI holds `InstanceLock(workspace)` in `spt_gui._run_gui`,
so a second GUI for the same workspace is rejected (regression coverage in
`tests/test_desktop_windows.py`). Independent CLI processes and external
filesystem writers do not share that lock; an operator must stop them before
manual maintenance. Native directory guards, tree fingerprints and recovery
checks reduce race exposure but do not promise transactional isolation from
an arbitrary outside process. Never present this as cross-process locking.
The sealed-COMPLETE pruning path must never purge historical/unsealed, partial,
active, recovery-bearing, unknown, locked or redirected jobs. A separate
**manual-only** incomplete-job path may delete explicitly selected PARTIAL/failed
jobs with a verified terminal marker, after a read-only complete scan, exact
in-memory job+tree-fingerprint selection, explicit second confirmation and
full revalidation under native source-directory guards. It must never delete a
sealed COMPLETE job, job with publication recovery, active/unknown/redirected
path, changed content, or job lacking a proven terminal marker. A failed or
partially completed deletion is reported incomplete and cannot authorize a
restart retry on a stale snapshot. Automatic cleanup never uses this path.
Prevent GUI export and preference changes during manual housekeeping. Do not
expose taxpayer names, paths or job IDs in aggregate preview, confirmation
or diagnostics; the private picker may show only anonymous row numbers, status,
timestamp and estimated bytes. Storage inspection at startup is read-only and
non-blocking, with no popup and no PARTIAL/failed auto-delete.

## Automatic completed-job pruning (Settings)

Desktop Settings allows 0–100 retained jobs (default 10, 0 disables).
The background pruning path is bounded to jobs explicitly sealed after
verified COMPLETE publication by the version that supports the seal.
A checkpoint or folder age is never a deletion permit. Ten newest run
directories (including failed/partial) are protected; older unsealed,
modified, redirected, in-use or recovery-bearing jobs are always retained.
The seal binds the private source inventory and current published output
hashes, which must be checked again before any removal. When that published
output was already removed by the operator, the seal contract, run hash,
source-tree digest and seal/run fingerprints are checked again instead, and
the fully verified private job remains eligible; present-but-unverifiable
evidence is still always retained. Pre-seal jobs are retained and counted
separately (`no_seal`); verified output-gone eligible candidates are counted
separately (`output_gone`, incremented at verification before removal
completes, so a failed removal still counts and reports
`verification_failed`). Existing output ancestors are pinned under the
caller's directory guard and absence is rechecked after source hashing and
fingerprint verification, then again inside verified deletion after its final
inventory comparison and immediately before the first mutation (revalidating
any newly existing ancestors, bound to the eligibility-time seal fingerprint
and output path); an output recreated or a redirected ancestor
introduced at any point is refused fail-closed and leaves the private tree
intact. Seal refusals and internal seal errors are diagnosed as
`jobs.seal_failed` with fixed reasons and never change the verified export
outcome. Issue #413 shares one fingerprinted run.json reader for sealing,
eligibility and classification. The candidate production run-metadata cap is
128 MiB; the independent 128 KiB seal and 2 KiB terminal-marker bounds remain.
Issue #509 makes that 128 MiB bound shared with every `run.json` writer and
reader, including publication recovery; oversized files fail closed with the
same fixed error (see [output](output.md#bounded-runjson-checkpoints)).
The stdlib streaming reader validates the entire UTF-8 JSON document through
EOF, rejects duplicate decoded keys, non-JSON literals, invalid completion
flags and bounded structural excesses, and retains only the four top-level
fields needed for maintenance (complete, npwp, year, year_basis). It hashes
the exact original bytes under checked custody and checks deadlines between
chunks and at EOF. Limits: 256 KiB read chunks, 128 nesting levels, 8 Mi
string characters, 4096 key/retained-string characters, 1024 number
characters, 16384 keys per object and 2 MiB conservative active-key charge.
These are conservative refusal limits, not an exact process RSS promise.
Classification binds the parsed run/terminal fingerprints (including absence)
to the tree snapshot before manual authorization; no summary grants deletion.
The parser discards split ignored string fragments instead of joining a long
token. A present run with no completion flag is unknown, not a FAILED
deletion candidate. The parser is included in the explicit worker resource
manifest. The benchmark can test a process-local 256 MiB cap, not production. Verify
hosted streaming timing/RSS and strict regression evidence before merge.
The separate `run-metadata-benchmark.yml` hosted workflow measures exact-head
synthetic 2/16/32/80/128/256 MiB files in isolated processes (three untraced
samples per operation and separate traced read/resident-seal samples through
32 MiB; larger stress cases use native RSS without tracing overhead). It
uses an experimental process-local cap only, measures native RSS, and retains
commit/run/attempt-bound JSON and summaries. Linux exercises portable custody,
Windows native custody. Tiny synthetic publication declarations do not prove
live workbook/PDF/packet performance. No normal CI or release gate is replaced.
Published Downloads outputs are not deleted. This does not supply independent
backup or authorize deleting historical, unsealed captures.
Tests must exercise partial, failure, tampering, new files, symlinks,
recovery notices, disabled/invalid limits and GUI persistence.

## Storage dashboard

The storage dashboard reports the number of newest jobs covered by retention
and oversized job metadata encountered during the bounded inventory. The
oversize count is a lower bound when the scan is incomplete. Keep the
128 MiB limit and existing seal, output verification and deletion rules.
