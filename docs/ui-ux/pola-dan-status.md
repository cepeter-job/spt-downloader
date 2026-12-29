<a id="pola-layar-interaksi-dan-status"></a>
# Screen, interaction, and status patterns

[Back to guide](README.md) · [B-TK-1 specification](../superpowers/specs/2026-10-13-magicpath-b-tkinter-design.md)

**Active baseline:** `ecbd9878aa732a379ba94ef848764f9815445003`, 21 October 2026; [existing matrix vs open work](baseline-2026-10-21.md). PR #12, #53 and #58 are merged. The shell, Phase 2 dialogs, mandatory folder context, and filter delay reduction are available. Dirty Settings confirmation and large-list batching remain proposals. The title/status tables are presentation patterns; actual captions are still checked in App/view before revision.

<a id="login-tersimpan-tanpa-pilihan-origin"></a>
## Saved login without origin choice

Settings only asks for account/password, browser, and download options. Navigation still starts from Coretax, then the app waits for a recognized Satu form; the login origin is not chosen by the user. The Windows Credential Manager key for automatic login is always the exact allowed Satu origin. Old Coretax origin preferences are ignored without reading, moving, or deleting their old credentials. If the Satu entry is not yet available, refill account/password through Settings and then Simpan.

**Download SPT** passes the selected identifier to the worker, waits for a recognized form, and matches the credential identifier before filling the form. For saved accounts, the worker uses a new temporary profile so it does not download with an old account session whose identity is unknown. The profile is cleaned up after the browser closes. SSO without credential submission does not prove the selected account; use manual mode if the session identity cannot be associated.

An empty account selects manual mode without reading saved credentials. Clearing the account and then Simpan does not delete the password; deletion still goes through a dedicated button with confirmation. Manual mode can use an existing manual profile. A new, non-empty account still requires a new password. Passwords are not passed via argv or stored in preferences/logs.

Insecure forms/challenges stay manual, CAPTCHA/MFA are not bypassed, and there are no repeated automatic submit attempts. Download login is tested with synthetic browser fixtures; that evidence is separate from real intranet account acceptance.

<a id="form-unduhan"></a>
## Download form

Labels stay visible; placeholders do not replace labels. Settings is not a required step for manual login. NPWP/year are entered in the scope dialog opened by **Download SPT** and are shown again during the process. Existing validation runs on submit/start and places errors near the field; do not claim blur validation exists. Additional validation must not scold the user when they have only typed one digit.

Errors are on the field; focus moves to the first error and the text is retained. Do not remove dots/spaces, fix two-digit years, or strip leading zeros automatically. Click/Enter/shortcut go through the same start guard; one active job.

The main button **Download SPT** uses Alt+M; Stop stays Alt+S. Settings Alt+P. Do not underline the wrong letter; show shortcuts in help. Global Enter must not confirm the replacement dialog without proper focus/action.

<a id="tahap-proses"></a>
## Process stages

The main window does not show the four numbered B-TK-1 stage markers. The current stage remains visible through the progress title, help text, counters, percent, and result panel below. Stage markers were presentation only, not navigation buttons; idle has no running stage yet.

| Evidence/condition | Main title | Important content/action |
| --- | --- | --- |
| Preparation | Preparing the application | Indeterminate, no ETA; internet required if preparing components. |
| `authentication` progress | Checking access to Coretax | Stage alone is not proof that login is ready. |
| `login_required` | Continue login in the browser | Login/CAPTCHA/verification in the browser; continues after access is checked. |
| `inventory` | Reading the SPT list | Counts are still changing; inventory units are not the total selected SPT. |
| `selection_required` | Select SPT to download | One dialog for the active request, initial selection empty. |
| `details` | Fetching SPT details | Counters belong to the approved subset; do not fabricate PDF progress. |
| `export` | Excel file already created | Event appears after the workbook is created/verified. Must not open results yet. |
| `publish` | Saving download results | Waiting for publication and cleanup; 99% is not complete. |
| `overwrite_required` | Replace previous results? | Full folder/file; safe default decision. |
| Stop requested | Stopping download… | The next Stop is locked; wait for terminal, not a view-made CANCELLED. |
| `COMPLETE` | Excel file ready | Results for the selected SPT and supported scope. |
| COMPLETE + valid empty-list evidence | No SPT found | Not an empty-result filter or failed connection. |
| `PARTIAL` | Download results incomplete | Warning and Audit; open only valid output. |
| `CANCELLED` | Download stopped | Temporary data already created remains; starting again is not a resume. |
| `BLOCKED` / `ERROR` | Download cannot continue yet / Download did not succeed | Safe message; specific cause only when available, not a guess. |

