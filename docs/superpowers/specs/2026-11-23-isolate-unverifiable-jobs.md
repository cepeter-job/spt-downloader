<a id="isolasi-job-yang-gagal-diverifikasi-dalam-inventaris-pembersihan-manual"></a>
# Isolation of jobs that fail verification in the manual cleanup inventory

**Status: proposal + implementation in this PR; not yet merged.** This PR does not
change the automatic deletion contract, does not touch real job data, and
does not run a live scrape.

<a id="latar-dan-bukti"></a>
## Background and evidence

The 23 November 2026 job cleanup review recorded two `run.json` files sized
44,9 MiB and 58,0 MiB. Source inspection on `origin/main` (`717ef88`)
confirmed the metadata read limits:

- `spt_desktop/job_maintenance.py:93-94` reads `run.json` with
  `max_bytes=16 * 1024 * 1024`.
- `spt_desktop/job_pruning.py:237,306` uses the same limit for seals and
  automatic PUBLISHED deletion.
- `inspect_job_storage()` marks `scan_complete=False` if *any job*
  fails to read, then empties `removable` entirely
  (`job_maintenance.py:178-182`).
- The `_remove_incomplete_jobs` UI stops cleanup when
  `scan_complete=False` (`app.py:730-734`), so one large job
  blocks every other PARTIAL/FAILED candidate that is actually verified.

At implementation time the KRUCIL storage already contained 4 sealed jobs (manual cleanup by
the owner), so the figure of 39 jobs in the review is not a current snapshot. This fix
targets a repeatable code property, not old data.

<a id="perilaku-yang-diubah"></a>
## Changed behavior

1. `inspect_job_storage()` still computes `scan_complete=False` when a job
   cannot be verified, but it **no longer empties** `removable`.
   Candidates that pass every check are still returned.
2. Jobs that fail to read/scan are still counted as `protected`; no
   status, size, or deletion permission is guessed from unreadable metadata.
3. The PARTIAL/FAILED cleanup UI still shows a warning that some
   jobs are unverified and remain protected, then shows only
   verified candidates for selection. With no candidates, the old flow still
   stops with an inventory-incomplete message.
4. `delete_incomplete_jobs()` is unchanged: every approval is re-verified
   (terminal marker, status, recovery, seal, snapshot digest, active job) immediately
   before native deletion. Explicit consent and default-No
   confirmation remain mandatory.

<a id="yang-tidak-berubah"></a>
## What does not change

- Auto-clean is unchanged and is **not** controlled by the manual inventory
  flag: `controller._finish()` calls `prune_published_jobs()` directly,
  without `inspect_job_storage().scan_complete`. Its protection comes from
  seal and publication-file verification in `job_pruning.py`. The manual COMPLETE
  preview (`preview_published_jobs()`) still uses its own `scan_complete`
  and remains fail-closed.
- The 16 MiB limit, `MAX_KEEP_JOBS`, `keep_jobs` retention, and Downloads publication
  verification are not relaxed. A COMPLETE job with a missing publication folder
  remains protected (P1, outside the scope of this PR).
- There are no new diagnostic events in this PR (P1, separate).
- There are no changes to exported result files in Downloads.

<a id="pengujian"></a>
## Testing

Offline synthetic tests: one job with a `run.json` over the limit together with one
valid PARTIAL; assert `scan_complete=False`, `removable` contains only the
valid job, the large job remains, and approved deletion removes only the
valid job. UI tests: a partial inventory with candidates opens the picker after the
warning; a partial inventory without candidates still stops. Hosted CI remains
the authority for full shards.

