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
    operator-selected `case-management/id-ID/case-routing/{case}` page
  - with the reviewed complete envelope and `RequestingAction: "Save"`.
- operator-confirmed attachment file upload through the reviewed Coretax
  **Lampiran** upload control inside the same bound form iframe:
  - `POST https://coretax.intranet.pajak.go.id/documentmanagement/api/upload/newupload`
  - `multipart/form-data` with the captured `upload-document-form` field order
    and fixed Lampiran values, from the same bound form iframe;
  - followed, only after an acknowledged upload, by one complete captured
    Simpan call that preserves the loaded record and appends the new verified
    `Lampirans` row.
  An upload route is not authorized until live request evidence exists and the
  implementation pins it; never guess an endpoint or reuse an unrelated upload
  API.
- operator-staged **Lampiran** deletion only through the same captured Simpan
  call. The live UI trash action is a local Angular row removal with zero
  network requests; persistence is the normal
  `POST /casemanagement/api/generichandler/save` with the remaining
  `Data.Lampirans` list and `RequestingAction: "Save"`. No dedicated delete
  endpoint exists or is authorized, and staging a deletion in the editor sends
  no request; only **Posting KKP ke Coretax** persists it.

The same owned, authenticated form iframe may call three reviewed read routes:

- `POST /casemanagement/api/generichandler/view` with the six captured request
  keys (`CaseAggregateIdentifier`, `CaseSubProcessIdentifier`,
  `MainSubProcessIdentifier`, `FormId`, `RequesterWorkflowStepIdentifier`,
  `RequesterFormId`) to load the current form record.
- `POST /casemanagement/api/caserouting/view` with
  `{AggregateIdentifier, LanguageId: "id-ID"}` to resolve the matching
  `WorkflowStepIdentifier` and the `FC I.02.1_FORM002` component `RecordId`.
- `GET /referencedata/api/currentreferencedata/id-ID/<types>` with the 21
  reviewed reference type names: `WORKING_PAPER_TYPE`, `RETURN_SHEET_TYPE`,
  `AUDIT_METHODS`, `AUDIT_TECHNIQUES`, `VERSIONING`, `AUDIT_PURPOSE`,
  `AUDIT_DATA_REQUEST`, and the 14 per-working-paper `TaxReturnsAccounts*`
  reference types (`CIT_CONVENTIONAL_BANK_TAX_RETURN_ACCOUNT`,
  `CIT_GENERAL_TRADING_AND_SERVICE_TAX_RETURN_ACCOUNT`,
  `CIT_MANUFACTURING_TAX_RETURN_ACCOUNT`,
  `CIT_PENSION_FUND_AND_INSURANCE_TAX_RETURN_ACCOUNT`,
  `CIT_PROPERTY_AND_INFRASTRUCTURE_TAX_RETURN_ACCOUNT`,
  `CIT_SHARIA_BANK_TAX_RETURN_ACCOUNT`,
  `CIT_SECURITIES_AND_FINANCING_TAX_RETURN_ACCOUNT`,
  `PERSONAL_INCOME_TAX_RETURN_ACCOUNT`, `WITHOLDING_TAX_RETURN_ACCOUNT`,
  `LAND_AND_BUILDING_TAX_RETURN_ACCOUNT`, `CIT_OIL_AND_GAS_TAX_RETURN_ACCOUNT`,
  `STAMP_DUTY_TAX_RETURN_ACCOUNT`, `STLG_TAX_RETURN_ACCOUNT`,
  `VALUE_ADDED_TAX_RETURN_ACCOUNT`) to refresh the Audit Program caption
  catalog.

The exception does not authorize any other Coretax write, document generation,
signature, workflow advance or submitted-return change. The local draft save
remains a separate local-file action.

## Lampiran upload boundary

- Upload requires a prior successful live load of the exact case link with
  verified `Taxpayer`/`Tin`. Before dispatch the worker re-reads and binds the
  same case/form iframe and captures an authoritative pre-dispatch `Lampirans`
  snapshot from the reviewed form-load response.
- The operator opens one **Unggah Lampiran** dialog, fills the captured live
  fields, explicitly selects each local file and receives private confirmation
  showing the verified case, taxpayer, filename, size, SHA-256, upload action
  and the immutable validated `upload_fields` snapshot (document number, dates,
  subject, sender, originality, description, notes, tag, language, tax year and
  month). The controller verifies the confirmation packet against the job-start
  `upload_fields`; the affirmative reply echoes that same snapshot, and any
  mismatch refuses agreement before dispatch. Templates, drafts and folder scans
  never trigger automatic upload. In Qt, switching to another case clears the
  cached label and all upload defaults derived from it, even after a declined
  upload. Selecting a file in the new case does not supply a label.
- Before confirmation and before dispatch, verify the selected absolute file and
  every ancestor path are regular non-reparse paths with pinned filesystem
  identities, within live-verified type and size limits. After confirmation and
  before the single dispatch, revalidate the same pinned identities and reread
  the exact approved bytes by handle-bound read (no path-reopen substitution) to
  confirm unchanged bytes/hash. Unsupported type/size, changed bytes, identity
  mismatch, missing pin, or unbounded/ambiguous control is refused before any
  request.
