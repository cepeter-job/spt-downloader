# Download and Upload KKP EWS

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Download KKP EWS

**Download KKP EWS** is a read-only compact tool job. Its job-owned browser follows configured headless mode and uses existing Satu Kemenkeu sign-in with visible manual challenge handling. It opens `https://ews.intranet.pajak.go.id/mytask`, reads the active My Task list through the case-bound `my-task` GET and each case's `detail-assignment` GET (taxpayer name and tax year only), then shows the operator a case selection consisting of the verified WP name and tax year. Only the confirmed My Task URL is opened as the bound case. Use only case-bound EWS detail-assignment GET and original download-file GET. Keep URL/case IDs, account, session
token, literal filenames and workbook contents out of diagnostics and process
arguments. Preserve original `.xlsm` bytes, request downloads by exact `originFile` basename, and record literal `originFile` in `monitor.xlsx`; rename each saved workbook on disk to `<Masa Pajak>.xlsm` from parsed `taxPeriodCode` (resolve same-folder collisions by tax label and minimal numeric suffix, keep validated `originFile` if `taxPeriodCode` absent or unparsed).

EWS shares the Satu Kemenkeu credential: both the cross-origin Satu login and the EWS same-origin `/auth/login` redirect trigger the saved sign-in (falling back to the sole saved login when the compact dialog collected no identifier), then the visible manual challenge flow when saved sign-in cannot complete. Page readiness and login detection read the real document `location.href`; Playwright's `page.url` can stay stale at `/mytask` across the in-document auth redirect. My Task reads dispatch only after the document settles on the exact quiet `location.href === /mytask` route, checking Stop immediately before the read. A committed Satu or EWS `/auth` route is expired-session drift and raises `AuthBlocked` for one bounded visible-login relaunch and rescan; a document that settles elsewhere or keeps destroying contexts past the settle limit is a generic `EwsRefused`, not auth recovery, and credential origins are not widened. Relaunch and scan recovery close the context that owns the live page before launching again on the same persistent profile, and the current `(context, page)` are threaded through open and scan so recovery never closes a stale, already-closed context while the active one still holds the profile lock.

The My Task scan is the case source. `my-task` pagination must be internally
consistent: `totalPages` and `totalRows` stay stable across pages, pages equal
`ceil(totalRows / pageSize)` with the endpoint's explicit empty convention
(`totalPages == 0` only with `totalRows == 0` and no rows), every page delivers
its exact promised share, and the collected rows total exactly `totalRows`.
Each row's canonical UUID (`caseID`) and Mongo id (`caseId`) are unique
independently after casefolding, so hex case variants and contradictory
re-pairings are refusals, never candidates. `caseStatus` is shape-validated
only (non-empty, bounded, no control characters): the endpoint's status
vocabulary is not contract-verified, so the scan does not filter on it; the
active-case guarantee comes from the My Task queue itself, and any case whose
summary cannot be verified is dropped, with an empty verified set refusing the
scan (`my_task_empty` / `my_task`) rather than being shown as a complete
inventory.
Derive eligible EWS captions from shared KKP Generator TAXES and refreshed/bundled object catalog; translate known EWS aliases into fixed tax folders. Never infer Badan currency or duplicate shared PPh 26 object. Preserve final/non-final monitor labels and include PPnBM under PPN. Refuse ambiguous catalog captions, unsafe names and Windows destination collisions before downloading.

Derive taxpayer identity from unique rendered NPWP (16 digits) and Nama WP on bound case. For Informasi Penugasan layout, accept only visible readonly/disabled inputs semantically bound or immediately adjacent to exact labels, with no competing label or duplicate control ID. Require both independently bound controls in that layout. Refuse missing or conflicting identity, guessed 16th digit, or distinct raw names sanitizing to same directory. Diagnostics record fixed field states and source shape without values.

Use start year of explicit case-level Periode (`MMMMYYYY` or `MMYYYY-MMYYYY`). Exclude bound Kertas Kerja workbook table periods from case-level candidates. If case-level label absent, use `result.excelfiles.ewsfiles[].taxYear` from verified case-bound inventory GET. Require nonempty list and same integer year in 1900–2100 on every row, including unsupported and pending rows. Present blank, invalid or conflicting case-level period, or missing, invalid or conflicting fallback year, blocks all downloads and publication. File-specific periods in `wpfiles`, `icalefiles` and `pkpmfiles` cannot establish case year.

