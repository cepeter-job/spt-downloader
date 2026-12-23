<a id="diagnostik-pembersihan-job-partialfailed-dan-auto-clean-nol"></a>
# Job cleanup diagnostics: PARTIAL/FAILED and zero auto-clean

**Status: proposal + implementation in this PR; not yet merged.**

<a id="latar"></a>
## Background

On `origin/main` (`4567dd5`), the registered events are only `jobs.pruned`,
`jobs.prune_preview`, and `jobs.manual_pruned`. There is no record for
PARTIAL/FAILED manual cleanup, and an auto-clean that removes zero jobs
produces no event at all. Logs cannot answer how many jobs were selected,
how many succeeded, how many were rejected, or why auto-clean removed
nothing.

<a id="perilaku-yang-diusulkan"></a>
## Proposed behavior

1. `jobs.incomplete_cleanup` records three counters: `selected`, `removed`,
   and `rejected` (= `selected - removed`, the number of **jobs** rejected,
   not the number of reason rows). This event is emitted once after
   confirmation and the simple deletion finish, not at preview time.
2. `jobs.incomplete_rejected` records one enum field `reason` with no job ID,
   path, or free-text message. Categories: `active`, `unknown`,
   `global_recovery`, `deadline`, `seal_or_recovery`, `no_terminal`,
   `wrong_status`, `recovery`, `changed`, `error`, `disabled`. There is no
   aggregate `partial_delete` category: the partial state is expressed by
   `removed < selected` and `incomplete`, not by a per-job reason.
3. `delete_incomplete_jobs(..., report_reasons=True)` returns an additional
   `rejected` field as a tuple of categories; old callers without this option
   still receive exactly the same result shape.
4. `jobs.prune_attempt` is recorded by `prune_published_jobs()` for every
   call, including when `removed == 0`. Fields: `removed`, `eligible`, and
   enum `reason`: `removed`, `no_candidates`, `no_eligible_candidates`,
   `verification_failed`, `disabled`. `verification_failed` takes precedence
   over `removed` when `incomplete=True`, so a partial failure is not hidden
   by partial success; `removed` remains a separate counter.
   `verification_failed` covers every real failure: an interrupted check
   (timeout or OS error during deletion), a candidate whose evidence exists
   but fails verification (source tree changed, workbook changed, seal
   replaced, fingerprint shifted), and an approved manual candidate that
   disappeared after preview. Jobs without a seal or with output already
   manually deleted are skipped as ordinary housekeeping, but only after
   their seal is read through the same bounded reader and its schema, job
   identity, source-tree digest and output-path safety are proven. Manual
   calls with `allowed_ids=()` are also recorded as `no_candidates`.
5. All new fields enter the COUNTERS/ENUMS allowlist in `diagnostics.py` and
   are documented in `docs/diagnostik.md`. No field carries values, paths,
   job IDs, or free-text reasons.

<a id="yang-tidak-berubah"></a>
## What does not change

- No deletion threshold, publication verification, retention, or seal is
  changed. No COMPLETE job without publication evidence is deleted.
- `jobs.pruned`, `jobs.prune_preview`, `jobs.manual_pruned` are still emitted
  as before.
- The auto-clean startup trigger (separate PR) is not changed in this PR;
  because logging lives inside `prune_published_jobs()`, both triggers will
  be recorded after that PR is merged.

<a id="pengujian"></a>
## Testing

Offline tests: rejection reasons for changed snapshots;
`jobs.incomplete_cleanup` + `jobs.incomplete_rejected` events on the UI flow;
and `jobs.prune_attempt` with `removed=0` and reason
`no_eligible_candidates`. Hosted CI remains the authority for all shards.

