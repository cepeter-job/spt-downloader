<a id="auto-clean-untuk-job-bersegel-yang-outputnya-sudah-dihapus-operator"></a>
# Auto-clean for sealed jobs whose output was already deleted by the operator

**Status: proposal + implementation in this PR; not yet merged.**

<a id="latar-dan-bukti"></a>
## Background and evidence

On one operator host (`keep_jobs = 10`), there were 27 private jobs and 17
candidates outside the newest-10 retention: 15 sealed COMPLETE jobs and 2 old
unsealed jobs. Both auto-clean triggers (at GUI startup and after the worker
finished) were recorded as running, but both logged
`jobs.prune_attempt` with `reason=no_eligible_candidates`, `removed=0`, and
`eligible=0`. All 15 sealed candidates no longer had a publication output
folder in Downloads (the operator had moved/deleted them), including sealed
jobs still within retention.

The cause was the `_eligible()` classification in `job_pruning.py`: a sealed
job whose output no longer exists is returned as `_ABSENT` after
seal/source-tree verification, and the prune loop then skips it without
ever deleting it. That classification was deliberate in an earlier change
("absent evidence must never authorize a deletion", see
`test_sealed_job_with_missing_output_is_absent_not_a_failure` before this
PR), but the practical consequence is that auto-clean would never run on a
host that routinely clears the Downloads folder: jobs whose output the
operator already deleted are precisely the jobs whose private copies are
safest to clean. There is no other UI path to delete them: the manual
preview counts only `_ELIGIBLE` jobs, and manual PARTIAL/FAILED cleanup
refuses sealed COMPLETE jobs.

Second evidence: one recent COMPLETE job on the same host had no seal at
all, and an earlier seal-creation failure was silently swallowed by the
worker (`except Exception: pass` around `seal_completed_job`), so the cause
was not visible in any log.

<a id="perilaku-yang-diusulkan"></a>
## Proposed behavior

1. A fourth verification outcome `_OUTPUT_GONE`: seal schema, job identity,
   `run.json` hash, file claims, output-path safety, source-tree digest, and
   post-hash seal/`run.json` fingerprint are all re-verified through the same
   authoritative path; only the output folder's existence is absent. The
   private job is then eligible for deletion by both the automatic and manual
   paths (preview and execution agree), and is counted under the new
   `output_gone` counter in `jobs.prune_attempt`. The Downloads output folder
   is never touched by pruning. Output ancestry that still exists is pinned
   under the caller's `DirectoryGuard` (held until deletion finishes) and
   output absence is rechecked after the source-tree digest and
   seal/`run.json` fingerprint; output recreated during the check is refused
   fail-closed. A deliberate remaining limitation: a nonexistent path cannot
   be pinned, so leaf creation after the last recheck cannot be completely
   ruled out for external writers; existing ancestry cannot be swapped to
   another directory without being refused. The same check is repeated inside
   `_remove_tree` after the final inventory comparison and immediately before
   the first mutation (the output-gone-path-specific `before_first_delete`
   callback): the second scan/hash inside `_remove_tree` must not open any new
   window at all; recreated output or redirect ancestry newly appearing at
   that point refuses deletion and leaves the private tree intact. The
   boundary check is bound to the seal fingerprint and the output Path
   captured by `_eligible` from the seal that verifies deletion; unbound fresh
   declaration reads are never trusted, and a seal replaced after the final
   inventory comparison (including to another missing path) is refused before
   any mutation.
2. Pre-seal jobs remain `_ABSENT`, are never deleted, are not a failure, and
   are now counted under the new `no_seal` counter. Evidence that exists but
   fails verification (broken/replaced seal, changed source tree, redirected
   ancestry, shifted fingerprint) remains `_REFUSED` and is reported as
   `verification_failed`.
3. `jobs.prune_attempt` logs `output_gone` and `no_seal` on all exit paths
   (including `disabled`, `no_candidates`, and outer failures), so the reason
   for zero deletions can be read directly from the log. `output_gone` counts
   candidates that passed verification via the output-gone path (a subset of
   `eligible`) at verification time, not successful deletions; a deletion that
   fails after verification still counts it and the aggregate reason becomes
   `verification_failed`.
4. Seal-creation failures are now logged as `jobs.seal_failed` at `WARNING`
   level with a fixed `reason` enum: `ineligible`, `run_not_object`,
   `run_mismatch`, `recovery_present`, `downloads_mismatch`,
   `no_published_files`, `target_escape`, `missing_resume`, and `error`. For
   `error`, only the diagnostics error-type summary is included; no job ID,
   path, or free-form message. `seal_completed_job()` still returns `False`
   for all failures and never replaces an already verified export result.

<a id="yang-tidak-berubah"></a>
## What does not change

- Jobs without a seal, PARTIAL/FAILED, recovery-bearing, active, unknown,
  locked, or redirected remain protected; the newest-N retention limit and
  active-job exclusion are unchanged.
- The PARTIAL/FAILED manual cleanup path is unchanged and still never
  touches sealed jobs.
- Publication output that still exists must match the seal claims
  byte-for-byte; any change remains a refusal.

<a id="pengujian"></a>
## Testing

Offline tests updated/added in this PR: a sealed job with missing output is
now deleted (including the entire missing output subtree), preview and
execution agree for missing output, output recreated during hashing is
refused fail-closed, pinned output ancestry cannot be swapped during the
check (Win32), recreated output or junction ancestry newly appearing during
the second hash inside `_remove_tree` is refused before the first mutation
with the private tree left intact, the manual confirmation contract
`allowed_ids=preview['candidate_ids']` with candidates newly eligible after
preview stays untouched, the `output_gone` counter is still counted when
deletion fails, the `output_gone`/`no_seal` counters on
`jobs.prune_attempt`, and every `jobs.seal_failed` reason including the
internal error path and the no-event success path. The existing
output-gone refusal test family (broken seal, wrong identity, escaping path,
broken tree, redirected ancestry) is retained. Hosted CI remains the
authority for the full shard.

