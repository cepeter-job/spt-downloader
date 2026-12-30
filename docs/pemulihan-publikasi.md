<a id="pemulihan-publikasi-desktop-yang-terputus"></a>
# Recovery of an interrupted desktop publication

[Back to documentation](README.md)

Use this procedure when the desktop process dies while replacing previously
approved results. A new journal is saved before old files are moved. The original
job folder contains one `publication-recovery-*.json` that points to
`manifest.json` under `jobs/.spt-publish-*`; backups and journals stay private.
Do not place them in Downloads, edit paths/hashes, or upload them to an issue.

This recovery requires Windows. The identity and hash of files to be cleaned up
are verified through a handle that stays open until the native deletion request;
changes, hardlinks and locked files are refused. Other platforms are refused
before results are moved, with no deletion fallback based on path name.

<a id="langkah-operator"></a>
## Operator steps

1. Stop the application and make sure its jobs/browsers have ended. Close Excel if it has the results open. Do not run recovery together with a new export.
2. Keep a private copy of the entire job, notices, recovery folder and affected results according to agency policy. Do not move the original location: the journal binds the directory identity and the original storage location.
3. From a checkout of the matching version and a prepared CLI environment, run the command below with the real job ID.
4. Check the output. A `pending` journal restores the previous result bytes; `restored` re-checks the recovered result; `committed` verifies the publication that completed before the cleanup interruption. Exit 0 only states that the local recovery check succeeded, not that the SPT capture is COMPLETE.
5. Privately check the workbook, scope, counts and links. Retain backups/journals until the data owner approves cleanup through the [maintenance procedure](pemeliharaan-privat.md).

**Command Prompt** example, without opening a browser or collecting credentials:

```bat
.venv\Scripts\python.exe -m spt_desktop.publication_recovery --job "%LOCALAPPDATA%\SPTDownloader\jobs\JOB_ID_ASLI"
```

For a publication outside Windows Downloads, add `--storage-folder` with the
exact original root. Recovery does not use the current Settings selection.

<a id="bila-pemulihan-ditolak"></a>
## When recovery is refused

File changes after the crash, altered backups, junction/symlink, changed
directory identity, locked files, multiple notices for one job, and old/incomplete
journals require private inspection. Recovery does not overwrite unrecognized
files to force success. Interrupted reconstruction copies remain
`.spt-restore-*.partial`; the next attempt uses new files and keeps the
incomplete copies for inspection. Retain all versions; do not automatically
delete `.recovery`, `.spt-publish-*`, `run.json` or the manifest. A still-readable
capture can be rebuilt into a **new folder** with
`coretax.py --from-json ... --output ...`, as shown in the README example.
Offline rebuild gives no permission to replace result versions that changed
after the crash.

Regression tests kill the real process after old-file moves, SPT file placement
and index placement. Those checks use synthetic data on the Windows runner.
They do not prove recovery from damaged media, endpoint sync policies, power
loss across all storage layers, or the validity of tax data on the portal.

