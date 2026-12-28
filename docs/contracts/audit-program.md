# Audit Program Generator

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Authorized Simpan and Lampiran upload workflow

Since the owner-approved change of 21 Dec 2026, the Audit Program Generator has
one narrow Coretax write exception in addition to the [KKP workflow](kkp.md).
Since the owner-approved change of 26 Dec 2026, that exception also permits
operator-confirmed Audit Program **Lampiran** attachment file uploads. It
permits only:

- the captured Audit Program **Simpan** call:
  - `POST https://coretax.intranet.pajak.go.id/casemanagement/api/generichandler/save`
  - from the bound `case-components/id-ID/form-render/{case}` iframe of the exact
    operator-provided `case-management/id-ID/case-routing/{case}` page
  - with the reviewed complete envelope and `RequestingAction: "Save"`.
- operator-confirmed attachment file upload through the reviewed Coretax
  **Lampiran** upload control inside the same bound form iframe, using the exact
  endpoint, method, request body or multipart shape, field names and response
  criteria captured from authorized live inspection. An upload route is not
  authorized until that live request evidence exists and the implementation pins
  it; never guess an endpoint or reuse an unrelated upload API.

The same owned, authenticated form iframe may call three reviewed read routes:

- `POST /casemanagement/api/generichandler/view` with the six captured request
  keys (`CaseAggregateIdentifier`, `CaseSubProcessIdentifier`,
  `MainSubProcessIdentifier`, `FormId`, `RequesterWorkflowStepIdentifier`,
  `RequesterFormId`) to load the current form record.
- `POST /casemanagement/api/caserouting/view` with
  `{AggregateIdentifier, LanguageId: "id-ID"}` to resolve the matching
  `WorkflowStepIdentifier` and the `FC I.02.1_FORM002` component `RecordId`.
- `GET /referencedata/api/currentreferencedata/id-ID/<types>` with the six
  reviewed reference type names (`WORKING_PAPER_TYPE`, `RETURN_SHEET_TYPE`,
  `AUDIT_METHODS`, `AUDIT_TECHNIQUES`, `VERSIONING`, `AUDIT_PURPOSE`) to refresh
  the Audit Program caption catalog.

The exception does not authorize any other Coretax write, document generation,
signature, workflow advance or submitted-return change. The local draft save
remains a separate local-file action.

## Lampiran upload boundary

- Upload requires a prior successful live load of the exact case link with
  verified `Taxpayer`/`Tin`. Before dispatch the worker re-reads and binds the
  same case/form iframe and captures an authoritative pre-dispatch `Lampirans`
  snapshot from the reviewed form-load response.
- The operator explicitly selects each local file and receives private
  confirmation showing the verified case, taxpayer, filename, size, SHA-256 and
  upload action. Templates, drafts and folder scans never trigger automatic
  upload.
- Before confirmation and before dispatch, verify the selected absolute file and
  every ancestor path are regular non-reparse paths with pinned filesystem
  identities, within live-verified type and size limits. After confirmation and
  before the single dispatch, revalidate the same pinned identities and reread
  the exact approved bytes by handle-bound read (no path-reopen substitution) to
  confirm unchanged bytes/hash. Unsupported type/size, changed bytes, identity
  mismatch, missing pin, or unbounded/ambiguous control is refused before any
  request.
- Local disk paths and file bytes never enter logs, GUI events, process
  arguments, templates, drafts, diagnostics, or unrelated services. Only the
  exact approved bytes may travel through the authenticated owned browser/page
  to the captured Coretax upload endpoint in the bound form iframe; session
  tokens stay in the page and never reach Python/logs/files. No credentials or
  session material reach the GUI or logs.
- Use only the application-owned worker and authenticated session. Honor Stop
  before dispatch; send at most one request per file and never automatically
  retry. Only the reviewed explicit success response is an acknowledgement.
  Explicit refusal blocks that file. Malformed, empty, transport-loss,
  post-dispatch uncertain outcomes, or worker/controller interruption after
  dispatch begins are `PARTIAL` with a do-not-reupload-until-reconciled
  caution.
- After an acknowledged upload, read the form back through the reviewed
  form-load path and require one uniquely correlated new `Lampirans` row
  (identifier/fields captured from live evidence) for the confirmed scope and
  exact selected file. A successful response or filename alone is not proof of
  persistence. Every pre-existing `Lampirans` row and every other protected
  loaded field must be preserved unchanged; same-name existing rows, duplicate
  IDs, replacement/removal, ambiguous correlation, or identity/workflow change
  is `PARTIAL`.