Source: [controller](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/spt_desktop/controller.py), [events](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/spt_desktop/events.py), and [worker](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/spt_desktop/worker.py). The view does not create its own success events.

`verified` on details states that capture is complete in the processed group, not tax correctness. `processed - verified` is not the total number of failures. An unavailable counter is not zero; when the stage changes, do not use the inventory denominator as the detail denominator.

Stage-weighted progress remains different from the selected SPT count, remaining time, or percent of a complete document. After the controller receives the selection reply, the detail count already starts at `0/N` with `verified=0` for the approved N; do not start it from inventory size or treat 0/N as failure evidence. The label is **Proses keseluruhan**; details explain its meaning. Do not make numbers rise while waiting for consent or change percents for animation. Terminal does not carry all counters/manifests: keep the last evidence for the same job and hide unavailable metrics.

<a id="pemilihan-spt"></a>
## SPT selection

Five checkboxes above the table set the selection: **All** selects all visible rows; **Pemb. Terakhir** selects the highest correction number per source type and Masa/year, or Normal if there is no correction yet. **SPT PPh 21** covers PPh Pasal 21/26; **SPT Unifikasi** covers PPh Unifikasi; **PPN** covers PPN. The three categories can be combined with Pemb. Terakhir. All replaces previous presets; selecting a category after All narrows the selection. Unchecking the last category clears the selection. Unchecking Pemb. Terakhir restores all active category models, or empty if there are no categories. Manual selection removes the preset indicator; sorting still keeps it. Search clears presets and selection. Correction ranking uses the full inventory before filtering so an old visible model does not replace a hidden latest correction. Full codes and captions for the same Masa are compared together without changing the source; `Tahunan` and short month names are not group identities. Ambiguous Masa/model/year requires manual selection. Checkboxes do not confirm or start fetching details.

Use the native dialog with search and a multi-select Treeview: Jenis pajak, Masa pajak, Normal/pembetulan, ID SPT. The Masa pajak column shows **Tahunan** for the PPh Badan type and Indonesian month names for recognized monthly Masa: numbers 1–12/01–12, the `MM` + `MM` + year code with the same start/end month, or a month-and-year caption. Ambiguous ranges or formats remain shown literally. Metadata, checkpoints, export, IDs, and sort keys still use original source values; search accepts both display labels and source text. The source ID is not a widget IID; use local IIDs mapped back to observed IDs.

When the dialog opens, the default display order is **PPh Badan → PPh Pasal 21/26 → PPh Unifikasi → PPN**, then other types. Captions are recognized as whole strings case-insensitively; source text is unchanged. Within each type, ascending year, Masa January–December, then Normal → Pembetulan 1 → Pembetulan 2 and so on following the existing sorting rules. Other types are sorted by caption; equal keys still follow inventory order.

No header click is needed to use the default order. Clicking the **Jenis pajak** header still uses A–Z, then Z–A; filter/clear keeps the active order. The initial list does not select SPT automatically. Filter changes still clear the selection, and confirmation sends selected IDs in the original inventory order—not visual order or export order.

Initially none selected; **Sedot SPT terpilih** is disabled until a valid selection exists. Filter uses casefold/trim query, not changing NPWP. Changing filter clears the selection; do not send a hidden selection. Show selected, visible, and inventory counts. Distinguish a search with no results from an empty inventory.

The highlighted row ID is shown in full in a readonly field; row focus is not selection approval. Alt+J uses the same type-sort action as the header and keeps selection/focus. Enter in search/table or double-clicking a row must not confirm; confirmation requires an action on a valid button.

Confirm uses `controller.respond('selection', request_id, {'selected_ids': [...]})`. The payload is only the visible, confirmed subset. X/Escape/Stop cancels the job without selecting all. Initial focus is on search; Ctrl/Shift and Treeview keyboard remain available.

The request is bound to `job_id`/operation/`request_id`, with only one pending and one answer. Stop/terminal invalidates the dialog before another callback can run. Old callbacks must not approve or stop a new job. Worker deadline 600 seconds, no auto-consent. `respond=False` does not mean the decision was accepted. Source: [App](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/spt_desktop/app.py), [interaction](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/spt_desktop/interaction.py).

