<a id="pemeliharaan-workspace-dan-data-pemulihan"></a>
# Workspace maintenance and recovery data

[Back to documentation](README.md)

**Close active work before assessing space or moving data.** The
`%LOCALAPPDATA%\SPTDownloader` folder may contain browser sessions, inventories,
captures, checkpoints, and recovery materials. Folder age or COMPLETE status
alone does not grant permission to delete it.

<a id="inventaris-yang-aman"></a>
## Safe inventory

| Group | Workspace-relative location | Handling |
| --- | --- | --- |
| Jobs and captures | `jobs\<job-id>` | Private; keep scope/manifest, JSON, PDF and their hierarchy together. |
| Publication recovery | `jobs\.spt-publish-*` and notices in the originating job | Keep until recovery is verified; do not separate backups from the journal. |
| Main profile | `profile` | Private session still in use; do not delete as ordinary cache. |
| Temporary profiles | `cache\login-check-*`, `cache\login-run-*` | Application cleanup applies only to profiles with valid ownership markers and inactive leases. Old/unknown folders require manual inspection. |
| Runtime, download cache and logs | `runtime`, `python`, `cache`, `logs` as versioned | Logs have limited retention; other locations are not proof that data is safe to delete. Do not clean the entire `cache` because it may contain session profiles. |

Check **Properties/Properti** of each folder through Explorer for size and file
count. Record only categories, job counts and total size in general support
notes. Output folder names, taxpayer names, full paths, JSON and workbook
contents remain private. The Downloads location may be on a different volume;
check free space on the workspace and Downloads volumes before large jobs or
recovery.

<a id="prosedur-pemeliharaan"></a>
## Maintenance procedure

1. Stop jobs through **Stop**, wait for terminal status and closure of application-owned processes, then close the application. Do not move active profiles/jobs.
2. List jobs that are still PARTIAL, `publication-recovery-*.json` notices, and `.spt-publish-*` folders. Mark all as **retained** until recovered or deliberately canceled by the data owner.
3. Copy all jobs and their recovery materials to agency-approved private encrypted storage. Preserve the hierarchy, restricted access and original checkpoints; do not upload to a repository or public storage.
4. Test copies in an authorized environment: offline rebuild into a new folder or run the publication recovery procedure, then match counts, scope, hashes and links. A copy that has never been restored is not yet proof of a usable backup.
5. Delete only specific job folders approved by the data owner and already having verified copies, using manual actions that show the exact path. Do not use age wildcards, recursive cleanup of the entire workspace, or automatic deletion of recovery materials.

Application cleanup of temporary profiles does not delete jobs, captures, outputs,
the main profile or unknown folders. Locked/changed/reparse-point folders are left
for inspection, not force-deleted. Cleanup failure must not turn a cancellation
into COMPLETE.

<a id="catatan-penerimaan-operasional"></a>
## Operational acceptance notes

Record date, operator, build commit/run/artifact, approved backup destination,
and restore results without tax contents. Checks that must be performed on real
endpoints include account ACL restrictions, volume encryption, Downloads sync
policy, backup space, and restore from backup. Synthetic tests on GitHub do not
establish user endpoint configuration.

Maintainer **@cepeter** reviews Actions failures and security alerts. Confirm
notification subscriptions are actually received on the maintainer account with
scheduled checks; the existence of a workflow or responsible-person list is not
proof of delivery. Private reporting guidance is in [SECURITY.md](../SECURITY.md).

<a id="retensi-job-otomatis-mulai-versi-dengan-segel-publikasi"></a>
## Automatic job retention (starting with the publication-seal version)

In Settings, fill in **jumlah cache job**. The initial value **30** means the
application keeps the **30 newest job directories** (including PARTIAL and
failed), then after the worker stops it tries to delete older jobs **only**
if they previously reached COMPLETE and have the local seal
.spt-published-prune-v1.json issued after verified publication. Fill **0** to
turn off automatic pruning; numeric range 0–100. New completed jobs without a
seal, jobs from before this version, PARTIAL/ERROR/CANCELLED/BLOCKED
checkpoints, or folders detected as needing recovery are **always retained**.

Before deleting each candidate, the application rechecks the fingerprint of
the entire private tree, the original manifest hash, and the list and hashes
of all publication files recorded in Downloads. Every publication result
file is held with a Windows handle that denies writing and
replacement/deletion during inspection until the **entire** private-tree
deletion is complete. If the user/Excel already holds an output open for
writing, pruning is refused; there is no fallback based on path names or
one-time hashes. Missing/overwritten/changed outputs, reparse points,
hardlinks, locked files, changed folder identity, recovery notices, or
symlinks cause pruning to be refused. Pruning runs on a separate thread
after the worker and readers finish; pruning failure does not change terminal
status. There is no random folder pruning by age or name, no deletion of
result archives in Downloads, and no deletion of profiles, session cache or
runtime.

**Important:** published results in Downloads are not a copy of all raw
evidence (JSON responses, checkpoint inventories, or audit history). Pruning
a job removes private sources needed for offline rebuild or further audit.
Before using automatic retention, the organization must separately assess
storage and encrypted-backup needs. This setting does **not** state that
backup succeeded or that agency retention obligations are met. Historical
jobs still require manual backup and deletion procedures.