- Before confirmation and again immediately before dispatch, preflight refuses
  existing rows that would make the unique-correlated readback impossible: a
  `SupportingDocumentName` already matching the selected filename, a present
  `SupportingDocumentAggregateIdentifier` that is not a non-empty string, or
  duplicate aggregate identifiers within the list (case-insensitive). Such a
  known ambiguity returns `BLOCKED` with zero upload and zero Simpan dispatches.
  A legacy row with the optional aggregate key absent stays accepted.
- Local disk paths and file bytes never enter logs, GUI events, process
  arguments, templates, drafts, diagnostics, or unrelated services. Only the
  exact approved bytes may travel through the authenticated owned browser/page
  to the captured Coretax upload endpoint in the bound form iframe; session
  tokens stay in the page and never reach Python/logs/files. No credentials or
  session material reach the GUI or logs.
- Use only the application-owned worker and authenticated session. Honor Stop
  before dispatch; send at most one upload request per file and at most one
  complete Simpan request to persist its verified row; never automatically
  retry either dispatch. Only the reviewed explicit success response is an
  acknowledgement. Explicit refusal blocks that file. Malformed, empty,
  transport-loss, post-dispatch uncertain outcomes, or worker/controller
  interruption after dispatch begins are `PARTIAL` with a
  do-not-reupload-until-reconciled caution.
- After an acknowledged upload, the worker re-reads the form and rebinds the
  route through the reviewed read paths immediately before Simpan. The entire
  pre-upload `Data`, identity, and route binding must be unchanged; any
  intervening change (including an unrelated `Lampirans` or Detail Tujuan row)
  or a returned aggregate identifier colliding with an existing row is
  `PARTIAL` with no Simpan dispatch and no reupload, never silently rebased.
  Only then does the worker append one new row built from the operator label and
  the validated response (`DocumentNumber`, `SupportingDocument`,
  `SupportingDocumentName`, `SupportingDocumentAggregateIdentifier`) to the
  verified record and send one complete reviewed Simpan call. The Simpan call
  preserves every other loaded field unchanged. It is not sent when the upload
  response is rejected, malformed or uncertain.
- After the Simpan acknowledgement, read the form back through the reviewed
  form-load path and require one uniquely correlated new `Lampirans` row
  (identifier/fields captured from live evidence) for the confirmed scope and
  exact selected file. A successful response or filename alone is not proof of
  persistence. Every pre-existing `Lampirans` row and every other protected
  loaded field must be preserved unchanged; duplicate IDs, replacement/removal,
  ambiguous correlation, or identity/workflow change is `PARTIAL`. Same-name
  pre-existing rows are refused earlier at preflight before any upload. Existing
  two-key legacy attachment rows are accepted on load; optional
  `SupportingDocument`/`SupportingDocumentAggregateIdentifier` row keys are
  validated when present.
- A stale form view refuses upload and staged-deletion save before dispatch with
  reviewed reload guidance (`worker.audit_program.upload_stale` or
  `worker.audit_program.post_stale`); the operator must run **Muat Data Live
  Coretax** again before starting another upload or post. Both stale terminal
  codes clear loaded authority and disable write actions while preserving the
  editable draft; duplicate-draft and declined-consent refusals keep current
  provenance.
- The Simpan payload builder preserves loaded `Lampirans` rows; it never
  overlays unverified local attachments and removes only rows staged for
  deletion by exact live identity under the boundary below. The upload workflow
  adds only the row verified from the captured upload response after operator
  confirmation.

## Lampiran staged deletion boundary

- Live capture of the Coretax Lampiran trash control showed zero network
  requests on the click, then one normal Simpan request
  (`POST /casemanagement/api/generichandler/save`, `RequestingAction: "Save"`)
  with `Data.Lampirans: []`, HTTP 200 `IsSuccessful: true`, and a reload
  form-load read-back with zero `Lampirans` rows. No dedicated delete endpoint
  exists, so deletion is never dispatched as its own write.
- A live-load packet may carry an optional `lampirans` list of unique,
  well-formed identities (`document_number`, `filename`, `aggregate_id`,
  `fingerprint`) taken from the loaded `Lampirans` rows. `fingerprint` is the
  canonical SHA-256 of the complete live row. Only rows with a non-empty
  `DocumentNumber`/`SupportingDocumentName` and a well-formed GUID
  `SupportingDocumentAggregateIdentifier` are carried; malformed, legacy and
  duplicate-aggregate rows are preserved untouched and cannot be staged for
  deletion. Loading never writes to Coretax.
- The editor lists the carried live rows in the Lampiran tab and stages a
  selected row's deletion locally; the row disappears from the table and the
  status reports the staged count. Staging sends no request. Fresh live load,
  template load, changed case link or provenance invalidation clears staged
  deletions; a declined post confirmation keeps them staged.
- **Posting KKP ke Coretax** remains the only persistence path. When deletions
  are staged, the confirmation dialog shows their count, and an affirmative
  reply may include `lampiran_deletions` as a list of
  `{document_number, filename, aggregate_id, fingerprint}` identities; otherwise
  the reply shape is unchanged. The controller validates the same bounded
  identity shape before signalling the worker.
- The worker validates the staged identities against both the pre-consent view
  and the fresh post-consent form view, then again while building the Simpan
  payload. A row is removable only when all three identity fields, the
  case-insensitive GUID and the complete-row `fingerprint` match, with exactly
  one match per identity. Ambiguous matches, stale or missing identity, any
  other field change such as a changed `SupportingDocument`, or a malformed
  deletion list refuses with `AuditProgramRefused('lampiran')` before any
  dispatch, mapped to the existing stale-form `BLOCKED` message and requiring a
  fresh live load. Every other loaded row, including malformed or legacy rows,
  stays unchanged.