**Proposal, not yet implemented:** render/filter batching for large lists. The baseline re-inserts all filter results through a synchronous loop in `selection_dialog.filter_records`; there is no render/chunk-generation worker. If batching is implemented later, do not truncate data; lock submit while generation is incomplete and reject stale results based on job/request tokens. Performance limits and measurements follow the specification, not a claim that the baseline is tested for all list sizes.

<a id="penggantian-file"></a>
## File replacement

Replacing only `resume.xlsx` happens automatically after scope and race verification. If selected SPT/PDF will be replaced, show the exact folder from the request and all paths that will be replaced, including PDFs if any. Do not show only basenames or pick the last folder yourself. Two-direction scrolling is available. **Jangan ganti** is the initial focus; X/Escape equals the answer `overwrite=False`. **Ganti file tersebut** sends `True`. Alt+S remains immediate Stop.

Explain that the file is replaced entirely, not row-merged. Other SPT in the replaced file are not automatically retained. Other Masa/model files that are not replaced remain. For an existing folder that passes verification, `coretax.write_folder_resume` creates a combined index of new results and retained old workbooks; not only the new selection list. The job COMPLETE still applies to the current process selection. If replacement is declined, the old resume is also not republished. After approval, wait for terminal and backend verification; do not immediately show success.

**Already implemented:** the GUI rejects a missing, non-string, empty, or whitespace-only `folder` before creating the approval dialog. Valid folder values are still shown exactly, including literal whitespace; long paths can be checked via the readonly field and scrollbar. File count does not change per-file replacement permission. Stale requests must not stop a new job. Folder/file identity checks, hashes, rollback, and PDF custody remain the backend's responsibility. See `overwrite_dialog` and the `test_desktop_dialog_layout.py` tests; no longer a Phase 2 proposal.

<a id="panel-hasil"></a>
## Results panel

Open folder only uses paths authorized by the controller. COMPLETE requires a valid terminal, matching exit code, valid output, and completed cleanup. COMPLETE applies to the selected subset, not the whole year. Partial results may be opened if the result location is valid, with the incomplete status still visible. Without valid output, the open button is unavailable.

Result hint: “Simpan seluruh folder hasil beserta subfoldernya. Jangan mengganti nama file agar tautannya tetap berfungsi.” The Excel structure is by tax type, source Masa/year, and **literal Model SPT**. All forms in one workbook come from that model only. Source values and relative links remain; different Normal and corrections are not merged in one workbook. Old combined files are verified before choosing a new folder, not silently rewritten or deleted.

Financial/audit report PDFs for Badan may also be saved if available through a supported read link and they pass checks. BPE/other attachments are still not promised. Metadata is not proof that PDF bytes were saved. Do not show PDF counts or actual file lists without valid presentation data. The old sentence rejecting all PDFs is no longer used.

**resume.xlsx** is not a GUI resume capability. Available temporary data is retained on cancellation, but an early failure does not necessarily create a checkpoint. Starting again is a new job.

Missing folder: explain it may have been moved/deleted. Folder exists but fails to open: explain the open failure. Do not create a new COMPLETE status or guess a replacement location.

<a id="pengaturan-dan-login-tersimpan"></a>
## Settings and saved login

Existing widget order: **Username Satu Kemenkeu**, **Username Appportal**, **Password baru**, **Browser**, **Sumber detail SPT**, **jumlah cache job**, checkbox **jalankan proses sedot di background**. The detail source provides **DOM** and **JSON**; a new desktop profile or a missing/invalid mode uses `json-first`, and valid `dom` or `json-first` preferences are retained. CLI/library stays DOM default without an explicit option. **Buka folder log** is already available; the open-folder action does not send its contents to another party. The Satu origin is set by the application, not a free combobox or URL. Helpers explain automatic login and empty/manual account mode. Microsoft Edge/Google Chrome are mapped to `msedge`/`chrome`.

An empty password keeps the entry per contract; account changes that need a new password are explained near the field. Delete login only removes the application entry at the fixed Satu origin (`LOGIN_ORIGIN`), not the user's site choices, portal account, legacy Coretax entries, or the whole Credential Manager. Do not promise atomic transactions between Credential Manager and the preferences file.