<a id="pemangkasan-manual-dari-pengaturan"></a>
## Manual pruning from Settings

Click **bersihkan cache job** after saving retention settings (1–100; 30 by
default). The application first performs a **preview without deleting**: the
number of old jobs that still have valid COMPLETE seals and the estimated
size of private data that can be freed (MiB). The review runs on a separate
thread, while the application does not start new jobs or save setting
changes. The deletable amount may decrease if files change, are locked, or
disappear after the preview. A preview that stops due to a timeout or fails
to check one candidate **cannot be confirmed**; no deletion occurs. Only
candidates listed in a complete preview can be deleted after confirmation;
other jobs that newly qualify are not deleted in the same action.

Only after an explicit confirmation dialog is accepted does the application
repeat the full check: COMPLETE status, source-tree seal and hashes, directory
identity, checksums of all Downloads outputs with Windows handles that deny
changes, and recovery. Sources are pinned with directory handles before
reading seals until deletion finishes. The file list and verified identities
are matched again before deletion; new files appearing mid-operation are
**not** included in the delete list. If any change cannot be proven safe, the
job is retained or deletion is reported as incomplete. When some files have
been deleted and Windows then refuses to continue, the UI warns; it does not
state that all jobs were cleaned successfully. Check deadlines are checked
between file-read blocks; a blocked I/O read cannot be stopped exactly at
the timeout millisecond.
No names or NPWP, job IDs, private paths, or transaction data appear in
previews/diagnostics. If any condition fails, that job is not deleted. This
action does not delete Downloads results, profiles or passwords. The value
**0** disables both automatic and manual pruning. *Estimated* size excludes
filesystem metadata costs and is not a promise of an exact number of bytes
freed.


<a id="pengelolaan-job-partialgagal-manual-saja"></a>
## Managing PARTIAL/failed jobs (manual only)

Settings places **hapus job PARTIAL/gagal** beside **Perbarui penggunaan
storage**, with **bersihkan cache job** beside it (which remains specific to
sealed, already-published COMPLETE jobs).
PARTIAL/failed deletion is **not automatic**, including when the application
is first opened or after a worker fails. The setting `jumlah
cache job = 0` disables COMPLETE pruning, but does not disable the
PARTIAL/failed delete button, which requires selection and confirmation.

1. Finish/Stop active work and save Settings changes.
2. Click **hapus job PARTIAL/gagal**, then wait for the inventory to finish.
3. Select one or more rows by status, last-modified time and size, or check **Select All** to select all candidate rows that pass checks. Clear the check to empty the selection; manual selection changes also update the checkbox. This checkbox does **not** confirm or start deletion. Taxpayer identities, paths, and full job IDs are not displayed.
4. Confirm permanent deletion separately (default **Tidak**).
5. The system rechecks the snapshot of all files and folder identities, ensures no changes/recovery, then deletes only the selected jobs.

To prove that a job is truly terminal, the new version writes a small
`.spt-terminal-v1.json` marker after the controller finishes and the
PARTIAL/ERROR/BLOCKED/CANCELLED status is set. **Historical PARTIAL jobs
without a marker remain protected** until a separate migration/archive
procedure determines that their process is inactive.
Unknown/reparse/hardlink/recovery, sealed COMPLETE, and still-active jobs are
not available in the selector. File changes between preview and deletion
cause refusal; failure after some files are deleted is reported as
**incomplete**, not success.

In the **Dashboard penyimpanan job**, COMPLETE, PARTIAL, failed and protected
counts are shown together with total jobs and estimated private space.
Protected may overlap with other statuses: jobs kept from Auto Clean because
of retention, incomplete, unknown or recovery. The total size comes from
files successfully checked; if the scan is incomplete, the figure is a lower
bound.

The dashboard also shows the number of recent jobs covered by retention and
the number of job metadata sets that exceeded the 128 MiB verification limit
and were detected. An incomplete inventory may miss other large metadata.
Jobs over the limit remain protected from cleanup.

At **startup**, the GUI runs a read-only inventory on a separate thread. There
are no spontaneous confirmation dialogs, automatic PARTIAL/failed deletion,
or operations on Downloads. COMPLETE Auto Clean still runs at worker terminal
according to the retention policy. Click **Perbarui penggunaan storage** to
see the latest state. Manual cleanup does not run if there is active work,
unsaved Settings changes, or an incomplete inventory.

**Concurrency limit:** `_PRUNE_LOCK` only synchronizes threads within one
application process, not between processes. A normal Windows GUI uses
`InstanceLock(workspace)`, so two SPT Downloader windows for the same
workspace are refused. However, the CLI, third-party scripts, or file changes
from other processes do not use that lock. Stop external work touching job
directories before manual cleanup. Identity checks, checksums and native
directory guards can refuse detected changes, but they are not a replacement
for an inter-process shared lock or filesystem transactions.

Deleting captures/checkpoints means losing the ability to rebuild offline
from those sources. Verify audit/backup requirements before confirming.

