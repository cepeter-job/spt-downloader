# Download and Upload KKP EWS

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

**Download KKP EWS** is a read-only Tools job scoped to the operator's exact HTTPS
EWS My Cases URL. Its owned browser follows the configured headless mode using the existing Satu Kemenkeu sign-in
with visible manual challenge handling. Use only the case-bound EWS detail-assignment
GET and the original download-file GET. Keep the URL/case IDs, account, session
token, literal filenames and workbook contents out of diagnostics and process
arguments. Preserve the original `.xlsm` bytes, request downloads by the exact `originFile` basename, and record the literal `originFile` in `monitor.xls`; rename each saved workbook on disk to `<Masa Pajak>.xlsm` from its parsed `taxPeriodCode` (disambiguating same-folder collisions by tax label and minimal numeric suffix, and keeping the validated `originFile` when `taxPeriodCode` is absent or unparsed).
Derive eligible EWS captions from the shared KKP Generator TAXES and refreshed/bundled object catalog; translate known EWS aliases into fixed tax folders. Never infer Badan currency or duplicate the shared PPh 26 object. Preserve final/non-final monitor labels and include PPnBM under PPN. Refuse ambiguous catalog captions, unsafe names and Windows destination collisions before downloading.

Derive taxpayer identity from unique rendered NPWP (16 digits) and Nama WP on the bound case. For the Informasi Penugasan layout, accept only visible readonly/disabled inputs semantically bound or immediately adjacent to exact labels, with no competing label or duplicate control ID. Require both independently bound controls in that layout. Refuse missing or conflicting identity, a guessed 16th digit, or distinct raw names that sanitize to the same directory. Diagnostics record fixed field states and source shape without values.

Use the start year of the explicit case-level Periode (`MMMMYYYY` or `MMYYYY-MMYYYY`). Exclude periods in the bound Kertas Kerja workbook table from case-level candidates. If the case-level label is absent, use `result.excelfiles.ewsfiles[].taxYear` from the verified case-bound inventory GET. Require a nonempty list and the same integer year in 1900–2100 on every row, including unsupported and pending rows. A present blank, invalid or conflicting case-level period, or a missing, invalid or conflicting fallback year, blocks before any download or publication. The file-specific periods in `wpfiles`, `icalefiles` and `pkpmfiles` supply no authority for the case year.

