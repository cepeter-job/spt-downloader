# Audit Program Generator

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Authorized Simpan workflow

On 21 Dec 2026, owner approved one narrow Coretax write exception for Audit
Program Generator alongside [KKP workflow](kkp.md).
Exception permits only captured Audit Program **Simpan** call:

- `POST https://coretax.intranet.pajak.go.id/casemanagement/api/generichandler/save`
- from bound `case-components/id-ID/form-render/{case}` iframe of exact
  operator-provided `case-management/id-ID/case-routing/{case}` page
- with complete reviewed envelope and `RequestingAction: "Save"`.

Same owned, authenticated form iframe may call two reviewed read routes:

- `POST /casemanagement/api/generichandler/view` with six captured request
  keys (`CaseAggregateIdentifier`, `CaseSubProcessIdentifier`,
  `MainSubProcessIdentifier`, `FormId`, `RequesterWorkflowStepIdentifier`,
  `RequesterFormId`) to load current form record.
- `POST /casemanagement/api/caserouting/view` with
  `{AggregateIdentifier, LanguageId: "id-ID"}` to resolve matching
  `WorkflowStepIdentifier` and `FC I.02.1_FORM002` component `RecordId`.

Exception authorizes no other Coretax write, document generation,
signature, attachment upload, workflow advance or submitted-return change.
Local draft save stays separate local-file action.

## Captured evidence

Operator supplied one sanitized Network capture from authorized test case.
Capture proves save endpoint, method, envelope shape and reported success
response. Live read-only inspection later captured form-load and routing
responses, reference-data catalogs and period-code catalog. Live save with
unchanged loaded payload returned HTTP 200 `IsSuccessful: true`,
`ErrorCode: 0`. Immediate form-load read-back showed same collection counts.
Live save added no duplicate rows. Actual mutation persistence through
read-back remains unproven. Validation failures, partial-`Data` behavior
and whether Simpan advances workflow remain unproven. Save response carries
no record or revision identifier.

Captured envelope has exactly these keys:

`CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data`,
`RequestingAction`, `workflowComponentIdentifier`, `WorkflowStepIdentifier`,
`IsReadOnlyForm`, `RequiresValidationEditableForm`,
`RequiresValidationReadOnlyForm`.

`Data` has 57 fields: six text fields (`DocumentVersioning`, `AuditPurpose`,
`Taxpayer`, `Tin`, `StartTaxablePeriod`, `EndTaxablePeriod`) and 51 collections.
Captured success response is HTTP 200 with `IsSuccessful: true`,
`ErrorCode: 0`, `Message: null`, `Payload: null` and `DocumentId: null`.

Live form-load response wraps `Payload` with `CaseAggregateIdentifier`,
`CaseSubProcessIdentifier`, `FormId`, `Data` and `Portal: false`. Its `Data`
has same 57 keys. Workflow component and step identifiers come only from
routing response. Routing returns one row per sub-process. Exactly one row
for requested `SubProcessIdentifier` must provide one `WorkflowStepIdentifier`
and one matching component with `Code: "FC I.02.1_FORM002"` and UUID `RecordId`.
Valid save payload requires all three identifiers.

Captured reference catalogs include all 14 `WORKING_PAPER_TYPE` codes, 21
`RETURN_SHEET_TYPE` codes, `AUDIT_METHODS_01/02`, 17 `AUDIT_TECHNIQUES_*`
codes, `VERSIONING` and `AUDIT_PURPOSE`. Captured `PERIOD` codes repeat
month twice before year: `2025-01` is `01012025` and `2025-12` is
`12122025`. Catalog contains 12-by-12 month pairs per year. `31122025` is absent.

## Payload boundary

`spt_desktop/audit_program_api.py` accepts only complete reviewed payload.
It validates exact envelope keys, UUID identifiers, `FormId`
`FC I.02.1_FORM002`, `RequestingAction` `Save`, three form flags, exact
57 `Data` keys, reviewed `Normal`/`COMPLIANCE` profile, non-empty unique
working-paper selection, eight-digit repeated-month period codes with
start no later than end, and typed row shapes. Form-load shares builder's
loaded-profile check, requiring `Normal`/`COMPLIANCE` profile and empty
revision collections. Only technique fields take lists. Other scalar
fields accept `None` or text. API refuses unknown working-paper codes,
non-empty revision collections, unknown row keys and unsupported scalar types.

`spt_desktop/audit_program_payload.py` builds complete payload only from one
loaded form record. Same profile check as API rejects records unless
`DocumentVersioning` is `Normal`, `AuditPurpose` is `COMPLIANCE` and
revision collections are empty. Builder preserves loaded profile and identity.
It keeps loaded `Data` object and overlays only reviewed draft fields:
periods, working-paper selection and Normal plan/uraian rows. Loaded identity,
attachments, other rows and revision collections stay as Coretax returned them.
Normal-only validator still refuses non-empty revision collections. Local draft
never replaces whole `Data` object. Builder refuses unknown working-paper,
return-type, position, method or technique mappings. Never guesses codes.
Draft's exact case-routing link must match loaded `CaseAggregateIdentifier`.

`spt_desktop/audit_program_browser.py` binds exact operator-provided case
page and its single reviewed `form-render` iframe for `FC I.02.1_FORM002`.
It compares frame's `subProcessId` and `componentId` with reviewed routing
binding, waits for visible enabled `Simpan` control, checks case route and
iframe binding before and after each call, and uses read transport for
`view`/`routing` and write transport for `save`.

Desktop editor still saves local JSON drafts. Direct save stays disabled
until confirmation flow is reviewed and wired.

## Transport and response

Call reuses `CORETAX_BROWSER_REQUEST` and Coretax's `X-DGT-CODE` checksum
inside bound iframe. Session token stays in page, never reaches Python,
logs, files or process arguments. API binds case to page case when exposed.
Save requires prior routing and form-load evidence. Payload case, subprocess,
workflow step and component must match unique routing binding and loaded
record. Loaded `Taxpayer` and `Tin` must stay unchanged. API refuses
mismatches before transport. API checks Stop and case/frame binding before
dispatch, sends at most one request and never retries. Each `view()` or
`routing_binding()` refresh clears corresponding cached evidence before
transport and publishes replacement only after full validation. Refused or
contradictory refresh leaves `save()` blocked. Successful form-load refresh
after dispatch keeps read-back access without resetting attempt marker.
Each API instance may dispatch one save. After success or uncertain outcome,
another save raises `already_dispatched`. Proven pre-dispatch binding, token,
expired-token or origin refusal rolls back attempt marker and permits retry.

Only HTTP 200 with `IsSuccessful: true` and `ErrorCode: 0` is `ok`. Explicit
`IsSuccessful: false` is `rejected`. Other responses, transport failures and
post-dispatch binding changes remain `malformed`, `http_error` or `uncertain`.
Reported success alone cannot prove persistence. Read back same record
through reviewed form-load path.

## UI and tests

Desktop editor still saves local JSON drafts. Synthetic tests cover
form-load and routing validation, payload construction and mapping refusals,
browser binding and transport, payload validation, pre-dispatch refusals
and response classification. Tests cannot certify live acceptance or
persistence. Run them on GitHub runners and bind results to exact head.