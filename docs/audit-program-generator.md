# Audit Program Generator

Open **Tools → Audit Program Generator**. This nontransient Tk window can be
maximized and uses the same desktop theme as the Coretax KKP Generator.

## Defaults

When the window opens, the editor fills these defaults:

- **Document Version**: `Normal`.
- **Audit Purpose**: `Menguji Kepatuhan` (the only available choice).
- **Start/End Tax Period**: `YYYY-01` and `YYYY-12` from the app's last
  validated SPT scope year (initialized to the current year), not from an
  editable main-form field. Both fields cannot be changed.
- **Working Papers**: the selection is display-only. It follows the loaded
  live record; a blank inbound record is a new blank program and shows the
  catalog default prefill (all 14 working papers). The operator cannot edit
  the selection. Saving a draft or posting still requires at least one
  selected working paper and one position,
  and a chosen working paper without positions surfaces through the pre-post
  validation instead of a hard block. The blank-form allowance is inbound
  only: it permits loading and editing a Coretax form that has no rows, never
  relaxing the outbound validation of a draft save, template save, payload
  build, or post.
- **Positions**, **description rows**, and the borrow-document table: empty.
  Legacy hidden local note fields stay blank.

This matches the Coretax KKP Generator default (`01`-`12` for the same
app-provided scope year, or the current year). The Audit Program tool is
independent of the SPT download scope and case-bound by the Coretax Case Flow
link. Defaults only fill the local draft; the operator can still change other
fields before saving.

Live-acceptance caveat for blank cases: the code now accepts a loaded Coretax
record whose two working-paper selection lists are both empty (a blank form)
and treats it as a new program. The allowance is inbound only — loading the
form and mapping it to an editable draft — while every outbound check (draft
save, template save, payload build, posting) keeps requiring at least one
selected working paper and at least one position. Whether Coretax itself
accepts a first
**Simpan** on such a blank case is NOT proven by the captured evidence. The
change is fail-safe: the editor still refuses to save or post a draft without
working papers and positions, so the worst case is a Coretax refusal reported
as BLOCKED or PARTIAL — never a silent overwrite of existing rows.

## Interface functions

### Window header and status

- The window has no scope/help paragraph above the editor tabs; actions are
  identified by their button labels and the status line.
- **Status line** shows validation messages, draft save/open results, live load
  progress, login requests, and fixed refusal reasons.

The window has seven section tabs in Coretax form order:
**Detail Kasus Pemeriksaan**, **Pemahaman Proses Bisnis Wajib Pajak**,
**Pos-pos SPT yang Akan Diperiksa**, **General and amendment items**,
**Program Uraian Pemeriksaan**, **Rencana Peminjaman**, and **Lampiran**.
Sections are listed as a vertical navigator on the left; the active section
uses the same blue selected highlight as the KKP selector.

### Detail Kasus Pemeriksaan tab

The first tab holds the case link and case metadata.

- **Coretax Case Flow link**: accepts only a validated HTTPS
  `case-management/id-ID/case-routing/{uuid}` link. The link binds the case for
  live load and draft validation. Changing the link after a successful live
  load invalidates the live-data status and disables **Simpan Draft Lokal** until the next
  load succeeds. The input box carries a drop-shadow frame so the primary
  entry stands out from the read-only metadata fields.
- **Document Version**: fixed to `Normal`; the read-only choice offers only the
  `Normal` catalog caption until amendment profiles exist, because every live
  path refuses `Perubahan` and `Perubahan Selanjutnya`. The version is draft
  metadata; live load accepts only the `Normal`/`COMPLIANCE` profile supported
  by the read path.
- **Audit Purpose**: choice `Menguji Kepatuhan`. Prefilled. Draft and template
  validation refuse any purpose that is not a catalog `audit_purposes` entry
  (templates may still leave it empty).
- **Start/End Tax Period**: format `YYYY-MM`. Prefilled and cannot be changed.
  The end period must be the same as or after the start period.