Resolve the shared taxpayer/year folder by literal NPWP and year, observing the
[output and recovery contract](output.md#canonical-taxpayer-year-publication).
Verify any applicable SPT receipt and publish into
`Downloads/NPWP - Nama WP/Tahun/KKP EWS/`. Read `resume.xlsx` with the
checked shared reader, so a compatible Excel write handle does not require
an exclusive open. Recheck the same directory, receipt and byte fingerprint
before publishing. Retry sharing violations briefly with Stop checks. A
persistent incompatible lock blocks the job and asks the operator to close
the file.

An original workbook GET can retry once on an explicitly transient HTTP
status (408, 429, 500, 502, 503 or 504) or an empty successful response.
Use the same bound browser, exact original filename and URL, 0.5 s delay and
at most eight retries per job. Redirects, authentication and case-binding
failures retain their existing refusal rules. A repeated download failure
still produces PARTIAL.

To continue a PARTIAL run, submit the same EWS case URL again. The worker
checks the approved BIFF8 monitor and the exact existing paths against a fresh
inventory. It re-reads matching originals from EWS and compares their hashes
with the saved workbooks, including for outputs created by earlier builds.
A changed or unverified existing workbook blocks continuation. Verified
workbooks keep their bytes, file identity and Mark of the Web. Add missing
workbooks with no-replace moves, then refresh only the derived monitor. A Stop
or failure during additive publication may leave verified additions beside the
previous monitor. A retry verifies those files again and reconciles the
monitor. If the worker stops after displacing the previous monitor, its
`.previous-monitor.xls` backup can remain in the original staging folder.
Later retries reconcile the canonical output independently and retain that
backup. A completed destination is replaced only with the operator's explicit
consent through the overwrite dialog (folder and file list, then a snapshot
re-check and rollback on failure); a partial download never replaces it.
Historical timestamped EWS results remain readable.

Use the current user's Downloads permissions. Local reads, directory guards,
and same-volume publication require ordinary access to that directory.
Persistent ACL denials remain failures. Resume does not depend on a previous
machine's private job store or change Windows ownership, ACLs or privileges.
Create an SPT tax subfolder only when it contains at least one verified `.xlsm` workbook; never create empty SPT folders. Generate
a BIFF8 `monitor.xls` with `no`, `file name`, `Jenis Pajak` and `Masa Pajak` (derived from each verified row's `taxPeriodCode` as an Indonesian period label, with Arial 10pt bold centered headers and thin cell borders) for verified
files only. An unavailable or failed eligible file makes the run PARTIAL. Preserve Windows Mark of the Web (`:Zone.Identifier`) on downloaded `.xlsm` files by default; only when the operator explicitly opts in per job via the Download KKP EWS checkbox (`unblock=True`), remove the `:Zone.Identifier` alternate stream via a handle-bound `SetFileInformationByHandle(FileDispositionInfo)` call after workbook verification on non-reparse, single-link staging files without altering main file bytes. If Windows/AV refuses removing `:Zone.Identifier`, keep the verified workbook, record `kkp_ews_failure=unblock`, and report the unblock failure clearly at both COMPLETE and PARTIAL completion. Local EWS staging/publication writes (`tax_folder.mkdir`, `_write_monitor`, `move_no_replace`) may retry briefly (~3.15s bounded, Stop-checked before every attempt) only on transient Windows `WinError 5` (`ERROR_ACCESS_DENIED`) and `WinError 32` (`ERROR_SHARING_VIOLATION`) locks; opt-in `remove_zone_identifier` retries only on `WinError 32` with a shorter bounded schedule (up to 1.15s per file, capped at 3 unblock retry failures per job so persistent locks fall back to zero-sleep single attempts). Never bypass `DirectoryGuard` or exclusive/no-replace guarantees (`WinError 183` fails immediately).

## Upload KKP EWS

**Upload KKP EWS** is the narrowly scoped write tool for one operator-selected
KKP EWS folder and one bound HTTPS EWS My Cases URL. It is a deliberate
exception to the read-only downloader rule and only sends the reviewed
`upload-assignment` POST for files that were verified locally and confirmed by
the operator. Never bypass login, CAPTCHA, MFA or permissions; the EWS session
still authorizes the request.

The tool opens the exact bound case in the same owned browser. It reads the
case-bound `detail-assignment` inventory and derives the upload field from the
top-level `result.statusUpdate`: `FIRST_UPDATE` uses `firstFile` and
`FINAL_UPDATE` uses `finalFile`. Refuse any other status, `targetRole` 0, a
missing row `_id`, pending rows or an empty supported plan before posting.
Reuse the download catalog routes and `plan_ews_downloads` saved names to map
each eligible EWS row to `<selected folder>/<tax folder>/<saved name>`.
Require the selected absolute folder, every mapped folder and every mapped
`.xlsm` to be plain non-reparse paths. Verify every mapped `.xlsm` as a macro
workbook package before asking for consent; for `TAX_SUPERVISORY` also require
a worksheet named `0_0`. A missing, extra or invalid mapped file blocks before
any POST. The selected folder is read-only; the tool never writes local files.

After preflight, the worker requests a private `upload` consent with the
folder, upload field and relative file list. The desktop shows that list and
must receive an explicit confirmation before the first POST. No automatic
retry is allowed for an upload POST. Each POST uses the in-tab session token,
the exact row `_id`, the derived `field` and top-level `statusUpdate`; server
messages and file bytes never return to the worker. Stop is honored before
every file. A declined confirmation cancels without posting. A first rejected
file blocks without output; a failure after some files succeeded is honest
PARTIAL with the selected folder as the result. Keep literal paths, case IDs,
row IDs, tokens and workbook contents out of diagnostics and process
arguments; record only fixed inventory counts, boundary/failure states and
file ordinals.