- A refused staged-deletion post invalidates loaded provenance, clears the
  staged deletion list and requires a fresh live load before another post. A
  successful upload also invalidates loaded provenance so the displayed live
  attachment rows and stale-write baseline refresh only through a new live
  load.
- After an acknowledged Simpan, read-back must equal the preserved loaded
  fields with `Lampirans` replaced by the exact post-removal rows; any
  resurrected, removed or altered row is `PARTIAL`. On confirmed `COMPLETE` the
  editor clears staged deletions and removes them from the displayed live list;
  confirmed failure or cancellation invalidates loaded provenance as above.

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

The authorized Lampiran upload capture from the served
`upload-document-form` component and live response pins:

- `POST /documentmanagement/api/upload/newupload` as
  `multipart/form-data`, with the page-memory `Authorization` token (never
  returned to Python), `Content-Disposition: multipart/form-data`, and the
  exact ordered fields: `DocumentTypeName`, `DocumentNo`, `DocumentDate`,
  `DocumentSubject`, `DocumentOriginality`, `DocumentDescription`, `Recipient`,
  `DocumentTag`, `NotesAndComments`, `Language`, `DocumentReceiptDate`,
  `IsTaxpayerDocument`, `PicTinNik`, `Action`, `RelatedDocumentAggregate`,
  `DocumentSender`, `Classification`, `IsPhysicalDocument`, `PhysicalDocStatus`,
  `UnitCode`, `File.DocumentNumber`, `File.FileName`, `File.File`,
  `File.VersionNumber`, `CaseAggregateIdentifier`, `CaseNumber`, `TaxType`,
  `TaxYear`, `TaxMonth`, `DocumentTypeConfigurationAggregateIdentifier`,
  `TaxpayerAggregateIdentifier`.
- One desktop **Unggah Lampiran** dialog exposes the captured live fields:
  top `Nomor/Nama Dokumen` (the Simpan row label), then `Tindakan *`, `Nama
  Jenis Dokumen *`, `Nomor Dokumen`, `Dokumen Wajib Pajak`, `Tanggal Dokumen *`,
  `Tanda Terima Dokumen *`, `Perihal Dokumen *`, `Pengirim Dokumen *`, `Keaslian
  Dokumen *`, `Deskripsi Dokumen`, `Catatan & Komentar`, `Tag Dokumen`,
  `Klasifikasi *`, `Bahasa *`, `Dokumen Fisik`, `Tahun Pajak`, `Bulan Pajak`,
  and `Mengarsipkan *` (the local file picker). `Tindakan *` stays the only
  authorized `Add New Document` (`Action: AddDocument`) choice, `Nama Jenis
  Dokumen *` stays the pinned `[AUD20053] Lampiran Pemberitahuan Pemeriksaan`
  configuration `732d2025-b914-408e-893a-6dcd57225201`, `Klasifikasi *` stays
  `Biasa` (`STANDARD`), and `Dokumen Wajib Pajak`/`Dokumen Fisik` stay false.
- The upload dialog is tracked with the other editor dialogs, so load, sync,
  post, upload and row actions are refused while it is open. Opening pins the
  exact loaded `case_url`, stale-write digest and overlay scope; submitting
  rechecks idle phase, live provenance, current case link and that pinned
  binding, refuses with zero worker launch on any drift or stale close, and
  closing clears the binding.
- Captured wire mapping for the operator dialog: top `Nomor/Nama Dokumen` is
  stored in the new `Lampirans.DocumentNumber` row; `Nomor Dokumen` travels in
  `DocumentNo` and `File.DocumentNumber`; `Tanggal Dokumen *` and `Tanda Terima
  Dokumen *` are entered as `dd-mm-yyyy` and sent as ISO `YYYY-MM-DD`;
  `Perihal Dokumen *` maps to `DocumentSubject`, `Pengirim Dokumen *` to
  `DocumentSender`, `Keaslian Dokumen *` (`Original`/`Copy`) to
  `DocumentOriginality`, `Deskripsi Dokumen` to `DocumentDescription`, `Catatan
  & Komentar` to `NotesAndComments`, `Tag Dokumen` to `DocumentTag`, `Bahasa *`
  (`Indonesia`/`English`) to `id-ID`/`en-EN`, `Tahun Pajak` to `TaxYear`
  (4-digit year, 1980 through current year), and `Bulan Pajak` to `TaxMonth`
  using the captured served month codes `Januari` `TD.00701` through `Desember`
  `TD.00712` (`Juni` = `TD.00706`). `CaseNumber` stays empty; the live UI sent a
  literal `"undefined"` there, which is not reproduced. The selected file bytes
  travel only as `File.File` with `File.FileName` matching the selected
  basename; local paths never travel to the page.