- The Simpan payload builder continues to preserve loaded `Lampirans` rows; it
  never overlays unverified local attachments. Upload implementation remains
  blocked until authorized live capture pins the exact route/request/response.

## Captured evidence

The operator supplied one sanitized Network capture from an authorized test
case. It proves the save endpoint, method, envelope shape and reported success
response. Live read-only inspection later captured the form-load and routing
responses, the reference-data catalogs and the period-code catalog. A live
save with an identical loaded payload returned HTTP 200 `IsSuccessful: true`,
`ErrorCode: 0`; immediate form-load read-back returned the same collection
counts. That live save added no duplicate rows, so a real mutation persisting
through read-back is still not separately proven. Validation failures,
partial-`Data` behavior and whether Simpan advances the workflow remain
unproven. The save response carries no record or revision identifier.

The captured envelope has exactly these keys:

`CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data`,
`RequestingAction`, `workflowComponentIdentifier`, `WorkflowStepIdentifier`,
`IsReadOnlyForm`, `RequiresValidationEditableForm`,
`RequiresValidationReadOnlyForm`.

`Data` has 57 fields: six text fields (`DocumentVersioning`, `AuditPurpose`,
`Taxpayer`, `Tin`, `StartTaxablePeriod`, `EndTaxablePeriod`) and 51 collections.
The captured success response is HTTP 200 with `IsSuccessful: true`,
`ErrorCode: 0`, `Message: null`, `Payload: null` and `DocumentId: null`.

The live form-load response wraps `Payload` with `CaseAggregateIdentifier`,
`CaseSubProcessIdentifier`, `FormId`, `Data` and `Portal: false`. Its `Data`
has the same 57 keys and does not carry workflow component or step identifiers;
those come from the routing response. The routing response has a row per
sub-process; exactly one row for the requested `SubProcessIdentifier` must
provide one `WorkflowStepIdentifier` and one matching component with
`Code: "FC I.02.1_FORM002"` and a UUID `RecordId`. All three identifiers are
required before a save payload is valid.

Captured reference catalogs include all 14 `WORKING_PAPER_TYPE` codes, 21
`RETURN_SHEET_TYPE` codes, `AUDIT_METHODS_01/02`, 17 `AUDIT_TECHNIQUES_*`
codes, `VERSIONING` and `AUDIT_PURPOSE`. Captured `PERIOD` codes repeat the
month twice before the year: `2025-01` is `01012025` and `2025-12` is
`12122025`. The catalog contains the 12-by-12 month pairs for each year; for
example `31122025` is absent. Only the captured `RETURN_SHEET_TYPE` codes
whose captions are literally recorded in this repository are bundled
(`ICT_RCITR`, `ICT_DCITR`, `ICT_WITR`, `ICT_WTR`, `VAT_VATR`); the remaining
captured codes are not guessed and stay available through **Sync Data
Coretax** until their captions are recorded.

## Payload boundary

`spt_desktop/audit_program_api.py` accepts only a complete reviewed payload. It
validates the exact envelope keys, UUID identifiers, `FormId`
`FC I.02.1_FORM002`, `RequestingAction` `Save`, the three form flags, the exact
57 `Data` keys, the reviewed `Normal`/`COMPLIANCE` profile, the unique
working-paper selection, the eight-digit repeated-month period codes with
start no later than end, and the typed row shapes. A blank-form allowance
exists only on the inbound side: an empty selection is accepted only when
`WorkingPaperTypeSelectionNormals` and `WorkingPaperTypeSelection001s` are both
empty — that shape is a blank Coretax form, i.e. a new program that has never
been saved — and only for loading and editing (the live view load and the
view-to-draft mapping; the payload builder keeps accepting such a loaded record
as the overlay base because the built envelope is validated strictly
afterwards). Outbound validation never receives the allowance:
`validate_save_payload`, the payload build and posting keep requiring at least
one selected working paper, and a draft with zero positions is still refused at
save and post as before APG-02. Every other strictness is
kept (list types, exact equality between the two lists, known codes,
uniqueness). Live acceptance caveat: whether Coretax accepts a first Simpan
on a blank case is NOT proven. The change is fail-safe — the payload builder
refuses a draft without working papers and positions, so a blank form can only
be filled and posted like any other draft; the worst case is a server refusal
reported as `BLOCKED` or `PARTIAL`, never a silent overwrite. The form-load
path also
requires the loaded record to have the supported `Normal`/`COMPLIANCE` profile
and empty revision collections, sharing the same loaded-profile check as the
builder. Technique fields are the only list-valued row fields; other scalar
fields accept `None` or text. It refuses unknown working-paper codes, non-empty
revision collections, unknown row keys and unsupported scalar types.

