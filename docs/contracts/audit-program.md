# Audit Program Generator

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Authorized Simpan workflow

Since the owner-approved change of 21 Dec 2026, the Audit Program Generator has
one narrow Coretax write exception in addition to the [KKP workflow](kkp.md).
It permits only the captured Audit Program **Simpan** call:

- `POST https://coretax.intranet.pajak.go.id/casemanagement/api/generichandler/save`
- from the bound `case-components/id-ID/form-render/{case}` iframe of the exact
  operator-provided `case-management/id-ID/case-routing/{case}` page
- with the reviewed complete envelope and `RequestingAction: "Save"`.

The exception does not authorize any other Coretax write, form-load endpoint,
document generation, signature, attachment upload, workflow advance or
submitted-return change. The local draft save remains a separate local-file
action.

## Captured evidence

The operator supplied one sanitized Network capture from an authorized test
case. It proves the endpoint, method, envelope shape and reported success
response. It does not prove the form-load request/response, persistence through
read-back, validation failures, partial-`Data` behavior or whether Simpan
advances the workflow. The response carries no record or revision identifier.

The captured envelope has exactly these keys:

`CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data`,
`RequestingAction`, `workflowComponentIdentifier`, `WorkflowStepIdentifier`,
`IsReadOnlyForm`, `RequiresValidationEditableForm`,
`RequiresValidationReadOnlyForm`.

`Data` has 57 fields: six text fields (`DocumentVersioning`, `AuditPurpose`,
`Taxpayer`, `Tin`, `StartTaxablePeriod`, `EndTaxablePeriod`) and 51 collections.
The captured success response is HTTP 200 with `IsSuccessful: true`,
`ErrorCode: 0`, `Message: null`, `Payload: null` and `DocumentId: null`.

## Payload boundary

`spt_desktop/audit_program_api.py` accepts only a complete reviewed payload. It
validates the exact envelope keys, UUID identifiers, `FormId`
`FC I.02.1_FORM002`, `RequestingAction` `Save`, the three form flags, the exact
57 `Data` keys, the reviewed `Normal`/`COMPLIANCE` profile, the eight-digit
period codes, the reviewed working-paper codes and the typed row shapes. It
refuses unknown working-paper codes, non-empty revision collections, unknown
row keys and unsupported scalar types.

The module never builds a partial `Data` object from a local draft. A partial
payload could clear fields the generator does not edit. Direct save from the
draft remains disabled until the form-load request/response, read-back proof and
the missing working-paper, position, uraian and workflow-step mappings are
reviewed. Do not guess those codes or identifiers.

## Transport and response

The call reuses `CORETAX_BROWSER_REQUEST` and Coretax's `X-DGT-CODE` checksum
inside the bound iframe. The session token stays in the page and never reaches
Python, logs, files or process arguments. The API checks Stop and the case/frame
binding before dispatch, sends at most one request and never retries. A
pre-dispatch binding refusal is distinct from an uncertain dispatched write.

Only HTTP 200 with `IsSuccessful: true` and `ErrorCode: 0` is `ok`. An explicit
`IsSuccessful: false` is `rejected`. Other responses, transport failures and
post-dispatch binding changes remain `malformed`, `http_error` or `uncertain`.
A reported success is not proof of persistence until the same record is read
back through a reviewed form-load path.

## UI and tests

The desktop editor continues to save local JSON drafts. A direct-save action
may be enabled only after the reviewed complete-payload profile and its
confirmation flow exist. Synthetic tests cover payload validation, refusal
paths, the single transport call and response classification. They do not
certify live acceptance or persistence.