- Accepted upload acknowledgement: HTTP 200 JSON with `IsSuccessful: true`,
  `ErrorType: 0`, `ErrorCode: 0`, and `Payload` matching the captured case,
  `DocumentTypeCode: AUD20053`, configuration identifier, `BusinessProcess:
  AUDIT`, `DocumentStatus: APPROVED`, `DocumentClassification: STANDARD`,
  `DocumentOriginality: Original`, `LanguageId: id-ID`, `Version: 1`, a GUID
  `AggregateIdentifier`, non-empty generated `DocumentNumber`, and a `FileName`
  equal to the selected basename or the captured numeric rename tied to that
  response number: `<stem>_<DocumentNumber>.<suffix>` only when `DocumentNumber`
  matches `DN[0-9]+` (captured `Temp0.pdf` acknowledged as
  `Temp0_DN20261798526918574448.pdf`). Any unrelated name, matching nonnumeric
  document-number rename, wrong number, wrong suffix, path separator or control
  character is treated as malformed. A response that cannot be correlated stays
  `PARTIAL` with no Simpan.
  `IsSuccessful: false` is an explicit
  rejection (`BLOCKED`); malformed, empty, transport-loss or uncertain
  responses remain `PARTIAL` and never trigger Simpan or retry. A malformed
  upload response records only a fixed structural rejection reason
  (`audit_program_upload_malformed_reason`) in diagnostics, never raw response
  values.
- Duplicate preflight before consent and again before dispatch refuses a
  pre-existing `Lampirans` row whose `SupportingDocumentName` equals the
  selected basename or matches the captured rename pattern
  `<stem>_DN<digits>.<suffix>` (the server-generated `DocumentNumber` shape
  observed live), alongside the existing unverifiable-aggregate checks.
  Post-upload aggregate collision remains a separate check.
- Authorized Lampiran deletion capture: clicking the page trash icon produced
  zero network requests (the served Angular form removed the row locally from
  `Data.Lampirans`). Clicking Simpan then sent the normal captured
  `POST /casemanagement/api/generichandler/save` with `RequestingAction: "Save"`
  and `Data.Lampirans: []`; the response was HTTP 200 `IsSuccessful: true`, and
  a reload form-load returned zero `Lampirans` rows. No delete route was
  observed.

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
codes, `VERSIONING`, `AUDIT_PURPOSE`, the 14 per-working-paper
`TaxReturnsAccounts*` Pos SPT groups (578 captured distinct codes, merged into
the `position_codes` catalog section), and `AUDIT_DATA_REQUEST` (32 captured
borrow-document entries, stored in `borrow_documents`). The reviewed reference
GET therefore requests 21 unique reference types and the catalog has eight
sections: `working_papers`, `return_sheet_types`, `methods`, `techniques`,
`document_versions`, `audit_purposes`, `position_codes`, and
`borrow_documents`. Captured `PERIOD` codes repeat the
month twice before the year: `2025-01` is `01012025` and `2025-12` is
`12122025`. The catalog contains the 12-by-12 month pairs for each year; for
example `31122025` is absent. Only the captured `RETURN_SHEET_TYPE` codes
whose captions are literally recorded in this repository are bundled
(`ICT_RCITR`, `ICT_DCITR`, `ICT_WITR`, `ICT_WTR`, `VAT_VATR`); the remaining
captured codes are not guessed and stay available through **Sync Data
Coretax** until their captions are recorded. Pos SPT captions may repeat
across working papers or within one working paper, so `position_codes` allows
repeated captions while a single code claiming multiple distinct captions is
quarantined. All other sections keep their one-caption-per-code rule.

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
`None`). A borrow-document caption or
code from the active `AUDIT_DATA_REQUEST` catalog resolves to its canonical
code; legacy free text outside the catalog passes through unchanged. Loaded
identity, non-deleted attachments, other rows and revision collections stay as
returned by Coretax; only
Lampirans rows staged for deletion by exact live identity are removed, and the
validator still refuses a non-empty revision collection because this flow is
Normal-only.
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
blank document names; it maps the Detail Tujuan collection back to editable
rows and refuses malformed rows, blank activity purposes, unknown technique
codes, or repeated technique codes. It additionally refuses a non-empty Normal
plan or uraian collection for an unselected working paper, or a malformed
reviewed collection, instead of silently projecting a partial record as
complete.

The same module owns the stale-write guard helpers. `overlay_digest` returns the
canonical sha256 digest (sorted-key JSON, ASCII) of the loaded record's guarded
scope: every `Data` field the Simpan payload overwrites ? the period scalars,
the working-paper selection collections, the 14 plan collections, the 14
uraian collections, the borrow-document collection, and the Detail Tujuan
collection ? plus the revision
collections and the preserved `Taxpayer`/`Tin` identity. Preserved non-identity
fields stay outside the digest because the overlay never replaces them; the
post read-back still compares every preserved non-overlay field against the
original view.
`overlay_snapshot` returns a detached copy of the overlay-relevant
`Data` fields, and `overlay_diff` compares two snapshots into added/removed/
changed row counts keyed by stable row identity (return type and position code
for plan and uraian rows, document name for borrow rows, activity purpose for
Detail Tujuan rows) without ever exposing
raw row values. `detail_row_diff` produces the same added/removed/changed counts
for the draft Detail Tujuan rows against the loaded Detail Tujuan baseline.
The live load packet also carries the active catalog digest. The editor refuses
to stage a guarded packet whose catalog digest does not match its own active
catalog, and the affirmative `audit_program_save` reply carries the editor's
catalog digest. The controller compares that digest with the active catalog
before accepting the reply. The worker recomputes the active catalog digest
after re-reading the catalog and refuses a drifted catalog with the fixed
`catalog_drift` reason before any dispatch; the user-facing message maps to the
existing mapping-blocked Sync Data Coretax copy.