### Pemahaman Proses Bisnis Wajib Pajak tab

- The business-process local note text area and its **Catatan lokal** banner
  are not displayed, and the **Catatan Lampiran** text input is also removed.
  The payload builder never sends the legacy local `business_process` or
  `attachments` values; original Coretax rows are preserved when the payload is
  built.
- The tab contains the **Detail Tujuan Teknik dan Prosedur Pemeriksaan**
  row editor, matching the Coretax form section and its live popup. The table
  shows **Tujuan Kegiatan**, **Teknik Pemeriksaan**, and **Prosedur
  Pemeriksaan** columns for each row and maps to the
  `DetailTujuanTeknikDanProsedurPemeriksaans` collection (`ActivityPurpose`,
  `AuditTechniques1s`, `AuditProcedures1`).
- **Tambah Data / Ubah Data / Hapus Data** manage the rows. The row dialog
  uses the live field labels **Tujuan Kegiatan**, **Teknik Pemeriksaan**, and
  **Prosedur Audit**, with **Simpan** and **Atur Ulang** buttons; the activity
  purpose is required free text, Audit Technique is the same multi-select
  catalog list as the uraian dialog (stored as semicolon-separated draft text
  and mapped back to stable codes in the payload), and the procedure is
  optional free text. Loaded live rows decode into the same editor rows and
  rebuild identically on Simpan. A live load packet carries the active catalog
  digest and is refused when it does not match the editor's active catalog.

### Pos-pos SPT yang Akan Diperiksa tab

- **Working Papers**: multi-select list of 14 working papers, display-only.
  It follows the loaded live record; a blank inbound record (a new blank
  program) shows the catalog default prefill (see the caveat under Defaults).
  The operator cannot change the selection. The selection determines which
  working papers each position may use. Selection
  order is preserved when a draft is saved and opened again.
- **Position table** shows Working Paper, SPT Type, and SPT Position columns
  with extended multi-row selection. It shows the same linked rows as the
  **Program Uraian Pemeriksaan** tab: one position maps 1:1 to its plan and
  uraian row. Adding, editing, removing, or duplicating a position updates both
  tables.
- **Tambah Pos** opens the position dialog for a working paper, SPT Type, and
  SPT Position. **Jenis SPT** is a read-only choice filled from the active
  reference catalog. **Pos SPT** is an editable choice list filled from the
  active catalog's `position_codes` section (merged from the 14 captured live
  `TaxReturnsAccounts*` reference groups) for the selected working paper;
  **Pilih Pos** opens the readable catalog choices for that paper. A repeated
  caption within one working paper is displayed as `caption (code)` so choices
  stay unambiguous, while the stored draft and Simpan payload keep the
  canonical `EWS_<prefiks>_TOTnn_ACCnn` code. The live page options are never
  changed, and a manually typed valid code still passes the shared format rule.
  **Terapkan** validates the row with the same shared rules the payload builder
  uses ? the selected working paper, a catalog Jenis SPT, and a Pos SPT matching
  `EWS_<prefiks>_TOTnn_ACCnn` for that working paper ? and then adds or
  replaces the row; a malformed Pos SPT, an unknown Jenis SPT, or a missing
  field is reported on the dialog error label before the row is accepted. The
  row is stored with the canonical Jenis SPT and Pos SPT codes, never the
  displayed captions; both tables map the codes back to readable labels. The
  Jenis SPT choices follow the working paper's frozen spec: no captured
  per-working-paper restriction exists yet, so every working paper currently
  offers the full catalog. **Terapkan** also refuses a duplicate row ? the same
  working paper, resolved Jenis SPT code, and Pos SPT already in the table, so
  a caption and its code count as the same row ? with its own error message.
  **Tutup** or `Escape` cancels without changing the list. Editing a plan row
  preserves its description fields; descriptions are edited only in the
  **Program Uraian Pemeriksaan** tab.