`spt_desktop/audit_program_payload.py` builds a complete payload only from one
loaded form record. It uses the same loaded-profile check as the API and
refuses a loaded record whose `DocumentVersioning` is not `Normal`, whose
`AuditPurpose` is not `COMPLIANCE`, whose two working-paper selector lists
disagree, or whose revision collections are non-empty, then preserves that
loaded profile and identity. It preserves the loaded `Data` object and overlays
only the reviewed draft fields: periods, working-paper selection, the Normal
plan/uraian rows, the borrow-document rows
(`NamaBukuCatatanDanDokumenYangDipinjams` built from each draft document and
remark, with an empty remark mapped to `None`), and the Detail Tujuan rows
(`DetailTujuanTeknikDanProsedurPemeriksaans` rebuilt from each draft row as
`{ActivityPurpose, AuditTechniques1s, AuditProcedures1}`, with technique
captions mapped back to stable catalog codes and an empty procedure mapped to
`None`). Loaded identity, attachments,
other rows and revision collections stay as returned by Coretax; the validator
still refuses a non-empty revision collection because this flow is Normal-only.
The local draft never replaces the whole `Data` object, and the builder refuses
unknown working-paper, return-type, position, method or technique mappings
instead of guessing codes. The `EWS_<prefix>_TOTnn_ACCnn` position rule and the
catalog return-type rule live once in `spt_desktop/audit_program.py` as shared
validators (`validate_position_code`, `validate_return_type`, both backed by the
frozen `WorkingPaperSpec` registry); the position dialog applies them on
**Terapkan**, draft and template validation apply them on every save and load,
and the payload builder applies the same rules while keeping its fixed refusal
codes (`position` for a malformed position code, `mapping` for an unknown or
unmapped return type). `validate_return_type` accepts a catalog caption or its
stable code as input but always returns the canonical API code (for example
`VAT_VATR`): the dialog stores that code in the draft position (tables map it
back to the caption for display), and the payload builder forwards codes, never
raw captions, into the `ReturnSheetType*` fields. When a working paper's frozen
spec carries
`allowed_return_types`, the same rule restricts the dialog's Jenis SPT choices
and refuses disallowed codes in drafts and payloads; no captured WP→return-type
map exists in this repository, so every bundled spec stays `None`
(unrestricted) until a reviewed capture records the per-working-paper
restriction. Draft and template validation also check the audit purpose
against the catalog `audit_purposes` section with the fixed `purpose` code
(templates may leave it empty), and the editor offers only the `Normal`
document version until amendment profiles exist. The draft's exact
case-routing link must also match
the loaded `CaseAggregateIdentifier`. Draft validation refuses
duplicate positions — the same working paper, resolved return-type code and
position code twice, so a caption and its code cannot alias into two rows —
with the fixed `duplicate` code; one shared canonical-key validator enforces it
for draft saves, template saves and posting confirmation. The read side stays
tolerant: the live view mapping, the loaded-draft serialization and the packet
parse accept duplicate rows so the editor can repair them, while the worker
refuses a duplicate consent draft with the fixed `duplicate` reason and a
dedicated blocked message before any write. The live loader still tolerates
duplicate loaded rows when pairing plan and
uraian rows. The live loader maps the loaded
borrow-document collection back to editable rows and refuses malformed rows or
blank document names; it additionally refuses a non-empty Normal plan or uraian
collection for an unselected working paper, or a malformed reviewed collection,
instead of silently projecting a partial record as complete.

The same module owns the stale-write guard helpers. `overlay_digest` returns the
canonical sha256 digest (sorted-key JSON, ASCII) of the loaded record's guarded
scope: every `Data` field the Simpan payload overwrites — the period scalars,
the working-paper selection collections, the 14 plan collections, the 14
uraian collections, the borrow-document collection, and the Detail Tujuan
collection — plus the revision
collections and the preserved `Taxpayer`/`Tin` identity. Preserved non-identity
fields stay outside the digest because the overlay never replaces them.
`overlay_snapshot` returns a detached copy of the overlay-relevant
`Data` fields, and `overlay_diff` compares two snapshots into added/removed/
changed row counts keyed by stable row identity (return type and position code
for plan and uraian rows, document name for borrow rows, activity purpose for
Detail Tujuan rows) without ever exposing
raw row values.

`spt_desktop/audit_program_browser.py` binds the exact operator-provided case
page and its one reviewed `form-render` iframe for `FC I.02.1_FORM002`. It
compares the frame's `subProcessId` and `componentId` with the reviewed routing
binding, waits for the form's visible enabled `Simpan` control, checks the case
route and the iframe binding before and after each call, and uses the read
transport for `view`/`routing` and the write transport for `save`.

