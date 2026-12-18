# Coretax KKP Generator

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Authorized KKP workflows

**Coretax KKP Generator is the explicit write exception.** Run a creation
batch from Tools in its own worker using the configured Satu Kemenkeu login
and an owned browser. Since the owner-approved change of 14 Dec 2026 the
worker creates and reconciles rows only through Coretax's own working-paper
API (`spt_desktop/kkp_api.py`); the former click-based Membuat path, its
verifier tab and grid scraping were removed. The decision followed a live
read-only inspection and one owner-authorized live create.

**Binding (`spt_desktop/kkp_browser.py`).** Authenticate before visiting the
exact operator-provided HTTPS Komponen yang Disematkan case route. Bind the
reviewed same-origin closing-conference working-paper iframe to the same case
UUID and component record, and refuse another case, a second iframe or a
changed route. Wait up to 45 seconds for one exact visible and enabled
**Buat Kertas Kerja** action in that iframe as evidence that the component is
ready: accept the reviewed ID and accessible name, or the exact visible caption
on a native non-submit button outside a form beside the visible list grid.
Refuse ambiguous candidates and show an action-specific blocked message when
it cannot be verified. Deletion waits for the unique visible reviewed
overview grid so a closed case can still report its read-only refusal.
Recheck the case route and the iframe
binding before and after every API call. Log only fixed load-step timings and
fixed refusal reasons.

**API calls.** Every call runs in the bound iframe through one fixed page
script limited to the reviewed routes: `generalInformation/view`, reference
data (`RETURN_SHEET_TYPE`, `WORKING_PAPER_TYPE`,
`WORKING_PAPER_TYPE_TAX_OBJECT_TYPE`, and only the requested `PERIOD` codes),
`workingpaper/getByCase`, `casecontext/update` (only the form's default
`WORKING_PAPER_CONTEXT` when the case lacks it), `workingpaper/create` and
`workingpaper/delete` for the selected draft described below. The
script reads the same-origin session bearer token in the page and computes
Coretax's `X-DGT-CODE` body checksum exactly as its interceptor does (verified
against live headers). The token never reaches Python, logs, files or process
arguments; a missing or expiring session blocks before anything is sent. No
other Coretax API write is permitted.

**KKP catalog refresh.** **Update Jenis KKP SPT Coretax** uses the existing
case URL in the KKP window and the same owned login and binding in a read-only mode. The desktop
submits all supported taxes for the current calendar year independently of the
Generator's selections. Build worksheet/object captions from reference data
with the creation form's own filters (tax-return list, worksheet code, valid
dates), whitespace-normalized and unique; skip worksheets without objects and
refuse malformed or ambiguous data. Save only the complete refreshed options and
never request consent or create a working paper. Ship the reviewed generic
captions as a versioned bundled catalog; a successful refresh replaces the
complete list per selected tax in the local cache, missing or unreadable
entries fall back to the bundled list and a failed refresh keeps the previous
choices. Do not put case URLs, taxpayer identities or credentials in either
catalog.

**Read-only inventory.** **List KKP yang Sudah Ada** uses the same case URL
without tax/period choices. Bind the overview, read the case and entire inventory,
refuse a foreign taxpayer or malformed source, and display caption-only rows
including non-deletable drafts. Empty inventory is COMPLETE. The job-specific
private receipt is bound by digest and does not constitute write consent.
Reject inventory packets for a different job mode and write prompts in list mode.
Do not expose source IDs, credentials, case URL or raw inventory in logs/stdout.
Clear failed or stale results. No context update, create or delete.

**Choices and preview.** Choose the worksheet and tax objects upfront in Tools
for selected taxes with catalog entries; open the first checked tax pane when
none is selected and focus an incomplete choice. For a selected tax without
entries, offer the live reference options through the existing worker choice
requests. Warn before starting a worker when no tax type is selected. Resolve
every caption to exact codes from the current reference data; a saved choice
that no longer exists is a stale catalog choice and blocks. Preview one Badan
row for the chosen period range and one row per inclusive month and selected
object for each selected Masa type; period codes are `MMMMYYYY` and must exist
with the exact previewed caption in the active PERIOD reference. For a fiscal
range crossing years, query both year-anchor candidates and require exactly
one matching active code; never split a Badan fiscal range or guess a year
anchor. Inventory/delete previews resolve reversed-month codes by reference
caption, not by inferred year. PPh 21,
Unifikasi and PPN permit any nonempty unique subset, including all objects
offered by the selected worksheet in the current reference catalog. Badan
uses one object. Use Pemeriksaan business process, Audit owner
and blank comment. Require the case business process `AUDIT`, owner `Audit`
and the main case taxpayer; refuse ambiguous client-context entries and the
unreviewed client-context `TIN` taxpayer override. The approved range is at most 12 months. Coretax has no
server-side duplicate check for Audit, so mark existing rows by exact codes
from the complete case inventory and refuse duplicates, rows of another
taxpayer and same-code rows of another business process. A single explicit
confirmation is bound by digest to the displayed batch; distinct approval is
required for another batch.