- **Duplikat Pos** opens the position dialog as a template for the selected
  row: the source row's working paper, Jenis SPT and description fields
  pre-fill the dialog with the NEXT FREE catalog position code for that working
  paper, displayed by its readable caption. An exact copy would share its
  source row's canonical duplicate key (working paper, resolved Jenis SPT code,
  Pos SPT) and the strict validator refuses it at draft save and posting, so
  the operator edits the suggested position before **Terapkan** inserts a
  genuinely new row ? which the shared validators and duplicate rule check like
  any manually edited row.
- **Ubah Pos** is active only when one row is selected. **Hapus Pos** removes
  the selected rows. All row actions are disabled while a section dialog is
  open, a live load is running, or catalog recovery is active.
- The former **Terapkan ke Pos Terpilih** bulk action and **Impor CSV** import
  are removed; no bulk-apply or CSV controls remain.
- All row actions are disabled until a successful live load; they are also
  disabled while a section dialog is open, a job is running, or catalog
  recovery is active.

### General and amendment items tab

- This tab explains that the local editor currently edits only the `Normal`
  profile; the section has no editable controls yet, and supported loaded
  `General and amendment items` data is preserved during posting. Amendment
  collections remain unsupported by the Normal-only flow.

### Program Uraian Pemeriksaan tab

- **Description table** shows Working Paper, SPT Type, SPT Position, Objective,
  Method, Technique, Procedure, and Person in Charge for the same linked rows
  as the **Pos-pos SPT yang Akan Diperiksa** tab. Pos SPT and Jenis SPT are
  shown by their readable catalog labels.
- **Ubah Uraian** opens the description dialog for the selected row. **Terapkan**
  validates and updates that row in both linked tables; **Tutup** or `Escape`
  cancels. Descriptions can be changed only through this tab.
- **Audit Technique** is a multi-select list of catalog techniques, matching
  the live form's list-valued technique fields. Selected captions are stored
  in the draft as semicolon-separated text; existing labels or codes preselect
  their matching options, and unknown codes are refused during payload mapping.

### Rencana Peminjaman tab

- **Plan for Books, Notes, and Documents to Borrow** is a multi-row table with
  **Dokumen yang Dipinjam** and **Keterangan** columns, matching the Coretax
  `NamaBukuCatatanDanDokumenYangDipinjams` collection. **Dokumen yang Dipinjam**
  is an editable choice list populated with readable captions from the active
  catalog's `borrow_documents` section (the captured live `AUDIT_DATA_REQUEST`
  reference data; 32 entries in the packaged default). A selected caption is
  stored as its canonical `AUDIT_DATA_REQUEST_*` code, and the table displays
  the readable caption. Legacy free text outside the catalog remains supported
  and passes through unchanged. **Tambah Dokumen** opens
  the row dialog; **Terapkan** requires a non-empty document and then adds
  or replaces the row; **Tutup** or `Escape` cancels without changing the list.
  **Ubah Dokumen** is active only when one row is selected, and **Hapus Dokumen**
  removes the selected row. Rows are saved in local drafts and templates, filled
  from live-loaded Coretax rows, overlaid when posting (captions and codes map
  to the canonical code), and checked during posting read-back. Older draft or
  template files whose
  `documents_to_borrow` value is text load as one row.

### Lampiran tab

