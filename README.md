# SPT Downloader

Local application for retrieving Coretax SPT through authorized access and exporting them to Excel. A Windows interface and CLI are available. Data retrieval uses only read navigation, preserves identity and source values, and explicitly records result completeness.

**For contributors:** start with the [development guide](docs/README.md) and [code function map](docs/peta-kode.md). Those guides cover `uv` setup, architecture, testing on GitHub runners, CI, production Python policy, and manual acceptance.

For changes already merged into `main`, the latest test evidence, and open work, read the [project status snapshot 25 December 2026](docs/status-2026-12-25.md). The snapshot is not a list of promised features or a pointer to the latest artifact.

<a id="memakai-aplikasi-windows"></a>
## Using the Windows application

**Feature status:** this code covers SPT selection, separate workbooks for each Masa and literal SPT model, Badan financial/audit PDFs placed directly in the Excel folder, PPh 21/26/PPN/Unifikasi form templates, tax-type sorting, and local diagnostic logging. **JSON** is the default in new desktop Pengaturan; a saved **DOM** selection is still honored. The CLI/library still uses DOM when no mode is given; use `--detail-source json-first` to explicitly select JSON-hybrid. Primary JSON is used only for verified observable formats; unsupported formats use the audited DOM fallback, rather than ignoring identity or authorization failures. Match results and artifacts to the commit/run to be used; the [old integration notes](docs/README.md#catatan-teknis-dan-bukti-historis) are not a pointer to the latest build. Manual/live acceptance remains separate from synthetic tests and builds.

Download `SPTDownloader-Windows-x64-<commit>-python3.14.8-attempt<attempt>` from a successful `main` run of [Build Windows app in this fork](https://github.com/cepeter/spt-downloader-pyside6/actions/workflows/windows-build.yml). Match the commit, run/attempt, artifact ID, and Python profile. Extract the ZIP and run **SPTDownloader.exe**. Builds with `frontend: qt-widgets` in `build-selftest.json` open Qt Layout B. The GUI and worker use CPython 3.14.8 x64/GIL. See [how to verify artifacts](docs/ci-dan-rilis.md#memverifikasi-artifact).

New distributions include `build-info.json` and `distribution-sbom.json` alongside the executable, license, instructions, self-test report, and checksums. Maintainers can promote a verified `main` artifact to a saved release through the [promotion and rollback procedure](docs/promosi-dan-rollback.md); the existence of the procedure is not proof that a release has been published.

The application targets Windows 10/11 x64. Opening the GUI does not require administrator privileges or Python on PATH. A usable portable location is `%LOCALAPPDATA%\Programs\SPTDownloader`. The executable does not yet have an Authenticode publisher signature; checksums and build provenance serve a different function from a publisher signature.

Do not copy `%LOCALAPPDATA%\SPTDownloader` between computers or Windows accounts. This per-user workspace can contain jobs, checkpoints, browser profiles, and private recovery data; move it only through a verified private backup/restore procedure (see [docs/pemeliharaan-privat.md](docs/pemeliharaan-privat.md)), not by copying or deleting the whole folder.

The runtime cache ownership guard runs during normal startup. Run the application normally first. The guard repairs only allowlisted generated cache files owned by **BUILTIN Administrators**, with ordinary inherited DACL and existing `WRITE_OWNER`/`WRITE_DAC` access. Files owned by another user/SID and any directory not owned by the current user, including the workspace root, are still rejected **even when run as administrator**. The directory-specific dialog states that elevation does not repair directories and asks for a non-recursive owner/ACL check. Reinstalling the executable in `%LOCALAPPDATA%\Programs\SPTDownloader` does not reset an existing `%LOCALAPPDATA%\SPTDownloader` workspace.

If the guard rejects cache, use the verified official executable and the same user account; run once as administrator only for cache files that qualify. Do not manually change ownership/ACL to work around a file lock.

1. Open **Pengaturan** if needed. Choose the `msedge` or `chrome` browser, **Sumber detail SPT**, and the background preference. Login always goes through Coretax → Satu; there is no origin choice. Enter the account/password in the Windows dialog for saved login, or leave the account empty for manual login.
2. Click **Download SPT** to open the scope dialog. Enter the **exactly 16 ASCII-digit NPWP** and **four-digit tax year**, then confirm. Spaces, separators, and automatic changes to input are not accepted. Only one application/job may use this dedicated profile at a time.
3. First preparation checks for a suitable runtime or sets up an isolated production CPython in `%LOCALAPPDATA%\SPTDownloader`, then installs dependencies with `uv` and hash verification. Preparation needs package/runtime download access; SPT retrieval needs an authorized intranet connection and installed Edge/Chrome. Setup failures can be retried.
4. Complete CAPTCHA, MFA, or an unrecognized login in the application's visible browser. Automatic login applies only to already-inspected forms and credentials matching the origin. If the session transfer to headless is rejected, the browser stays visible.
5. After the SPT list appears, search by tax type, Masa, amendment, or ID. Use **All**, **Pemb. Terakhir**, **SPT PPh 21**, **SPT Unifikasi**, or **PPN** to prepare the selection. PPh 21 covers PPh Pasal 21/26; Unifikasi is separate. Pemb. Terakhir selects the highest amendment per type and Masa/year, or Normal if there is no amendment. Review the selection then click **Sedot SPT terpilih** to retrieve the confirmed ID details. Closing the selection dialog cancels the job.
6. `resume.xlsx` is updated automatically without confirmation after the scope and old files pass checks. If **selected SPT/PDF files** already exist, check the **displayed folder and the list of files that will be replaced**. **Jangan ganti**, Escape, or closing the dialog preserves all old results and cancels publication, including the resume update. **Ganti file tersebut** approves replacement in that folder. Other unselected Masa files remain stored; `resume.xlsx` indexes every workbook in the folder whose scope was verified.
7. Wait for the terminal status. **100% means COMPLETE for the confirmed selection, after workbook verification, publication, and cleanup of application-owned processes.** Click **Buka folder hasil** (or **Buka hasil sementara** for PARTIAL) only if the result location has been authorized by the controller.

**Stop** requests job cancellation; available checkpoints are still saved as incomplete data. The application closes its owned worker/browser processes; a worker that does not stop is terminated after 15 seconds. Closing the main window while a job is running asks for confirmation. Stale requests or responses do not continue stopped jobs. Previous result SPT/PDF files are not replaced without approval; automatic resume updates still go through scope and race checks.

Checkpoint writes on Stop use a temporary file that is flushed before atomic replacement. If the disk is full or replacement fails, the old checkpoint is retained and the job result stays CANCELLED. Temporary login profiles whose ownership can be verified are cleaned up after application-owned processes end or at the next preparation. Active profiles, the main profile, old folders without a marker, and changed paths are retained; see [private data maintenance](docs/pemeliharaan-privat.md).

### Tools

The main window has direct buttons under **Tools** beside the scope/progress summary. Each tool owns its inputs; **Download SPT**, **Unduh MPN**, and **Unduh detail faktur** each open a scope dialog rather than editable NPWP/year fields on the main window.

- **Unduh MPN** asks for NPWP and tax year in a separate dialog, then retrieves Accounting payments covering the selected tax year. The application uses the Coretax login and asks for confirmation before replacing an old MPN workbook. The desktop defaults to [verified year-scoped acquisition](docs/mpn-period-probe.md#native-scoped-only), with an all-years bootstrap page only, not a full all-years inventory. Missing or contradictory guard evidence stays PARTIAL; there is no automatic all-years rollback.
- **Unduh detail faktur** asks for NPWP and tax year in a separate dialog, then runs an Appportal January–December search for **Penjual** and **Pembeli** with the **Semua** and **Semua Status** filters. Each result contains a **Faktur Penjualan** or **Faktur Pembelian** CSV and a **Detil Objek Faktur** CSV. See `Audit_Faktur.csv` for the results for each Masa and role, including empty or incomplete results.

- **Coretax KKP Generator** opens the case and period editor; any generation or deletion must follow the verified inventory and explicit consent in the [KKP contract](docs/contracts/kkp.md).
- **Audit Program Generator** opens the [editor](docs/audit-program-generator.md) for reference catalog sync, read-only live load, and local JSON draft/template saving. Desktop **Simpan** does not POST the draft to Coretax.
- **Merge Sedotan SPT** fills the bundled KKP Gabungan WP/Pemeriksa template from existing SPT workbooks. Select the taxpayer-year download folder and a new `.xlsx` filename. Missing or unreadable returns are left blank. After the merge, **Yes** opens the saved workbook and **No** dismisses the prompt. See [supported sources and limits](docs/contracts/mapping.md#merge-sedotan-spt).
- **Upload KKP EWS** selects one EWS case from the My Task list and one verified taxpayer-year KKP EWS folder. Review the private file/scope consent before any POST. Uncertain outcomes require read-only reconciliation, never automatic retry; see the [upload contract](docs/contracts/kkp-ews.md#upload-kkp-ews). Packaged live upload acceptance remains a separate operator-confirmed gate.

Fill in **Username Appportal** in **Pengaturan**. Appportal automatic login uses the Coretax/Satu password stored in Windows Credential Manager. The application browser remains available for manual login or completing challenges.

- **Download KKP EWS** logs in automatically and lists active cases from **My Task** in EWS with the WP name and tax year. Select one case and confirm; complete the Satu Kemenkeu login if prompted, then open the results from the application. The 16-digit NPWP and WP name are read from the EWS case page. The tax year uses the start year of the case Periode. If the case Periode label is absent, all verified KKP list rows must have a valid and identical tax year. No folder selection is needed. Like Detail Faktur, KKP EWS uses a shared folder based on NPWP and year. Results are in `KKP EWS/` directly under the year folder. For PARTIAL results, select the same case again. The application verifies old files, adds missing files, and updates monitor.xlsx. COMPLETE results remain protected from replacement. The original `.xlsm` files are in the tax-object folder according to the KKP Generator catalog (Badan, PPh 21/26, Unifikasi, PPN/PPnBM) and are named by Masa Pajak (`<Masa Pajak>.xlsm`), while the original EWS name history (`file name`), `Jenis Pajak`, and `Masa Pajak` are recorded in `monitor.xlsx`. By default the Windows Mark of the Web marker (`Zone.Identifier`) is retained; check the `trust file KKP macro agar bisa dipakai langsung` option in the Download KKP EWS dialog if you want verified `.xlsm` files automatically unblocked after download. Browser mode follows Pengaturan; manual login may temporarily open a visible browser. If any download did not succeed, the status is `PARTIAL`.

Faktur results are in `Detail Faktur\` directly under the shared year folder for the same NPWP. If it does not exist yet, the application creates the folder `Downloads\<NPWP> - <Nama WP>\<Tahun>\`. Re-download is refused if the destination already exists. If the name is not yet verified, the folder marked **Nama WP Belum Terverifikasi** contains only an audit and the result stays `PARTIAL`. The **Keterangan** column shows the search or download phase that stopped.

After download, `Faktur Gabungan.xlsx` contains the **Faktur Pembelian** and **Faktur Penjualan** tabs. Each matches `TAX_INVOICE_NUMBER` and `NO_FAKTUR` exactly for the same year and Masa. Every matched detail row carries the Faktur columns and the names of both source CSVs. Rows without a match or with ambiguous numbers remain visible through the **Status pencocokan** column. Supported amount columns use Excel numbers with accounting display and no decimals. Detail dates and purchase-invoice dates use Excel dates when the source format is valid. Invoice numbers, NPWP, sales-invoice dates, and values with unsupported format or precision remain text.

For `COMPLETE` results, the application reads the Excel back and verifies its rows before publishing only the workbook and `Audit_Faktur.csv` to the result folder. `PARTIAL` results still include the Faktur and detail CSVs that were successfully downloaded according to result identity checks.

If the download stops, reopen **Unduh detail faktur** with the same NPWP and year. With the same saved Appportal account and the browser in the background, the application automatically resumes the Masa and role whose two CSVs passed checkpoint checks. Audit marks reused pairs. The application searches the other combinations again, including previously empty results. If no valid checkpoint is available or login was manual, the application searches all combinations from Appportal. COMPLETE publication with a verified account disables the checkpoint for that account and scope.

**Jalankan browser di background** also applies to Detail Faktur. If manual login is required, the browser window is used only for login and the application verifies the background session before starting the search. **Hapus login** removes both the username and password together from the application store.

<a id="log-diagnostik-untuk-bugfixing"></a>
### Diagnostic logs for bug fixing

Open **Pengaturan → Buka folder log** to view rotated local diagnostics. Logs record phase, duration, status, and error locations without copying SPT/credential data or raw stdout/stderr. See [how to use logs, DEBUG level, retention, and privacy limits](docs/diagnostik.md). Logging is not proof of COMPLETE and does not upload data automatically.

<a id="login-tersimpan"></a>
### Saved login

Save the account and password in **Pengaturan**, close the dialog, then choose **Download SPT** and enter an authorized NPWP and year. Automatic login runs as part of the download through Coretax → Satu. There is no separate button or operation to check login. An empty account uses manual login; CAPTCHA/MFA and unrecognized forms are completed in the visible browser.

Passwords are stored only in Windows Credential Manager, bound to the authorized Satu origin. An empty password retains the old entry; deletion via **Hapus login** asks for confirmation. Preference files do not store passwords, tokens, or cookies. For saved accounts, every download uses a new temporary profile and matches the account before filling the form; an SSO session whose identity is not yet linked to an account is not enough to start an automatic download.

When closing Pengaturan or the application with unsaved changes, choose **Simpan**, **Abaikan**, or **Kembali**. Escape/X on the decision is equivalent to Kembali. A save failure keeps the dialog open. If the login was saved/deleted but preferences failed to write, a message explains that partial result; Abaikan does not undo login changes that already succeeded.

<a id="bahasa-sesi-coretax"></a>
### Coretax session language

SPT retrieval requires an Indonesian (ID) display and a verifiable Indonesian number format. If the session does not match, open Coretax, change the language/number settings, then repeat the download. The application does not change account settings automatically. See the [session language checklist](docs/penerimaan-manual.md#bahasa-sesi-coretax).

<a id="setelah-login-manual"></a>
### After manual login

The route `https://coretax.intranet.pajak.go.id/home/id-ID/` is only a navigation hint. The application opens the known taxpayer search address once, then waits for the `ObjectPermitNumber` control to appear. The homepage alone does not prove authentication is ready. The five-minute limit is a maximum deadline; work continues as soon as the search control is verified. The same mechanism is used after password submission in the download flow without trying the password a second time.

<a id="migrasi-folder-hasil-historis-offline"></a>
## Historical result-folder migration (offline)

Use the tool from a development checkout, not while the application or CLI is
scraping/publishing. This migration copies results from duplicate roots with
the same NPWP and year into a single official root proven by the SPT
resume.xlsx. A folder name alone is not proof that the workbook contents are
correct. Historical runs are kept intact so relative links and old recovery
data are not broken. There is no flattening, source deletion, or automatic
rename.

Dry-run (read-only; the receipt option creates a new private manifest outside
Downloads and the jobs directory):

```powershell
python -m scripts.migrate_historical_output dry-run --downloads "$HOME\Downloads" --npwp <NPWP16> --year 2025 --target-name "<NPWP16> - <Nama resmi WP>" --receipt "$HOME\migration-plan.json"
```

Review the manifest and plan SHA256 locally. The manifest contains private
paths and a checksum inventory; do not upload or commit the manifest.
Case-insensitive name conflicts, different files/folders, invalid receipt
scope, junctions, or unfinished publication staging directories are refused.
Identical units are not copied again; the contents of different folders are
not merged recursively. If using the submission-year basis, state
`--basis submission`.

After all jobs are stopped and the operator approves that plan SHA256:

```powershell
python -m scripts.migrate_historical_output apply --receipt "$HOME\migration-plan.json" --approve-sha256 <SHA256-plan>
```

Each unit is copied to a new staging area on the Downloads volume, flushed,
re-verified, then moved without overwriting (Windows-only activation). If
interrupted, use the same receipt and hash:

```powershell
python -m scripts.migrate_historical_output recover --receipt "$HOME\migration-plan.json" --approve-sha256 <SHA256-plan>
```

Recovery verifies the baseline, all sources and already-installed units;
identical units are skipped, unexpected changes stop the process. Leftover
staging folders are retained for inspection. The migration is copy-only per
unit, not an atomic whole-tree transaction, and does not change AppData
checkpoints. Verify sources and results before considering alias archiving or
further structural changes. This migration does not resolve temporary-name
promotion when no verified official root exists yet, and does not delete
physical source duplicates automatically.

<a id="lokasi-hasil-dan-kerahasiaan"></a>
## Result locations and confidentiality

Downloads is determined through the Windows Known Folder API, including relocated locations, OneDrive, network locations, or non-ASCII names.

| Contents | Location |
| --- | --- |
| Desktop-published Excel set | `<Downloads aktual>\NPWP - NAMA WP\TAHUN PAJAK\` |
| Desktop checkpoints and recovery data | `%LOCALAPPDATA%\SPTDownloader\jobs\<job-id>\` |
| Desktop dedicated browser profile | `%LOCALAPPDATA%\SPTDownloader\profile\` |
| Desktop runtime, packages, and preferences | `%LOCALAPPDATA%\SPTDownloader\` |

The desktop folder identity is the exact-matching 16-digit NPWP, then the tax year; the WP name is a display label. SPT, Detail Faktur, and KKP EWS use the same resolver. If there is one NPWP folder, reuse that folder without renaming it. If there are multiple folders, only one folder whose name is proven by a valid SPT resume.xlsx can be selected; conflicting or ambiguous scope is refused. Historical Resume can be used as scope evidence without changing old results. Temporary-name promotion from Faktur and merging of old folders require a separate verified migration. Source names remain literal in Excel.

Windows treats `CON`, `PRN`, `AUX`, `NUL`, certain `COM`/`LPT` names, and forms with an extension as devices, not files. The CLI and desktop refuse the **final path component** if it exactly matches one of those device names. Tax names such as `CON` remain valid when inside an NPWP-prefixed folder (`<NPWP> - CON`); workbooks still use the `SPT_` prefix. Source names in metadata/Excel are not changed, and refusal does not authorize automatic replacement.

When replacement is approved, the desktop uses the previous export folder shown in the dialog. The application rechecks that folder and files before replacing them; changes since confirmation stop publication.

Workbooks, checkpoints, and profiles are local confidential data. Workbooks are not encrypted. Do not upload those files, cookies, credentials, or screenshots containing taxpayer data to issues, PRs, public logs, or conversations.

The CLI prints only a non-identifying scope summary: the taxpayer identifier is masked in normal console output, while exports, workbooks, and private checkpoints keep the literal value. Captured transcripts remain private data.

<a id="cakupan-pengambilan"></a>
## Retrieval scope

The default selection basis is the **tax Masa/year**, not the filing year. December 2025 SPT filed in January 2026 belong to tax-year 2025 exports. The CLI provides `--year-basis submission` if selection must be based on the filing date.

The application opens `/returnsheets/id-ID/taxpayer-search`, selects the exact-matching NPWP, finds the status list available for that taxpayer, then reads all pages. The observed JSON responses come from the UI navigation itself. `TotalRecords` is reconciled with the read rows; the application does not retrieve authentication tokens or run separate API write requests.

The inventory covers SPT types, Masa, and amendments found in scope. The desktop then retrieves details only for the user's selection and records the count and selected IDs. An empty selection or invalid IDs do not automatically become an all-SPT selection. The same `RecordId` in several status lists is exported once with its occurrence origin recorded. Different amendment IDs remain separate entries. An unprovable year format becomes an error, not a reason to silently discard SPT.

Each detail is opened only through a recognized **View** control. The detail URL must match the taxpayer and SPT identity. Available tabs, read fields, tables, and supported pagination are retrieved; disabled tabs are not explored. Financial/audit report PDF links already visible as ordinary hrefs on a verified Induk Badan can be downloaded via GET on an approved HTTPS origin. Redirects, document-generation controls, HTML, invalid bytes/size/hash, and mismatched scope remain refused or reported PARTIAL. Only PDFs declared COMPLETE and verified are published with relative links on the resume Audit; metadata is not proof that the PDF bytes were downloaded. Other PDF/BPE/attachments, remote PDF generation, and per-row detail dialogs remain out of scope.

**COMPLETE** means the supported page coverage has been reconciled; on the desktop, this result applies to the confirmed SPT subset. This status does not state that all years, documents, or Coretax database objects have been downloaded. Unsupported layouts, failed pages, test limits, or cancellations still limit the result status according to their phase. Read **Ringkasan → Status** and the **Audit** sheet in `resume.xlsx`.

<a id="susunan-workbook"></a>
## Workbook layout

Every full CLI live job retrieves MPN after the SPT details, including when the valid SPT Dilaporkan inventory is empty. On the desktop, choose **Tools → Unduh MPN**. The year follows the **parent tax Masa/year**, so payments from the following year can still be included. Retrieval selects **Debit** under **Menampilkan Debit/Kredit** and **No** under **Tampilkan Transaksi yang Dibatalkan** and **Menampilkan transaksi dengan nilai 0**. The inventory includes only non-cancelled, nonzero-value Debit parents. DOM mode uses the detail view only if the identity and all its precision values match; a parent detail uses the full original JSON when the DOM is incomplete or ambiguous. JSON mode uses the original `list`/`listdetail` XHR responses from the UI's read navigation.

The MPN Audit records Debit coverage and zero-value exclusions, parent/detail counts, selected payments, DOM/JSON sources, excluded details, unresolved items, duplicates and component status. An MPN limit or failure makes the MPN job or full CLI live job **PARTIAL**. `--inventory-only` and offline exports of old captures do not add MPN coverage. Checkpoints and original Accounting responses stay private in the job folder; raw MPN JSON is not copied to the result folder. Existing MPN files enter the replacement approval list.

The new Resume follows the operator template: Ringkasan, Daftar SPT and Audit, with the Total Pilihan SPT label, COMPLETE capture count, dynamic chart and MPN links. The old administrative layout remains verifiable when old results are retained.

| File | Contents |
| --- | --- |
| `resume.xlsx` | Current-process Ringkasan, Daftar SPT, and Audit; the index links to the workbook and the correct detail sheets. On the desktop, the summary states the user's selection. |
| `MPN_<tahun>.xlsx` | Accounting payments from nonzero-value Debit parents with negative detail `Amount` and a year in the parent tax Masa matching the job year. The MPN and Audit sheets are separate from the SPT count. |
| `SPT_Badan_<masa-tahun>_<model>.xlsx` | Normal, Pembetulan 1, Pembetulan 2, and so on have separate files; each file contains all observed forms for that model. |
| `SPT Masa 21/SPT_21_<masa>_<model>.xlsx` | One file per literal Masa and PPh Pasal 21/26 model, one sheet per observed form/tab. |
| `SPT Masa Unifikasi/SPT_Unifikasi_<masa>_<model>.xlsx` | One file per literal Masa and PPh Unifikasi model, one sheet per observed form/tab. |
| `SPT Masa PPN/SPT_PPN_<masa>_<model>.xlsx` | One file per literal Masa and PPN model, one sheet per observed form/tab. |
| `SPT_<jenis>_<masa-tahun>_<model>.xlsx` | The same Masa/model separation for other tax types that are actually captured. |

**Newly downloaded financial report PDFs are saved directly in the same result folder as Excel**, without an `attachments` subfolder. The name `LK_<record-key>_<document-key>.pdf` stays unique per SPT and document; relative links in Audit/proof point to that file. Old captures/proofs are not rewritten or moved. To switch from results with subfoldered PDFs to flat new downloads, the desktop checks historical results then uses the canonical year folder. If the old layout is already in the canonical year folder, publication is refused until the conflict is resolved.

**Normal and every amendment number have their own file.** Masa/model come from the source, sanitized only for filename safety; literal values and leading zeroes are still kept in the proof. Examples: `SPT Masa PPN/SPT_PPN_Januari 2025_Normal.xlsx` and `SPT Masa PPN/SPT_PPN_Januari 2025_Pembetulan 1.xlsx`. This rule replaces the model merging in the old specification.

SPT type/Masa/model workbooks **contain only form sheets**; Ringkasan, Daftar SPT, and Audit are only in `resume.xlsx`. Title/NPWP/year/general-link banners and print headers/footers are not added to form sheets. Source fields, context text, section paths, and table column headers are retained. No Masa/type workbook is created if its data was not retrieved. **Preserve the entire folder hierarchy and do not rename workbooks** so relative links keep working. Result folders can be moved together. Templated forms keep the approved default layout, styles and merges. The generic renderer uses filtered tables/freeze panes. NPWP/ID remain text; verified monetary slots may use Excel numbers according to the rules below.

Checkpoints preserve source values. In Excel, NPWP/ID, leading zeroes and formula-like text remain literal. Monetary slots in supported templates can be converted to Excel numbers only with the id-ID format and verified precision limits; malformed or unsafe-precision text is not guessed or rounded. Summary counts stay numeric. Renderer details and display exceptions are in the [Excel contract](docs/arsitektur.md#kontrak-excel-dan-transaksi-publikasi). Cells exceeding 32.767 characters, unsupported XML characters, or numeric values that would lose precision explicitly stop export. Long page-context text is split across cells without truncation. Only HTTP/HTTPS URLs become active links.

The entire set is written to staging and checked before publication. New SPT workbooks store scope/identity/form/PDF declarations in the nonvisual XLSX document property `identifier`; old workbooks are still checked through their physical header/index/Audit, independently of `run.json`. Resume still proves scope through administrative sheets. Proofs in new output must match the selected capture and its physical sheets; missing, changed, or invalid proofs are refused. Old-result checks support legacy formats but still refuse other scopes. Metadata is neither a digital signature nor a replacement for PDF byte/hash verification. Case-insensitive filename collisions and unknown files are refused. Replacement failures attempt rollback and retain recovery data. A process crash or power loss during multi-file replacement has no atomic-transaction guarantee. Use a new folder when changing scope or recovering a blocked publication.

Desktop replacement works **per approved SPT/PDF file**. Masa/model workbooks listed in the dialog are replaced entirely with the current selection's results. Other unselected model or Masa files remain intact. `resume.xlsx` is updated automatically only after scope/fingerprint/race checks pass, not as permission to overwrite other SPT/PDF files. On desktop publication to an existing folder that passes verification, the new Resume indexes the retained valid workbooks together with the new results. The combined folder index is not proof that old files were downloaded again: the job's COMPLETE status remains for the SPT selected in this process.

New desktop results in Downloads contain only Excel and PDF. Source JSON is still stored in the private job for verification/resume, not copied to the result folder. If old JSON is in a historical run folder, that evidence stays intact during new canonical publication. If old JSON is in the canonical year folder, publication is refused until the conflict is resolved in a verified way; new results stay in the private job.

The desktop validates scope, resume links, and all COMPLETE PDFs from combined historical results before separate-format publication in the canonical year folder. Layout or period-identity conflicts in the canonical folder block publication; no new timestamp folder is created. Old files are not deleted or replaced during this migration. To recreate an old capture through the CLI, choose a **new output folder** via `--from-json ... --output ...`. The old layout is not automatically overwritten or deleted when its filename set differs. Both relative and absolute output paths are supported; move the entire result folder together so its links stay intact.

<a id="memakai-cli-di-windows"></a>
## Using the CLI on Windows

The CLI still uses arguments and checkpoints to determine scope and the output folder. The CLI does not use the desktop's selection or replacement-approval dialogs; ordinary retrieval still processes the inventory within its argument scope, unless limited by the options below.

Install `uv` according to the [toolchain policy](docs/python-314.md), then run **setup.cmd** from this checkout. After setup succeeds, run **run.cmd** to enter NPWP and year interactively. Login is done directly in a separate browser; complete password, CAPTCHA, or MFA there, then press Enter in the terminal if prompted.

`run.cmd` **always opens the CLI's own browser** and no longer checks port 9235 or uses a login session that happens to be active. Reuse via CDP is an advanced option that must be explicitly requested with `--reuse-browser` and a matching `--profile`. Do not expose the debugging endpoint to the network or use a personal profile.

The following example is for **Command Prompt**. Replace `NPWP_16_DIGIT_ANDA` with an NPWP you are actually authorized to access; the placeholder is intentionally not a valid NPWP. Specify a new folder outside the checkout for local data.

```bat
.venv\Scripts\python.exe coretax.py --npwp NPWP_16_DIGIT_ANDA --year 2025 --output "%LOCALAPPDATA%\SPTDownloader-CLI\run-baru" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\profile"
```

<a id="pagination-daftar-spt-di-aplikasi-windows"></a>
### SPT list pagination in the Windows application

**JSON** mode can speed up re-retrieval of the SPT Dilaporkan list for the same NPWP and year. The application uses comparison evidence from the private job cache. If evidence does not exist yet or the list changes, the browser retrieves the list and compares partitions that have more than one page for the next retrieval. **DOM** mode uses the browser path.

<a id="pilot-pagination-langsung-spt-dilaporkan"></a>
### Direct pagination pilot for SPT Dilaporkan

Add `--inventory-only --pilot-direct-pagination` to a new CLI retrieval with a dedicated browser profile. The pilot compares the count, RecordId, and order of each API page with the already-reconciled browser retrieval. See `audit[].direct_pagination_pilot` in `inventory.json`. A `matched` result means all partition pages match. If comparison fails, the verified browser result is still used, including the applicable DOM fallback. The pilot does not speed up this retrieval.

To speed up the next retrieval with the same scope, use `--direct-pagination-baseline "C:\lokasi-privat\inventory.json"` with a reconciled `inventory.json`. A partition qualifies when its pilot status is `matched`, or — reviewed policy — when it is a complete multi-page `json` capture whose rows carry body digests, even without a pilot; a previously mismatched pilot is not a permanent refusal provided the fresh full verification succeeds. The first page is still verified in the browser. Later pages are used directly only if the response and order exactly match that evidence. Data changes or validation failures return the partition to browser pagination. This option can be used with detail retrieval or `--inventory-only`. See `audit[].direct_pagination` for the result; `reason` contains fixed categories explaining the fallback without sensitive data.

The desktop **JSON** mode additionally seeds the direct tail from its own recent reconciled multi-page inventories without a pilot and reuses proven PERIOD filter facts (`period-catalog-cache.json` in the private job) when the portal catalog cache is absent at run start. The desktop tail stays sequential by default; bounded in-page concurrency remains available through `--direct-concurrency`. Cached facts carry filter conditions and catalog bindings only — never inventory rows — and every partition still passes the live filter and digest gates; a filtered partition is certified complete only when a currently verified live catalog agrees at recheck, and any mismatch keeps browser pagination or stays PARTIAL.

Add `--direct-concurrency 2..4` to fetch the verified later pages concurrently inside the page (default 1 = sequential). Validation order and refusal behavior are unchanged; a failed batch may issue up to N-1 extra read requests before the partition returns to browser pagination.

<a id="api-mpn"></a>
### MPN API

To retrieve **MPN only** without downloading the SPT list and details, use `--mpn-only`. Add `--mpn-direct-api` to test the API transport:

```powershell
.\.venv\Scripts\python.exe coretax.py --mpn-only --mpn-direct-api --profile "$env:LOCALAPPDATA\SPTDownloader-CLI\profile-mpn"
```

Enter NPWP and tax year when prompted. Use a new output folder and dedicated browser profile. Without `--mpn-direct-api`, this mode uses the ordinary MPN browser path. Results contain `MPN_<tahun>.xlsx`, `resume.xlsx` and private checkpoints, with no SPT workbook. This mode uses only the parent Masa Pajak; re-retrieval must start as a new job, not `--resume`. `--from-json` remains available to rebuild workbooks offline with the stored original evidence.

For scoped-only CLI acquisition, pass `--mpn-scoped-only` with `--mpn-direct-api` (`--mpn-scoped-only` requires `--mpn-direct-api`), including on a fresh combined SPT+MPN run. Pinned scoped-only startup can POST the reviewed bootstrap without Search/DOM detail on a fresh owned document with no prior list traffic; the list-first transport may then fetch all selected details from verified scoped parents. Without this opt-in, the combined CLI keeps the ordinary all-years acquisition default. Explicit `--mpn-all-years` requires `--mpn-direct-api` and selects the ordinary all-years branch; see [native scoped-only](docs/mpn-period-probe.md#native-scoped-only) for guard and refusal rules.

Ordinary all-years direct API (`--mpn-direct-api` without `--mpn-scoped-only`): use a new live CLI process that includes MPN and a dedicated browser profile. The CLI verifies Cari and one Detail Transaksi through Buku Besar WP, then reads later pages and further details through the Accounting API. The three Buku Besar WP filters remain in effect and the year scope follows the parent Masa Pajak. The result stays PARTIAL if the Accounting response or source has not passed verification. This mode requires a reviewed Accounting provider and does not apply to resume, offline export, or inventory-only.

<a id="eksperimen-api-first-l3-b"></a>
### L3-B API-first experiment

Use `--spt-badan-only --detail-source json-first --l3b-api-first` for a new CLI capture with the application-owned browser. This opt-in mode verifies the first L3-B page and DOM footer against the original response, then retrieves later pages directly through the API without clicking the paginator. Requests must come from a verified document, identity, and query; only the First offset may change. Original responses are still stored by the observer for native projection and checkpoint replay.

If the browser profile stores a previous page size or position, the application checks the initial query and paginator controls on the same table. The application selects size 10 through the UI control, then presses First if still needed, with a 30-second reset limit within the acquisition budget. Every action must produce a new response bound to the document and SPT identity. Initial packets of other sizes are still kept as initialization evidence; the count and all row values at their positions must match the native packet. Those packets are not counted as additional rows. Reset or reconciliation failure refuses the native path. The corporate.l3b_native_pagination log records size, offset, and total; corporate.l3b_native_acquisition records the l3b_native_gate category.

The corporate-l3-v1 native contract still uses 10 rows per page, a maximum of 500 pages or a lower --max-pages limit, a 180-second acquisition budget, at most 8 seconds transport per request, and a 4 MiB body limit. After the seed page verifies, the mode probes one larger page size (100, then 50) and adopts it only when the probe keeps the seed rows, the paged total, and exact original-packet byte equality; otherwise the 10-row plan stays. Tail reads carry 50-250 ms of jitter, and after five measured pages a throughput ETA that cannot fit the remaining budget refuses the native path early (`eta_exceeded` gate) instead of burning it. The 500-row DOM baseline does not extend this native contract. The entire SPT must still pass coverage, projection, registry, and attachment checks. If evidence is insufficient, json-first uses the whole-SPT DOM result, not a mix of JSON and DOM tables. Identity, privacy, authorization-refusal, or Stop violations do not permit fallback.

Read-only in-page POSTs may be repeated by the transport on transient outcomes (timeout, transport failure, HTTP 408/425/429/5xx) with bounded exponential backoff, jitter, and Retry-After honored up to 30 seconds; mutating requests are never retried. This retry is a bounded in-page transport behavior, not a native recovery guarantee: a permanent browser-level request failure (network abort) latches `request-failed`, and L3-B native acquisition then fails closed to the audited DOM fallback or stops; native success across a real network abort or a contradictory retry history is not reconstructed or replayed. The optional `--max-rps RPS` CLI flag applies one shared token bucket to the programmatic direct reads (the transport's retried reads and batched direct-page dispatches; 0, the default, disables it). When the ceiling is enabled, batch dispatches pace sequentially one token per read so the actual request rate cannot burst above the configured RPS; with the ceiling disabled the concurrent in-page fan-out is unchanged. It does not pace DOM navigation, whose pacing stays with the observed UI jitter. Before any direct read, the observer self-calibrates the X-DGT-CODE checksum against the portal's own first POST; a mismatch refuses direct mode early with the fixed `dgt_code_mismatch` reason instead of failing silently later. The CLI summary also prints a `Portal path summary` line counting JSON and DOM pages per source with fallback reasons, so a portal redeploy that silently moves pages to the DOM path becomes visible.

Check detail_source.used and corporate.l3b_native_acquisition in the private checkpoint/log. CLI default remains unchanged. The desktop JSON path has a separate opt-in L3-B attachment-progress pilot (`SPT_L3B_ATTACHMENT_PILOT=1`), not a default expansion. See the [project status](docs/status-2026-12-25.md#live-acceptance) for scope and gaps. This CLI flag is not available for resume, offline, inventory-only, or json-only.

Retirement note: the `--pilot-l3b-direct-api` flag for the DOM-only L3-B comparison pilot has been removed. The parser still recognizes it but refuses it with a migration message before the browser starts. That pilot retrieved a fresh L3-B table through the DOM and then compared it with direct read requests; `--l3b-api-first` is the native API-first acquisition path for `json-first`, not a silent alias. Use `--spt-badan-only --detail-source json-first --l3b-api-first` for native acquisition.
For L9 in the same experimental mode, each GroupType read query is initialized independently to First=0, without changing paginator configuration or browser storage. Only sizes 10 or 50 already observed in that group's original query are used; all other parameters are retained. Valid old pages are retrieved again after reset and must be identical to the original bytes. Empty responses beyond the total are still stored as initialization dependencies (not coverage pages), must precede the new zero page, and their count must equal the group total. There are no added endpoints or reduced identity, authorization, catalog, coverage, projection, and replay validations. The L9 budget is 120 seconds for all groups, at most 8 seconds per request and a 4 MiB response limit. The L9 default mode is unchanged.

L10-A accepts verified original page sizes 10 or 50, with consistent size, sequential offsets from zero, and exact row counts and totals. All original queries and responses remain bound to the document, catalog, and registry; final validation and replay use the same contract. There are no active L10-A request parameter changes.

L11-A also uses original page sizes 10 or 50, consistent per endpoint, and verifies coverage starting at offset zero plus original duplicates. During a Corporate DOM fallback, the total of each L9 group from the verified original response must match the content row count and DOM total. If they differ, the program attempts one inspected paginator reset (First or an alternative 10/50 page size) and rereads the table. Empty groups with an API total of zero may omit the DOM paginator total if the content rows are truly empty and the table is complete; conflicting totals are still refused. Playwright errors during recovery preserve PARTIAL evidence. If it still does not match, the result is PARTIAL; old evidence is not overwritten or mixed with DOM data. Old DOM checkpoints that conflict with L9 evidence are refused on resume. The API-first CLI console shows L3-B progress on the first page, every 25 pages, and the last page; the log stores page counts and safe integer percentages.

In the same experimental mode, L10-A, L4, and the four online L11-A grids use genuinely observed initial requests and retrieve only canonical pages not yet available through read APIs in the same document. Complete initial pages are not resent. The L4 query must also carry PeriodYear from the selected tax Masa and original page size 10/25/50/100/250/500; other sizes are still refused. This mode does not change page size or paginator position, does not mix JSON and DOM, and still uses the original projection contract. Seeds that do not match the contract, including offsets beyond the total, do not authorize direct requests; recoverable refusals still use whole-SPT fallback. A source total that changes within one query is a fatal contradiction, not a fallback. The four online L11-A grids share a 120-second budget; if it is exhausted, fallback applies to the whole SPT. The DOM default and the passive path without flags are unchanged.

Live native baseline #469 at commit 74586a3: 340,51 seconds end-to-end, 525 original responses, L3-B 4.654, L9 184, L10-A 31, L11-A 285 records. Compare later runs with the same scope and configuration, including request count, acquisition time per form, projection, export, and whole-SPT verification results. Do not claim savings based only on request count.

Native speed and success still need to be proven in live acceptance.

<a id="pagination-langsung-grid-masa-dan-pph-2126"></a>
### Direct pagination for Masa and PPh 21/26 grids

A new CLI retrieval with `--detail-source json-first` and the application-owned browser (without `--spt-badan-only`, `--mpn-only`, `--inventory-only`, `--resume`, `--from-json`, `--reuse-browser`, or `--reset-build-pins`) now enables direct pagination for all three grid families by default. New Desktop GUI `json-first` jobs use the same default; desktop DOM mode stays passive. Use `--masa-api-first [ppn|unifikasi|pph21|all]` to select a specific family, or `--no-masa-api-first` to return to the passive `json-first` path in the CLI.

For each reviewed paged grid (the six PPN `loadndvat` grids, five PPh Unifikasi `loadwtr` grids, and seven PPh 21/26 `loadarticle2126` attachment grids), the observer still opens the tab in the browser, verifies headers, groups, and SPT identity, then matches the total in `.p-paginator-current` against the initial packet before retrieving only unavailable offsets through read APIs in the same document. Complete initial pages are not resent. The PPN Induk layout table, Unifikasi Induk `income-taxes` tree, `lc-grid/footer` footer, PPh 21/26 Induk prefill (`onManualClick=false`), and `Branch ID Summary` are unchanged.

Prerequisites: the application-owned browser must use locale `id-ID` and timezone `Asia/Jakarta`; the guard refuses other grids before additional requests. Each grid gets a 120-second budget with a 240-second per-tab upper limit (at most 8 seconds per request, 4 MiB body limit, original page size 10/25/50/100/250/500, and `min(max_pages, 1000)` limit). An exhausted budget is reported as a `budget` gate and uses whole-SPT DOM fallback. All direct responses must match the observer's original packet byte-for-byte and still pass `_pages()`, native projection, and checkpoint replay. Ordinary evidence refusals use whole-SPT DOM fallback; identity, authorization, total-change-within-one-query, original-byte-difference, or Stop violations remain fatal. The `.p-paginator-current` total parser now accepts local thousands separators (`1.234`/`1,234`) on both passive and direct paths; only old rejections changed to accepted. The native JSON projection for all three paged families (PPN, PPh 21/26 attachments, and Unifikasi) uses the global request-offset ordinal (`First + index + 1`), so direct and passive `json-first` runs share continuous numbering across API page sizes; Unifikasi RowNumber keeps its trailing dot (`1.`), while PPN and PPh 21/26 have no dot. Legacy DOM scraping (Desktop GUI DOM mode) is unchanged and reads the portal's rendered per-page counter, so JSON exports can still differ from old DOM-scraped workbooks in this one sequence column with identical tax data; `--no-masa-api-first` keeps passive `json-first` acquisition and the DOM default is unchanged. A matched full-scope benchmark of 48 SPT showed about 25% faster operation with 48/48 verified results.

<a id="diagnosis-kegagalan-startup-cli"></a>
### CLI startup failure diagnosis

If the CLI stops with exit code 1 before inventory, check the phase.failed event in the CLI diagnostic log. The cli_driver_startup, cli_browser_startup, cli_page_startup, cli_navigation, cli_search_probe, cli_authentication, and cli_search_readiness phases identify the failed stage. HTTP status, route category, search-control indicators, and transport_failure category are recorded only if available; unknown means the cause is not yet classified. No private URLs, raw exception messages, credentials, tokens, or payloads are recorded. This diagnosis does not change security decisions. After manual login, the CLI passively waits for the search redirect for up to 15 seconds, without navigation from an external origin. If the browser stays on another Coretax route, at most one search navigation is allowed. Recognized redirect conflicts wait for the final route without repeating navigation. All phases after Enter share a 45-second limit, including navigation, redirects, and search-control verification. Wrong-locale routes and other transport errors remain refused. cli_post_signin_action records already_search, navigate, or redirect_collision without URLs or private values.

<a id="live-test-cli-khusus-spt-badan"></a>
### SPT Badan-only CLI live test

Use `--spt-badan-only --detail-source dom` to limit the **opened details** to SPT list rows whose `Jenis Pajak` is exactly `PPh Badan`. Example:

```bat
.venv\Scripts\python.exe coretax.py --npwp NPWP_16_DIGIT_ANDA --year 2025 --year-basis period --detail-source dom --spt-badan-only --output "%LOCALAPPDATA%\SPTDownloader-CLI\badan-2025-baru" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\profile"
```

For types other than Badan, replace `--spt-badan-only` with `--spt-only pph21`, `--spt-only unifikasi`, or `--spt-only ppn` (`--spt-only badan` is equivalent to the old alias). Each scope retrieves only that type's details, skips MPN, and stores selected IDs that can be continued with `--resume`.

To test **strict JSON** without DOM fallback, use `--detail-source json-only` together with `--spt-badan-only`. This mode is **SPT Badan CLI only**; the GUI does not show the new option. If JSON source coverage is incomplete/unverified, the result stays **PARTIAL (exit code 2)** and the JSON checkpoint is retained, rather than replacing data with DOM values. SPT list metadata, UI form-binding observation, and financial PDF download still use the existing read-only flow; `json-only` limits the **source of SPT detail form/table values**, not the entire browser interaction.

PowerShell example from the checkout root (variables contain the appropriate local values):

```powershell
& ".\.venv\Scripts\python.exe" ".\coretax.py" `
  --npwp $npwp `
  --year 2025 `
  --year-basis period `
  --detail-source json-only `
  --spt-badan-only `
  --output $output `
  --profile $profile
```

Continue that result with `--resume $output --spt-badan-only`; the `json-only` mode is taken from `selection.json`. Always use a new output folder to compare JSON-only, JSON-first, and DOM.

The CLI must still read **metadata of the entire SPT Dilaporkan list** to determine the correct document type. Only PPh Badan records are opened, without retrieving SPT Masa details or MPN. The exact record selection is stored in `selection.json` with the inventory digest and selected source mode before the first View action. If there is no PPh Badan in the inventory, the CLI refuses rather than retrieving another type. A COMPLETE result only indicates that the entire **selected SPT type scope** (in this example PPh Badan) succeeded, not completeness of other SPT types or MPN; `resume.xlsx` still contains the broad inventory audit as context.

To continue this job, use `--resume FOLDER_HASIL
--spt-badan-only` (or `--spt-only jenis-yang-sama`) and the same browser profile. The scope is stored atomically in `selection.json` with the selected IDs and is also recorded in `run.json`; a resume without a scope flag, or with a different type, is refused before the browser opens. A matching resume continues only that type subset and still does not retrieve MPN. Do not manually edit `inventory.json`, `selection.json`, or `run.json`. Use a new result folder for the comparison live test.

<a id="penggunaan-ulang-browser-cdp-khusus-pengguna-ahli"></a>
### CDP browser reuse (expert users only)

**Normal:** use `run.cmd` without `--reuse-browser`; the CLI launches a separate application-managed profile. There is no automatic debugging-port check.

**Advanced option:** in a separate Command Prompt, run Microsoft Edge with a dedicated profile directory and **random port**. The following example uses the standard Edge install location (adjust if different):

```bat
start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --user-data-dir="%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile" --remote-debugging-port=0 --enable-automation --no-first-run
```

After the browser is running, look at the **first** line of `DevToolsActivePort` for the port number, then replace `PORT_DARI_FILE` in the export command with that number. The second line is the browser debugging identity and does not need to be sent to issues or logs.

```bat
type "%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile\DevToolsActivePort"
.venv\Scripts\python.exe coretax.py --npwp NPWP_16_DIGIT_ANDA --year 2025 --output "%LOCALAPPDATA%\SPTDownloader-CLI\run-baru" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile" --reuse-browser http://127.0.0.1:PORT_DARI_FILE
```

This option accepts only an **HTTP loopback origin with an explicit port**, a matching original `DevToolsActivePort` file, a Chromium command line with `--remote-debugging-port=0` and the exact same `--user-data-dir`, and one default context. If any evidence is unavailable, reuse is refused and the CLI does **not** switch to another context. The port must still not be accessible by other devices. This check reduces the risk of selecting the wrong session; it is **not** cryptographic proof if a local process with the same user rights is already malicious.

To continue the same CLI checkpoint:

```bat
.venv\Scripts\python.exe coretax.py --resume "%LOCALAPPDATA%\SPTDownloader-CLI\run-sebelumnya" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile" --reuse-browser http://127.0.0.1:PORT_DARI_FILE
```

Close the CDP browser manually after export. This option is not used by the desktop application.

<a id="checkpoint-dan-pemulihan-cli"></a>
### CLI checkpoint and recovery

`--resume` continues data retrieval from `inventory.json` and matching detail checkpoints. For new desktop jobs, `selection.json` binds the inventory hash, scope, selected ID order, and DOM/JSON-hybrid mode before the first detail is opened. The CLI restores that selection and mode; a conflicting `--detail-source` is refused. Changed inventories and old desktop jobs without a manifest are refused so the selection does not expand. Old CLI jobs without the desktop marker are still supported. That option is different from the workbook name `resume.xlsx`. Valid complete details are skipped, incomplete details are retried.

```bat
.venv\Scripts\python.exe coretax.py --resume "%LOCALAPPDATA%\SPTDownloader-CLI\run-sebelumnya" --reuse-browser http://127.0.0.1:9235
```

`--from-json` rebuilds the entire Excel set offline without opening a browser. Use a new folder so old results remain easy to inspect:

```bat
.venv\Scripts\python.exe coretax.py --from-json "%LOCALAPPDATA%\SPTDownloader-CLI\run-sebelumnya\run.json" --output "%LOCALAPPDATA%\SPTDownloader-CLI\hasil-pemulihan-baru"
```

`--inventory-only` retrieves only the list, so the status is PARTIAL for full detail coverage. `--detail-limit N` limits the number of details for testing; the remaining unretrieved SPT keep the run PARTIAL. `--max-pages` has a default limit of 1000 per list/table; a limit that blocks completeness is reported as PARTIAL. Do not manually edit checkpoints.

<a id="publikasi-desktop-yang-terputus"></a>
### Interrupted desktop publication

Before the first old file is moved, the desktop saves a flushed backup, a private journal, and a `publication-recovery-*.json` notice in the originating job. If the process dies, stop the application then follow the [publication recovery](docs/pemulihan-publikasi.md). Recovery checks scope, directory identity, and all file bytes before changing results; files edited after a crash or redirected paths cause refusal while preserving recovery materials. Multi-file replacement is still not an atomic transaction against power loss or storage-media failure.

| CLI exit code | Meaning |
| --- | --- |
| `0` | COMPLETE for the supported scope. |
| `2` | PARTIAL. |
| `1` | Blocked/failed. |
| `130` | Interrupted. |

Desktop worker protocol codes differ for some statuses; refer to the [architecture](docs/arsitektur.md#status-dan-stop) when changing the controller.

<a id="development-dan-verifikasi"></a>
## Development and verification

Start from the [contributor index](docs/README.md) for setup, testing, architecture, UI/UX, CI and toolchain. Those guides distinguish active instructions from decision archives. CLI and desktop changes are reviewed through PRs toward `main`.

Automated tests and self-tests use synthetic data, with no account or taxpayer data. Their results do not replace [authorized manual acceptance](docs/penerimaan-manual.md).

<a id="lisensi"></a>
## License

The existing license is retained: **GNU General Public License version 3**. See [LICENSE](LICENSE).

