<a id="pemeriksaan-auto-clean-saat-startup-gui"></a>
# Auto-clean check at GUI startup

**Status: implemented and merged in PR #345; missing-output behavior
updated by PR #407.**

<a id="latar-historis"></a>
## Historical background

Historical baseline on `origin/main` (`4567dd5`): the only auto-clean trigger
was
`JobController._finish()` (`spt_desktop/controller.py:325-339`), that is, after
a worker finished. `App.__init__()` (`spt_desktop/app.py:257-260`) only scheduled
`_refresh_storage()`, which is read-only. If the application was reopened while
eligible old jobs already existed (for example a worker had failed to start or
the application was closed before `worker.finished`), no auto-clean check ran
until new jobs finished.

<a id="perilaku-yang-diimplementasikan"></a>
## Implemented behavior

The following proposal was implemented in PR #345; missing-output behavior
follows the PR #407 update.

1. After the GUI window is built, the App schedules one asynchronous
   auto-clean check on the Tk event loop. The check runs only for an App that
   actually owns a `JobController` (not self-tests with a synthetic
   controller).
2. A **non-daemon** thread calls `prune_published_jobs(workspace, downloads,
   keep_jobs, exclude=<job aktif>)`. `keep_jobs == 0` skips the check.
3. Failures to obtain the Downloads folder or OSError/ValueError/
   TypeError/RuntimeError errors are safely swallowed: startup must not fail
   because of housekeeping, and no job status is changed.
4. No PARTIAL/FAILED deletion, no active-job deletion, and no new
   dialog/confirmation. `prune_published_jobs` still performs the same seal
   verification and retention limits: publication outputs that still exist
   are verified byte-per-byte against seal claims, while outputs that are
   already missing must pass absence and ancestry verification before
   deletion.
5. Manual inventory (`inspect_job_storage`) stays read-only at startup.
6. `_dispose()` does **not** join the Tk thread; closing the window stays
   responsive. Because the thread is non-daemon, the process still waits until
   `prune_published_jobs()` finishes; no process exits in the middle of
   `_remove_tree()`.

<a id="yang-tidak-berubah"></a>
## What did not change

- Publication verification, the shared 128 MiB `run.json` limit
  (`RUN_JSON_MAX_BYTES` / `_MAX_RUN_BYTES`), the separate 128 KiB seal and
  2 KiB terminal-marker limits, `keep_jobs`, and seals are not relaxed. Only
  private jobs are deleted according to retention rules and guards; Downloads
  is never deleted.
- A sealed COMPLETE job that has lost its publication folder can still be
  deleted after the seal schema, `run.json` hash, source-tree digest, file
  claims, path safety and seal/`run.json` fingerprint are re-verified,
  including re-validation of absence/ancestry immediately before the first
  deletion. Jobs with existing outputs must match the seal claims
  byte-per-byte; evidence that exists but fails verification stays protected.
- The `jobs.prune_attempt` diagnostic event and `jobs.incomplete_cleanup`
  count were added by PR #346.

<a id="pengujian"></a>
## Testing

Synthetic GUI tests:
`test_gui_close_does_not_block_on_startup_prune` ensures `_dispose()` returns
quickly while the non-daemon startup thread is still running (`daemon is
False`), then the test detaches the worker and joins separately. Startup with
an owned controller calls `prune_published_jobs` exactly once with the correct
`keep_jobs` and `exclude`; `keep_jobs == 0` does not call it; self-tests with an
injected controller do not call it; `delete_incomplete_jobs` is never called at
startup. Hosted CI remains the authority for all shards.