- The tab is the entry point for operator-confirmed Lampiran upload allowed by
  the [Audit Program contract](contracts/audit-program.md#lampiran-upload-boundary).
  After a verified live load, **Unggah Lampiran** opens one dialog with
  `Nomor/Nama Dokumen` on top and the captured live fields from `Tindakan *`
  through `Bulan Pajak` below, plus `Mengarsipkan *` to pick a local `.pdf`,
  `.doc` or `.docx` file (max 512 MB). `Tindakan *` is `Add New Document`,
  `Nama Jenis Dokumen *` is `[AUD20053] Lampiran Pemberitahuan Pemeriksaan`,
  `Klasifikasi *` is `Biasa`, `Dokumen Wajib Pajak`/`Dokumen Fisik` stay false,
  dates use `dd-mm-yyyy` display and ISO wire format, `Bulan Pajak` maps the
  captured month codes (`Juni` = `TD.00706`), and `Tahun Pajak` accepts a
  4-digit year. Defaults mirror the captured live values; the dialog pins the
  loaded case, digest and scope and refuses submit if provenance changes or a
  job becomes busy, while open it blocks other editor actions. The operator
  reviews the private confirmation (case, taxpayer, filename, size, SHA-256,
  label and every metadata field snapshot) and confirms with the same bound
  snapshot. If Coretax changed since the live load, the worker refuses before
  confirmation with `worker.audit_program.upload_stale`; the terminal
  invalidates loaded authority and keeps the draft, so run **Muat Data Live
  Coretax** again before retrying. The same stale invalidation applies to
  `audit_program.post_stale`; duplicate and declined outcomes keep provenance.
  The upload button is disabled while the editor is not live-loaded or a job is
  active. Live Coretax attachment
  identities from the load packet appear in the table; malformed, legacy and
  duplicate-aggregate rows are preserved untouched and not listed. Select one
  listed row and click **Hapus Lampiran** to stage its deletion locally
  (enabled only after a successful live load and a row selection). The row
  disappears from the table and the status reports the staged count; no request
  is sent and existing Coretax attachment rows are preserved when posting unless
  staged for deletion.
- The worker pins and re-reads the selected file by handle, refuses a
  pre-existing `Lampirans` row for the selected file (same basename or the
  server-renamed `<stem>_DN<digits>.<suffix>` name) or an unverifiable existing
  aggregate identifier (present-but-empty or duplicated) before confirmation and
  again before dispatch (`BLOCKED`, zero writes), sends one captured
  `POST /documentmanagement/api/upload/newupload` request from the bound form
  iframe, and on acknowledgement re-reads and rebinds the record immediately
  before Simpan. The full pre-upload `Data`, identity, and route must be
  unchanged and the returned aggregate identifier must not collide with an
  existing row; any drift is `PARTIAL` with no Simpan and no retry. Otherwise it
  sends one complete Simpan call appending the new response-correlated
  `Lampirans` row, then reads the form back and requires exactly one uniquely
  correlated new row with all pre-existing rows and protected fields unchanged.
  A completed upload invalidates loaded provenance so the Lampiran table and
  posting baseline refresh only through a fresh live load.
- The uploaded bytes, local path, and session token never reach logs, events,
  diagnostics or Python diagnostics; only the fixed confirmation fields cross
  the worker/controller packet. A clear server refusal is `BLOCKED`; uncertain
  or post-acknowledgement failures are `PARTIAL` with a do-not-reupload
  caution. No upload endpoint is guessed.
- Staged deletions are persisted only through **Posting KKP ke Coretax**. The
  captured Coretax trash action itself sends zero requests and removes the row
  locally; the normal Simpan call with the remaining `Lampirans` list is the
  only write. When deletions are staged, the post confirmation dialog shows
  their count and the affirmative reply carries their exact identities
  (`document_number`, `filename`, `aggregate_id`, `fingerprint` for the complete
  row). The worker verifies those identities against both the pre-consent and
  post-consent form reads, then removes only rows matching all three fields,
  the case-insensitive GUID and the complete-row fingerprint with exactly one
  match; a stale, changed-field or ambiguous identity refuses before dispatch
  with the stale-form `BLOCKED` message. A refused staged-deletion post
  invalidates loaded provenance and requires a fresh live load before another
  post. Read-back must equal the post-removal rows and all other preserved
  fields; mismatch is `PARTIAL`. Successful posting clears the staged deletions;
  a fresh live load, template load, changed case link or provenance
  invalidation also clears them, while declining the confirmation keeps them
  staged.
- The former **Catatan Lampiran** text input is no longer displayed. Its legacy
  `attachments` draft field stays only for local draft/template compatibility;
  the payload builder never overlays it and non-deleted Coretax rows are
  preserved when the payload is built.

### Bottom buttons

- **All action buttons wait for live load.** Before a successful **Muat Data
  Live Coretax** commits, every action button (template, load template, sync,
  row/document actions, upload, delete attachment, save draft, post)
  and the left section navigator are disabled; only **Muat Data Live Coretax**
  is enabled, plus
  **Hentikan Proses** while a job is active. The sole exception is a live-load
  mapping refusal: when Coretax returns a reference or working-paper type
  missing from the active catalog, the editor preserves the visible draft,
  invalidates live-load provenance and enables only **Sync Data Coretax**
  alongside **Muat Data Live Coretax**. All edit, template,
  row/document, upload, save and post actions stay disabled until a successful
  live load; a successful sync exits mapping recovery and the operator runs
  **Muat Data Live Coretax** again. A template load, changed case link, failed
  sync recovery, uncertain write or failed/cancelled first load with no prior
  provenance disables the action buttons again until the next successful live
  load. A failed or cancelled reload on the same case with existing valid
  provenance preserves the previous draft and loaded provenance (discarding
  only the staged replacement), so actions bound to the previous verification
  remain available.
- **Simpan Template**: replaces the **Buka Draf Lokal** button. It is active
  only after a successful live load. It validates the editor values and writes
  the currently displayed values to a JSON template file. The case link, working
  papers, and positions may be empty; filled values must still be valid. The
  template does not change Coretax data.
- **Load Template**: sits beside **Simpan Template**, is active only after a
  successful live load, and opens a local JSON template. It validates the file
  with the same template rules (partial fields allowed), asks before discarding
  unsaved editor changes, and loads the values into the editor. Invalid files
  leave the editor unchanged. It does not change Coretax data; loading a
  template invalidates loaded provenance and disables every action button and
  the section navigator again until a fresh live load. The loaded template's own
  saved working-paper selection is a local preview, not a verified live or
  default selection: the display-only listbox shows it, and no post can happen
  until a fresh live load binds the editor to the live record.
- **Muat Data Live Coretax**: validates the case link, asks for confirmation
  when there are unsaved draft changes (entering the case link alone does not
  trigger the discard prompt, so the first live load starts without a warning),
  then starts the application-owned worker. The
  worker uses the **jalankan proses sedot di background** setting: headless
  when enabled, visible when disabled. The worker logs in through the
  application session, binds the case page and form iframe, reads the record
  through the reviewed read path, and sends one validated draft to the editor.
  No Coretax write call is made. While running, the **Hentikan Proses** button
  appears and editor controls, including case inputs, are disabled until
  completion. The draft is staged and applied only after the receipt matches
  and the worker reports terminal `COMPLETE` without an accepted Stop. Failure,
  cancellation or accepted Stop preserves the previous draft. A late Stop refused
  after the worker has exited does not discard the acknowledged stage; the matching
  COMPLETE can still commit it. If local commit is refused, the status reports that
  refusal rather than claiming worker success applied the draft. A committed
  live load confirms itself with a visible info dialog (**Muat data live
  berhasil**). A live form that
  already contains duplicate position rows still loads into the editor so the
  operator can remove or repair them; posting refuses the draft with a dedicated
  message until the duplicates are gone.
- **Sync Data Coretax**: active after a successful live load, and as the sole
  read-only recovery action after a live-load mapping refusal while editing,
  submit and upload stay locked. It validates the case link, then starts the
  `audit_program` worker in `sync_catalog` mode with
  the same browser/background settings as live load. The worker calls only the reviewed reference read
  path, stages the validated complete caption catalog for that job, and sends
  no draft or Coretax write. The controller publishes the staged catalog to the
  workspace file `audit-program-catalog.json` only after verified terminal
  `COMPLETE` without an accepted Stop; failure, cancellation, or accepted Stop preserves the previous
  catalog bytes and discards the staged file. The editor reloads the catalog
  only after that completion and reconciles the draft, position rows and
  baseline by stable catalog code and rebuilds the working-paper listbox from
  the active catalog before selecting entries. A catalog that removes a code
  used by the active draft is refused, adopts the new workspace catalog as the
  active catalog, invalidates loaded provenance and **Simpan Draft Lokal**, and preserves
  the previous draft unchanged in an explicit recovery state bound to its
  original draft catalog. Sync, template, and section editing actions stay
  locked while recovery is active, so another refresh cannot remap retained captions;
  closing and the next live load require confirmation. The previous draft
  remains intact until a successful live-load terminal commits its replacement.
  Reconciliation never treats an unidentified old caption as valid merely
  because the new catalog reuses that text. Defaults select the `Normal` and
  `COMPLIANCE` codes explicitly. Bundled defaults live in
  `resources/audit-program-catalog-default.json`, which carries the reviewed
  captions including 578 Pos SPT entries and 32 borrow-document entries.
  Reference sync reads 21 reference groups into eight catalog sections;
  `position_codes` merges the 14 per-working-paper groups and permits repeated
  captions (one code with conflicting captions is quarantined). Catalog expiry is compared
  timezone-aware (`Z` as UTC, explicit offsets kept, naive stamps read as WIB),
  single expired, duplicated or ambiguous entries are skipped with a
  per-section warning instead of failing the whole sync — a caption claimed by
  several distinct codes, or a code claiming several distinct captions, is
  quarantined as a whole so the kept catalog never depends on the response
  order — and a live load or posting that meets an
  unknown SPT type reports that the local catalog is behind and asks the
  operator to run **Sync Data Coretax** first. After a live-load mapping
  refusal, **Sync Data Coretax** is the only enabled non-load action; after
  the refresh, run **Muat Data Live Coretax** again to bind the editor.
- **Simpan Draft Lokal**: active only after **Muat Data Live Coretax** has
  loaded data once for the same case link. The button validates the draft, asks
  for a JSON file location, then writes the draft atomically. It does not write
  to Coretax. Drafts and templates are saved as schema version 2: every
  catalog-bound value is stored as a stable code with its readable caption plus
  a catalog digest, so a later catalog refresh keeps the file loadable by code.
  Loading refuses with a fixed error when a stored non-null code is missing
  from the active catalog, or when a stored free-text caption now matches a
  catalog caption; the editor asks the operator to re-select the value or run
  **Sync Data Coretax** first, so a refreshed catalog can never silently
  remap a saved choice to a replacement code.
  Older schema version 1 files (captions only) still load and are rewritten in
  version 2 on the next save.
- **Posting KKP ke Coretax**: active after **Muat Data Live Coretax** has
  loaded data for the same case link. It validates the complete draft, starts
  an owned worker, re-reads the case form and asks for explicit confirmation
  showing the verified NPWP/WP name and draft scope. The live load records a
  canonical digest of every record field the posting overwrites: the period
  range, the working-paper selections, the plan, description, borrow-document,
  and Detail Tujuan rows, the revision collections, and the taxpayer identity.
  Before asking for confirmation the worker recomputes that digest from the
  fresh form record and refuses with
  **Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum
  posting.** when Coretax changed any of those fields after the load, so newer
  rows from a colleague can never be silently deleted. The live load packet and
  the affirmative save reply also bind the active catalog digest: the editor
  refuses a mismatched staged load, the controller compares the reply digest
  with the active catalog, and the worker refuses a catalog drift with the
  fixed `catalog_drift` reason before any dispatch, mapped to the existing
  mapping-blocked Sync Data Coretax message. The confirmation dialog
  also shows how many rows Coretax added, removed, or changed since the load
  (counts only, never row contents), shows the Detail Tujuan row count to be
  sent with added/removed/changed counts against the loaded baseline and an
  explicit all-rows-deleted warning when every loaded Detail Tujuan row is
  removed, summarizes the proposed write scope
  including the working papers and position count, a non-blocking checklist of counts —
  positions without method/procedure/PIC, selected working papers without
  positions, and an empty borrow list — and a line clarifying that the
  Lampiran note is local-only while the Detail Tujuan table is sent to
  Coretax. The affirmative reply carries the editor's catalog digest.
  Because the dialog can stay open for up to a minute, the worker re-reads the
  form and re-verifies the digest immediately after affirmative confirmation
  and refuses with the same message before any write when Coretax changed
  during the dialog; it never retries. On confirmation the worker
  sends one reviewed Coretax Simpan call for the draft, then reads the form back
  to verify the reviewed period, working-paper, position, borrow-document, and
  Detail Tujuan fields (borrow captions and codes normalize to the canonical
  code; Detail Tujuan technique captions map back to stable codes), the
  confirmed taxpayer/TIN identity, and every preserved non-overlay field.
  Only a matching
  read-back is COMPLETE; an uncertain or mismatched result is PARTIAL and
  requires a fresh live load before retrying. Declining confirmation cancels
  without a write. After affirmative confirmation, including when signalling
  the worker raises after a possible delivery, a worker `ERROR`, Stop, crash,
  lost terminal, or cancelled/uncertain outcome never returns a retryable
  CANCELLED: a verified COMPLETE is preserved and other uncertain outcomes
  become PARTIAL, invalidating loaded provenance until the next successful live
  load.

## Live data limits

Live load maps the `Normal` version, `COMPLIANCE` purpose, `YYYY-MM` periods,
working-paper selection, Normal plan and description rows, borrow-document
rows (`DocumentRequiredBasedOnAuditProgram` and `Remark`; catalog captions and
codes display readably while the canonical code is stored), and
`DetailTujuanTeknikDanProsedurPemeriksaans` rows (`ActivityPurpose`,
`AuditTechniques1s`, and `AuditProcedures1`) to the editor draft. A detail row
requires a non-empty activity purpose; technique codes decode to their catalog
captions, and malformed rows, unknown codes, or repeated codes are refused.
Post read-back additionally requires the confirmed `Taxpayer`/`Tin` identity and
all non-overlay `Data` fields to match the original verified view; a
contradiction is PARTIAL.
Both working-paper selection lists must match; known codes are mapped back to
display labels, and unknown codes are refused. A non-empty Normal plan or
description collection for an unselected working paper, or a malformed
borrow-document or Detail Tujuan collection, is also refused so mapping does not
silently lose rows. General position rows, change rows, taxpayer identity,
non-deleted attachments, and the hidden legacy local note fields are not
changed by this mapping. The Coretax **Simpan** payload is built only from the
loaded record and overlays the reviewed draft fields, including the
borrow-document and Detail Tujuan rows (technique captions map back to stable
codes and an empty procedure maps to `None`), while removing only Lampirans rows
staged for deletion by exact live identity. Before
dispatch, the worker compares a canonical digest of every loaded field the
posting overwrites (period range, working-paper selections, plan, description,
borrow-document, Detail Tujuan, revision, and taxpayer-identity fields) against
the fresh form record, both before the confirmation dialog and again immediately
after it, and refuses a changed record as BLOCKED; a catalog digest mismatch
between live load, save reply and active catalog refuses as `catalog_drift`
with zero dispatch. The confirmation dialog reports added/removed/changed row
counts for the overlay fields, the Detail Tujuan count and added/removed/changed
counts with an all-rows-deleted warning, and the staged Lampiran deletion
count. The
[Audit Program](contracts/audit-program.md) contract permits one narrow Coretax
**Simpan** call, exposed through **Posting KKP ke Coretax** with explicit
confirmation, one dispatch, and read-back verification.
[Coretax Analysis](superpowers/reports/2026-12-21-audit-program-coretax.md)
· [Plan](superpowers/plans/2026-12-21-audit-program-generator.md)