Resolve shared taxpayer/year folder by literal NPWP and year, following
[output and recovery contract](output.md#canonical-taxpayer-year-publication).
Verify any applicable SPT receipt and publish into
`Downloads/NPWP - Nama WP/Tahun/KKP EWS/`. Read `resume.xlsx` with
checked shared reader so compatible Excel write handle needs no
exclusive open. Recheck same directory, receipt and byte fingerprint
before publishing. Retry sharing violations briefly with Stop checks.
Persistent incompatible lock blocks job and prompts operator to close
file.

After a terminal COMPLETE download, the desktop shows an informational popup
telling the operator that the folder structure must not be changed when using
Upload KKP EWS; the popup's OK button dismisses it. PARTIAL, CANCELLED, ERROR,
BLOCKED and other non-COMPLETE outcomes do not show this success popup.

Original workbook GET may retry once on explicitly transient HTTP
status (408, 429, 500, 502, 503 or 504) or empty successful response.
Use same bound browser, exact original filename and URL, 0.5 s delay and
at most eight retries per job. Redirects, authentication and case-binding
failures retain existing refusal rules. Repeated download failure
still yields PARTIAL.

To continue a PARTIAL run, start the tool again and select the same EWS case. Worker
checks approved OOXML `monitor.xlsx` index and exact existing
paths against fresh inventory. It re-reads matching EWS originals and compares hashes
with saved workbooks.
Reading `monitor.xlsx`
is bounded before parsing: compressed size cap, per-member and total
expanded ZIP member caps, streamed rows with the 2001-row cap and Stop
checks, and literal cell types only (`data_only=False`; formula strings
are refused, cached values are not trusted).
Changed or unverified existing workbook blocks continuation. Verified
workbooks keep bytes, file identity and Mark of the Web. Add missing
workbooks with no-replace moves, then refresh only derived monitor. Stop
or failure during additive publication may leave verified additions beside
previous monitor. Retry rechecks those files and reconciles
monitor. If worker stops after displacing previous monitor,
`.previous-monitor.xlsx` backup may remain in original staging folder.
Later retries independently reconcile canonical output and retain
backup. A completed destination is replaced only with operator's explicit
consent through overwrite dialog (folder and file list, then snapshot
re-check and rollback on failure); partial download never replaces it.
Historical timestamped EWS results remain readable.

Use current user's Downloads permissions. Local reads, directory guards,
and same-volume publication require ordinary directory access.
Persistent ACL denials remain failures. Resume needs no previous
machine's private job store and leaves Windows ownership, ACLs and privileges unchanged.
Create SPT tax subfolder only for at least one verified `.xlsm` workbook; never create empty SPT folders. Generate
OOXML `monitor.xlsx` with `no`, `file name`, `Jenis Pajak` and `Masa Pajak` (derive Indonesian period label from each verified row's `taxPeriodCode`, use Arial 10pt bold centered headers and thin cell borders) for verified
files only. Unavailable or failed eligible file makes run PARTIAL. Preserve Windows Mark of the Web (`:Zone.Identifier`) on downloaded `.xlsm` files by default; only if operator explicitly opts in per job via Download KKP EWS checkbox (`unblock=True`), remove `:Zone.Identifier` alternate stream via handle-bound `SetFileInformationByHandle(FileDispositionInfo)` call after workbook verification on non-reparse, single-link staging files without altering main file bytes. If Windows/AV refuses `:Zone.Identifier` removal, keep verified workbook, record `kkp_ews_failure=unblock`, and clearly report unblock failure at both COMPLETE and PARTIAL completion. Local EWS staging/publication writes (`tax_folder.mkdir`, `_write_monitor`, `move_no_replace`) may retry briefly (~3.15s limit, check Stop before every attempt) only on transient Windows `WinError 5` (`ERROR_ACCESS_DENIED`) and `WinError 32` (`ERROR_SHARING_VIOLATION`) locks; opt-in `remove_zone_identifier` retries only on `WinError 32` with shorter bounded schedule (up to 1.15s per file, cap at 3 unblock retry failures per job, then use zero-sleep single attempts for persistent locks). Never bypass `DirectoryGuard` or exclusive/no-replace guarantees (`WinError 183` fails immediately).

## Upload KKP EWS

**Upload KKP EWS** is the narrowly scoped write tool for one operator-selected KKP EWS folder and one operator-confirmed EWS My Task case. It uses the same automatic My Task scan and WP-name/tax-year case selection as the downloader before opening the bound case URL. It is a deliberate exception to the read-only downloader rule and only sends the reviewed `upload-assignment` POST for locally verified files after explicit operator confirmation. Never bypass login, CAPTCHA, MFA or permissions; EWS still authorizes the session request.

The tool opens exact bound case in same owned browser and reads case-bound `detail-assignment` inventory. Derive upload field from top-level `result.statusUpdate`: `FIRST_UPDATE` uses `firstFile`; `FINAL_UPDATE` uses `finalFile`. Refuse other status, `targetRole` 0, missing row `_id`, pending rows or empty supported plan before posting. Reuse download catalog routes and `plan_ews_downloads` saved names to map each eligible row to `<selected folder>/<tax folder>/<saved name>`. Bind selected folder to case-verified taxpayer/year from `EwsReader.case_scope`: only `<Downloads>/<verified NPWP> - <verified Nama WP>/<verified year>/KKP EWS` is accepted. Wrong-taxpayer or wrong-year folders block before consent or any POST. Refuse any upload mapping that required a numeric collision suffix (for example repeated tax/period with `(2)`), because inventory reorder can reassign suffix names across row `_id`s without stable provenance. Require selected absolute folder, all its ancestors, every mapped folder and every mapped `.xlsm` as plain non-reparse paths. Verify every mapped `.xlsm` as macro workbook package before consent and record its SHA-256 plus filesystem identity and pinned ancestor identities; for `TAX_SUPERVISORY` also require worksheet named `0_0`. Missing or invalid mapped file blocks before any POST; unrelated files are never uploaded. Selected folder is read-only; tool never writes local files.

After preflight, worker requests private `upload` consent with verified taxpayer/year scope, folder, upload field and relative file list. Desktop shows verified scope and that list and must receive explicit confirmation before first POST. After consent, revalidate every pinned path/identity and exact file fingerprint before the first POST; before each POST reread and revalidate exact approved bytes/identity, failing closed with `upload_changed` on any mismatch or replacement. No automatic retry for upload POST. Each POST uses in-tab session token, exact row `_id`, derived `field` and top-level `statusUpdate`; server messages and file bytes never return to worker. Treat only explicit success true as acknowledgement and explicit false or definite HTTP refusal as rejection; any malformed/empty 2xx body, transport/timeout/response loss, or Playwright evaluate failure after dispatch is uncertain, never retried. Honor Stop before dispatch; in-flight acknowledgement is processed before later Stop. Declined confirmation or pre-dispatch Stop with no confirmed writes cancels without output or POST. First definitive refusal with no confirmed write blocks without output. Any confirmed write followed by definitive refusal, auth failure, Stop, or unknown post-dispatch outcome is honest PARTIAL with selected folder as result and confirmed `verified/total` counts; unknown outcomes caution against re-upload until read-only reconciliation. Controller force-stop, unexpected worker exit/termination, an exit-mismatched PARTIAL caution terminal, an exit-mismatched COMPLETE acknowledgement, or an unexpected ERROR terminal after upload progress preserves the last confirmed upload progress and keeps/emits conservative PARTIAL reconciliation caution with counts; a COMPLETE acknowledgement is blessed only with its matching zero exit code, and missing or unusable terminal/exit pairing is not reported as generic ERROR/no output after dispatch begins. Known pre-dispatch cancellation without upload progress remains CANCELLED with no output, and definitive BLOCKED refusal is not converted to uncertain. A valid terminal COMPLETE acknowledgement is not discarded merely because Stop was requested, and the desktop reducer presents that trusted upload COMPLETE from the stopping state; ordinary read-only cancellation and consent denial still reject COMPLETE. Keep literal paths, case IDs, row IDs, tokens and workbook contents out of diagnostics and process arguments; record only fixed inventory counts, boundary/failure states and file ordinals.