The editor is divided into eight Coretax form section tabs: **Detail Kasus
Pemeriksaan**, **Pemahaman Proses Bisnis Wajib Pajak**, **Pos-pos SPT yang Akan
Diperiksa**, **General and amendment items**, **Program Uraian Pemeriksaan**,
**Detail Tujuan, Teknik, dan Prosedur Pemeriksaan**, **Rencana Peminjaman**, and
**Lampiran**. Sections are listed vertically on the
left of the content panel; the active section uses the same blue selected
highlight as the KKP selector. The Pos-pos tab edits plan rows (working paper,
SPT type, SPT position); the working-paper selection itself is display-only and
follows the loaded live record (a blank inbound record shows the catalog
default prefill), with extended
multi-row selection: **Terapkan ke Pos Terpilih** applies method, technique
and/or person-in-charge to every selected row (empty fields leave a row
unchanged, and every resulting row is validated against the active catalog
before anything changes),
**Duplikat Pos** opens the position dialog as a template for the selected row
pre-filled with the next free position code, and **Impor CSV** validates a CSV
of the eight position columns in a dry-run report dialog (row-by-row
valid/invalid with the shared validator reasons) before the operator applies
the valid rows; Excel import is out of scope. Both batch paths validate
against the editor's active catalog — the same instance the position dialog
uses — and enforce the one shared canonical duplicate key (working paper,
resolved return-type code, position code) so the editor can never silently
produce rows the strict validator refuses at draft save and posting: an exact
**Duplikat Pos** copy would share its source row's key, so duplicating opens
the pre-filled template dialog with the next free code instead and Terapkan
inserts a genuinely new row only after the shared validators accept it; the
CSV dry-run report marks rows that repeat an
existing table row or a previous CSV row with the fixed `duplicate` reason and
**Terapkan Baris Valid** excludes them from the applied set (the first
occurrence stays valid). Because the report stays open while the case inputs
and paper list remain live, **Terapkan Baris Valid** re-verifies the captured
rows against the current editor scope before appending — same case link, same
selected working papers, same catalog object, idle phase, and a fresh
canonical duplicate check against the current rows and within the batch — and
refuses with a status message, keeping the report open for re-import, when
anything drifted. The report dialog registers with the editor state
machine like every other section dialog: while it is open, row actions are
refused, no second section dialog can open, and closing the main window is
refused until the operator closes the report. The position dialog offers
**Pilih Pos**, which suggests free `EWS_<prefix>_TOTnn_ACCnn` codes for the
chosen working paper from the frozen spec registry and the active catalog,
next free number first. The Program
Uraian tab edits each plan row's description and presents Audit Technique as a
multi-select catalog list, matching the live form's list-valued
`AuditTechnique*s` fields; selected captions are stored as semicolon-separated
draft text and unknown tokens are still refused by payload mapping. The
**Detail Tujuan, Teknik, dan Prosedur Pemeriksaan** tab presents the loaded
`DetailTujuanTeknikDanProsedurPemeriksaans` rows as a multi-row table with
add/edit/delete actions and a validated row dialog for the activity purpose,
a multi-select catalog technique list (stored as semicolon-separated draft
text, mapped back to stable codes in the payload and in schema version 2
saves), and the audit procedure
text; a row requires a non-empty activity purpose. The
Rencana Peminjaman tab presents **Rencana Buku, Catatan, dan Dokumen yang Akan
Dipinjam** as a multi-row table with add/edit/delete actions and a validated
row dialog for document and remark; the document name stays free text because
no reviewed Coretax borrow-document reference catalog exists. Local drafts and
templates store the rows as objects with `document` and `remark` keys, while
legacy text values load as one row. Saved drafts and templates use schema
version 2: every catalog-bound value is stored as a `{code, caption}` pair
with the stable code authoritative plus a catalog digest, so renamed or
reordered catalog entries keep loading by code; schema version 1 files
(display captions only) still load and migrate to version 2 on the next save.
Loading a version 2 file refuses with the fixed
`code` error when a stored non-null code (purpose, method, technique, or any
other coded field) is absent from the active catalog, and when a stored
null-code value matches a catalog caption or a raw catalog key (an API code
string), instead of falling back to caption or key matching that a refreshed
catalog could silently remap to a replacement code; the editor message tells
the operator to re-select the value
or run **Sync Data Coretax** first. Detail Tujuan technique pairs are held to
the same custody and are stricter: a saved detail row stores every technique
as a `{code, caption}` pair, a save refuses a technique token outside the
catalog, and a load refuses a detail technique pair with a missing code or a
caption-only `null` code. Because a technique selection is stored as
semicolon-joined caption text, catalog admission skips any technique entry
whose caption carries the `;` separator (and a persisted catalog with such a
caption refuses), so a caption string can always be resolved back to exactly
one code list; the save read-back therefore compares normalized technique
code lists, never the lossy joined caption string, and a readback row with a
repeated code refuses because its multiplicity could never be verified
against the posted unique list. Version 1 files carry no
digest and keep
their caption resolution unchanged.
The Lampiran tab is the entry point for the
separately authorized upload workflow. Until that workflow is implemented, the
tab states that upload is not yet available and keeps **Attachment Notes** as a
local draft note; existing Coretax attachment rows are preserved when building
the Simpan payload. The desktop editor
saves a local JSON template from the current editor values, loads a local JSON
template through **Load Template** beside **Simpan Template** (validating
partial template
values and preserving the editor on invalid files), and saves a local JSON
draft after a successful live load through **Simpan Draft Lokal**. Loading a
template invalidates live-loaded provenance and keeps **Simpan Draft Lokal**
disabled until the next successful live load.
**Posting KKP ke Coretax** is enabled after a successful live load for the same
case link. It validates the complete draft, starts the owned `audit_program`
worker in `mode: "save"` with the live-load stale-write baseline, and the worker
re-reads the case form, compares the fresh record's guarded-scope digest with
the baseline, and requests explicit confirmation through the private
`audit_program_save` interaction with the verified `Taxpayer` and `Tin`. A
digest mismatch means Coretax changed the guarded scope after the operator
loaded the form; the worker refuses with `BLOCKED` and the message
"Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum
posting." before any confirmation or write, so rows a colleague added in
Coretax can never be silently deleted by the overlay. The confirmation request
also carries an added/removed/changed row-count diff between the loaded
overlay-relevant `Data` fields and the fresh record (counts only, never raw
values), and the confirmation dialog shows that diff line. The dialog also
summarizes the proposed write scope including the Detail Tujuan row count.
The dialog also
shows a non-blocking pre-post checklist of counts only — positions without
method/procedure/PIC, selected working papers without positions, and an empty
borrow list — plus a line noting that the business-process and attachment
notes are local-only and never posted; neither line changes the
confirm/cancel contract or the packet. Only an affirmative
confirmation carrying the
validated draft reply authorizes one `AuditProgramApi.save` dispatch for the
complete payload built from the loaded record and that draft. Because the
consent dialog can stay open for up to a minute, the worker re-reads the bound
record immediately after affirmative confirmation, re-verifies the guarded-scope
digest against the baseline, and refuses with the same `BLOCKED` stale-write
message before building or dispatching anything when Coretax changed during
confirmation; it never retries. The captured Coretax API offers no reviewed
server-side version or precondition (no ETag/`If-Match`/optimistic-concurrency
field on the Simpan route), so the residual window between this post-consent
re-read and the server applying the write cannot be closed client-side and is
accepted as a documented race; the read-back verification and provenance
invalidation below are the compensating controls. The worker does
not retry and sends no write when confirmation is declined. On an `ok` outcome
it reads the form back through the reviewed form-load route and compares the
reviewed period, working-paper, position, borrow-document, and Detail Tujuan
fields against
the draft, and also compares the read-back's exact confirmed `Taxpayer`/`Tin`
identity and every preserved non-overlay `Data` field against the original
verified view. Only a matching read-back is `COMPLETE`. Uncertain, malformed,
HTTP-error, or mismatched read-back outcomes are `PARTIAL` and invalidate
loaded provenance in the editor so a fresh live load is required before another
posting attempt. The controller records affirmative confirmation before writing
the affirmative signal, so a write/flush exception or any post-confirmation
worker `ERROR` (including cleanup failure after dispatch), Stop, crash, lost
terminal, exit mismatch, or `CANCELLED`/uncertain status preserves a verified
`COMPLETE` or becomes conservative `PARTIAL` instead of retryable `CANCELLED`;
the editor invalidates loaded provenance whenever post-confirmation cancellation
or failure reaches it. Pre-dispatch refusals and explicit Coretax rejection
remain `BLOCKED`; declined confirmation or Stop before affirmative confirmation
is `CANCELLED`.