`spt_desktop/audit_program_browser.py` binds the exact operator-provided case
page and its one reviewed `form-render` iframe for `FC I.02.1_FORM002`. It
compares the frame's `subProcessId` and `componentId` with the reviewed routing
binding, waits for the form's visible enabled `Simpan` control, checks the case
route and the iframe binding before and after each call, and uses the read
transport for `view`/`routing` and the write transport for `save`.

The editor is divided into seven Coretax form section tabs: **Detail Kasus
Pemeriksaan**, **Pemahaman Proses Bisnis Wajib Pajak**, **Pos-pos SPT yang Akan
Diperiksa**, **General and amendment items**, **Program Uraian Pemeriksaan**,
**Rencana Peminjaman**, and **Lampiran**. Sections are listed vertically on the
left of the content panel; the active section uses the same blue selected
highlight as the KKP selector. The Pos-pos tab edits plan rows (working paper,
SPT type, SPT position); the working-paper selection itself is display-only and
follows the loaded live record (a blank inbound record shows the catalog
default prefill). The Pos SPT field is an editable choice list populated from
the active catalog's `position_codes` (merged from the captured
per-working-paper `TaxReturnsAccounts*` groups), and **Pilih Pos** lists the
readable choices for the selected working paper. Repeated live captions
within one working paper are disambiguated for display as `caption (code)`
while the stored draft and Simpan payload keep the canonical
`EWS_<prefix>_TOTnn_ACCnn` code; manual codes still pass
`validate_position_code`. **Duplikat Pos** opens the position dialog as a
template for the selected row pre-filled with the next free catalog position
for that working paper, shown by its readable caption; an exact copy would
share the source row's canonical duplicate key (working paper, resolved
return-type code, position code), so Terapkan inserts a genuinely new row only
after the shared validators accept it. The former **Terapkan ke Pos Terpilih**
bulk action and **Impor CSV** import (and their `audit_program_bulk.py` module)
are removed. The Program Uraian tab shows the same linked rows as the Pos-pos
tab (one row per plan/uraian pair) and is the only place descriptions are
edited; adding, editing, removing, or duplicating a position updates both
tables, and the position dialog edits only working paper, SPT type, and Pos
SPT. The Program Uraian tab presents Audit Technique as a multi-select catalog
list, matching the live form's list-valued `AuditTechnique*s` fields; selected
captions are stored as semicolon-separated draft text and unknown tokens are
still refused by payload mapping. The **Pemahaman Proses Bisnis Wajib Pajak**
tab hosts only the **Detail Tujuan Teknik dan Prosedur Pemeriksaan** table and
**Tambah Data / Ubah Data / Hapus Data** actions, matching the live form section
and popup instead of adding a separate tab. The former business-process local
note text area and banner are not displayed; the legacy `business_process`
draft field stays only for local draft/template compatibility and is never
overlaid. The former **Catatan Lampiran** text input is not displayed either;
the legacy `attachments` draft field stays only for local draft/template
compatibility and is never overlaid. The row dialog presents **Tujuan Kegiatan**, **Teknik Pemeriksaan**, and
**Prosedur Audit** with **Simpan** and **Atur Ulang**; **Prosedur Audit** uses
a multi-line text box with a 120 px minimum height, matching the position
procedure input. The Qt Audit Program window is resizable and supports
maximize; it has no redundant footer **Tutup** button because the window close
control remains available, and **Posting KKP ke Coretax** occupies the
bottom-right footer position. The top action area uses two rows: **Muat Data
Live Coretax** spans both rows on the left and is highlighted green on first
open until its first click, **Sync Data Coretax** and **Simpan Draft Lokal**
occupy the middle column, and **Simpan Template** / **Load Template** are
stacked top-to-bottom on the right. The method editor is a catalog choice list, not
free text. A row requires a
non-empty activity purpose, technique choices use the multi-select catalog list
(stored as semicolon-separated draft text and mapped back to stable codes in the
payload), and the procedure is optional. Live Detail Tujuan rows decode into
these editor rows, rebuild through the payload overlay, participate in the
stale-write digest and diff, and are verified by posting read-back. The Rencana Peminjaman tab presents **Rencana
Buku, Catatan, dan Dokumen yang Akan Dipinjam** as a multi-row table with
add/edit/delete actions and a validated row dialog for document and remark;
the document field is an editable choice list populated from the active
`AUDIT_DATA_REQUEST` catalog (`borrow_documents`, 32 captured entries). A
selected caption resolves to its canonical code, the table shows the readable
caption, and legacy free text outside the catalog passes through unchanged.
Local drafts and templates store the rows as objects with `document` and
`remark` keys, while legacy text values load as one row. Saved drafts and
templates use schema version 2: every catalog-bound value is stored as a
`{code, caption}` pair with the stable code authoritative plus a catalog
digest, so renamed or reordered catalog entries keep loading by code; schema
version 1 files (display captions only) still load and migrate to version 2 on
the next save. Loading a version 2 file refuses with the fixed `code` error
when a stored non-null code (purpose, method, technique, or any other coded
field) is absent from the active catalog, and when a stored null-code value
matches a catalog caption or a raw catalog key (an API code string), instead
of falling back to caption or key matching that a refreshed catalog could
silently remap to a replacement code; the editor message tells the operator
to re-select the value or run **Sync Data Coretax** first. Draft and template
files store `detail_rows` with strict detail technique-code custody, while
older files without the key default to no rows and still load; the editor
snapshot and payload overlay both carry the Detail Tujuan rows. Because a
technique selection is stored as semicolon-joined caption text, catalog
admission skips any technique entry whose caption carries the `;` separator
(and a persisted catalog with such a caption refuses), so a caption string
can always be resolved back to exactly one code list. Version 1 files carry no
digest and keep their caption resolution unchanged.
The Lampiran tab is the entry point for the separately authorized upload
workflow. After a verified live load, **Unggah Lampiran** opens one dialog with
`Nomor/Nama Dokumen` on top and the captured live fields from `Tindakan *`
through `Bulan Pajak` plus the `Mengarsipkan *` file picker below. The operator
fills the required fields, chooses a supported local attachment file, reviews
the private confirmation packet (`case_url`, `taxpayer`, `tin`, `filename`,
`size`, `sha256`, `document_number`) and confirms. The worker starts in
`mode: "upload"`, revalidates the pinned file bytes and live baseline, performs
one captured upload request, then one captured Simpan request and the required
read-back. The tab lists live `Lampirans` identities from the load packet and
stages a selected row's deletion locally; the staged rows are removed only when
**Posting KKP ke Coretax** builds and confirms the normal Simpan payload, with
the fresh-view exact-identity and read-back controls above. The former
**Catatan Lampiran** text input is not displayed; legacy `attachments` draft
fields stay hidden for local compatibility and non-deleted Coretax attachment
rows are preserved when building the Simpan payload. The
desktop editor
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
summarizes the proposed write scope: case, taxpayer, period, working papers,
and position count. It shows the Detail Tujuan count to be posted together with
the added/removed/changed counts against the loaded baseline, and appends an
explicit all-rows-deleted warning when the draft would clear every loaded Detail
Tujuan row. The dialog also
shows a non-blocking pre-post checklist of counts only — positions without
method/procedure/PIC, selected working papers without positions, and an empty
borrow list — plus a line clarifying that the Lampiran note is local-only and
never posted while the Detail Tujuan table is sent to Coretax; neither line changes the
confirm/cancel contract or the packet. When Lampiran deletions are staged, the
dialog also shows their count, and an affirmative reply adds the validated
`lampiran_deletions` identity list that the worker revalidates against the
fresh view. The affirmative reply also carries `catalog_digest` for the
controller to compare with the active catalog. Only an affirmative
confirmation carrying the
validated draft reply authorizes one `AuditProgramApi.save` dispatch for the
complete payload built from the loaded record and that draft (with staged
Lampiran rows removed only after exact fresh-view identity matching). Because the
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
fields against the draft (borrow-document captions and codes normalize to their
canonical code; Detail Tujuan technique captions map back to stable codes), and
also compares the read-back's exact confirmed `Taxpayer`/`Tin` identity and every
preserved non-overlay `Data` field against the original verified view. Only a matching
read-back is `COMPLETE`. Uncertain, malformed,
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

