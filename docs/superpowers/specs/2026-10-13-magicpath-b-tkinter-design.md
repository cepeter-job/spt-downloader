<a id="spesifikasi-implementasi-magicpath-b--tkinterttk"></a>
<a id="spesifikasi-implementasi-magicpath-b-tkinterttk"></a>
# MagicPath B → Tkinter/ttk implementation specification

**Consolidation adjustment, 13 October 2026:** the PR #14 request removed the personal-name footer and the `app.credit` ID; the general subtitle and five other locked texts remain. The active catalog contains 43 IDs. The SPT workbook now contains only form worksheets; Ringkasan/Daftar SPT/Audit are in `resume.xlsx`. The resume may be replaced automatically after verification, while SPT/PDF still require approval.

**Project:** `cepeter-job/spt-downloader`
**Revision:** B-TK-1 · 13 October 2026
**Code baseline:** `be67f5153a07ce100048d67191a02ca1d0fca1db` (`main` after the PR #8 consolidation)
**Visual baseline:** MagicPath component `460285747178659840`, revision `460301118992445440`, `warmly-meadow-4315`
**Status:** specification for review. Direction B and Tkinter/ttk have been selected; this document does not state that implementation, Windows acceptance, merge, or deployment has been done.

[Prototype B](https://designs.magicpath.ai/v1/warmly-meadow-4315) · [Reviewed code](https://github.com/cepeter-job/spt-downloader/tree/be67f5153a07ce100048d67191a02ca1d0fca1db) · [UI/UX guide](../../ui-ux/README.md)

<a id="1-keputusan-implementasi"></a>
## 1. Implementation decisions

Use visual structure B: one work window with a header, four stage markers, a form/progress/result area, a job summary, and a footer. Use real Tkinter/ttk widgets, not React, webview, or SVG images as the interactive interface. Settings and selection/overwrite approval remain separate dialogs.

**Do not copy the prototype's behavior literally.** The code is already further along: the user selects SPT after the inventory is read, file replacement requires approval, Excel is arranged per period, and certain Badan financial/audit PDFs are already supported. Structure B is applied on top of these contracts, not by removing them. Sources: [App][app], [worker][worker], [interaction][interaction], [publication][output], [repo instructions][agents].

Decision precedence: the still-required business/safety boundaries, the latest explicit owner decision, this specification once approved, then the MagicPath visuals and old design notes. Tests that lock owner requests are evidence of baseline intent, not a ban on later explicitly approved changes. Factual conflicts are resolved using code and tests, not mockup wording. The visual values below are design targets, not application measurement results.

This work's boundary is documentation. The next stage requires specification review, a separate implementation plan, then small changes with tests. Figma and Penpot are not development dependencies or acceptance gates.

<a id="2-perubahan-yang-wajib-dibawa-dari-kode-terbaru"></a>
## 2. Changes that must be carried over from the latest code

| Area | Previous B prototype/document | Current baseline contract and decision |
| --- | --- | --- |
| SPT selection | Form went straight to details; instructions said all periods were downloaded too. | Inventory first; initial selection empty; details only for confirmed IDs. Add a visual representation of the existing dialog. |
| List search | Not present in B. | Search tax type, period, model/amendment, or ID. Changing the search clears the selection, including hidden items. |
| Result replacement | Not present in B. | Show the actual folder and all paths to be replaced. Decline/X/Escape means not approving replacement, not continuing with another choice. |
| Meaning of COMPLETE | Easily read as all SPT for the year. | Applies to the approved subset and supported scope. Do not claim all annual SPT were downloaded. |
| Excel layout | One workbook per type; all files flat in one folder. | Period workbooks are in subfolders; Badan uses a sheet per form/amendment. Preserve the full hierarchy and relative links. |
| PDF | B wording rejected all PDFs. | Badan financial/audit report PDFs from supported read links may also be published after verification. BPE/other attachments remain not promised. |
| Application identity | Generic title and checkbox in B language. | Keep the three owner-specific texts, subtitle, and the `Sedot SPT terpilih` button already locked by tests. |
| Runtime | Old notes reference Python 3.11. | The production profile in [runtime][runtime] is CPython `3.14.8`; the redesign does not change pins, dependencies, or the worker allowlist. |
| Acceptance evidence | Reports/README may still call PR #8 a draft. | Historical status is not the latest branch status. Pin the specification to a commit; do not treat old notes as new execution evidence. |

Key source tests: [GUI selection][selection-tests], [requested text][text-tests]. The test counts mentioned in old reports are not used as evidence that this specification or the later implementation passes.

<a id="3-lingkup-dan-hal-yang-tidak-ditambahkan"></a>
## 3. Scope and what is not added

Included: visual structure B; natural text; inline validation; correct stages and metrics; complete/incomplete results; login; the existing selection and replacement dialogs; confirmation for unsaved Settings edits; small-window layout; keyboard, accessibility, and GUI work boundaries.

Retained without expansion: ID search/selection, data sources, Excel/PDF formats, result verification, private consent channel, cancellation, login origin allowlist, Credential Manager, and CLI. Source: [AGENTS][agents].

Not included: multiple-NPWP queues, parallel work, history, GUI resume, retry of only failed SPT, new location selection, dark mode, JSON-first capture, PDF generator, or toolkit migration. There are no empty buttons for these features. Existing PDF and SPT selection are **not new features** in this redesign work.

<a id="4-alur-dan-inventaris-permukaan"></a>
## 4. Flow and surface inventory

```text
Form → Persiapan → Autentikasi [↔ login manual di browser]
     → Inventaris → Pilih SPT → Rincian pilihan + PDF yang didukung
     → File Excel dibuat → Publikasi [↔ persetujuan ganti file]
     → Verifikasi controller/cleanup → COMPLETE | PARTIAL

Daftar teramati kosong → jalur kosong worker, tanpa pilihan otomatis.
Stop → sedang menghentikan → terminal yang disahkan controller.
Pengaturan → simpan / cek login / hapus login adalah cabang terpisah.
```

The four markers stay concise: **Masuk ke Coretax · Daftar SPT · Mengambil rincian · Hasil unduhan**. The second marker covers inventory and selection; the fourth covers Excel, publication, and replacement approval. The change from “Hasil Excel” to “Hasil unduhan” accommodates the existing PDF output. Markers are not navigation buttons. When the form is still idle, no stage is running yet.

| Surface ID | Required content and variants | Implementation |
| --- | --- | --- |
| B01 | Empty/filled form; NPWP error; year error. | Main frame. |
| B02 | Preparation, authentication, manual login action. | Status panel in the same work area. |
| B03 | Reading inventory and temporary counts. | Status panel; do not equate scan count with unique IDs. |
| B04 | Select SPT: not yet selected, selecting, filter with no results, list being populated, expired request. | `Toplevel` + `Treeview` + two scrollbars. |
| B05 | Fetching details; processed/complete/uncertain counts. | Progress panel. No separate PDF progress without event data. |
| B06 | Excel file finished being created; publication/cleanup not yet done. | Progress panel; result cannot be opened yet. |
| B07 | Replace result: long folder/path, file list, approve, decline, request no longer valid. | `Toplevel` + path list. |
| B08 | COMPLETE, empty COMPLETE, PARTIAL with/without output, CANCELLED, BLOCKED, ERROR. | Result panel in the work area. |
| B09 | Stop requested / close application while active. | Stopping panel and close-confirmation dialog. |
| B10 | Settings normal, dirty, save failed, delete login, all login-check results, check being cancelled. | `Toplevel`; small dialog only for decisions. |
| B11 | Folder missing / failed to open folder; application already running / startup failed. | Native message with appropriate actions. |
| B12 | Compact layout and long text for the whole family above. | Reflow/scroll, not other business functions. |

This list replaces the assumption that the old 36-mockup package already covered all the latest code. B04/B07 and the PDF/period result context must receive visual evidence during implementation; there is no claim that MagicPath already contains them.

<a id="5-pemetaan-layout-dan-widget"></a>
## 5. Layout and widget mapping

<a id="51-jendela-kerja"></a>
### 5.1 Work window

```text
Tk root — titlebar Windows asli
└─ shell: ttk.Frame (grid, satu baris konten elastis)
   ├─ header: Title.TLabel + subtitle + tombol Pengaturan
   ├─ stage_strip: empat kelompok label, tanpa tab stop
   ├─ workspace: area yang dapat digulir bila tinggi tidak cukup
   │  ├─ content_slot: FormView | ProgressView | ResultView
   │  └─ ScopeSummary: NPWP, tahun, jumlah pilihan bila diketahui
   ├─ action_bar: aksi untuk state aktif, tetap terjangkau
   └─ footer: results_label yang diminta
```

The owner's long header text stays one real `Title.TLabel`, wrapping to the available width. The Windows caption and heading content must match exactly. Do not hide the heading behind the caption, replace it with B slogans, or enlarge the window minimum to cover layout problems. `results_label` appears exactly once. Contract source: [test_desktop_requested_text.py][text-tests].

The form, progress panel, and result panel are created once and their visibility swapped with `grid_remove`/`grid`. The summary retains the NPWP/year accepted at `start`, not fields that can change during the job. Only values from the active job may enter the summary.

<a id="52-ukuran-dan-reflow"></a>
### 5.2 Sizes and reflow

| Parameter | B-TK-1 target |
| --- | --- |
| Regular window | 1120 × 800 DIP as design size, bounded by the screen work area. |
| Two columns | Client width at least 960 DIP: summary about 244 DIP, gap 24 DIP, main area takes the rest. |
| Compact | Below 960 DIP, the summary moves above the main area; it is not removed. |
| Single-column form | If content width is below 560 DIP or the actual text does not fit. |
| Stage markers | Four columns; in compact becomes 2 × 2, without reducing font size. |
| Spacing | 4/8/12/16/24/32 DIP; shell padding regular 24–32, compact 16. |
| Controls | Target height 40–44 DIP, at minimum following font height + native padding. |
| Selection table | Dialog target 920 × 600 DIP if the work area allows; content/columns may scroll in both directions. |
| Settings/replacement | Size follows content and work area; the button row is not outside the viewport. |

Breakpoints are a desktop adaptation of B, not a CSS copy. DIP values are not directly treated as Tk pixels. Use one centralized scale helper based on measured effective DPI; do not scale point fonts and pixel sizes twice. Record Windows scaling and Tcl/Tk patchlevel in runner evidence. Process DPI awareness changes are made before root creation and only if truly needed and tested; do not change it mid-session.

Keep the geometry request tests 540 × 390 and 900 × 700, then add 640 × 560 and 1120 × 800 to the agreed matrix. Actual sizes may adapt to content needs as in the baseline, but must fit the work area. On a short work area, scroll the content rather than forcing a minimum beyond the screen. Do not pass clipping tests merely by making the window larger than the screen.

Use `grid` for relationships between groups, `pack` only inside different containers; do not mix the two geometry managers on the same parent. `<Configure>` updates wraplength/content width with a 75 ms debounce and one pending callback. Preserve focus, input content, valid selection, and a reasonable scroll position on reflow. `Canvas` may be the viewport for a scrolled widget frame, not a place to draw fake buttons/fields. Tables use native `Treeview` scrolling.

<a id="53-komponen-konkret"></a>
### 5.3 Concrete components

| MagicPath element | Tkinter/ttk | Contract |
| --- | --- | --- |
| Header/card | `Frame`, `Label`, `Separator` | Hierarchy, spacing, readability; not mandatory shadow/gradient. |
| Input | `Entry` + `StringVar` + helper/error `Label` | NPWP stays a string; permanent label. |
| Browser/site dropdown | `Combobox(state='readonly')` | Browser label differs from internal value, site from allowlist. |
| Primary/secondary | `Button` + style map | Real disabled/focus states, not color changes alone. |
| Stage strip | Number/name labels + text status | Cannot skip selection/verification. |
| Progress | `Progressbar` determinate/indeterminate | Numbers from the controller; do not fabricate progress animation. |
| Metrics | State-bound `Label` | Unknown data is not filled with zero. |
| SPT/path list | `Treeview`, `Scrollbar` | Source IDs are not used as Tcl item IDs. |
| Settings/consent | `Toplevel.transient` + grab + focus restore | `WM_DELETE_WINDOW`, Escape, Stop handled according to dialog type. |
| Details | Disclosure frame + restricted read-only labels/text | Safe technical status; not a payload dump or tax log. |

Use the available Windows ttk theme; do not replace it with a third-party toolkit to make corners identical. Some native style options do not follow all CSS colors. Readability, focus, and disabled states matter more than pixel-perfect radius/shadow. API references: [Tkinter][tkinter] and [ttk][ttk].

<a id="6-batas-modul-dan-api"></a>
## 6. Module and API boundaries

Keep `App(root, workspace, controller=None)` as the integration point and test dependency injection. The action methods `start`, `stop`, `settings`, `selection_dialog`, `overwrite_dialog`, `on_event`, `open_result`, and `request_close` do not disappear just because views are split. Keep widget handles still used by self-tests, or migrate their tests explicitly in the same PR without reducing the contract.

| Module | Assigned responsibility |
| --- | --- |
| `spt_desktop/app.py` — existing | Coordinator of actions, controller, active operations, dialog lifecycle, Tk scheduling, and state/view integration. Do not move worker authorization to the renderer. |
| `spt_desktop/ui_state.py` — proposed | Presentation state and pure event mapping; does not import Tk, output filesystem, Playwright, or openpyxl. |
| `spt_desktop/ui_copy.py` — proposed | Text IDs, named templates, browser caption mapping; no new i18n framework. |
| `spt_desktop/ui_theme.py` — proposed | Named fonts, style map, spacing/scale, layout rules. Values are not copied into every view. |
| `spt_desktop/ui_views.py` — proposed | Work-area widgets and incremental updates; dialog builder functions may stay close to the App lifecycle until there is a real need to split them. |

These four new modules are responsibility boundaries, not an order to create generic interfaces, event buses, dependency containers, or a class for every label. Additional splits happen only if the code that actually emerges requires them.

The controller API stays: `start(npwp, year, browser, headless)`, `start_login_check(origin, account, browser, headless)`, `poll()`, `stop()`, `close()`, `read_request(event)`, and `respond(kind, request_id, payload)`. GUI text does not require new event fields. The return value of `respond` must be honored: `False` is not successful approval. Source: [controller][controller].

The minimal presentation state holds `operation`, `job_id`, `view_state`, `stage`, `percent`, NPWP/year snapshot, optional counters, terminal status, validated output, and the consent context currently shown. Selection details are kept only as long as needed. Login status and last export result are separated so a login check does not overwrite the export result summary.

`controller.active`, job/request validity, and the controller terminal remain authoritative. The reducer does not create a “done” boolean from percentage. A job change clears counters, errors, consent, and old local decision reasons. Keep only required context, not whole payloads/tax records in global state.

<a id="7-pemetaan-event--state--tindakan"></a>
<a id="7-pemetaan-event-state-tindakan"></a>
## 7. Event → state → action mapping

| Evidence/trigger | Display state | Required behavior |
| --- | --- | --- |
| Not started | `idle` | Form active, no stage running, Start available according to validation. |
| Invalid input | `form_invalid` | Does not call the worker; field errors and focus on the first error. |
| Start accepted, setup event | `preparing` | Indeterminate; NPWP/year/Settings locked; Stop available. |
| `progress`, stage `authentication` | `authenticating` | “Memeriksa akses ke Coretax”; the stage alone does not prove login succeeded. |
| `login_required` | `login_required` | Instructions to move to the browser, with no button that approves login itself. |
| `progress`, stage `inventory` | `inventory` | Counters match inventory meaning; do not treat as total SPT count. |
| Active `selection_required` | `awaiting_selection` | Dialog opens once; progress numbers are held, not made to rise while waiting for the user. |
| Selection answer received by controller | `selection_submitted` | Close dialog; store the number of selections actually approved; wait for detail events. |
| `progress`, stage `details` | `capturing` | `processed/total/verified` belong to the subset. PDF is within this job, with no fake PDF counter. |
| `progress`, stage `export` | `exported` | Event arrives after the workbook is created/verified; text “File Excel sudah dibuat”, not a claim of currently creating an unobserved stage. |
| `progress`, stage `publish` | `publishing` | 99% is not complete. Result cannot be opened. |
| Active `overwrite_required` | `awaiting_overwrite` | Exact folder and file list; safe default action; no timeout means approval. |
| Overwrite approval received | `publishing` | Still waits for the controller; clicking approve does not yet mean files were replaced successfully. |
| Overwrite decline received | `cancellation_pending` | Wait for terminal; do not show success or run another export. |
| Stop in an active state | `stopping` | Stop sent once, dialog invalid, Start/Settings stay locked until terminal. |
| Terminal `COMPLETE` from controller | `complete` | Open validated output; clearly applies to the current selection. |
| COMPLETE + empty-scope evidence | `empty_complete` | “Tidak ada SPT yang ditemukan”; not an empty search-filter result. |
| Terminal `PARTIAL` | `partial` | Warning; open results only if validated output is available. |
| Terminal `CANCELLED` | `cancelled` | No success; available checkpoints are retained; starting again is not a resume. |
| Terminal `BLOCKED` / `ERROR` | `blocked` / `error` | Safe title and relevant actions; do not guess causes not provided structurally. |
| `login_check` operation | `login_*` | Separate path; all percentages zero/no export output; do not enter download-result state. |

Priority: job/operation mismatch → ignore; stopping/closing or terminal → must not open new consent; active consent → waiting state; the rest → normal progress. Old callbacks must not stop a new job. Pending callbacks are tokenized with job/request and view generation; delayed read/render results are rechecked before being applied.

Current transport limits: event lines at most 16,384 characters; 32-character hex `request_id` only for consent; large payloads read from private messages, at most 16 MiB; controller queue 128 events. Do not put private SPT/path lists on stdout/stdin for the view's convenience. Sources: [controller][controller], [interaction][interaction].

`Progress` gives weights authentication 5, inventory 5–20, details 20–90, export 95, publish 99, and 100 only for COMPLETE. Do not recompute percentages in the GUI. In inventory, `processed/total` is inventory-unit progress, not the selected-SPT denominator; `scanned` is not automatically the unique ID count. In details, show “SPT diproses”, “Lengkap”, and “Belum pasti lengkap” with the `processed - verified` difference only if all counters are valid. Missing values stay unknown; do not retain the inventory denominator as the detail denominator. Source: [events][events].

Terminals do not carry all counters or the output manifest. Retain the last valid counters from the same job; do not read Excel or `run.json` on the main thread to fabricate an additional summary. If count data is not yet available, hide that metric. An empty display requires a COMPLETE terminal and `0/0` detail evidence from a valid empty path; network errors/empty filtered lists do not qualify.

<a id="8-dialog-pemilihan-spt-kontrak-rinci"></a>
## 8. SPT selection dialog: detailed contract

The dialog retains the columns **Jenis pajak · Masa pajak · Normal / pembetulan · ID SPT** from observed metadata. Cell values stay literal. Do not merge different amendments, normalize IDs, or replace source labels with guesses.

Initial selection is empty, the **Sedot SPT terpilih** button disabled. Multiple selection uses Ctrl/Shift and `Treeview` keyboard navigation. Search applies casefold/trim to the search query only; this rule is not applied to NPWP. Every filter change clears all selections rather than keeping a hidden selection. After the filter changes, show the hint “Pencarian berubah. Pilih lagi SPT yang akan diunduh.” when there was a prior selection. Selection clearing is already locked by baseline tests; the post-filter hint is added copy. Source: [selection tests][selection-tests].

Dialog summary: “{selected} SPT dipilih · {visible} dari {inventory} SPT ditampilkan.” All numbers come from valid payloads and row models. Distinguish “Tidak ada SPT yang cocok dengan pencarian” from “Daftar ini tidak memuat SPT yang bisa dipilih.” There is no default select-all and no empty submit.

Run `read_request(event)` through the controller, not by reading view-constructed paths. `record_id` is mapped to a local IID, for example `record-17`; Tcl characters in source IDs are not executed. On confirm, send only `{'selected_ids': [...]}` to `respond('selection', request_id, payload)`, in inventory order. The selection snapshot must actually still be visible and selected in the latest filter generation.

X, Escape, and **Hentikan unduhan** cancel the job without approving the selection. Initial focus is on search. Stop/terminal destroys the dialog, releases the grab, and discards callbacks/traces. One request cannot open a second dialog or be answered twice; foreign requests do not replace the active dialog. Callbacks from an old dialog are only closed, and do not affect later work.

The worker gives a 600-second consent deadline. The view does not reset it on filter/resize and does not turn timeout into a default choice. Help text may mention a limit of up to 10 minutes, but must not show an exact countdown from an estimated event-arrival time. A timeout may currently arrive as a generic ERROR; without a structured reason code, do not claim a definite timeout cause.

For large lists, insert/filter rows incrementally via `after` with a render generation. While rendering is incomplete, submit is disabled; each batch checks job/request/cancel. Do not truncate record counts to look fast. Start with batches of at most 100 rows or 8 ms of callback work, then measure on the runner. Private payload limits still apply. Large JSON reads in baseline callbacks are a static risk to measure, not evidence of an observed hang. If over budget, use one scheduled I/O path in the controller with job/request-tagged results; no Tk in the reader thread, no path access without validation, and all checks before sending consent are still redone. This optimization does not change the IPC format.

<a id="9-dialog-penggantian-hasil-tidak-ada-persetujuan-tersirat"></a>
## 9. Result replacement dialog: no implied approval

Use the `files` and `folder` payload already read by the controller. Show the actual folder and every path to be replaced, including PDFs if listed. The list scrolls in both directions; paths are not reduced to basenames that could hide subfolder differences. Do not scan Downloads from the view or pick the “newest” folder yourself.

Core copy:

> **Ganti hasil sebelumnya?**
> File di bawah akan diganti seluruhnya dengan hasil pilihan kali ini. SPT lain yang sebelumnya berada dalam file yang sama tidak ikut dipertahankan. File lain yang tidak tercantum tetap ada.

**Jangan ganti** receives initial focus and sends `{'overwrite': False}`; Escape/X equals that choice. **Ganti file tersebut** sends `{'overwrite': True}`. Alt+S remains immediate Stop, not approval. Only the controller/worker writes the answer and starts publication. The current worker always sends a folder for overwrite requests, but the baseline dialog validator still accepts payloads without a folder. B-TK-1 specifies a presentation hardening: a payload without folder context must not open a destructive approval action. This is a change to be tested, not a claim of baseline behavior. Old fixtures without a folder need updating or to be used only to test the decline path; do not weaken approval for the sake of fixtures.

Approval replaces files wholesale, **not a row merge**. Other period files that are not replaced remain; the new `resume.xlsx` indexes only the current processed selection, not re-index all old files in the folder. Both must be explained without promising the whole folder is homogeneous/new. Folder identity checks, file hashes, paths, rollback, and post-consent replacement remain the responsibility of [output.py][output] and are not changed by the view.

Failed/stale answers are not retried automatically. When a decision cannot be sent, the App follows the existing safe cancellation. Do not say “file sudah diganti” before a successful terminal. Do not offer a new-folder alternative that the GUI does not support.

<a id="10-hasil-excelpdf-dan-batas-klaim"></a>
## 10. Excel/PDF results and claim limits

COMPLETE requires a valid terminal event, matching exit code, valid output, and the application's own cleanup to finish. `os.startfile` uses only paths passed by the controller. Folder-open error handling is distinguished: folder no longer exists versus folder exists but Windows failed to open it. Do not guess replacement paths.

| State | Title and actions |
| --- | --- |
| COMPLETE | **File Excel sudah siap**. Body: “Hasil untuk SPT yang dipilih sudah disimpan dan diperiksa.” Buttons **Buka folder hasil** and **Unduh SPT lain**. |
| PARTIAL with output | **Hasil unduhan belum lengkap**. Body: “Ada data yang belum bisa dipastikan lengkap. Lihat lembar Audit di resume.xlsx untuk rinciannya.” Button **Buka hasil sementara**. No success checkmark. |
| PARTIAL without output | Same title; explain there is no result folder to open yet. Open button unavailable. |
| Empty COMPLETE | **Tidak ada SPT yang ditemukan**. State NPWP/year; open summary only if valid output is available. |
| CANCELLED | **Unduhan dihentikan**. “Data sementara yang sudah dibuat tetap disimpan di komputer. Mulai lagi akan menjalankan unduhan baru.” |
| Replacement decline ending in CANCELLED | May add “Penggantian file tidak disetujui” from the job-bound local decision; do not use this reason for other jobs or to cover up ERROR. |
| BLOCKED/ERROR | Safe message; does not state a complete result. Back/settings buttons if the operation is no longer active. |

Correct result information:

> Simpan seluruh folder hasil beserta subfoldernya. Jangan mengganti nama file agar tautannya tetap berfungsi. PDF laporan keuangan/auditan Badan ikut disimpan jika tersedia melalui tautan yang didukung dan lolos pemeriksaan. BPE dan lampiran lain belum termasuk.

This sentence describes a conditional capability, not a claim that a particular PDF was downloaded successfully. Do not show PDF counts, taxpayer names, actual file lists, or PDF percentages if that data is not available under the presentation contract. Attachment metadata is not proof that PDF bytes were saved. The overwrite path list only proves a replacement plan, not a publication result.

Retained layout: `resume.xlsx`; `SPT_Badan.xlsx`; `SPT Masa 21/SPT_21_<masa>.xlsx`; `SPT Masa Unifikasi/SPT_Unifikasi_<masa>.xlsx`; `SPT Masa PPN/SPT_PPN_<masa>.xlsx`; and other observed type workbooks. Period names come from the source; the view does not form its own names. PDF paths follow the backend declaration, not guesses. Detailed contracts: [AGENTS][agents], [baseline README][readme], [publication][output].

<a id="11-teks-final-dan-pengecualian-milik-pemilik"></a>
## 11. Final text and owner exceptions

The main language uses short, natural, specific sentences. The terms `worker`, `cleanup`, `job_id`, `request_id`, `COMPLETE`, and `PARTIAL` are not the primary guidance. Status codes may appear under **Lihat rincian**. Do not put developer instructions or prototype watermarks into the production application.

The following texts are **locked**, including capitalization and punctuation:

| Presentation ID | Text |
| --- | --- |
| `app.title` | Coretax SPT downloader : kalau bisa ribet, kenapa dibikin gampang |
| `settings.background.label` | jalankan proses sedot di background |
| `results.location_hint` | Hasil Sedot berada di folder Downloads Windows |
| `app.subtitle` | Coretax → Excel · for personal use only |
| `selection.confirm` | Sedot SPT terpilih |

The first three texts are locked by the [requested text tests][text-tests], the subtitle is covered by the self-test, and the selection confirm is used by the [GUI consent tests][selection-tests]. Do not “humanize” these texts again by removing the deliberately requested humor. Humor is not extended to errors, data-loss warnings, or replacement consent.

The following catalog is a delta against the B-copy-2 catalog; old IDs are reused when the meaning is the same, and IDs are not created from sentence content.

| ID | B-TK-1 text/template |
| --- | --- |
| `form.title` | Masukkan NPWP dan tahun pajak |
| `form.help` | Setelah daftar muncul, pilih SPT yang ingin diunduh. |
| `form.npwp.label` | NPWP (16 digit) |
| `form.npwp.help` | Ketik 16 angka, tanpa spasi, titik, atau tanda hubung. |
| `form.npwp.error` | Isi NPWP dengan 16 angka (0–9), tanpa pemisah. |
| `form.year.help` | Gunakan tahun pajak, bukan tahun pelaporan. |
| `form.year.error` | Gunakan 4 angka, dari 1900 sampai 2100. |
| `action.start` | Mulai unduh |
| `action.stop` | Hentikan unduhan |
| `action.open_result` | Buka folder hasil |
| `action.open_partial` | Buka hasil sementara |
| `action.new` | Unduh SPT lain |
| `action.details` | Lihat rincian |
| `selection.title` | Pilih SPT yang akan diunduh |
| `selection.summary` | {selected} SPT dipilih · {visible} dari {inventory} SPT ditampilkan. |
| `selection.no_match` | Tidak ada SPT yang cocok dengan pencarian. |
| `selection.filter_reset` | Pencarian berubah. Pilih lagi SPT yang akan diunduh. |
| `download.details.body` | {processed} dari {total} SPT sudah diproses. Kelengkapan {verified} SPT sudah diperiksa. |
| `download.exported.title` | File Excel sudah dibuat |
| `download.publish.title` | Menyimpan hasil unduhan |
| `download.complete.title` | File Excel sudah siap |
| `download.complete.body` | Hasil untuk SPT yang dipilih sudah disimpan dan diperiksa. |
| `download.partial.title` | Hasil unduhan belum lengkap |
| `download.stopping.title` | Menghentikan unduhan… |
| `download.cancelled.title` | Unduhan dihentikan |
| `download.error.title` | Unduhan belum berhasil |
| `overwrite.title` | Ganti hasil sebelumnya? |
| `overwrite.decline` | Jangan ganti |
| `overwrite.confirm` | Ganti file tersebut |
| `settings.origin.label` | Situs login |
| `settings.account.label` | Nama pengguna |
| `settings.password.help` | Kosongkan jika tidak diganti |
| `settings.background.help` | Jika memungkinkan. Browser tetap muncul saat perlu login. |
| `settings.check` | Cek login |
| `settings.cancel_check` | Batalkan cek |
| `settings.delete` | Hapus login |
| `settings.dirty.title` | Perubahan belum disimpan |
| `login.unverified.title` | Password belum bisa dipastikan |

Templates check named parameters and their value types; a missing key is a tested presentation defect, not a reason to show an exception to the user. SPT-related counters are not concatenated with percent strings. The raw source texts in the table are not translation objects.

Old labels such as `Mulai`, `Cek Kredensial`, or `Buka Hasil` that are not the three special texts may be changed according to the catalog. Tests/self-tests asserting those labels must be updated together with the view to assert the function and new text; do not delete tests just so a wording change passes. If the technical hint “Setup Python/uv otomatis saat Mulai.” is moved to details, explicitly change the placement contract while keeping the setup information and evidence for the three special texts.

<a id="12-pengaturan-dan-login"></a>
## 12. Settings and login

Tab order in the dialog: situs login → nama pengguna → password baru → browser → checkbox background → Simpan → Cek login → Batalkan cek bila aktif → Hapus login → Tutup. Domains come from `ALLOWED_ORIGINS`, not free URL input. Microsoft Edge/Google Chrome captions are mapped to `msedge`/`chrome`; stored values do not change.

`dirty` comes from comparing values with stored preferences plus a nonempty new password. Typing and then restoring the original value does not leave a false dirty state. Changing the browser must not be considered saved just because the combobox closed.

A successful Simpan does not prove the password is correct. An empty password retains the entry per the storage contract; account changes requiring a new password get a message near the field. Do not promise an atomic transaction between Credential Manager and the preferences file. If either write fails, the dialog stays open, the status does not say everything was saved, and login status remains unchecked. Deletion applies only to the selected origin, not the portal account, other-site logins, or result files.

Cek login is available only when there is no other operation, not dirty, and a valid nonempty account is stored. During a check: edit/Simpan/Hapus controls are locked; Batalkan cek is active; no export. X/Escape requests cancellation and waits for the controller to finish before closing the dialog. Previous export results are not lost or changed into check results.

| Login status | Title and meaning |
| --- | --- |
| Not tested | Login belum dicek. |
| Active | Mengecek login… Trying once with the stored account. |
| `LOGIN_OK` | Login berhasil. The stored account/password was actually used and access was verified. |
| `LOGIN_UNVERIFIED` | Password belum bisa dipastikan. This does not mean the password is wrong. |
| `LOGIN_MANUAL` | Perlu login di browser. Do this when starting the download. |
| `LOGIN_BLOCKED` | Login belum bisa dicek. Check the login site and account. |
| `LOGIN_ERROR` / `ERROR` | Cek login belum berhasil. Check the intranet connection and browser. |
| Cancel request | Membatalkan cek login…; not a view-made CANCELLED terminal. |
| `CANCELLED` | Cek login dibatalkan. No SPT were downloaded. |

SSO, timeout, or other causes are not guessed through message substring matching. If there is no safe reason code, use the generic title in the table. Safe worker messages may appear as details, but are not made into a new protocol. Sources: [auth][auth], [controller][controller].

Closing idle Settings with changes opens the **Perubahan belum disimpan** dialog: Simpan, Abaikan, Kembali. Escape/X on the confirmation means Kembali. Simpan only closes after all required saves succeed. This is a UX improvement not yet in the baseline, not a claim the code already implements it.

<a id="13-keyboard-fokus-dan-aksesibilitas"></a>
## 13. Keyboard, focus, and accessibility

Focus order follows reading order after reflow, not the incidental widget creation order. The form starts focus on NPWP. Invalid submit preserves text and focuses the first error. Progress changes do not steal focus. After results finish, move focus to an available result action only on an explicit transition, not every event; do not take OS focus from a login browser in use.

Alt+M remains start; Alt+S remains Stop; Alt+P Settings; Alt+C login check. Because S/C are not letters in some Indonesian labels, show shortcuts in help/details and do not underline the wrong character. Enter on form inputs follows the same start guard; Enter/Space on a button activates the focused button. Do not install a global Return that could approve overwrite while focus is on a table or other field.

Escape/X semantics are distinguished: SPT selection → cancel job; overwrite → false answer; Settings during check → cancel check then wait; dirty confirmation → back; delete/close-application dialog → safe choice. Dialogs restore focus to the still-alive trigger; if the trigger is disabled, use Stop when a job is active or NPWP when idle. Dialog callbacks/traces/after are cleared before destroy and before the next job.

Targets: normal text contrast 4.5:1, large text and relevant components 3:1; states not by color alone. Use system colors in High Contrast. The 40–44 DIP control-size target is a product decision, not a claim of a universal Windows requirement. Reference [WCAG 2.2][wcag] is used as a visual reference; native accessibility must be tested separately.

Visible labels and HTML tags in MagicPath do not prove readable name/role/value/focus in Tkinter. Test Narrator/NVDA and UI Automation inspection on Windows, especially label-input relationships, selection/table, disabled states, dialogs, and status messages. If a critical control is unreadable, record it as an accessibility blocker; do not claim compliance or silently change toolkits. Focus and keyboard principles: [Microsoft][keyboard].

<a id="14-performa-lifecycle-dan-kerahasiaan"></a>
## 14. Performance, lifecycle, and privacy

The GUI does not import Playwright, openpyxl, `coretax_exporter`, or `spt_desktop.output`. All workbook/PDF parsing, result file hashing, login, and download stay in the worker. Setup does not run just from opening the application. Source/frozen GUI stays thin; new UI modules are not added to `WORKER_FILES`. Sources: [runtime][runtime], [AGENTS][agents].

Keep the `after(100, ...)` polling loop as the initial baseline, update only changed properties, and have only one active indeterminate-progress timer. Job/dialog changes cancel relevant pending callbacks. Do not use `sleep`, nested `update()` to wait for the worker, or blocking loops in callbacks. The Tk event model requires short handlers; reference [Python][tkinter].

**Proposed budget, not yet measured:** p95 action/cancellation feedback ≤100 ms on the synthetic harness; p95 render callback ≤16 ms with list batching; p95 startup no more than 10% over baseline on a comparable machine/runner; idle GUI working set does not grow more than 10 MiB; after 100 synthetic cycles, no growth in widget, trace, callback, or leftover thread counts. Measure warm/cold start and the GUI separately from worker/browser. Inter-runner noise is not used as a regression/pass claim; set tolerance from repeated measurements.

The 15-second worker cleanup deadline is not the total GUI close ETA: reader/EOF are still drained by the controller. Temporary data may not have been created on an early failure; the message must say “yang sudah dibuat”, not guarantee a checkpoint always exists.

NPWP, taxpayer name, SPT IDs, output paths, and PDF/Excel contents remain private data. They may be visible in required local windows, but must not enter telemetry, public logs, PRs, MagicPath, public CI snapshots, or automated help payloads. Presentation details are only safe status/stage/counters; keep at most 100 concise status entries if detail history is truly needed, not all events. Do not add cloud analytics.

<a id="15-matriks-penerimaan-implementasi"></a>
## 15. Implementation acceptance matrix

All rows are future criteria, not test results at specification writing. Synthetic fixtures; behavior tests use the public API and visible effects. Existing test family names are referenced from the [baseline report][report] and reviewed files, not a claim that every new scenario already exists.

| ID | Case | Required evidence |
| --- | --- | --- |
| AC01 | B shell and three special texts | Caption, one real Title.TLabel, results_label exactly once, preference-bound checkbox; source/frozen report actual text. |
| AC02 | NPWP/year input | Leading zeroes preserved; Unicode digits/spaces/separators/two-digit year rejected; no auto-correction or worker start. |
| AC03 | Double start | Click/Enter/Alt+M does not create a second job; fields locked during active work. |
| AC04 | Setup/auth | Indeterminate without ETA; manual login has no “sudah login” button that approves the session itself. |
| AC05 | Counters and 99% | Inventory units do not become SPT total; details use subset; missing field is not zero; 99% does not open output. |
| AC06 | Initial selection | List populated but not selected; submit disabled; payload never automatically “all”. |
| AC07 | Search | Filter clears selection; hidden IDs not sent; no-match differs from empty inventory. |
| AC08 | Literal IDs | Tcl-character IDs treated as data; rows use local IID; ID order follows inventory. |
| AC09 | Consent once | Duplicate requests/clicks produce at most one answer; invalid payload gets no approval. |
| AC10 | Stale consent | Stop, terminal, close, new job, delayed filter/render, or `respond=False` does not reopen/approve the dialog. |
| AC11 | Consent deadline | Timeout does not mean select-all or overwrite true; GUI does not reset the deadline. |
| AC12 | Exact overwrite | Folder and all paths visible; PDF shown too if present; no folder means no approve; safe action gets focus. |
| AC13 | Decline replacement | Button/X/Escape sends false; old files not republished; status waits for terminal, not success. |
| AC14 | Replace semantics | Replaced files not claimed as merge; other files remain; new index only the current selection. |
| AC15 | Final result | COMPLETE/PARTIAL only from controller; invalid output cannot be opened; subset selection stated. |
| AC16 | Empty scope | Only an observed empty path + COMPLETE produces empty-success; error/empty filter is not empty-success. |
| AC17 | PDF | No promise all PDFs fetched or fabricated counters; metadata alone is not called a download; PDF contract still passes. |
| AC18 | Stop/close | Stopping differs from CANCELLED; cleanup/EOF finishes; old callbacks do not stop a new job. |
| AC19 | Dirty settings | Simpan/Abaikan/Kembali, Escape, changes restored to initial values, and save failure has the correct state. |
| AC20 | Login check | Separate operation, all login states mapped, SSO/timeout not wrong password, no export or change to previous export results. |
| AC21 | Storage | Credential Manager/preferences/delete failure injection produces no false success; password does not appear in test output/logs. |
| AC22 | Result folder | Distinguish missing folder from failed open; do not guess location or change job status. |
| AC23 | Reflow | Regular/compact, long labels, long paths, DPI 100/125/150/200%, text scaling, and multi-monitor; no minimum beyond work area. |
| AC24 | Keyboard | All actions have a keyboard path; safe focus; Tab order after reflow matches visual; clean grab/restore. |
| AC25 | Assistive technology | Table/field/modal/result name/role/value/state checked on Windows; shortcomings not covered by screenshots. |
| AC26 | Lifecycle/performance | 100 synthetic cycles without UI resource leaks; latency/working set measurements follow budget and recorded machine. |
| AC27 | Output contract | Period layout, output split, numeric/raw values, PDF capture/publication, collision, overwrite, and rollback regressions do not weaken. |
| AC28 | Distribution | Source/frozen build, resource allowlist, exact run/commit/artifact-ID readback; do not equate docs-green with product acceptance. |

Keep the test families `test_desktop_selection_gui.py`, `test_desktop_selection_transport.py`, `test_desktop_consent_lifecycle.py`, `test_desktop_selected_capture.py`, `test_desktop_overwrite.py`, `test_desktop_overwrite_safety.py`, `test_desktop_requested_text.py`, `test_desktop_login_check.py`, as well as `test_period_layout.py` and `test_financial_*.py`. Add pure tests for state/copy and widget tests for the B differences; do not only test prototype HTML strings.

**Mandatory execution policy:** per [AGENTS][agents], pytest, product imports, Tk/browser fixtures, source/frozen self-tests, builds, and EXE are GitHub-runner-only. Locally only document/source/AST and hash/metadata checks are allowed, not runtime evidence. Do not change workflows, rulesets, coverage, or artifact verification to get GREEN. Follow the [development guide](../../pengembangan.md) and [CI/release](../../ci-dan-rilis.md) on the implementation branch; pin exact head for every claim.

Manual Coretax/Excel/UI acceptance remains postponed until the consolidated changes are ready. This document does not start a live portal or request real tax data. Plan authorized acceptance after the combined implementation, rather than treating runner fixtures as a substitute.

<a id="16-urutan-implementasi-setelah-review"></a>
## 16. Implementation order after review

| Slice | Change scope | Gate |
| --- | --- | --- |
| 1 — State, copy, and shell | Minimal presentation modules, tokens/native styles, locked header, form + summary + stages. | AC01–05; controller API and protocol unchanged. |
| 2 — Selection and replacement | Apply B visuals to existing dialogs; search/selection stays explicit; expiry/stale/folder binding stays safe. | AC06–14 and AC18; consent/overwrite regression. |
| 3 — Progress, results, login | Latest subset/PDF copy; valid results; dirty/error Settings; login-check separation. | AC15–22; no fake data/counters. |
| 4 — Reflow and accessibility | Small windows, DPI, keyboard, native accessibility, evidence-backed batching/performance. | AC23–26; do not hide critical information. |
| 5 — Regression/distribution | All output contracts, source/frozen, exact artifact, then approved manual acceptance. | AC27–28; separate release decision. |

This is an order of change slices, not an implementation plan of approved execution steps. Do not redo the Python migration or create a new backend just because of React prototype filenames. Choose reviewable PR sizes; record the acceptance IDs touched and the evidence still missing.

<a id="17-pemeliharaan-spesifikasi-dan-drift"></a>
## 17. Specification maintenance and drift

When adding a feature, use the [feature template](../../ui-ux/checklist-fitur.md): user needs, flow/state changes, available data, button effects, privacy limits, tests, and acceptance. List the code commit and MagicPath revision compared. Documentation must distinguish: already in code; specified display changes; UX improvements not yet implemented; and prototype behavior that is not a production contract.

The B-TK-1 drift decisions that must be consistent in companion documents: no longer “semua masa otomatis”; no longer absolutely excluding all PDFs; results not always one workbook per type; preserve humor/special texts; consent API and Escape/X semantics follow baseline; COMPLETE only for the subset. Update `docs/ui-ux/README.md`, the language catalog, and status patterns together with the specification so the two active guides do not conflict.

When `main` moves, compare at minimum App/controller/interaction/worker/output/runtime, consent/text tests, and output/PDF changes before implementation. B does not need redesign if only CI changed; but event/selection/output changes must be reconciled before writing code.

<a id="18-bukti-dan-batas-dokumen-ini"></a>
## 18. Evidence and limits of this document

Baseline sources and tests and MagicPath B TSX/CSS source were read. Saved MagicPath previews were inspected for visual structure; there is not yet interaction testing of all states in a browser, application measurement, or Windows testing in this specification work. No MagicPath or product code was changed. The specification provides decisions and test criteria, not a claim that implementation already works.

The UI baseline has blob `6fdae0910c3883ae9f7fa6b7e0f647020a0d520f`; controller `1d4c15b61e2071688ae82b29e6a85c1ada2a1dea`; interaction `a431e63ca8674bc620f9f53585bf1ecb6c2d2aba`; worker `bf184f0692e0be3efc2db52f823fa0acf0c39baf`; events `05f1816c21a2592f46f23170114149d049525751`; runtime `fdba1701a57dea6769813f3927a26078df409147`. These are source identities, not build results.

**Next decision:** review B-TK-1, especially the prototype adjustments for SPT selection, replacement consent, PDF, and locked texts. Once approved, derive the first slice into an implementation plan and runner tests.

[app]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/app.py
[controller]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/controller.py
[interaction]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/interaction.py
[worker]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/worker.py
[events]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/events.py
[output]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/output.py
[runtime]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/runtime.py
[auth]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/spt_desktop/auth.py
[agents]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/AGENTS.md
[readme]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/README.md
[selection-tests]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/tests/test_desktop_selection_gui.py
[text-tests]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/tests/test_desktop_requested_text.py
[report]: https://github.com/cepeter-job/spt-downloader/blob/be67f5153a07ce100048d67191a02ca1d0fca1db/docs/superpowers/reports/2026-10-13-feature-acceptance.md
[tkinter]: https://docs.python.org/3.14/library/tkinter.html#threading-model
[ttk]: https://docs.python.org/3.14/library/tkinter.ttk.html
[wcag]: https://www.w3.org/TR/WCAG22/
[keyboard]: https://learn.microsoft.com/en-us/windows/apps/design/accessibility/keyboard-accessibility

