# Desktop runtime and UI

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Public update notification boundary

Public update announcements are **informational-only**. Fetch only from
user-approved exact `https://divine-hill-13fc.punzer4.workers.dev/` Worker
root. Never use Cloudflare Pages or `/latest.json`. Operator manually
deploys four-field release JSON only after CI/review, verified source-main
release publication and distribution acceptance. Never advertise PR builds,
unreviewed source commits, OneDrive credentials, private metadata or
download links from public Worker metadata. Sole exception is owner-approved
fixed in-app destination, an organization-shared folder in owner's personal
OneDrive within organizational tenant, **not** a SharePoint team-site library.
Microsoft 365 controls folder access. URL visible in source/distributed
binaries. Loss of owner account, sharing or folder location requires
separately reviewed migration. GUI says only `update tersedia`,
offers **Update** (opens fixed organization-permissioned SharePoint
folder in user's browser) and **Close** (dismisses). Never auto-download,
run installer, call GitHub/Graph clients or mutate Coretax/worker network.
Check updates off Tk's thread using bounded no-redirect HTTPS JSON GET,
strict source-build identity validation, no source tax data and idle-only
notifications. Failed checks never block jobs. Keep synthetic offline
tests and frozen GUI self-test gates. See
[update notification contract](../update-notifications.md).

## Selection and consent

Selection dialog offers All, Pemb. Terakhir, SPT PPh 21, SPT Unifikasi and PPN checkboxes.
Checkboxes prepare visible selections only. Require explicit confirmation.
Selection reply contains only confirmed SPT IDs. Compact tool buttons in
main window launch **Unduh MPN**, **Unduh detail faktur**, **Coretax KKP
Generator**, **Download KKP EWS**, **Upload KKP EWS** or **Audit Program
Generator** without separate Tools launcher dialog. **Unduh MPN** and **Unduh
detail faktur** use NPWP and tax year entered in tool's own dialog. **Unduh
MPN** uses only scoped acquisition per [MPN contract](mpn.md) for that year.
**Coretax KKP Generator** uses own case and period fields. **Upload KKP
EWS** uses its case URL and folder dialog and requires private upload
confirmation showing verified taxpayer/year scope and file list before any POST.
SPT PPh 21 matches exactly PPh Pasal 21/26. SPT Unifikasi matches exactly
PPh Unifikasi (case-insensitive full captions). Each combines independently
with PPN and latest-model modifier. Rank whole inventory before
intersecting search results. Use bounded recognized original period/year
syntax, never Tahunan/month display label. Reviewed source codes and full
captions for same period share decision key without metadata changes.
Badan must cover January–December annually. Masa must cover one month.
Month-only numbers require explicit valid source year or matching job-snapshot
year. Keep unsupported periods and contradictory source years manual.
Conflicting year candidates block automatic ranking for both known groups.
Keep tied IDs. Unknown models invalidate automatic ranking for their group
and require manual selection. Filter changes clear presets and selection.
Manual edits clear preset indicators. Sorting preserves them. Preserve
original-order consent IDs, Stop/stale-job guards and empty initial selection.

Audit Program Generator opens nontransient Tk window for local drafts. Editor validates Case Flow link and saves/opens version-1 JSON files. Open only validated links on operator action. [Audit Program](audit-program.md) contract permits one narrow Coretax **Simpan** call after full payload profile review. Until form-read path, reload and code mapping are available, window saves local drafts only. Never call worker or write to Coretax during this phase. See [guide](../audit-program-generator.md).

## Capture-mode dependency boundary

Stdlib-only `coretax_detail_source` owns literal capture-mode validation.
GUI controller must import without loading tax JSON adapter or
worker/browser/Excel dependencies. Keep exact `str`/`dom`/`json-first`
policy, original return value and ValueError text.
`coretax_json.validate_detail_source` remains explicit same-object export.
Keep controller/App local names and backend call-site namespaces patchable.
Re-exporting won't propagate later patches to already bound aliases.
Register common owner in `WORKER_FILES` and verify frozen/managed-worker
resources. Structural boundary provides no measured startup/size improvement
or recovery decoupling. Filesystem, source and completion gates stay unchanged.

## GUI and worker isolation

- Bottom-right bug-report contact uses own 12-point font. Keep wrapping and bottom-right placement. Compact windows reserve enough vertical space for summary and initial inputs. Retain existing horizontal wrapping measurements. Source/frozen self-tests verify effective font size and actual geometry. Do not enlarge shared caption/status styles.
- SPT selection list uses display-only period captions. Exact case-insensitive PPh Badan displays `Tahunan`. Recognized monthly numbers, same-month period codes and Indonesian month/year captions display month name. Ambiguous periods stay literal. Preserve original metadata, checkpoint/export periods, identifiers, search by source values, original chronology keys and inventory-order consent IDs.
- GUI is thin stdlib/Tkinter launcher. Do not import Playwright/openpyxl into GUI process. Prepare isolated worker with uv and copy only `spt_desktop.runtime.WORKER_FILES`. When adding worker modules, update explicit allowlist and `spt_desktop.diagnostics._RUNTIME_RESOURCE_NAMES`. Keep equality regression test passing. Never recursively package workspace/profile/output directories.
- Desktop `json-first` jobs forward `masa_api_first='all'` to `collect_details`. Desktop DOM jobs keep existing call contract. [native-masa.md](native-masa.md) owns direct-grid evidence, fallback and refusal contracts.
- Windows GUI sets default process-token owner to token user before creating diagnostics or workspace files. Under instance lock, normalize only allowlisted generated cache paths with existing WRITE_OWNER/WRITE_DAC access and fully inherited DACLs. Re-submit and verify exact inherited DACL during file-only ownership changes. Never grant privileges, edit ACEs, mutate directory ACLs, follow aliases/hardlinks or recursively change private workspace/dependency trees. Verify resources and ready markers before worker execution.
- GUI owns **minimal subprocess environment policy** in `spt_desktop.runtime.worker_environment` and `bootstrap_environment`. Do not forward `os.environ.copy()` to worker, Python probes or uv. Retain only approved Windows OS/profile/temp paths, HTTP(S)/SOCKS proxy and certificate trust variables. Force fixed safe Python startup settings. Exclude inherited Node/Playwright/Python debug/preload controls and external uv index/config flags. Synthetic tests must verify unsafe injection denial and supported corporate proxy/CA compatibility. Never log proxy/CA environment values. See [worker environment policy](../worker-environment.md).
- Windows Job Objects must contain suspended children **before** resuming them. uv-created virtualenv Python launchers can spawn interpreter before Python code runs. Preserve start authorization, cooperative cancellation, 15-second forced owned-tree cleanup and main-thread-only UI callbacks. Success requires terminal COMPLETE, matching exit code, verified output and completed owned cleanup. Zero exit alone insufficient.
- Store saved credentials only in Windows Credential Manager for exact approved origins. Never print fill exceptions, inherit Playwright credential-debug flags, guess login actions or click generic form-submit controls. Require inspected sign-in intent and no unknown challenge/fields. Otherwise require manual visible login. Never bypass MFA/CAPTCHA.
- Application-owned CLI and desktop download contexts explicitly use browser locale `id-ID` and timezone `Asia/Jakarta`, matching reviewed Indonesian display/date consumers. Keep service workers blocked and native observer environment checks strict. External reused browsers retain own environment. Unsupported environments use explicit whole-record DOM fallback. Never infer browser locale from workstation or portal URL.
- Run source and frozen GUI self-tests without real accounts. Read back Windows CI artifact by exact run/commit/artifact ID before reporting build success. Exclude private diagnostic logs and local test tax output from artifacts. Preserve source-level COMPLETE/PARTIAL checks and relative Excel links when staging/publishing to Known Folder Downloads.

## Overwrite consent timeouts

Issue #143 overwrite follow-up. Classify time-bounded operator selection
or overwrite requests without on-time response as ConsentTimeout
(BLOCKED exit 3), never tax DOM or network ERROR. Never infer affirmative
overwrite permission, publish without valid reply, extend consent
window or emit private file names/paths. Finite diagnostics distinguish
controller consent.requested, mapped and actually viewable overwrite modal
consent.dialog_presented, confirmed consent.replied and worker
consent.timeout. Map event doesn't prove operator saw window.
Preserve existing safe decline focus, cancellation, Stop, checkpoint
and publication guards.