Qt's **Audit Program Generator** uses the case and tax year selected in the
main workspace. It opens only for the `Create Audit Program` workflow step and
shows the selected scope directly. Without a previously committed live load
with valid provenance, **Muat Data Live Coretax** requires a fresh, complete
read of **Kasus Saya**. It must match the selected NPWP, taxpayer name, case
number, year and workflow step before the worker uses the verified
`AggregateIdentifier`. A partial, stopped, failed or mismatched lookup does
not start the form load. A failed or stopped first load does not bind its URL
for retry. A mapping refusal retains that URL only for read-only catalog sync.
Before acknowledging the live form, Qt checks that its validated start and
end periods include the selected tax year. A cross-year range can qualify.
A mismatch refuses the receipt, clears any previous write authorization, and
shows the period mismatch. To switch cases, close the editor and change the
selection in the main workspace.

In legacy Tk, **Pilih Wajib Pajak** shows cases from the Coretax **Kasus Saya** picker whose
workflow step is exactly `Create Audit Program`. Confirming a case uses its
`AggregateIdentifier` in `/case-management/id-ID/case-routing/{case}` and
starts the read-only live load. The case link is read-only, and opening a local
template preserves the editor's selected case.

The editor button **Muat Data Live Coretax** replaces the former **Buka Kasus
di Coretax** action. It starts the owned `audit_program` worker with the
operator's saved browser and the **jalankan proses sedot di background**
preference: headless when enabled, visible when disabled. The worker uses the
same owned authentication and `AuditProgramPage`/`AuditProgramApi` read path,
maps one loaded `Normal`/`COMPLIANCE` record back to a draft, and delivers it
through the private interaction channel. No Coretax write is sent. The active
job retains the authorized case URL and UUID, and the controller refuses any
packet whose draft case does not match before the editor stages it. The editor
asks before discarding unsaved draft changes, except that changing
only the case-link scope input does not by itself trigger the discard prompt
(the first live load from a fresh editor therefore starts without a warning),
and disables individual case, plan,
description, borrow-document and note inputs while the load is active. Loaded
positions may be empty; local draft save still requires at least one position. The editor
prefills the period range and all 14 working papers. The period fields stay
locked; the working-paper selection is display-only — it follows the loaded
live record (a blank inbound record is a new program and shows the catalog
default prefill) and the operator cannot edit it, so a chosen working paper
without positions surfaces through the pre-post validation instead of a hard
block. The Simpan payload builder refuses a draft whose working-paper selection
differs from the loaded record's own non-empty selection, so the posted selection
is always the verified source selection. Before
a successful live load commits, every action button and the section navigator
are disabled; **Muat Data Live Coretax** remains available (also **Pilih Wajib
Pajak** in Tk, and **Hentikan
Proses** while a job is active). This includes **Simpan Template**, **Load
Template**, **Sync Data Coretax**, all position, description
and borrow-document row buttons, **Unggah Lampiran**, **Hapus Lampiran**,
**Simpan Draft Lokal**, and **Posting KKP ke Coretax**. The sole exception is a live-load mapping
refusal: when the loaded record contains a reference or working-paper type
absent from the active catalog and the worker reports the fixed
`audit_program.mapping_blocked` terminal, the editor preserves the visible
draft, invalidates live-load provenance and enters a read-only mapping-recovery
state. Only **Sync Data Coretax** (plus **Muat Data Live Coretax** and
**Hentikan Proses** while busy) is enabled until the reviewed reference read
refreshes the catalog; all editing, template, row/document, upload,
local-save and posting actions stay disabled, and a successful sync exits
mapping recovery and automatically reloads the live form before editing resumes.
If the refreshed catalog conflicts with the preserved draft, the explicit
catalog-recovery state below applies. Any provenance invalidation (template
load, changed case link, failed sync recovery, uncertain write, mapping refusal
or failed/cancelled first load with no prior provenance) disables those buttons
again until the next successful live load. A failed or cancelled reload on the
same case with existing valid provenance preserves the previous editor draft
and loaded provenance without replacing its stale-write baseline, so actions
bound to that previous verification remain available and the staged replacement
is discarded. **Simpan Template** writes the current editor values to a local JSON template,
and **Load Template** beside it reads a local JSON template back into the editor
after validation and discard confirmation; loading a template invalidates
loaded provenance, so all those buttons are disabled again until a fresh live
load. The former business-process note text area and **Catatan Lampiran** text
input are no longer displayed, while their legacy `business_process` and
`attachments` draft fields stay for local file compatibility and are never
overlaid. Borrow-document rows and Detail Tujuan
rows are loaded from Coretax, decoded into their editors and are part of the
payload overlay. The editable Detail Tujuan table lives inside the Pemahaman
Proses Bisnis Wajib Pajak tab. Live
Lampirans identity rows from the load packet populate the Lampiran table; staged
deletions are local editor state cleared by fresh load or provenance
invalidation and persisted only through posting. A
committed live load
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
stage, except that an `audit_program.mapping_blocked` terminal enters the
read-only mapping-recovery state and invalidates loaded provenance. The editor
Stop callback propagates an explicit boolean: only an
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
catalog the same way the KKP catalog refresh works. It is available after a
successful live load, and is the sole read-only recovery action after a
live-load mapping refusal while editing, submit and upload actions stay
locked. It requires a valid case link, starts the owned
`audit_program` worker with `mode: "sync_catalog"`, and
uses the same browser and background preference as live load. The worker calls
only the reviewed reference `GET` route, parses the 21 reference groups into
the eight catalog sections, validates the complete caption catalog, and stages
it privately under a job-bound path. It sends no Coretax write and no draft
packet. `position_codes` merges the 14 per-working-paper reference groups and
allows repeated captions (a single code with conflicting captions is
quarantined); `borrow_documents` reads `AUDIT_DATA_REQUEST`. The bundled
`resources/audit-program-catalog-default.json` carries the reviewed 578
position-code captions and 32 borrow-document captions. The controller
publishes the staged catalog atomically to the workspace file
`audit-program-catalog.json` only after the matching worker terminal is verified
`COMPLETE` without an accepted Stop; a failed, cancelled, stopped or rejected
terminal keeps the previous bytes and discards the staged file. The editor
reloads the workspace catalog only after that verified completion. It
reconciles the active draft, position rows and baseline by stable catalog code,
so reordered entries or renamed captions preserve the selected working papers
and profile; the working-paper listbox is rebuilt from the active catalog before
selection so renamed or reordered entries keep their stable-code selection. The
successful sync then automatically runs the live form read again using the same
case link. When the editor already held a committed live draft, the fresh live
data becomes the new stale-write baseline and local progress is merged onto it:
locally edited or added positions are preserved, locally deleted positions stay
deleted, untouched positions take all fresh live rows including duplicate keys
retained for operator repair, edited or deleted local position groups with
changed fresh cardinality retain all fresh rows for explicit repair, while a
local deletion stays deleted when the live group keeps the same cardinality even
if its captions or procedures changed, new live
rows are appended, independent
borrow-document and Detail Tujuan local/live changes merge while conflicting
edits are refused without adopting the fresh live digest, and locked header
fields come from the live record while an edited purpose is preserved. A merge
conflict retains the local edits and previous attachments, clears loaded
provenance, and keeps posting and upload disabled until a verified live reload.
Staged Lampiran
deletions are kept only when the exact row identity remains in the fresh live
attachments. A reload after mapping recovery has no prior live provenance, so it
just commits the fresh live draft. A failed, cancelled, or stopped automatic
reload keeps the reconciled draft and previous provenance. A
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
code; the reviewed bundled method caption `Langsung` maps by its stable
`AUDIT_METHODS_01` code to the synced caption (`Secara langsung`) when that code
is active. The normal document-version default is selected by the `Normal` code and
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
Payload mapping also resolves the reviewed bundled method caption `Langsung` by
its stable `AUDIT_METHODS_01` code when the active catalog renamed that code;
unknown method text still refuses with the fixed `mapping` reason.
After a live-load mapping refusal, **Sync Data Coretax** is available as the
read-only recovery action; a successful refresh automatically reloads the live
form.
The exact
live method and technique type names remain unverified until authorized manual
acceptance; only the reviewed codes `AUDIT_METHODS_01/02` and
`AUDIT_TECHNIQUES_*` are recorded.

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