Simpan keeps the dialog open and does not start the worker or prove login succeeded. Close Settings then choose Download SPT to use a saved account. There is no Cek login/Batalkan cek button or Alt+C shortcut. Dirty is computed from values compared to saved preferences plus the new password; restoring the original values leaves no false dirty state. Simpan, changing account/password, and Hapus login keep the last export result.

<a id="dialog-dan-fokus"></a>
## Dialogs and focus

| Trigger | Title | Choices and Escape/X |
| --- | --- | --- |
| Close while download active | Hentikan unduhan dan tutup aplikasi? | Kembali; Hentikan dan tutup. Escape/X = Kembali. |
| Delete login | Hapus login yang disimpan? | Batal; Hapus login. Escape/X = Batal. |
| Close Settings or app with changes | Perubahan belum disimpan | Simpan; Abaikan; Kembali. Fokus awal Kembali; Escape/X = Kembali. |
| SPT selection | Pilih SPT yang akan diunduh | Sedot SPT terpilih; Hentikan unduhan. Escape/X = Stop. |
| Replacement | Ganti hasil sebelumnya? | Jangan ganti; Ganti file tersebut. Escape/X = false. |

The overwrite dialog gives initial focus to **Jangan ganti** when the button
becomes visible. It transfers focus from its owner window without forcing
focus away from another application. Return approves only when **Ganti file
tersebut** has focus. The Stop button cancels immediately without additional
confirmation. Dialogs return focus to a still-valid trigger; progress does not
steal focus. After terminal export, App moves focus to Open result if available,
or Start download, not an Entry that can scroll out of the viewport. Clear
grab, traces, and after callbacks before destroy/next job.

Changes to browser, account, detail source, background preference, or new password require a **Simpan / Abaikan / Kembali** decision when Settings or the application closes. Back, Escape, and X keep edits and cancel application close. Save closes only after saving succeeds; failure keeps the dialog open.

Windows Credential Manager and preferences are two separate stores. After a password is saved successfully, the password field is cleared immediately; retrying preferences does not rewrite the password. After login is deleted successfully, a preference failure is reported as a deletion that already happened plus preferences still needing save. Abaikan discards unsaved edits but does not undo Credential Manager changes that already succeeded; the dialog states this limit. A deleted account cannot be selected again without a new password.

<a id="aksesibilitas-dan-performa"></a>
## Accessibility and performance

Visible labels and blue focus do not yet prove native accessibility. Test name/role/value/focus through UI Automation, Narrator/NVDA, especially selection tables, inputs, modals, and results. Critical control gaps are recorded as blockers, not as a reason to silently replace the toolkit.

Test DPI 100/125/150/200%, text scaling, multi-monitor, High Contrast, Tab/Shift+Tab, Enter/Space/Escape, and shortcuts. Reflow must preserve scope information; do not approve clipping by using a minimum window larger than the work area. Full normal/compact size at 200% is not yet verified on sufficiently large screens; the available 200% screenshots test clamped and minimum sizes. Do not label this result as full DPI compliance.

PR #58 uses the dialog's own idle callback for initial/content-change mapping, ignores redundant Configure notifications based on the actual viewport size, and still coalesces real resize through the 75 ms callback. No new Tk thread, row batching, or new record-count limit. All callbacks must be cancelled on Stop/terminal/close; do not cancel root timers that do not belong to the dialog.

In the reported synthetic Windows pairs, median filter times for 1/100/1,000 SPT were 4.86/9.55/15.73 ms; median opening remained 137–185 ms and all 40 samples were above 100 ms. Sorting was not consistently faster. The 73.33 ms maximum cancellation applies to that sample, not to all machines. See [PR #58 methodology and evidence](../superpowers/reports/2026-10-21-phase2-performance-evidence.md); these measurements are not Coretax/Excel/PDF throughput.

Measure GUI separately from worker/browser; limit events, status history, row batches, and pending callbacks. Keep baseline polling and incremental widget updates. All pytest, product import, Tk/browser fixture, source/frozen self-test, build, and EXE work runs only on GitHub runners per [AGENTS.md](../../AGENTS.md). Local document checks are not runtime or accessibility evidence.

Consolidated workbook contract: Ringkasan, Daftar SPT, and Audit exist only in `resume.xlsx`. SPT workbooks are separate per Masa/year and literal Model SPT, containing form/tab worksheets for that model only, without administrative banners/headers/footers or hidden administrative sheets. Hyperlinks from resume to forms remain relative.

