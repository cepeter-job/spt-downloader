# Desktop runtime and UI

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Public update notification boundary

Public update announcements are **informational-only** and fetched from the
user-approved exact `https://divine-hill-13fc.punzer4.workers.dev/` Worker
root; no Cloudflare Pages or `/latest.json` route is used. The operator
manually deploys four-field release JSON only after CI/review, verified
source-main release publication and distribution acceptance. No PR build,
unreviewed source commit, OneDrive credentials, private metadata, or
download links supplied by public Worker metadata may be advertised. The
exception is the fixed in-app navigation destination explicitly approved by
the owner: an organization-shared folder in the owner's personal OneDrive
within the organizational tenant, **not** a SharePoint team-site library.
The folder is access-controlled by Microsoft 365 and its URL is visible in
source/distributed binaries; loss of owner account, sharing, or folder location
requires a separately reviewed migration. The GUI says only `update tersedia`,
provides **Update** (opens the fixed organization-permissioned SharePoint
folder in the user's browser) and **Close** (dismisses). No auto-download,
installer, GitHub/Graph client call or Coretax/worker network mutation is
permitted. Source launchers check automatically at startup and daily. Frozen Qt
enables the same channel only for GitHub Actions builds from pushes to upstream
`main`. The EXE must contain the build-time marker for its embedded commit.
Fork, PR, dispatch and offline self-test runs make no automatic check. Enabled checks run
off the UI thread, with a bounded no-redirect HTTPS JSON GET, strict source-build identity
validation, no source tax data, and idle-only notifications. Settings has no
manual update-check button or manual update-check action. Failed checks never
block jobs; keep synthetic offline tests and frozen GUI self-test gates. See
[update notification contract](../update-notifications.md).

## Selection and consent

The selection dialog offers All, Pemb. Terakhir, SPT PPh 21, SPT Unifikasi and PPN checkboxes.
They prepare visible selections only and still require explicit confirmation.
The selection reply contains only the confirmed SPT IDs. In the desktop
workspace, **Download SPT**, **Unduh MPN**, and **Unduh detail faktur** use the
selected Coretax case and tax year. **Coretax KKP Generator** uses its own case
and period fields. **Download KKP EWS** and **Upload KKP EWS** ask the operator
to select a matching case from the EWS My Task list. The uploader also asks
for a folder and requires private confirmation showing the verified taxpayer,
tax year, and file list before any POST. **Audit Program Generator** uses the
case and tax year selected in the main workspace, as described in the
[Audit Program contract](audit-program.md#live-form-load).
**Unduh MPN** uses the scoped-only acquisition described in the
[MPN contract](mpn.md) for that year.
**Merge Sedotan SPT** takes a local download folder and a new workbook destination.
The owned worker uses the bundled WP/Pemeriksa template and reads and writes workbooks
off the GUI thread without opening a browser. See the [merge mapping contract](mapping.md#merge-sedotan-spt).
The destination chooser uses the native platform save dialog. An existing destination
still requires the application's explicit default-no overwrite confirmation showing its
file and folder. The worker verifies the consented file digest and identity, refuses a missing
or changed consented destination, refuses resume, MPN, and `SPT_*.xlsx` source workbooks even
with consent, and uses exclusive guarded recovery plus a private journal for an authorized
replaced file. Failed rollback moves the replacement to a journaled private slot and restores
the old output. Rollback and restart recovery hold the verified old output through cleanup
or retain the staged replacement and journal when custody cannot be verified. Lost backup
custody leaves a recoverable workbook, and conflicts fail closed. The worker reports whether
it published with or without verified MPN. Both successful outcomes can open the workbook
on **Yes**. An unusable MPN
produces a separate error.
SPT PPh 21 matches exactly PPh Pasal 21/26; SPT Unifikasi matches exactly
PPh Unifikasi (case-insensitive full captions). Both independently combine
with PPN and the latest-model modifier. Rank the whole
inventory before intersecting search results, using bounded recognized original
period/year syntax, never the Tahunan/month display label. Reviewed source codes
and full captions for the same period share a decision key without rewriting
metadata. Badan must be annual January-to-December; Masa must be one month.
Month-only numbers require an explicit valid source year or matching job-snapshot
year. Unsupported periods and contradictory source years stay manual; conflicting
year candidates block automatic ranking for both known groups. Keep tied IDs;
unknown models invalidate automatic ranking for their group and require manual
selection. Filter changes clear presets and selection; manual edits clear preset
indicators, while sorting preserves them. Preserve original-order consent IDs,
Stop/stale-job guards and empty initial selection.

The desktop uses PySide6 Qt Widgets only; there is no alternative UI toolkit
or fallback. Desktop folder controls (**Pengaturan → Folder
Penyimpanan** and **Upload KKP EWS**) open the native platform folder picker.
**KKP Generator** start/end year fields accept only four-digit years from 1900
through 2100 through a Qt validator while preserving the month picker and
`YYYY-MM` payload; backend validation remains authoritative. Selection,
overwrite, upload and row-picker dialogs use standard Qt dialog button roles
for their affirmative and reject actions. Default-No/reject focus and Escape
behavior remain unchanged.

**Lanjutkan unduhan** resumes an interrupted desktop export from its private job
folder. The picker scan runs off the GUI thread with candidate, byte and time
budgets and generation-checked delivery; each listed row carries a private
source identity (folder object and inventory/selection digests, scope, detail
source and selected IDs) that the worker revalidates under custody before any
browser launch, refusing drift with zero browser or publication. The worker
`--resume-job` path independently admits only an incomplete, unsealed,
desktop-scope source with no publication recovery, holds source custody
through capture and publication, reuses the saved hash-bound selection and
its saved `detail_source` without a new selection dialog, skips inventory
collection and the completion seal, and keeps the existing publication and
overwrite-consent gates unchanged. Only desktop job folders with
`inventory.json`, `selection.json` and a readable `run.json` whose
`complete` is not `True` qualify; the picker lists them newest-first with
NPWP, tax year, detail source and selected count. Every export path —
including a fresh export before its job folder exists — acquires an exclusive
filesystem-backed source fence keyed by the resolved workspace and validated
job identifier, held through capture, publication and terminal emission.
The fence canonicalizes the validated job identifier (ASCII casefold on the
case-insensitive Windows filesystem) and hashes it into one of a fixed number
of stable slot files under `.spt-source-locks/` outside the enumerated `jobs/`
tree, so alternate-case aliases share one fence and lifetime tombstones cannot
accumulate there; slot collisions refuse safely as busy. Native Windows holds a slot with a deny-all-sharing handle
valid across processes and logon sessions on that filesystem, portable
platforms hold a non-blocking `flock`, and access refusal fails closed.
Legacy `.spt-resume-*.lock` entries inside `jobs/` are ignored without
consuming the accepted-job bound while raw enumeration remains separately
bounded. Resume admission also checks
completion/seal/recovery under the fence, holds the source directory and the
inventory/selection file handles through capture and publication (native
Windows sharing denial blocks concurrent manifest swaps), rechecks held
manifest state and bytes as a refusal before publication, and releases
best-effort with diagnostics after the terminal outcome. Manual
incomplete-job deletion acquires the same per-job fence and rejects a busy
source as `active_resume`; separate-process tests cover fresh-export,
resume and deletion contention. Fresh-export selection attestation is
certified from the persisted inventory and selection under one custody
boundary against the approved run (selected IDs, source mode, scope,
inventory digest and record identities); a post-persistence swap is refused
and never certified. The scanner reads inventory/selection in bounded chunks
and polls cancellation/deadline within reads, decoding and run streaming;
replacement scans cancel the prior token before launch. A fresh export
certifies its persisted selection identity to the GUI; after an export job
ends `PARTIAL` with a resumable checkpoint, the GUI may offer one
operator-confirmed resume prompt only when the rescan reproduces that exact
certified identity (same job, scope, source mode and selected IDs) or the
picker identity for a resumed job. It is never automatic, never repeats
for the same job id, and never appears for `CANCELLED`, `BLOCKED` or `ERROR`
terminals. Drifted identity suppresses the prompt; explicit picker selection
remains available. Stop remains honored and no silent auto-retry exists.
The main-window **Lanjutkan unduhan** button reflects this same scanner: it is
green and enabled only after a background `resumable_jobs` scan returns at least
one verified checkpoint. Before the first scan completes, after an empty or
failed scan, or after deletion removes the last candidate, it is red and
disabled. The availability scan is independent of the post-PARTIAL prompt scan;
canceling or replacing that prompt does not discard a verified checkpoint
state. A failed manual picker scan clears the green state until a fresh scan
succeeds. An active worker keeps the green eligible state but disables the
button under the global job lock. The button never treats an arbitrary JSON
file as resumable.

Qt identifies the resumed taxpayer and year beside progress and terminal
status without changing the selected case. Folder actions for a resumed
result require a matching verified workspace selection and a fresh receipt
check. Selecting another case explicitly returns the result panel to that
case's workspace. Changing or removing the saved login clears the old job
status, resume label, and folder actions before the workspace returns to idle.

The Audit Program Generator is the Qt editor described in [Audit Program UI
and tests](audit-program.md#ui-and-tests) and the
[guide](../audit-program-generator.md). Its local draft, live load, catalog
sync, explicit **Posting KKP ke Coretax** confirmation and Lampiran upload
rules remain owned by the [Audit Program](audit-program.md) contract.

## Capture-mode dependency boundary

Literal capture-mode validation belongs to the stdlib-only
`coretax_detail_source` owner. The GUI controller must import without loading
the tax JSON adapter or worker/browser/Excel dependencies. Keep the exact
`str`/`dom`/`json-first` policy, original return value and ValueError text;
`coretax_json.validate_detail_source` remains an explicit same-object export.
Keep controller/App local names and backend call-site namespaces patchable;
re-exporting does not make a later patch propagate to already bound aliases.
Register the common owner in `WORKER_FILES` and verify frozen/managed-worker
resources. This structural boundary is not a measured startup/size improvement
or recovery decoupling; filesystem, source and completion gates are unchanged.

## GUI and worker isolation

- The bottom-right bug-report contact uses its own 12-point font and retains wrapping and bottom-right placement. Compact windows stack the action column above the information/progress column and keep the primary action reachable; retain existing horizontal wrapping measurements. Source/frozen self-tests verify its effective font size and real geometry; do not enlarge shared caption/status styles to achieve this.
- The main window does not render the four numbered process stage markers. Keep stage progression in the controller/state and show it through the progress title, help text, counters, percent, and result panel; do not reintroduce the marker strip or its stage-label copy without a reviewed UI contract change.
- The SPT selection list uses presentation-only period captions: exact case-insensitive PPh Badan displays `Tahunan`; recognized monthly numbers, same-month period codes and Indonesian month/year captions display the month name. Ambiguous periods remain literal. Preserve original metadata, checkpoint/export periods, identifiers, search by source values, original chronology keys and inventory-order consent IDs.
- The default desktop launcher, `spt_qt.py`, uses PySide6 Qt Widgets. Do not import Playwright/openpyxl into the GUI process; prepare the isolated worker with uv and copy only `spt_desktop.runtime.WORKER_FILES`. Update the explicit allowlist in `spt_desktop.worker_resources` when adding worker modules. Diagnostics derive the worker filenames from the same list and allow only three additional fixed runtime names. Keep the alignment test green and never recursively package workspace/profile/output directories.
- Desktop `json-first` jobs forward `masa_api_first='all'` to `collect_details`; Desktop DOM jobs keep the existing call contract. Direct-grid evidence, fallback and refusal contracts remain owned by [native-masa.md](native-masa.md).
- The Windows GUI sets the default process-token owner to the token user before creating diagnostics or workspace files. Under the instance lock, normalize only allowlisted generated cache paths with existing WRITE_OWNER/WRITE_DAC access and fully inherited DACLs. Re-submit and verify the exact inherited DACL during file-only ownership changes; never grant privileges, edit ACEs, mutate directory ACLs, follow aliases/hardlinks, or recursively change private workspace/dependency trees. Resource and ready-marker verification remains mandatory before worker execution.
- The GUI owns a **minimal subprocess environment policy** in `spt_desktop.runtime.worker_environment` and `bootstrap_environment`. Do not forward `os.environ.copy()` to the worker, Python probes or uv. Retain only approved Windows OS/profile/temp paths, HTTP(S)/SOCKS proxy, and certificate trust variables; force fixed safe Python startup settings; exclude inherited Node/Playwright/Python debug/preload controls and external uv index/config flags. Synthetic tests must verify unsafe injection denial and supported corporate proxy/CA compatibility. Never log proxy/CA environment values. See [worker environment policy](../worker-environment.md).
- Windows Job Objects must contain suspended children **before** resuming them; uv-created virtualenv Python launchers can spawn an interpreter before Python code runs. Preserve start authorization, cooperative cancellation, 15-second forced owned-tree cleanup and main-thread-only UI callbacks. Success requires terminal COMPLETE, matching exit code, verified output and completed owned cleanup—not a zero exit alone.
- Saved credentials belong only to Windows Credential Manager and exact approved origins. Never print fill exceptions, inherit Playwright credential-debug flags, guess login actions or click generic form-submit controls. Require inspected sign-in intent and no unknown challenge/fields; otherwise manual visible login. No MFA/CAPTCHA bypass.
- Application-owned CLI and desktop download contexts explicitly use browser locale `id-ID` and timezone `Asia/Jakarta`, matching the reviewed Indonesian display/date consumers. Keep service workers blocked and native observer environment checks strict. External reused browsers retain their own environment and unsupported environments use explicit whole-record DOM fallback; never infer the browser locale from the workstation or portal URL.
- Exercise both source and frozen GUI self-tests without real accounts. The Windows CI artifact must be read back by exact run/commit/artifact ID before reporting build success. Do not include private diagnostic logs or local test tax output in artifacts. Preserve source-level COMPLETE/PARTIAL checks and relative Excel links when staging/publishing to Known Folder Downloads.

### Output folder setting

**Pengaturan → Folder Penyimpanan** chooses an existing desktop results folder.
New and older settings without an override use Windows Known Folder Downloads.
**Gunakan Downloads** clears the override when saved. Changing the setting
does not move results or change private workspace storage. The Settings
dialog keeps the account fields and action buttons visible alongside the new
folder controls.

The controller resolves the selected root, including the Downloads default,
and captures its directory identity and each ancestor's identity. Jobs that
publish to that root and the offline workspace inventory reader receive the
snapshot in a private start message before opening any results.
An SPT continuation uses the current authorized results folder and retains
its original private checkpoint folder.
The Windows worker holds that authorized directory chain during
result reads, overwrite and upload consent, and publication. Terminal checking
reacquires the same identities. A missing or replaced directory blocks access
to local results. For an EWS upload already dispatched, invalid local storage
withholds the folder link and preserves the remote outcome and retry caution.
A later change
to the Downloads Known Folder does not redirect an authorized job. The start
message is bounded to 32 KiB of UTF-8 before spawning. Settings refuses reparse
points and folders that overlap the private workspace. Automatic cache pruning
still uses Windows Downloads only.
Storage validation and guard failures retain sanitized exception categories and
numeric OS error codes in local diagnostics. GUI errors omit paths and raw
exception text.

### Coretax workspace

In Qt, one **Kasus Saya** choice selects both the case and the tax year. The
picker lists one entry per detected case year and identifies cases by case
number as well as NPWP. A case without a detected year is visible but cannot be
selected. Account changes
clear the selection. Active jobs lock it until the owned worker has exited.
**Muat ulang** starts a read-only refresh and respects Stop. A verified partial
list remains selectable. Qt reports its partial status and verified case count
in the job dock. A partial read records one `my_cases.list_partial` warning with
the fixed stop reason and counts only; it never records NPWP, taxpayer names,
case numbers, or row values.
If the owned browser observes HTTP 500 on the main-frame GET to Coretax's
sign-in authorization endpoint, the worker stops waiting for login and returns
`BLOCKED` before reading the case grid. The workspace shows the HTTP 500 and
lets the operator start a fresh refresh. The diagnostic records only a fixed
reason and request categories, without the authorization URL or response body.

The native Design B workspace places its four download cards beside **Folder
hasil** at reference widths. Startup uses full cards with visible descriptions
when they fit within the monitor's work area, including the window frame. It
trims spare height and uses compact cards if full cards would require scrolling.
Compact cards keep their title, action, and result status visible. The action
also exposes its description through a tooltip and to assistive technology.
The window can still be resized or maximized. Narrow
windows stack the folder panel below the actions. The body can scroll on smaller
work areas or after resizing, including horizontally when controls need more
width; the progress and Stop dock stays visible. The three buttons under the
download cards share control metrics and equal columns sized from the widest
label. Merge Sedotan SPT exposes its current readiness or blocker to assistive
technology as well as in its tooltip.
**Upload KKP EWS** has a separate preparation panel that explains the send and
confirmation steps.
Source and frozen GUI self-tests check wide and narrow placement and stylesheet
loading, the applied qt-material theme, the visible Stop control during a
synthetic job, and opening Audit Program with its bundled catalog and selected
case-year without starting a worker. The frozen report's `checks` gate includes
`material_theme`, which requires both bundled palettes and their icons.

**Pengaturan → Tema** lists **Terang**, **Gelap**, and any
[developer-bundled themes](../pengembangan.md#add-a-desktop-theme).
The theme field has the same width and expanding policy as the other Pengaturan
inputs. Settings dropdowns use scrollable lists with rows sized from the
current font. Selecting a theme applies it immediately to the workspace and
dialogs and shows a status note. **Simpan** saves the selected theme for the
next launch; it does not apply the theme.
The workspace **Kasus Saya** picker uses the same scrollable, compact-row
dropdown behavior so long case labels do not inflate the popup.
Missing or unrecognized choices use **Terang**. The light palette uses
qt-material `light_blue.xml` with brand blue `#0b66b4`; the dark palette uses
`dark_blue.xml`. Both load from absolute package paths, so same-named files
in the launch directory are ignored. Each palette has a distinct Qt icon
prefix under a private per-process temporary directory removed at exit.
The theme keeps the system font family and strips qt-material's
universal pixel font size, fixed control heights and text transforms: the Qt view
owns widget placement, reflow thresholds, control metrics, and font adjustments
relative to the system font, and `resources/ui/id-ID.xml` owns rendered copy.
Edit the remaining Qt workspace appearance in
[`workspace.qss`](../../resources/ui/workspace.qss) — the scoped domain rules:
card frames, role/status colors, focus rings, the geometry-only control metrics,
and its [`workspace-compact.qss`](../../resources/ui/workspace-compact.qss)
overrides. Restart a source run to pick up edits. Windows packaging embeds
workspace styles and discovered theme files as Python constants and collects
the `qt_material` package data. The EXE needs a rebuild to pick up edits and
does not discover new themes at runtime. Only dependency changes require edits
to `locks/desktop-qt-windows.txt` (GUI stack only; the worker never installs it).

The fork's Qt workspace uses the ZIP's Layout B as its visual reference. Once
the operator selects a case-year entry, **Detail Kasus** shows the selected
case's literal workflow step and **Jatuh Tempo Kasus** from **Tanggal Jatuh
Tempo Tertinggi** (`TopDueDate`). Qt formats the source calendar date in
Indonesian without shifting time zones. Missing, empty, null, and the portal's
`0001-01-01T00:00:00` blank value display as **tidak tersedia**. The picker collapses behind
**Ganti lingkup…**. Folder actions are disabled during an
active job and cleared when scope or storage changes. The status cards use
verified workspace results; the ZIP's example counts and timestamps are
illustrations, not proof of coverage. Folder hasil lists only relative
receipt filenames validated by the offline reader for the selected scope.
It lists no unverified output files. The default `spt_qt.py` launcher
connects Kasus Saya, SPT, MPN, Faktur, Resume, KKP consolidation, KKP Generator,
Audit Program and KKP EWS to the existing controller. The Qt KKP Generator uses its own
verified case picker. It previews the exact worker batch before creation and
lists every selected draft in a default-No deletion confirmation. Catalog
refresh and inventory use their existing read-only modes. Qt Settings uses the shared preferences and Windows Credential
Manager. Changing or deleting the account clears the case selection; changing
the storage folder refreshes the evidence for the selected scope. Qt Settings
also supports [private job maintenance](maintenance.md). Qt consent dialogs use
nonblocking `open()` so polling can continue
while consent is pending. KKP EWS retains the separate My Task case picker,
default-off macro option, and explicit upload confirmation. Resume displays
only verified checkpoint candidates and passes their source identity to the
existing launch guard. After a `PARTIAL` export, Qt offers one continuation
prompt if the background scan reproduces the original certified identity.
The prompt defaults to No. Qt rechecks the result folder evidence before opening
the folder or copying its path. The fork's [Windows package](../ci-dan-rilis.md#qt-windows-package)
ships Qt as `SPTDownloader.exe` with Qt as the only UI runtime.

Qt restores the last admitted **Kasus Saya** list for the same saved Coretax
account at startup without launching a browser. The private workspace
`my-cases.json` preserves row order, workflow steps, available due dates, empty
results, and the partial flag. Restored partial lists show a saved-result
status in the job dock.
**Muat ulang** refreshes the list from Coretax; a failed or stopped refresh
keeps the current list, including when Coretax reports HTTP 500 during sign-in.
The worker binds the result to the saved account only after saved sign-in
succeeds in the fresh, owned headless browser. Visible login and manual
fallback results are session-only, even if no login prompt appeared. Older
cache files without this requirement are ignored. Saving or removing login
credentials clears the snapshot. Cached rows can go stale;
the operator still selects a case and tax year, and jobs still enforce their
normal live access and scope checks.

Qt checks the selected storage root in the background as soon as it has a
case list. A **Folder WP ditemukan** marker identifies cases with exactly one
ordinary `<NPWP> - <Nama WP>` directory matching their literal NPWP, even if
the folder uses an older name. The marker appears on each year entry for the case.
Multiple matches produce no marker. The
marker does not select a case or year, certify files, or enable folder actions.

Qt download jobs (SPT, MPN, Faktur, KKP EWS, and SPT continuation) write
`task-progress/<job_id>.json` in the private workspace when accepted. The
file records the tool, UTC timestamps, progress percentage, and status. It
starts at `RUNNING` and records `STOPPING` when Stop is accepted. The
controller's reconciled terminal event supplies `COMPLETE`, `PARTIAL`,
`ERROR`, `BLOCKED`, or `CANCELLED`. Qt retries a terminal write blocked by a
file permission or sharing error up to five times on its poll timer. Normal
close waits for these attempts. A persistent write failure or force-close
can leave the last nonterminal snapshot. Replacing a scope's
`latest-<scope>.json` pointer is fail-closed: if that replacement fails, the
writer creates `latest-<scope>.blocked`, and consolidation refuses the stale
pointer until a later job replaces the pointer and removes the marker.
Terminal retries are ownership- and generation-bound. Each scope registration
receives a monotonic generation stored in the pointer, blocked marker, and a
private generation counter. The counter is the durable allocation authority:
if it exists but the pointer is missing, invalid, or behind its generation, the
reader refuses the registration. An unreadable or malformed counter, pointer,
or blocked marker fails closed; only an absent record means absent. In a
generation-aware scope, a blocked marker without a valid positive generation is
untrusted and an older retry cannot remove it.
A delayed retry from an older generation cannot replace a newer job's pointer
or remove the newer job's blocked marker. Only the current generation's owner
may repair its own registration, and a newly started scope job allocates the
next generation and may supersede the previous registration. Scopes with no
counter and no generation fields retain the older owner-only behavior. These
files contain no taxpayer fields, worker messages, or output paths. They are
separate from receipts, checkpoints, and published outputs.

SPT, MPN, and SPT continuation also update private references keyed by taxpayer,
tax year, and tool. Consolidation checks the latest referenced task monitor
first. If a monitor exists, it must report `COMPLETE`; a malformed or incomplete
monitor blocks consolidation. If the monitor is absent, the reader falls back
to the scoped files. A completed SPT monitor must reference the job that
captured the full submitted inventory, including when continuation finished
that job.

The desktop launcher renders checked event codes through `event_display.py`.
The copy catalog loader has no dependency on the worker event protocol.

The Windows Qt workflow captures wide and compact synthetic Layout B previews,
checks keyboard activation and Escape, and records opening samples for a
1,000-row selection dialog. It checks startup at a 960 × 510 logical-pixel work
area with all tool and folder actions visible without scrolling. It repeats
those checks at `QT_SCALE_FACTOR=2`.
Forced Qt scale is separate from native Windows per-monitor DPI and screen-reader
acceptance. Opening timings are reported without a flaky pass threshold.

New SPT, MPN and Faktur jobs receive the selected NPWP and year through the private
worker start packet. KKP EWS keeps the separate **My Task** selection filtered
to that taxpayer and year, then verifies the live case scope again. KKP and
Audit Program keep their own verification and consent.
**Lanjutkan unduhan** opens the SPT checkpoint picker from the workspace.
Continuation uses the selected checkpoint's verified scope and source mode.

The results cards distinguish selected SPT receipts, scoped MPN workbook proof,
and verified Faktur audit/workbook bytes. KKP EWS folders remain unverified until
a separate offline receipt exists. Live job outcomes still appear in job status.
SPT receipts do not prove annual coverage.

SPT, MPN and Faktur share one private per-taxpayer/year index:

```text
scope-coverage-<NPWP>-<YEAR>.json
```

The manifest is schema version 2 and contains bounded `spt`, `mpn`, and
`faktur` sections with job identity, state, relative artifact paths, counts,
byte sizes and SHA-256 digests. It is an index, not an authority: the reader
and KKP worker reopen every source artifact and compare current bytes, sizes
and row counts with the manifest. Workers update only their own section under a
scope lock. This preproduction build does not read or migrate the older
`spt-coverage-<NPWP>-<YEAR>.json` version 1 file; a current-build SPT run writes
the v2 SPT section.

Faktur verification reads `Detail Faktur/Audit_Faktur.csv` and, for a complete
audit, `Detail Faktur/Faktur Gabungan.xlsx`. The audit must contain exactly 24
unique month/role rows for 12 months and `Penjual`/`Pembeli`. `LENGKAP` and
`KOSONG` are complete states; `PARTIAL` and `BELUM DIPROSES` make the Faktur
status partial or unverified and block KKP. The workbook must have the reviewed
purchase/sales sheet order, fixed source headers, bounded source filenames,
writer-consistent match statuses and scope-consistent rows.

**Download KKP EWS** sits below **Download SPT**, beside **Unduh detail faktur**.
**Buat KKP Konsolidasi** starts the next row beside the upcoming-feature
placeholder card **Mapping KKP Konsolidasi ke KKP EWS** (**Fitur yang akan
datang**). Arrow labels connect the visible flow SPT -> MPN -> Detil Faktur ->
KKP EWS -> KKP Konsolidasi -> Mapping KKP Konsolidasi ke KKP EWS; each arrow
turns green only when its preceding card step has scoped verified output
evidence, and resets when results are invalidated. Unverified or missing steps
stay neutral. KKP EWS output has no scoped completion proof in the offline
inventory, so its arrow stays neutral; consolidation readiness alone does not
turn the last arrow green. Consolidation
is red and disabled until
the reader verifies full SPT coverage, matching resume-index rows when present,
a complete MPN workbook with matching manifest digest, and complete verified
Faktur audit/workbook coverage for the selected taxpayer-year. It is green when
ready and unavailable during another job. **Download SPT** records the required
latest returns from the complete **SPT Dilaporkan** list before selection. A
verified latest **Pembetulan** satisfies its period without the **Normal**
workbook. Filenames alone, ambiguous latest returns, partial inventories,
wrong-scope proofs, digest mismatches, and contradictory resume-index rows
cannot enable consolidation. An absent resume row does not block an older subset
index.

The reader returns fixed blocker codes rather than raw exception text. Qt maps
the first code to an Indonesian tooltip on the disabled KKP button and badge.
The consolidation dialog locks the selected source folder and asks for a
destination. The offline worker rechecks and holds the resume index, verified
SPT workbooks, complete MPN workbook, and verified Faktur audit/workbook through
publication. MPN row count and held file size, plus Faktur audit/workbook byte
sizes, are compared with the manifest in addition to digests. The manifest bytes
and Faktur digests are included in the consolidation proof digest. PDF
completion remains a separate output gate and is not a KKP template input.

The offline reader rejects ambiguous roots and contradictory tax-period receipts
before enabling **Buka folder hasil**. Workbook inspection stays in the owned
worker. Scope or storage changes clear the visible evidence and discard older
reader responses. Reader exceptions leave results unverified and record a
sanitized warning in local diagnostics. Open Folder rechecks the chosen
storage, exact taxpayer/year and `Detail Faktur` directory identities, and the
names, identities, and bytes of the resume, MPN and Faktur audit/workbook
receipts used for the current result. This includes audit-only partial Faktur
output. On Windows it holds those directories and files until the shell
dispatch or clipboard copy returns.

The panel scope is the signed-in operator's assigned **Kasus Saya** list, with
exact **Jenis Kasus: Pemeriksaan Lengkap di KPP** and **Status Kasus: Diproses**.

The worker opens `/case-management/id-ID/my-cases`, applies exact filters
to each observed list POST, and uses the same document's authenticated
transport for `/casemanagement/api/caselist/mycases`. The grid may wait for
its own Refresh control before it posts its first page; when no natural
request arrives shortly after load, the worker polls for the unique visible
actionable Refresh control inside the grid, rechecks cancellation and the
held request, and clicks with a short bounded normal click only while no
natural request has arrived; an uncertain click fails the refresh. Each
natural request must belong to the pinned document. The worker forwards only
its uniquely marked read. It removes the local prefix from the body and
forwards the exact JSON bytes used to compute the request checksum. The
browser sends its own headers; the worker never reads Authorization or Cookie
headers. The worker rechecks document ownership before supplying the response
to the grid. A same-URL history state update keeps the refresh; a new document
navigation, including a reload at the same URL, and competing list requests
invalidate it.

Only after a list page passes cardinality, total, exact-filter, required-field,
case-number, and canonical unique `AggregateIdentifier` admission may the same
owned document issue read-only
`/casemanagement/api/caseprocessingrequest/getcaseprocessingrequests` queries
for that page's rows. Its `CaseIdentifier` is the admitted list row's
`AggregateIdentifier`; the body uses empty `Filters`, `Rows: 10`, empty sort
fields, `SortOrder: 1`, `LanguageId: id-ID`, and bounded `First` offsets. Each
processing response row must bind `CaseAggregateIdentifier` to the requested
case identifier; a missing or mismatched identity refuses the refresh. The
worker reads the embedded processing-request form's `TaxPeriodCode`, validates
the observed 8-digit DDMMYYYY period shape, and keeps its final four-digit year.
Audit processing requests may carry their `Data` as a JSON array whose items
hold `StartTaxablePeriod` and `EndTaxablePeriod` instead of a form; each of
those period codes is validated the same way.
It follows stable processing totals and offsets and unique
`ProcessingRequestIdentifier` values; short, inconsistent, duplicate, or
over-bound inventories mark the result PARTIAL instead of COMPLETE. Detail
queries run sequentially and honor Stop and document ownership. Year stays
blank when no processing request or valid period is available. Processing
identifiers, full period codes, case identifiers, and detail response values
never cross the panel's private result channel.

The worker streams up to 1 MiB
per page with a read deadline and honors Stop during the read. It rejects
access refusals, invalid UTF-8, ambiguous JSON, identity mismatches, and
document-ownership changes. The exact `CaseStatus` filter value is
`In Progress`. List pagination uses the returned total and the portal's
Next control, plus one same-filter continuation read at the offset after the
last row of a short filtered page when the reported total is still higher. An
empty continuation with the same total reconciles the scan as COMPLETE: the
portal total can include rows excluded by the exact `CaseStatus` filter. A
non-empty continuation, changed total, malformed page, or transport failure
keeps the verified rows PARTIAL. An off-filter, oversized, duplicate, or invalid-identifier
page is not enriched. The five core values cross the job-bound
private channel, in panel order: `MainTaxpayerTIN`, `MainTaxpayerName`,
derived tax year, `CaseNumber`, and `WorkflowStep`. Preserve the four list
values literally and their portal order; the year is derived only from a
validated `TaxPeriodCode`, `StartTaxablePeriod`, or `EndTaxablePeriod` suffix or is blank. Require a 16-digit NPWP,
distinct case numbers and canonical case identifiers, bounded captions,
and nonblank values except the optional year, without control characters.
A populated `TopDueDate` is validated as an ISO timestamp and appended
literally to the private workspace row. Malformed timestamps are rejected.
Five-value rows remain valid without a due date.
A nonblank year must be `YYYY` or comma-separated unique `YYYY` values.
If list or processing inventory cannot be completely reconciled, show
verified rows with an incomplete status. An empty list is verified only
when the bound response reports zero.

Display results after worker exit and cleanup. Cap each refresh at 50 pages
of 10 rows and mark limited results incomplete. Keep case values out of command
arguments, process events, diagnostics, exports, and saved preferences.
Use only normal Coretax sign-in inside the owned browser, including manual
challenges when required.

### Generator case selection

**Pilih Wajib Pajak** runs a fresh owned **Kasus Saya** scan with the same
list scope and admission rules. Audit Program accepts only rows whose
`WorkflowStep` is exactly `Create Audit Program`. KKP uses the full admitted
scope. The worker counts all admitted rows against the source total before
reporting COMPLETE, except when a short page's same-filter continuation is
verified empty with the same total, and enriches only eligible rows with tax
years.
The main-window **Audit Program Generator** button applies that same exact-step
gate before the dialog opens. It is green and enabled only when the selected
scope has `WorkflowStep` exactly `Create Audit Program`; no selection, another
step, surrounding whitespace or different casing shows the red disabled state.
An active worker keeps the green eligible state but disables the button under
the global job lock. The dialog's scope guard remains authoritative for
programmatic activation.

Picker results use the same job-bound private result channel. They carry the
three displayed fields (WP name, tax year, case number) and the exact generator
route built from the admitted row's `AggregateIdentifier`. The controller checks
the route for the requesting generator and consumes the private result once
after worker cleanup. Stop, incomplete scans and failed scans offer no choices.
A verified zero-match scan shows a separate empty state. EWS upload and
download share the picker controls and retain their own EWS **My Task** source.

## Overwrite consent timeouts

Issue #143 overwrite follow-up: classify a time-bounded operator selection
or overwrite request that receives no on-time response as ConsentTimeout
(BLOCKED exit 3), not a tax DOM or network ERROR. Never infer affirmative
overwrite permission, publish without a valid reply, extend the consent
window, or emit private file names/paths. Finite diagnostics distinguish
controller consent.requested, mapped and actually viewable overwrite modal
consent.dialog_presented, confirmed consent.replied, and worker
consent.timeout. A Map event is not proof the operator saw the window;
preserve the existing safe decline focus, cancellation, Stop, checkpoint
and publication guards.