The opt-in Qt workspace opens the same seven-section editor using the verified
case picker and the existing controller. It stages a private load receipt and
opens editing only after the controller reports `COMPLETE`. Simpan and
Lampiran previews require a separate, default-No decision; an attachment
deletion changes only the local list until the operator confirms a Simpan
preview that includes it. The two desktop editors share preview text and
upload field validation. The Qt tests cover accepted and refused Stop after a
staged load, read-only catalog recovery, private Lampiran consent, and the
do-not-reupload message after an uncertain upload.

The desktop editor saves local JSON drafts and posts through **Posting KKP ke
Coretax** after explicit confirmation. In Qt, **Simpan Draft Lokal** validates
the draft, writes it atomically to a per-case recovery file in the local AppData
`SPTDownloader` workspace without asking for a file name or path, and shows the
`Simpan Draft Berhasil` popup. The recovery path is
`audit-program-drafts/<npwp>-<year>-<sanitized_case>-<sha256[:16]>.json`; its
`spt-audit-program-local-draft` version 1 wrapper stores the expected
`npwp`/`year`/`case_number` scope, the current draft and the committed live
baseline. Opening the Qt Audit Program window automatically loads the saved
recovery draft for that scope into the editor and keeps it as pending recovery
progress. A corrupt wrapper or a scope mismatch is refused with the fixed
recovery error and the editor starts from fresh prefill without restoring that
file. Before merging, the embedded case URL of the saved draft and of any saved
baseline must match the verified live case; a mismatch is refused without
consuming the recovery file or enabling posting. The next successful live load
for the same scope merges the saved draft and its saved live baseline onto fresh
Coretax data using the live-reload merge rules, then clears the pending recovery
progress and makes the fresh live draft the new baseline. Loading a template
clears pending recovery progress. A failed, cancelled or stopped live load keeps
it. A confirmed posting that reaches `COMPLETE` clears pending recovery progress,
removes the per-case recovery file, and shows the info popup **Audit Program
Berhasil Disimpan di Coretax, Silahkan Lanjutkan di Coretax** when the window is
not closing. Before a posting dispatch,
generation-bound markers are persisted beside the draft and in a workspace-root
fallback, recording a `pending` or confirmed `obsolete` state for the saved
file generation. Uncertain outcomes (`PARTIAL`, `ERROR`, confirmed or late
cancellation, and interrupted posting) retain the pending draft and its markers
for explicit reconciliation without automatic replay or retry. A valid pending
marker blocks load, save and a new posting regardless of the file's current
mtime generation, preserving its bytes and markers until reconciled; posting
also refuses malformed markers and preserves existing valid obsolete markers.
When a valid obsolete marker occupies one slot, posting writes pending
protection for the current saved draft generation to the free slot; it refuses
dispatch before starting when no slot can persist that pending marker.
Markers are validated in full; empty, unknown or malformed markers fail closed
with the fixed recovery error and preserve bytes without automatic deletion or
replay. Only known no-write outcomes clear the pending marker (and only that
pending marker) while keeping the recovery file and any obsolete marker. A
confirmed complete post requires the obsolete
marker state before stale drafts can be discarded; a later acknowledged save
may replace an obsolete marker bound to an older generation, while an unbound
marker refuses a new save before replacing bytes. **Simpan Template** still asks
for a JSON file destination. Legacy Tk keeps its file picker. Synthetic tests cover form-load and
routing validation, payload construction and mapping refusals, seven-tab
section layout, linked Pos-pos/Program Uraian rows, readable Pos SPT and
borrow-document catalog choices, removed bulk/CSV/separate-Detail-tab controls,
editable Detail Tujuan rows inside the business-process tab, borrow-document
row editing and payload/read-back mapping including confirmed identity and
preserved non-overlay fields, browser binding and transport, payload validation,
pre-dispatch refusal paths, confirmation cancellation, post-confirmation
Stop/lost-terminal controller and editor regressions, response classification,
read-back matching, and editor state after COMPLETE, PARTIAL, BLOCKED, and
CANCELLED outcomes. Stale-write coverage includes digest stability and
sensitivity over the guarded scope (including the period and working-paper
selection fields), overlay and Detail Tujuan diff counts, confirmation Detail
Tujuan counts including the all-rows-deleted warning, catalog digest binding
across live load, save reply, controller validation and worker pre-dispatch
refusal (`catalog_drift`), the worker refusing a changed Coretax
record with `BLOCKED` before any confirmation or write, and the worker
re-checking the record after affirmative confirmation and refusing drift
during the consent window with `BLOCKED` and no dispatch. They do not
certify live acceptance or persistence. Run them on GitHub runners and bind results to
the exact head.