**Creation.** For each confirmed missing row, re-read the case and require
the confirmed taxpayer identity and AUDIT process, then re-read the complete
inventory and require it unchanged from the reviewed baseline. If the default
working-paper context is missing, initialize it once and revalidate both the
case (including context presence) and complete inventory before creation.
Existing rows share those complete reads. A batch with only existing rows
rechecks the complete list once after confirmation, before reporting
completion. The final successful post-create read covers any trailing
existing rows. Keep Stop checks on the existing-row path and report skipped
rows as verified only after a complete post-confirmation comparison.
The final pre-create `getByCase` read can retry once only when its 30-second
browser timer aborts the request. Each attempt checks Stop, the owned case
frame and the session token, and requires the complete inventory to match the
same reviewed baseline before dispatch. Never retry a write. Send the exact
form payload once with client GUIDs. Accept the row only when
the next inventory differs by exactly one added row with the planned codes,
the case taxpayer and AUDIT. An explicit refusal (HTTP 4xx or
`IsSuccessful=false`) with an unchanged inventory is `create_rejected`; a
server or transport error, an unreadable answer (including a missing or
non-boolean `IsSuccessful` on HTTP 200) or any other inventory change
stops as `result` after a bounded read-only reconciliation window. The server
may replace the base record ID and has kept the owner record ID; neither is
required for acceptance. Stop prevents further writes and does not undo a
request already sent. Record only fixed route/outcome categories, HTTP status,
durations, aggregate inventory counts and whether the owner record ID was
preserved. The case URL and credentials must stay out of logs, process
arguments and source control. This exception grants no additional write,
endpoint or release permissions. Gate runtime with synthetic tests and require
a separately authorized live acceptance on an exact build before treating the
API reconciliation as established live.

**Coba lagi.** Show the action beside the initial preview only after a
confirmed batch exits unsuccessfully and the owned worker signaled it reached
a row's create step. Use the same scope and reviewed worksheet/object
selections in a fresh worker. Read the complete list and validate the same
case, taxpayer and exact ordered plan before requesting new job-bound consent.
Require every row up to the last attempted row to be confirmed present, with
only an explicit create refusal and unchanged inventory allowing that row to
remain absent. A missing row with uncertain disposition holds the batch.
The plan digest and retry scope travel only on private job channels. Stop may
preserve the last create-step marker but may not advance or authorize a write.

**Delete one KKP draft.** In the same owned closing-conference iframe, use
Coretax's reviewed POST `workingpaper/delete` with only
`OwnerDataRecordId` from the selected row's original `OwnerData.RecordId`.
The deployed UI binds that identity to its per-row **Hapus** confirmation.
Admit only a unique, local CREATED Audit draft for the bound taxpayer on an
explicitly open case, with no EWS status or EWS approval and no contradictory
owner status. Require the case's working-paper context and expose separate
refusals for a closed case, EWS approval and absent or invalid context.
Show the selected draft and ask for separate, job-bound consent. A decline
ends the worker as CANCELLED before any further API call.
Re-read case eligibility and reconcile the complete inventory before dispatch,
including an in-memory digest of each original record to detect edited drafts.
The existing opted-in pre-dispatch inventory reads may repeat the same bound
list request once after timeout or transport failure (one shared retry budget
per eligible read, not per job). Each attempt has a nominal 30-second request
timeout (up to 60 seconds for two attempts, excluding guard and other overhead).
Malformed responses are intentionally not retried. Keep case, frame, token,
Stop and exact inventory checks; do not extend this permission to initial reads,
post-dispatch reconciliation or any write.
Send the delete once, and require an affirmative API response and the complete
inventory to differ by exactly that removed row. Preserve Stop, fail closed on
changed inventory and treat uncertain outcomes as PARTIAL. When only the
selected row is absent and the response did not acknowledge the request, the
terminal and preview state report both facts. Keep private
identifiers and source payloads out of diagnostics and version control. The
read-only source and control inspection did not dispatch a live deletion.