## Live form load

The editor button **Muat Data Live Coretax** replaces the former **Buka Kasus
di Coretax** action. It starts the owned `audit_program` worker with the
operator's saved browser and the **jalankan proses sedot di background**
preference: headless when enabled, visible when disabled. The worker uses the
same owned authentication and `AuditProgramPage`/`AuditProgramApi` read path,
maps one loaded `Normal`/`COMPLIANCE` record back to a draft, and delivers it
through the private interaction channel. No Coretax write is sent. The active
job retains the authorized case URL and UUID, and the controller refuses any
packet whose draft case does not match before the editor stages it. The editor
asks before discarding unsaved changes and disables individual case, plan,
description, borrow-document and note inputs while the load is active. Loaded
positions may be empty; local draft save still requires at least one position. The editor
prefills the period range and all 14 working papers. The period fields stay
locked; the working-paper selection is display-only — it follows the loaded
live record (a blank inbound record is a new program and shows the catalog
default prefill) and the operator cannot edit it, so a chosen working paper
without positions surfaces through the pre-post validation instead of a hard
block. The **Saran dari Data** dialog is advisory only: its rows never change
the selection, and the Simpan payload builder refuses a draft whose
working-paper selection differs from the loaded record's own non-empty
selection, so the posted selection is always the verified source selection. **Simpan Draft Lokal** stays disabled until one live load has succeeded,
while **Simpan Template** replaces the former **Buka Draf Lokal** action and
writes the current editor values to a local JSON template, and **Load Template**
beside it reads a local JSON template back into the editor after validation and
discard confirmation. Business-process and attachment text notes are not loaded
from Coretax and are not part of the payload overlay; borrow-document and
Detail Tujuan rows are
loaded from Coretax and are part of the payload overlay. A committed live load
confirms itself with a visible info dialog (**Muat data live berhasil**). Each successful live
load also records a stale-write baseline with the staged draft: the canonical
sha256 digest of the loaded record's guarded scope (see [Payload
boundary](#payload-boundary)) and a detached copy of the overlay-relevant `Data`
fields. The editor keeps that baseline only while the loaded provenance is
valid and refuses to start a posting without one.

The validated packet is staged privately and applied only after the controller
accepts the matching receipt and the worker reports terminal `COMPLETE` without
an accepted Stop. A rejected receipt, failed or cancelled terminal, or accepted
Stop preserves the previous editor draft and loaded provenance and discards the
stage. The editor Stop callback propagates an explicit boolean: only an
accepted Stop discards staged data, while a late Stop refused because the worker
already exited during reader cleanup preserves the acknowledged stage so the
following terminal `COMPLETE` can still commit it. If the local commit is
refused (missing/unaccepted stage or a declined discard confirmation), the
editor and main status report the local commit failure instead of the worker
success message and the previous editor values remain. The editor does not ask
for a second discard confirmation when the operator already authorized
replacement and the editor state has not changed since the load started.
Changing the case link after a successful load invalidates loaded provenance and
disables **Simpan Draft Lokal**, so rows loaded for one case cannot be saved under another
case link.

## Reference catalog sync

The editor button **Sync Data Coretax** refreshes the Audit Program reference
catalog the same way the KKP catalog refresh works. It requires a valid case
link, starts the owned `audit_program` worker with `mode: "sync_catalog"`, and
uses the same browser and background preference as live load. The worker calls
only the reviewed reference `GET` route, parses the six reference groups,
validates the complete caption catalog, and stages it privately under a
job-bound path. It sends no Coretax write and no draft packet. The controller
publishes the staged catalog atomically to the workspace file
`audit-program-catalog.json` only after the matching worker terminal is verified
`COMPLETE` without an accepted Stop; a failed, cancelled, stopped or rejected
terminal keeps the previous bytes and discards the staged file. The editor
reloads the workspace catalog only after that verified completion. It
reconciles the active draft, position rows and baseline by stable catalog code,
so reordered entries or renamed captions preserve the selected working papers
and profile; the working-paper listbox is rebuilt from the active catalog before
selection so renamed or reordered entries keep their stable-code selection. A
successful refresh whose catalog removes a code used by the active draft is
refused explicitly and adopts the new workspace catalog as the active catalog,
without dropping the previous draft. It invalidates loaded provenance and
**Simpan Draft Lokal** and enters an explicit recovery state: the previous draft remains
visible and unchanged, retains its separate draft-catalog binding, and cannot be
remapped by further syncs or edited through template and position actions.
Closing requires confirmation, and **Muat Data Live Coretax** requires an
explicit confirmation before starting another live load. The previous draft
stays intact until a matched successful live-load terminal commits the
replacement; a failed, rejected or stopped load keeps the previous draft and
recovery state. Caption reconciliation refuses any value not identified by the
bound old catalog, even when that text appears in the new catalog under another
code. The normal document-version default is selected by the `Normal` code and
the purpose default by the `COMPLIANCE` code, not by server order. Catalog
expiry is compared timezone-aware: a `ValidTo` ending in `Z` is UTC, an
explicit offset is kept, and a naive stamp is read as Coretax server-local
WIB. One expired, duplicated, invalid-label or ambiguous entry is skipped with
a per-section warning diagnostic carrying the section name and skipped count
(never entry content): a caption claimed by several distinct codes, a code
claiming several distinct captions, or a caption equal to a different active
code in the same section is quarantined as a whole — every mapping involved
is excluded — so the kept catalog never depends on the response order, while
exact duplicates (same code and caption) still collapse and a caption equal
to its own code stays supported; a
section left without live entries still refuses the
whole sync with the fixed `catalog` reason and names the section in the
diagnostic. Catalog validation refuses the same cross-namespace collision (a
caption equal to a different active key) in persisted catalogs too, both when
staging or saving a refresh and when loading the bundled or workspace file, so
a stored raw code can never be remapped through a colliding caption.

The bundled `resources/audit-program-catalog-default.json` supplies the
reviewed default captions. Catalog-aware validation and payload mapping use the
active catalog captions while retaining the structural code maps. A live-load
or posting refusal for an unmapped reference code reports that the local
catalog is behind and tells the operator to run **Sync Data Coretax** first.
The exact
live method and technique type names remain unverified until authorized manual
acceptance; only the reviewed codes `AUDIT_METHODS_01/02` and
`AUDIT_TECHNIQUES_*` are recorded.

## Draft suggestions

The editor button **Saran dari Data** proposes working papers and return
types from data the application already downloaded, as advisory information
only. It never posts: the operator reviews each suggestion row in a
dialog, and acknowledging the rows never changes the display-only
working-paper selection, which follows the loaded live record (or the
catalog default prefill on a blank inbound record). The
suggestion logic (`spt_desktop/audit_program_suggest`) is Tk-free and reads
no workbook itself: the GUI process is stdlib/Tk-only and must not import
openpyxl, so the window takes an injectable `resume_reader(receive)`
callable that starts one read and later delivers already-parsed resume index
rows plus the workbook's year basis on the Tk thread; synthetic tests cover
the scaffold with a fake reader. In production the callable runs the
read-only `--resume-reader` worker mode (`spt_desktop/audit_program_resume`)
off the Tk thread: the app validates the operator scope, spawns one
short-lived owned worker on a daemon thread outside the main job lifecycle
(refusing while a job is active; the pending read is a cancellable editor
phase whose visible Stop button reaches the same cancellation path as
close/disposal; Stop, close or disposal cancels it, stale outcomes are
discarded, and a replacement read is fenced until the cancelled outer
read/retirement thread is reaped),
and the worker derives the
`Downloads/<NPWP> - <nama>/<tahun>/resume.xlsx` location from the operator
scope with the shared safe directory checks (never an arbitrary path,
refusing missing or ambiguous folders), inspects the archive's expanded ZIP
member sizes against fixed bounds on the same locked file stream that
openpyxl then parses — the preflight and the parse share one locked open, so
a concurrent replacement cannot slip between them — verifies the
administrative layout with `summary_scope` against the requested NPWP/year,
the declared record count against the physical rows actually present, and
one row past the declared extent (physical data there refuses instead of
being silently truncated by the bounded range), scans the same locked
worksheet XML for `Daftar SPT` and `Ringkasan` physical extents (the only
approved `Ringkasan` column-C extension is the single bounded MPN declaration
row; its literal filename/status/scope and exact external hyperlink target,
relationship and `'MPN'!A1` location are validated on the same locked archive
without normal-mode workbook materialization; unrelated out-of-range cells
refuse), and streams parsed `Daftar SPT` index rows in self-describing chunks — every chunk declares the
total row count, chunk count, its own index and the year basis, each row
must match the reviewed `{tax, period?, amendment?}` schema, and the
controller fails closed on malformed, oversize, duplicate, out-of-order,
missing or truncated chunks, a changed declaration or year basis between
chunks, a total above the supported row cap, rows outside the schema, and
any packet after the terminal (valid or malformed), accepting exactly one
terminal after the final complete chunk. The terminal carries no year
basis: the collector derives one consistent basis from the verified chunks
only. Ingress is bounded twice — each pipe read takes at most one protocol
line plus one character, and the hand-off queue is bounded — so a hostile
worker cannot exhaust memory ahead of the consumer. Shared runtime
preparation is serialized between normal jobs and resume readers through a
cancel-aware lock wait that re-checks cancellation after acquiring (a Stop
that arrives while waiting or just before the acquire completes refuses and
releases the just-acquired lock), and the single overall deadline covers
runtime preparation (its remaining budget is part of the runtime
cancellation predicate; after `ensure_runtime` returns, the reader re-checks
both Stop and the deadline and refuses before spawning), collection, the
terminal wait (bounded and cancellation-aware: a Stop during the wait
refuses instead of blocking), the post-terminal drain (which also observes
cancellation) and exit. Retirement closes stdin, kills and re-waits after a
timeout, drains and joins the stdout reader before closing its pipe on the
background read thread, records cleanup failure instead of silently
swallowing it, and confirms process/reader termination. A failed retirement
fails the collector instead of recording `COMPLETE`; the app fences an
overlapping replacement read until the cancelled outer read/retirement
thread is reaped.
Masa text becomes a period only for unambiguous single-month
forms; ranges, annual years and multi-year text are omitted, and
submission-basis receipts present no masa gaps. A failed read delivers an
explicit failure outcome that is reported as the suggest error, not
silently discarded. The suggestion dialog is a tracked editor
dialog whose creation and destruction synchronize the state machine's
dialog flag: while it is open every editor action is refused, and both the
pending read and Apply are bound to the scope captured at suggest time
(the operator NPWP/year actually read and returned by the worker, the loaded
case link with the actual case_url and period field values, the catalog
object, and monotonic scope/provenance generations) — the dialog
visibly states that source scope (local workbook NPWP, year basis, source year, target period,
plus the loaded case link when one is bound) so the operator sees the
association before applying. The source is the operator's local resume workbook, not a Coretax-verified taxpayer identity. Apply requires an explicit confirmation checkbox stating the source/target period match, then re-verifies the captured scope, including the received NPWP/year and
current generations; a changed and restored operator scope/case/period, an
intervening reload, a different catalog, or missing confirmation refuses
Apply with a fixed status message. Restoring visible values does not roll
back a generation; the operator must start a fresh suggestion and confirm
it. The tax-type to working-paper
mapping is a reviewed
heuristic, not Coretax evidence, and covers PPh Badan, PPh 21-26, PPN and
Unifikasi present or missing, aggregating every matching observed label and
flagging masa with amendments or per-year gaps between observed periods.

## Transport and response

The call reuses `CORETAX_BROWSER_REQUEST` and Coretax's `X-DGT-CODE` checksum
inside the bound iframe. The session token stays in the page and never reaches
Python, logs, files or process arguments. The API binds its case to the bound
page case when exposed, and a save requires prior routing and form-load
evidence: the payload case, subprocess, workflow step and component must match
the unique routing binding and the loaded record, and the loaded `Taxpayer` and
`Tin` must remain unchanged. Mismatches refuse before transport. The API checks
Stop and the case/frame binding before dispatch, sends at most one request and
never retries. Each new `view()` or `routing_binding()` refresh clears its
corresponding cached evidence before transport and publishes replacement
evidence only after full validation, so a refused or contradictory refresh
leaves `save()` refused. A later successful form-load refresh keeps read-back
access after a dispatch without resetting the attempt marker. One API instance
may dispatch one save: after a success or an uncertain outcome, another save
raises `already_dispatched`. A proven pre-dispatch binding refusal, token,
expired-token or origin refusal rolls back the attempt marker and may be
retried.

Only HTTP 200 with `IsSuccessful: true` and `ErrorCode: 0` is `ok`. An explicit
`IsSuccessful: false` is `rejected`. Other responses, transport failures and
post-dispatch binding changes remain `malformed`, `http_error` or `uncertain`.
A reported success is not proof of persistence until the same record is read
back through the reviewed form-load path.

## UI and tests

The desktop editor saves local JSON drafts and posts through **Posting KKP ke
Coretax** after explicit confirmation. Synthetic tests cover form-load and
routing validation, payload construction and mapping refusals, seven-tab
section layout, plan and description row editing, borrow-document row editing
and payload/read-back mapping including confirmed identity and preserved
non-overlay fields, browser binding and transport, payload validation,
pre-dispatch refusal paths, confirmation cancellation, post-confirmation
Stop/lost-terminal controller and editor regressions, response classification,
read-back matching, and editor state after COMPLETE, PARTIAL, BLOCKED, and
CANCELLED outcomes. Stale-write coverage includes digest stability and
sensitivity over the guarded scope (including the period and working-paper
selection fields), overlay diff counts, the worker refusing a changed Coretax
record with `BLOCKED` before any confirmation or write, and the worker
re-checking the record after affirmative confirmation and refusing drift
during the consent window with `BLOCKED` and no dispatch. They do not
certify live acceptance or persistence. Run them on GitHub runners and bind results to
the exact head.
