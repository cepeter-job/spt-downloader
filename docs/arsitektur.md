<a id="arsitektur-dan-kontrak-yang-harus-dipertahankan"></a>
# Architecture and contracts that must be retained

[Back to documentation](README.md)

The application has a capture/export engine shared by the CLI and desktop. The desktop adds runtime management, credentials, process ownership, progress, and publication to Downloads. Interface changes must not expand the capture engine's authority.

<a id="peta-modul"></a>
## Module map

To locate functions and tests when starting to change code, use the [code map](peta-kode.md).
This section describes module responsibilities; the following sections set their contracts.

| Module | Responsibility |
| --- | --- |
| `coretax.py` | CLI entry point, CLI manual authentication, orchestration, workbook-set verification, staging, and local publication rollback. |
| `coretax_browser.py` | List inventory, UI response observation, origin/identity checks, View navigation, pagination, and detail checkpoints. |
| `coretax_resume.py` | Desktop selection manifest bound to inventory/scope/order/mode hashes; CLI recovery without expanding the selection. |
| `coretax_inventory.py`, `coretax_json_capture.py` | Period-filter and catalog evidence, plus observation/storage of JSON responses bound to records and capture attempts. |
| `coretax_exporter.py` | Scope and value validation, ID deduplication, workbook layout, and relative links. Does not open a browser. |
| `coretax_json.py`, `coretax_masa_json.py` and related observer/projection modules | Native response binding to identity/scope and form projection; eligibility is checked separately from mode selection. |
| `coretax_masa_templates.py`, `coretax_pph21.py`, `coretax_badan_template.py` | Verified template renderers, monetary numbers and display rules per type/form. |
| `coretax_attachments.py`, `coretax_financial_post.py`, `coretax_pdf.py` | Discovery of supported PDF hrefs/controls, POST of existing documents, bounded downloads, declarations, and byte verification through held streams. |
| `spt_gui.py`, `spt_desktop/app.py` | Entry point and Tkinter GUI, settings, buttons, and source/frozen self-tests. |
| `spt_desktop/controller.py`, `events.py` | Progress/terminal protocol, start authorization, Stop, and event processing on the GUI thread. |
| `spt_desktop/interaction.py` | SPT selection request/response and job-bound result replacement; private payloads separated from stdout/stdin signals. |
| `spt_desktop/runtime.py` | Interpreter selection, explicit worker resources, fingerprinting, dependency setup, and readiness verification. |
| `spt_desktop/worker.py` | Isolated process for authentication and capture/export. |
| `spt_desktop/faktur.py` | Appportal search per month and role, HTML result binding, portal CSV downloads, and completeness audit. |
| `spt_desktop/auth.py`, `credentials.py` | Login on inspected forms, manual challenges, and origin-based Windows Credential Manager. |
| `spt_desktop/windows.py` | Instance lock and Windows Job Object for process-tree ownership. |
| `spt_desktop/profile_lifecycle.py` | Temporary login profiles with identity markers and process leases; conservative cleanup after processes end. |
| `spt_desktop/paths.py`, `output.py`, `output_windows.py` | Known Folders, native folder/handle checks, copy verification, and Excel and PDF publication to Downloads. |
| `spt_desktop/diagnostics.py`, `diagnostic_store.py` | Diagnostic events with allowed fields, bounded queue, and rotating log files. |
| `spt_desktop/build_info.py`, `publication_recovery.py` | Validated public build identity and private publication recovery journal before output moves. |
| `scripts/ci_route.py`, `ci_tests.py`, `ci_artifact.py` | CI routing, test-coverage evidence per runner/shard, and distribution artifact content/hash checks. |
| `build_desktop.py` | Thin GUI package, `uv` bundle, resource allowlist, and built-executable checks. |

The GUI uses stdlib/Tkinter and does not import Playwright or openpyxl into its process. The worker installs dependencies in an isolated runtime. `WORKER_FILES` is an explicit allowlist; new worker modules must be added there along with their contract tests. Do not replace it with recursive directory copying, because a checkout may sit alongside profiles, results, or local environments.

## Coretax KKP Generator

Compact main-window tool buttons open a separate batch form and use the browser choice, browser mode,
and Satu Kemenkeu account from Settings. The case URL is sent through the
worker's stdin. The worker verifies the session before opening the Embedded
Component URL, then binds the `closing-conference` list iframe belonging to
the same case and component and waits for the **Buat Kertas Kerja** button as
a sign that the component is ready. That button is never clicked. Since
14 December 2026 all reads and creation use Coretax's own working-paper API
(`spt_desktop/kkp_api.py`) inside that iframe with the operator session;
tokens never leave the page. The old path that filled the form and clicked
**Membuat** has been removed.

The built-in catalog contains labels from the Coretax reference update for
all five SPT types (Badan Rupiah, Badan Dolar, PPh 21/26, Unifikasi, and PPN)
and is directly available on a new profile. If multiple working-paper
types or objects exist, the operator chooses explicitly; there is no automatic
Unifikasi multi-selection. Valid local data still replaces the built-in list
per SPT type; selections that remain valid are retained on reload. The **Update Jenis KKP SPT Coretax** button in the KKP
window uses the same Embedded Component URL and reads reference data for all
supported SPT types with the same filters as the form. A successful catalog
reload stays within the KKP window; a failed update retains the previous
catalog. **List KKP yang Sudah Ada** reads the complete inventory of cases
bound to the taxpayer, including rows that do not qualify for deletion, then
displays labels in the right panel.
List mode does not run create, context update or delete, does not request
write approval, and does not use period/SPT-selection filters.
An empty list is a valid successful result. Only captions pass through the
private job channel with a digest-bound receipt; no source IDs or payloads go
to stdout/logs. The preview is cleared if retrieval fails or the URL changes.
When a tax type is not yet listed in the catalog, its choice is taken from
reference data when preparing the preview. The SPT selection appears on the
left and the preview list and results stay on the right.

The preview loads one Badan row for the selected range and one row per
selected month and object for each Masa type. The maximum range is 12
inclusive months and may cross years (for example October 2024 - September
2025).
For Badan, the fiscal-year range stays one row; two start/end year-code
candidates are checked against exact captions in the active PERIOD reference.
If a code is missing or ambiguous, the batch is rejected before confirmation
and writing. Cross-year KKP deletion lists and previews use the original
reference captions, not year guesses from codes. PPh 21, Unifikasi, and PPN
support one, several, or all available objects within one working-paper type.
There is no special restriction on Unifikasi combinations; objects must be
unique and match the current Coretax reference. The business process
Review, Audit owner, and empty comments apply to the whole batch.
Existing rows are recognized by exact code from the complete case list.
One confirmation on the complete list authorizes one `create` request for
each row that does not yet exist. If the last list read before `create` hits
the 30-second timeout, the worker may repeat the read once with the same Stop
check, case iframe, and session. The complete list must remain identical
before `create` and gain exactly one matching row afterward.
Existing rows are also verified through a complete-list check before or after
`create`. If all rows already exist, the worker checks the complete list once
after confirmation before declaring COMPLETE.
Write requests are sent once. Any other change, ambiguous result, or Stop
ends the batch.

After creation starts and the batch fails or stops, **Coba lagi** appears next
to **Load dan Buat KKP**. A new worker re-reads the list for the same case,
taxpayer, and selection order. Rows found are marked **Sudah ada**. If a row
that may already have been submitted is still not found, check its status in
Coretax before continuing. Explicitly rejected rows may be offered again.
Every continuation requires a new confirmation.

KKP COMPLETE status states batch reconciliation and does not publish a
workbook.

If the Embedded Component URL is empty, both the **Load dan Buat KKP** and
**Pilih dan Hapus KKP** buttons show a red message below the URL field,
without opening a browser or starting a worker. The message disappears when
the URL is filled; URLs that do not match the contract remain rejected.

**Pilih dan Hapus KKP** loads local Audit drafts from the same case. The
operator selects one or more rows (Ctrl/Shift), or all eligible drafts through
the Pilih Semua KKP checklist, then confirms the count. The worker binds the
selection to the KKP owner IDs from Coretax. Before each deletion, the case
and complete inventory are rechecked. Each request is sent once and verified
before moving to the next row. The batch stops on rejection, inventory change,
or uncertain result; previous rows remain counted as verified. There is no
automatic re-deletion. COMPLETE only if all confirmed rows are verified. The
**hapus kkp selesai** popup appears once after a COMPLETE matching all
confirmed selections. PARTIAL, CANCELLED, ERROR, BLOCKED or a mismatched result
does not show the success popup.
If the list already matches and the response is not yet confirmed, the status
stays PARTIAL and rows are marked **Tidak ada di daftar**. The **Tidak** answer
immediately cancels the request. The worker explains separately if the case is
closed, the KKP has been approved in EWS, or the Kertas Kerja context is not yet
available.

## Download KKP EWS

Compact **Download KKP EWS** button logs in automatically and opens the **My Task** page through the owned
browser. The worker reads the active My Task list and each case's taxpayer name and tax year through the
session API, then asks the operator to confirm one case from the list. The confirmed case URL is kept in
the job; the worker follows the headless setting with an
application-owned profile and Satu Kemenkeu login; a visible browser is only
required for manual login. In the same case tab, detail-assignment binds the
case identity and the `excelfiles.ewsfiles` list. Download-file fetches
`originFile` with `typeField=ORIGINAL`. The session stays in the browser. The
worker checks for a safe name before download and binds the received file to
that GET response.

The 16-digit NPWP and WP name are taken from the EWS case page. The Assignment
Information layout supports visible readonly/disabled input values bound to
exact labels. Both identities must come from verified controls when using this
layout. Metadata diagnostics record NPWP status, WP name, period and source
form without identities or raw values.

The case period determines the start year. The synthetic example `01122025`
means 2025 and `102024-092025` means 2024. If the case Periode label is absent,
use `taxYear` from `result.excelfiles.ewsfiles` bound to the same case. The
list must be populated and every row, including rows without a file or rows with
an unsupported tax type, must have the same integer year 1900–2100. An empty,
invalid, or contradictory Periode label still blocks work. The period in the
Kertas Kerja table applies to each row.

As with Detail Faktur, use the shared NPWP and year resolver, with resume.xlsx
scope checks when available. Results are published to
`Downloads/NPWP - Nama WP/Tahun/KKP EWS/`. A PARTIAL retry checks the monitor and
compares old files against downloads from the same EWS case. Publication only
adds files that do not yet exist and updates the monitor. COMPLETE results
stay protected. Filters follow the SPT list and tax objects from the KKP
Generator catalog, including final PPh, all Unifikasi objects, PPh 26, and
PPN/PPnBM. Badan Rupiah/Dolar are merged if the currency is unknown. PPh 26 is
stored once because its object exists in two SPT types.
Tax folders are created only if they contain at least one original `.xlsm`
file that was successfully verified (no empty SPT folders are created). Saved
files are named according to the `Masa Pajak` label from `taxPeriodCode` (with
a tax-type/sequence discriminator if one folder contains the same period, or
retaining the validated `originFile` if `taxPeriodCode` is empty/unreadable),
while the OOXML monitor `monitor.xlsx` (`no`, `file name`, `Jenis Pajak`,
`Masa Pajak`) still records the original `originFile` name for original `.xlsm`
files that were successfully verified. By default the Windows alternate stream
`:Zone.Identifier` is retained; only when the operator checks the per-job
opt-in option on the EWS link dialog (`unblock=True`) does the worker remove
the `:Zone.Identifier` stream after `.xlsm` package verification completes,
without changing the main file contents. After a terminal COMPLETE download, an
informational popup reminds the operator not to change the folder structure
when using Upload KKP EWS; OK dismisses the popup. KKP changes remain done by the operator in the portal. Compact **Upload KKP EWS** button binds selected KKP folder to case-verified taxpayer/year scope, rejects ambiguous collision-suffixed mappings, verifies top-level `statusUpdate` (`FIRST_UPDATE` to `firstFile`, `FINAL_UPDATE` to `finalFile`) and exact file fingerprints, requests private scope/file-list confirmation, then sends one `upload-assignment` POST per verified file without automatic retry while preserving confirmed partial results, treating browser/evaluate or malformed acknowledgement as uncertain, and cautioning uncertain post-dispatch outcomes even across forced Stop.

<a id="detail-faktur-appportal"></a>
## Appportal invoice detail

The **Aplikasi Konfirmasi A → Detil e-Faktur CTAS** menu loads
`objekfakturct/index.php` into `portal/index.php`. In live observation, the
module page opened directly did not load jQuery and the **Cari** button did not
submit a search. Through the portal menu, **Cari** sends a read POST to
`hasil_oracle.php` and displays an HTML fragment. The search-scope fields are
`thpj`, `masa`, `faktur`, `pkpm`, `status`, and `npwp`. A live structure probe
on 10 December 2026 across two roles confirmed one additional empty field
`kasus`. The probe used synthetic identities and cancelled the POST before it
was sent. The worker checks that the module offers the requested filters, then
sends those six fields and one empty `kasus` through the worker-owned browser
session. Each POST runs on its own from an already verified portal document.
The worker checks response status, type and URL without following redirects.
Fragments are not mounted into the page. The parser matches NPWP, period title,
and column-title source text in the checked order.

After result identity and period are verified, the `faktur.result_shape` and
`faktur.result_cell_shape` diagnostics record cell counts, positions,
colspan/rowspan, fixed-label classification and the number of recognized
download controls (maximum 12 cells). No free text, HTML, taxpayer identities,
URLs, or download token values are recorded. These diagnostics neither change
the result contract nor open access to unverified downloads.

Operator confirmation on 11 December 2026: Penjual results for a period without
invoices may contain seven cells with no download control and the label
`hanya ada di masa 02, 03, ...` (a list of other periods). The contract accepts
a unique explicit list of months 01?12 that does not contain the period being
requested and sits in an ordinary cell without a download control. The
ellipsis notation in documentation is not part of the accepted label. Each
period and role is still searched separately; that list is not download
evidence for other periods. Unknown labels, contradictory lists or unverified
controls remain rejected. This evidence comes from operator confirmation, not
live acceptance of a new implementation.

The worker checks both controls before fetching CSVs through
`download_oracle1.php` and `download_oracle_detil.php`. The `enwp1` values come
from the respective controls and are held only in memory. Attachment names
must bind file type, NPWP, year, period, and role. The worker fetches both CSVs
sequentially with original bytes, size and time limits, and Stop checks. The
audit distinguishes complete downloads, verified empty results, PARTIAL
results, and unprocessed scope. Live acceptance of this transport requires EXE
testing from the same revision.

If background mode requires manual login, the worker verifies the newly logged-in
session in the background browser before opening the module. For results, the
worker uses year folders under the same NPWP, in the Detail Faktur subfolder.
The portal name is not an identity key. The resolver reuses one existing NPWP
root; for duplicates, only one root whose label is proven by a valid SPT
resume.xlsx may be selected. Historical scope evidence is read without being
moved. If the name is not yet verified and there is no matching SPT evidence,
only a PARTIAL audit is published. Merging and changing old folder labels
requires a separate verified migration.

<a id="bukti-json-spt"></a>
## SPT JSON evidence

JSON-hybrid mode results store the capture manifest and original response
bytes declared by selected records in
`json/<SPT name>/<ordinal>/<attempt>/` inside the SPT result folder for the CLI
and in private job storage. New desktop publication to Downloads contains only
Excel and PDF; original JSON evidence remains verified and stored in the
private job. If a historical run has a JSON folder, old evidence is retained.
A JSON conflict in the canonical year folder rejects publication without
deleting old evidence. Job metadata records
`desktop_output_policy=workbooks-pdfs-v1`; old jobs remain recoverable.
The fixed private evidence folder names are
`PPh Badan`, `SPT PPh 21`, `SPT PPh Unifikasi`, and `PPN`; other types use
`SPT Lainnya`. The original ordinal still separates each record. New run
metadata declares `json_output_layout=tax-kind-v1`; without this field readers
use the old layout `json/<ordinal>/<attempt>/`. Any other explicit layout is
rejected. Re-export reads the source layout and produces the new layout without
deleting old evidence; both selected evidence locations are checked before
replacement. Private checkpoint storage `returns/json/` stays compatible; only
the publication copy location prefix changes. Manifest contents stay literal,
including the originating checkpoint reference; these copies are evidence, not
standalone jobs for resume. The `output_json` declaration is separate from the
Excel `output_files`. Identity/scope, hash, privacy and budget verification
remain required before copying from held streams and after
staging/publication. Consent snapshots and recovery journals include JSON; old
unselected attempts are retained on overwrite. Other job files are not copied,
pure DOM mode creates no JSON folder, and the existence of copies changes
neither PARTIAL status nor native eligibility.

<a id="identitas-scope-dan-provenance"></a>
## Identity, scope, and provenance

`validate_scope` accepts an NPWP of exactly 16 ASCII digits. Leading zeros are part of the identity. The tax year is in the range 1900 to 2100; GUI/CLI input must be four digits. Do not apply `strip()`, remove separators, convert the NPWP to a number, or choose partial matches to accommodate wrong input.

Scope consists of NPWP, year, and `year_basis`. The default `period` uses tax period/year; `submission` uses the filing date. Period metadata that cannot be interpreted in a verified way becomes an error. Migration period patterns are interpreted only according to validated observed patterns, and the original value is retained.

The maintained provenance chain:

1. The search returns to an allowed HTTPS origin and search path before the NPWP is entered.
2. Exactly one row is selected, with an exact NPWP cell and the taxpayer name coming from that row.
3. The list URL proves taxpayer identity. New inventory follows only one observed SPT Dilaporkan navigation bound to the same taxpayer. The initial page after Pilih may be a draft, but draft/archive/other-status lists are not scanned. A missing, ambiguous, or identity-switching Dilaporkan navigation is not certified as an empty list.
4. The list response must have a supported schema, an explicit success status, and a row count matching the DOM. `TotalRecords` is reconciled across all pages.
5. A recognized View control opens detail; the detail URL must contain identity segments for the selected taxpayer and SPT.
6. Detail checkpoints must match scope, IDs, metadata, list position/page, and inventory provenance before being merged.

A repeated `RecordId` across statuses is merged only when metadata is consistent; `source_occurrences` preserves its occurrence origins. Code/label period pairs may be accepted only with a valid, fresh and unambiguous source catalog; each occurrence value stays literal. The [period-alias note](period-metadata-conflict.md) explains those evidence limits. Corrections with different IDs stay distinct. Metadata conflicts without equivalence evidence remain validation failures, not a basis for choosing one value.

Cross-status reconciliation is still required to read old evidence; new
inventory does not expand scope to archives. Old selection manifests and
checkpoints are not rewritten to look as if they came from a new Dilaporkan
scan.

Per-record scope metadata unavailable in old captures cannot independently prove the NPWP. Do not infer unrecorded legacy provenance. New captures carry scope metadata; available checks remain required during re-export.

Native period binding accepts the exact same literal source code or an
already supported verified caption. Inventory/checkpoint metadata values are
not normalized. Response custody checks and scope month/year limits still
take precedence over acceptance; Badan annual codes remain January to
December and Masa ranges remain unsupported. The period code on the main
payload must match the literal selection code even when listing evidence is
not yet available. Code/year differences remain identity contradictions, not
a basis for correcting captions or declaring a fallback successful.

The PPh21/Unifikasi grid catalog may use dated version selection only when
the browser clock interval owned by the capture attempt proves the same
selection at both bounds and every cutoff within them. Optional manifest
version 1 metadata is taken before View and after the final drain, then passed
to packets and checkpoints without changing response bytes. Replay does not
read the current machine clock. Corrupt stored metadata, a different attempt,
or mixed-across-packet metadata is rejected before fallback. Absence of
evidence retains the old support boundary; the Model/PERIOD dropdown unique-code
rule is not relaxed.

Before choosing a grid version, the ordinary PPh21/Unifikasi catalog and
corporate COUNTRY_CODE follow the source cache order for all Details. The
default is literal CodeDescription in stable UTF-16 order. Only the first raw
ParameterData row containing the exact substring `"DisplayIndex":` enables
DisplayIndex sorting; the safe subset accepts one family of safe JSON integers
or literal strings, with no type coercion. Code groups are formed after
sorting, while candidate evidence and selected paths keep the original response
order/index. ParameterData is retained in provenance. Malformed metadata or
unproven keys remain unsupported; replay timing, Model/PERIOD dropdowns and
request permissions are unchanged.
Explicit language contradictions on catalog/detail are checked before metadata
fallback, including packets with no observed form. Repeated ordinary codes in
PPh21/Unifikasi require `reference_order_build` on Induk: a positive hash of the
loaded vendor that provides the comparator. The observer measures once through
the existing bounded asset reader; absent assets are not fetched. Absence proof
stays compatible for unique codes, wrong proof stays unsupported, and verified
digests are stored with the selected-value provenance. The pure projector only
declares `requires_vendor`; it does not claim the browser loaded the asset.
This vendor proof requires a connected script or a script-initiator resource.
Fetch/preload entries alone are insufficient; the bounded hash check and reader
run in one evaluation. The generic source reader is unchanged.

Final environment sampling may also pump network events. New requests at that
boundary make the capture PARTIAL even if their responses were already dropped
by the MIME filter; pending counts from earlier timeouts are retained. Late
bytes are not read. Date grammar, source pins, support limits and runner
evidence are recorded in the [dated catalog report](superpowers/reports/2026-10-23-dated-reference-catalogs.md).

Every primary PPN, including Normal, must declare ReturnSheetStatusCode=SUBMITTED: a missing status is not eligible, a contradiction is fatal before fallback. The PPN `AskedTo` choice projection proves the final value from the source lifecycle. A1 export alone is insufficient: the calendar block must cover both start and end export values, or a proven invoice/facility quartet predicate, or capture-owned attempt intervals that have not all passed the bookkeeping year/period boundary. The null-facility predicate uses literal codes AS.09-01/AS.09-02. The nonnegative Normal branch reconciles two stored operands against four/six VAT components in order before using the final balance; unsafe sources or operations remain fallback. The shared balance helper accepts only exact direct fractions in binary64, besides the integral subset, and every intermediate operation must be exact and within precision bounds. FORWARD_REFUND without clear-event evidence, an active calendar and Normal-negative is not yet supported. All original values/paths, the external PeriodYear clock and audits are retained. See the [PPN choice ledger and plan](superpowers/plans/2026-10-23-ppn-choice-invariants.md).

<a id="batas-akses-baca"></a>
## Read-access boundary

The capture manifest may store optional `component_lifetime` evidence for the
SPA transition from the visible submitted-list owner to the unique corporate
owner. The context must be worker-owned with Service Workers blocked; capture
retains the original Document and exactly one main-frame navigation to the
selected URL with `?view=true`. Final checks enter the same drain fence as the
clock, so late requests do not receive COMPLETE. Known Document detours or
replacements remain fatal. An exact recognized financial-report replacement
POST only sets a veto without reading body/headers or adding request
permissions. Replay validates attempt/record/URL, rejects per-descriptor
overrides and mixed-packet evidence, then copies validated metadata. Old
captures without evidence remain readable; metadata alone grants neither L1-D
native eligibility nor mapping/PDF proof.

The L1-D native branch also requires three loaded corporate/main/vendor pins,
the literal submitted route `?view=true`, a matching source model, Induk
observed first, outside-BC04 classification and an explicit IsMigrated boolean.
The observer checks one visible L1-D form, three table components, the first
financial-grid chain and A/B accordion groups through the same corporate
structure checker. All three pins require script-provider evidence, not
fetch/preload alone; the p-table ancestor chain and first financial wrapper
must contain the actually checked table. Headers, footer colspan and
source_structure may be read; body, footer and input values are not read from
the DOM. The adapter uses CurrentFormData.L1dFormData after validated
PreviousFormData encoding, projects proven code/mask/totals and binds
provenance to the original response/container/path. Missing evidence uses
whole-record fallback; lifetime/encoding contradictions remain fatal. Replay
requires the same manifest custody. Induk mapping, financial PDFs and other
corporate forms still have their own gates.

The pure L11-A helper is separated from admission evidence, observer and
dispatcher. The current-only subset requires a null predecessor, four complete
page inventories, Facilities/Recapitulation and five table structures without
footers. Source Index, identity and year stay literal; PartnerName text is not
converted to currency. Six costs are summed in order with checks on every
intermediate, then clamped to zero only on the final result before total
reconciliation. Null cost inputs stay empty in the display and are stored as
null in provenance.
The twelve IV.B fields remain canonical and unmapped; approved templates and
format ranges are unchanged.

L11-A native integration uses the corporate-l11a-v1 marker, three loaded
script-provider pins, fresh SPA lifetime, the literal submitted route
?view=true, prior Induk and a numeric1 IsDeclareEntertainmentExpense flag on
outer/current for old proof. The optional marker
`visibility_binding=current-induk-enabled-v1` allows an absent outer when current
is numeric1 and the exact active tab/panel/form is re-proven after observation.
Null, zero, boolean or string outer, missing current and unknown explicit
markers remain unsupported.
PreviousFormData must be explicit and must not carry a nonnull L11A
predecessor. The observer binds five grids with all groups/headers/ancestry,
including IV/IV.A, before and after their four paginators. The adapter allows
only inspected seven-field requests, capacity10, four complete
Data/TotalRecords inventories and five singleton GETs or literal
DEDUCTION_METHOD,TYPE_OF_FULFILLMENT pairs. It does not read DOM/cache business
values or request additional catalogs. Original Payload/catalog/detail paths are
retained even if the order of two catalogs in the payload differs. A compared
catalog type must be requested from its originating endpoint; a wrong marker
remains a form of unsupported.
Overlap of the same singleton/pair binds all four to six reviewed routes with
all their successful sequences. Deterministically choose the earliest original
sequence per type and store provenance for every route; failed or unbound
secondary responses must not be hidden. Same-typed catalogs that differ across
endpoints remain fatal before fallback,
including metadata, duplicate order,
JSON type and number tokens. Known grid identity/snapshot/count is also fatal
without binding; counts are distinguished per endpoint and query other than
First.
The `corporate-l11a-entertainment-only-v1` profile can be used when the observer
sees no L11-A catalog request and there is no L11-A catalog packet in the
capture. This profile requires an explicit `Facilities` `null`, Entertainment
containing data, and three other server grids proven complete with zero totals
and empty `Data`.
The same provider, form ownership, page coverage, provenance and recap
reconciliation rules still apply. Partial-only catalog evidence remains
ineligible.
L3 and L11-A each check their own auxiliary packets. It does not change
templates, the twelve unresolved IV.B fields, capture/PDF limits or live
acceptance requirements.

The pure L8 helper projects eight physical rows and one footer from the
CalculationFacilitiesIncomeTaxRateReduction root; this helper does not yet
grant native eligibility, observer, dispatch or transport permission. The
ICT_RCIT/id-ID subset requires the literal original numeric year
MainFormData.TaxYear and matching outer PeriodYear within 2020..2100, safe
nonnegative integral operands without signed zero, turnover at most 4.8
billion and zero research. Captured shares must match the main taxable
thousands mask; the 11%/zero tax and captured totals must reconcile without
changing values. Provenance retains original tokens/paths, cell destinations
and the contribution of both taxes to the footer. Optional numeric/null
ExchangeRateValue is only evidence of an unused parent control.
The caller must still prove the original input equals the stable final input,
the grid internal rate is 1 and the Rupiah lifetime/route match. The rate-1
invariant on a fresh grid does not prove main stability, callback cache, async
readiness or native admission. Renderers, templates, raw capture and Audit
stay intact. See the [pure L8 plan](superpowers/plans/2026-10-24-corporate-l8-pure.md).

The separate L8 native integration uses three corporate/main/vendor script
providers, id-ID/Asia/Jakarta, the literal submitted route `?view=true` and
prior Induk. Capture arms structure observation before View: no Badan root or
L7/L13A/L13B host, including hidden ones. Root identities that later appear
must stay unique and connected; removal/replacement/duplication stays fatal
even after reinsertion, while dependent hosts that briefly appeared remain
unsupported. The 4096 record/node budget can make evidence unavailable. There
is no reading of inputs, business body/footer or Angular state. Final sampling
stays inside the late-response fence; observer/handles are released at cleanup.
Optional `corporate_l8_lifetime` metadata is manifest-owned and requires old
component-lifetime evidence. Replay validates all bindings and cross-packet
equality; descriptor overrides or corrupt present evidence remain fatal.

The L8 adapter limits to fresh current rupiah: outer/main TX03 rate, literal
numeric annual 1/12, both predecessors explicitly null and five literal
numeric-zero visibility flags on both owners. Dependent roots must be absent,
including rejecting unmapped null. Safe nonnegative integral net must equal
fiscal net; the four deduction totals must be zero and taxable must match
thousands truncation. The pure helper still checks all original
shares/taxes/footers. All original operand/control paths bind the originating
response sequence and container; outer PeriodYear stays on the Payload. There
is no catalog fetch/quietness timer, template change or new transport
permission. Other branches use one-record fallback; capture, Induk mapping, PDF
and live acceptance stay separate. See the
[L8 native design](superpowers/specs/2026-10-26-corporate-l8-native-design.md).

The pure L3 helper does not yet grant native eligibility or new transport
permission. It projects body A from the current source and body B from page
metadata already normalized by the caller, with active aliases
IncomeTax/WithholdingSlipsNumber/WithholdingSlipsDate and local row numbers per
page. Footer B comes from the captured footer payload and foreign-tax-credit
model operands; body B is not summed in place of the footer. The integral
arithmetic subset checks every operand/intermediate to fifteen digits.
Provenance stores source tokens, source/page type and destination, including
controls later overwritten or not displayed. Two standalone fields stay literal
and unmapped; observer, catalog/footer custody, native dispatch, Induk and PDF
stay separate. Empty-string dates on A follow explicit null conversion. On B,
null stays empty, but empty strings are rejected because their date consumer
differs.

L3 native integration uses the separate corporate-l3-v1 marker: capture-owned
SPA lifetime still fresh, the literal submitted route ?view=true, prior Induk,
explicit predecessor encoding and a numeric1 IsIncomeTaxOverseas flag on outer
and current MainFormData for old proof. The current-induk-enabled-v1 marker uses
the absent-outer/current-numeric1 boundary and the same active re-observation as
L11-A; it does not fill or normalize missing source fields.
The observer proves three loaded script providers and
hashes, two grid/ui-grid/p-table/form with groups/headers/spans, then turns only
its owned B paginator. There is no reading of DOM or cache business values.
The adapter binds the ten-row B request and the actually observed footer,
stores the original decoded payload with events for provenance, and requires
four inspected singleton catalog GETs. Comparator/version order and original
catalog ordinal paths are retained; missing catalogs are not fetched. B
identity/snapshot/footer and catalog locale/snapshot contradictions stay fatal
before fallback. The old generic grid Index schema is not relaxed. Final drain,
Stop, JSON custody, two unmapped fields, Induk/PDF and live acceptance are
separate.

L3/L11-A native page consumers accept a Data/TotalRecords envelope with an
optional Index that must be literal null. This metadata is retained as typed
provenance without affecting the business Index in each row. Nonnull envelope
Index, other extra fields and Result-only remain unsupported; the generic grid
contract and ten-row request are unchanged.


The L7/L11-C semantic projection accepts a literal submitted URL without query
for old checkpoints, or a URL identical with `?view=true` like the inspected
View action. Proof routes must stay exactly equal to the response frame. This
change retains existing identity, submitted-status, source, other-query and
history-route checks.

The L7 Badan business projection lives in the per-form slice
`coretax_corporate_projection_l7.py`, re-exported by
`coretax_corporate_projection.py`, separate from the structure observer and
adapter custody checks. The native
branch requires two loaded source pins, the literal submitted route, a current
source and a present `PreviousFormData` field with supported encoding, current-year
rows, safe integral numbers, and six captured totals matching the source
consumer. Rows/leading zeros/duplicates stay literal; zero profit adjustments on
the first current-year row record the original value and Induk contribution in
provenance. Unsupported forms use whole-record fallback. Old bindings without
the semantic marker remain evidence leaves; they are not template-mapping
proof. Test status, artifacts, branch limits and other work are recorded in the
[L7 report](superpowers/reports/2026-10-23-corporate-l7-semantic.md).

The separate L11-C semantic branch uses loaded corporate/main/vendor pins, the ordinary rupiah submitted route, an offline sixteen-column structure and a physical footer with an empty number prefix. Six captured totals must match safe sequential integral operations; sources are not replaced by computed results. Dates are limited to a validated ISO subset in Asia/Jakarta, with Number and Number2 kept distinct. Country labels come only from a genuinely observed id-ID COUNTRY_CODE GET, byte-custodied and sequential on the same attempt; there is no artificial fetch or cache reading. Additional catalogs unused by L7/legacy still pass all safety and snapshot checks without becoming unbound business responses. Unproven forms remain whole-record fallback. See the [L11-C plan and ledger](superpowers/plans/2026-10-23-corporate-l11c-semantic.md).

`ListObserver` observes JSON responses from browser-owned UI actions. It stores the last response and an increasing sequence number, not the entire response history in RAM. It does not read cookies/authentication headers and does not run its own write API requests.

List recovery holds the identity handle of the Document first committed on the
inspected submitted route/path/query. Router notifications on the same Document
are acceptable; reloads or route/query/taxpayer changes remain rejected,
including detours that return to the originating URL. A later main-frame
document request immediately vetoes the attempt, including when handle
acquisition pumps events. Post-commit grid requests stay bounded during identity
acquisition, but wait/View require proven identity. Probes do not read business
values and keep checking Stop; handles are released on retry, failure and close.
Fresh markers, excluded old requests, the 128 pending limit, terminal errors,
the single timeout-only retry, metadata and RecordId are not relaxed.
The identity RPC may still be pending after goto finishes. Only response waits
for that state within the same deadline, while checking Stop, route, request,
filter and terminal errors. Late/incomplete identity is rejected as an ownership
failure without retry; responses not yet arrived after identity is proven still
use the old timeout-retry rule. The attempt token prevents old callbacks from
installing a handle or changing the next attempt's flags, including after
close/reset. Pending flags persist until validation finishes.
Check the token again after the validation RPC before a callback changes failure
state, including for repeated notifications. The acquisition deadline ends
after on-time validation; the separate loading-overlay wait limit is retained.
Filter state and errors are re-read after the RPC; each record/metadata and the
source immediately before View are checked again. Clicks use the View element
retained before JSON preparation, then the handle is released without masking
Stop/initial errors. View navigation in the same tab is still judged by existing
detail and lifecycle guards.

Capture uses recognized read controls: taxpayer search, Pilih, status navigation, View, tabs, accordions, page size, and pagination. Submit, SPT cancellation, email sending, document creation and unknown row actions must not be used as fallback. If the View selector changes, results stay blocked/partial until the new layout is checked and regression fixtures exist.

Financial/audit PDFs are supported through ordinary read hrefs or Unduh controls on the FinancialStatement grid observed on a verified Badan Induk. The [POST adapter](pdf-keuangan-post.md) verifies source pins, control ownership and the final request, cancels application requests before one bounded stream replay, and rejects scope/redirect changes. Identity, origin, bytes, size, signature/hash and custody are still checked; metadata alone is not a download. Other PDF/BPE/attachments, remote document generation and per-row drill-down stay out of scope. Disabled tabs are not explored. Detail capture must have meaningful structured fields or tables; empty pages or unknown layouts are not certified complete.

<a id="kredensial-dan-autentikasi-desktop"></a>
## Desktop credentials and authentication

Desktop credentials may only be retrieved from Windows Credential Manager for the fixed Satu `LOGIN_ORIGIN` and the selected account identifier. The user does not choose an origin URL. Allowlist preferences store browser, headless, identifier and detail-source mode; the `login_origin` value is forced to the application constant. An empty account chooses manual login without reading stored credentials. Passwords, tokens and cookies do not enter preference files or GUI events. The user action sequence is in the [README](../README.md#login-tersimpan); Settings caption/focus is in the [UI patterns](ui-ux/pola-dan-status.md#pengaturan-dan-login-tersimpan).

Saved login binds inspected elements/forms. Origin, control identity, and the submit destination from browser resolution are rechecked before every credential action, with Stop checks at the same boundaries. Form, destination, challenge, or unknown-field changes require manual login in a visible browser.

The Coretax home route is a cue to navigate to search, not authentication proof. A visible taxpayer search control becomes the readiness marker. Authentication runs through `authenticate_owned` when download starts. Every download with a saved account uses a new temporary profile and matches the identifier before filling the form; an SSO session not yet linked to that account is rejected for automatic login. An empty account uses the manual flow. There is no separate credential-check operation, no `--check-login` command, and no acceptance of a `login_check` event on the controller.

Old-version `login-check` temporary profiles can still be cleaned by the reaper after ownership and process end are verified. Old diagnostic schemas remain readable, but the new product flow does not emit that operation.

Do not pass raw browser or Credential Manager exceptions to GUI logs. Diagnostics may contain page source, identifiers, proxy URLs, or secrets. Do not pass Playwright credential debug flags.

<a id="status-dan-stop"></a>
## Status and Stop

Run data distinguishes inventory, detail, table and whole-run completeness. Flags must be real booleans; values such as the string `"true"` are not accepted as COMPLETE evidence. Partial inventory, capture errors, incomplete details, partial tables, and explicit ID duplication block complete claims.

| Channel | Status/code |
| --- | --- |
| CLI | COMPLETE `0`, PARTIAL `2`, blocked `1`, interruption `130`. |
| Desktop export worker | COMPLETE `0`, PARTIAL `2`, BLOCKED `3`, CANCELLED `4`, ERROR `1`. |

Do not equate CLI exit codes with worker codes. The controller requires terminal events matching `job_id`, operation, exit code, verified result, and completed process cleanup. Exit `0` alone does not mean success. Stage progress is job information; 100 percent appears only on final COMPLETE.

The worker waits for `start` permission through the parent protocol. Windows child processes are created suspended, placed in the Job Object, then resumed. This matters because the virtualenv launcher may create a child interpreter before Python code starts running. Moving assignment into the worker would open a process-ownership gap.

Stop has priority over late start/progress. Cooperative cancellation is checked at capture and publication boundaries; `CaptureCancelled` bypasses per-record `Exception` handling. After a 15-second deadline, the controller closes its process tree. The UI keeps processing readers until EOF, then drains final events. All Tk callbacks run on the main thread. Do not stop personal browsers or other processes on the machine.

<a id="kontrak-excel-dan-transaksi-publikasi"></a>
## Excel contract and publication transactions

`coretax_exporter` validates scope, completion and values before producing a workbook. Checkpoints are not changed by renderers. Identity and plain text stay literal, including leading zeros and formula-like strings. Verified monetary slots in templates may be written as Excel numbers with id-ID rules and precision checks before conversion; malformed text or unsafe precision stays literal, not guessed/rounded. Derived counts remain numeric. Values exceeding Excel representation limits are rejected. Only HTTP/HTTPS URLs become active hyperlinks.

The result set consists of `resume.xlsx` and workbooks per tax type, literal source period/year, and literal `Model SPT`. Normal and every correction number always have separate files. Period folders remain `SPT Masa 21`, `SPT Masa Unifikasi`, and `SPT Masa PPN`; Badan and other types also include period/model in filenames. Summary, Daftar SPT, and Audit live only in the resume; each SPT file contains all observed forms belonging to its model without extra banners/general links/print headers or footers. Sheets use simple form names and minimal numeric suffixes for local collisions; full source captions are retained. Relative resume links bind the exact model file and first sheet. Filename collisions without case distinction are rejected based on original type/period/model identity, not derived correction labels.

When publication retains old workbooks, the resume index includes every verified workbook in the folder, while the Audit mapping report covers only the latest capture. Version 1 workbook proof does not store old mapping reports. Check the originating checkpoint to assess retained-file mapping; unlisted reports do not prove zero unmapped fields or COMPLETE mapping.

PPh Pasal 21/26 uses approved templates only for observed Induk, L-IA, L-IB, L-II, and L-III. Those forms do not show additional raw source blocks. Checkpoints stay intact; ambiguous fields/headers/groups, unsupported footers, and incomplete tables remain reported unmapped/PARTIAL in the resume Audit for that capture. Unsupported forms still use the generic renderer. Removing display blocks does not change capture completeness or JSON native eligibility.

Sanitized Badan templates are in `resources/corporate_format.xlsx`; `coretax_badan_template.py` copies only actually observed reference appendices. The operator-approved clean display reference adds two-column Induk and three-column L8 through static captions/styles in source, without copying private workbooks. Induk binds fields through unique field identity, captions and groups; L8 requires matching observed groups and headers. The literal L10-B/L10-D names are excluded from new workbooks, not from checkpoints. Proof reads and old workbook links use the stored physical sheet namespace, without applying new exclusions to old files.

Induk only binds fields and has no worksheet block for document tables. The document grid table under `I. LAMPIRAN LAINNYA` (headers `NO.`, `NAMA DOKUMEN`, `TINDAKAN`, one row per document) is intentionally left unmapped: `_induk()` records every Induk table as `complete=False` in the mapping report, so those rows appear unbound in the resume Audit. This is not data loss and not a capture failure. Its PDF documents are downloaded separately and declared COMPLETE as attachments (`output_attachments`), not copied to the Induk sheet. Induk tables must not be added to the two-column Induk template just to clear `unmapped_tables`/`unmapped_rows` counts; annotations that turn them COMPLETE without separate permission are not allowed. The same provision applies to redundant HEADER fields and to all other Induk tables without approved slots.

Table mapping requires matching headers; repeated L1-D/L9 headers also require the owning component and group from `source_structure`. That metadata is added only after DOM form ownership is observed; it does not grant JSON native eligibility. Old checkpoints without structure discriminators must not be enriched with guessed order or values. Ambiguous rows, unsupported footers, and fields without slots remain visible as raw evidence with incomplete mapping reports. Safe id-ID monetary values use Excel numbers; numbers with unsafe precision stay literal. Totals come from captured footers, not re-summing.

Badan footers use physical source position and colspan. Total labels may sit after empty cells within the same template merge range, but contradictory labels or mismatched colspan remain rejected. L1-D footer account codes are retained as text; the final total stays on row 101 for reference capacity. L3 supports three observed footers: JUMLAH, KREDIT PAJAK LUAR NEGERI, and JUMLAH KREDIT PAJAK, without recomputing their values. Row growth shifts the footer with the layout.

Under the approved display exceptions, Induk, L1-D, L2, L3, L4, L6, L7, L8, L9, L10-A, L10-C, L11-A, and L11-B do not show additional/unmapped blocks or copies of page text. Checkpoints stay intact and the resume Audit still reports unbound fields/tables/rows; display removal does not make them COMPLETE. L11-C DOM binds only the one-row footer with an empty prefix, the TOTAL label on colspan B:F, and a 16-column structure matching the JUMLAH A:F template; literal source is unchanged. Two redundant HEADER controls are recorded as unmapped in the Audit, without re-adding page text when exactly one L11-C table is fully mapped and the HEADER controls are not duplicates. Unsupported headers, footers or other fields are still shown as raw evidence and are not considered COMPLETE. Other Badan appendices still show unsupported raw evidence.

DOM exceptions limited to L2, L3-A and L11-B allow only the TOTAL label
captured in one footer with the correct header, observed physical colspan,
and matching JUMLAH label and merge in the reference. L2 Table 1 uses
[1,5,1,1,1] to A9:F9 and Table 2 [1,5,1,2,1,2] to A22:F22; L3-A
uses [1,4,1,1,2,1] to A4:E4. L11-B uses [3,1x13] to A13:C13,
[1x14] to A23, and [1x5] to A32. Source label names and colspan
evidence are not rewritten; changes to form, spelling, prefix or owner still
fail closed. The new L3-B form that captures part of a page must still not be
mapped COMPLETE even though the L3-A footer is now supported. DER refers only
to mapped and verified average debt/equity total figures.

Reference table body capacity is compacted to the number of captured rows containing values, with one body slot for an empty table. Zero and False remain content. Only known body ranges may be compacted; headers, captured totals, separators, merges and styles are retained. Footers and DER formulas follow both compaction and growth. L1-D removes three display title/identity rows plus one empty row before the first header; source metadata stays in the checkpoint and workbook proof. Induk removes empty fields without filling defaults; one identity/calculation separator row remains if both blocks contain data. All Badan accounting uses zero decimals per the latest operator requirement, including reference styles and new monetary slots. Stored numeric values stay exact without rounding; DER ratios and percentage displays still use two decimals. Compaction does not change counts/source_total or capture completeness evidence.

Approved monetary ranges on L1-D, L2, L3, L6, L7, L9, L10-A, L11-A, and L11-B use accounting format on writable cells. Headers, codes and unsafe values stay literal. L2 percentages in columns bound to percentage headers use numeric fractions with syntax and precision checks; applying percent format to text cells does not turn text into numbers. Row insertion copies the original format and retains label merges.

L1-D negative normalization applies only to accumulated-depreciation deduction captions that match exactly on a verified source group. L9 accepts the `LAINNYA` and `KELOMPOK LAINNYA` group captions under the matching component owner; old captures without owner evidence remain unmapped. Source and checkpoint values are not changed by these display rules.

PERHITUNGAN DER on L11-B refers to observed average debt and equity totals that were uniquely mapped. Formula references follow row movement when the table grows. The ratio is available only when both numeric operands are safe and equity is nonzero. Missing/unsafe operands or zero equity produce a separate partial DER reason in the audit, without fictitiously adding unmapped source field/table/row counts.

On Unifikasi, all approved and observed reference forms, including Induk, use the clean display without additional raw blocks. Checkpoints and unresolved counts are retained. DAFTAR-I rate columns store Excel percent-formatted fractions; the source value `2,50` becomes `0.025`, not `2.5`. Spacers are not treated as rates/footers. Keep the empty separator before the BPNR group and exactly one empty row before the LAMPIRAN-I total; position follows the observed number of data rows. These display rules do not change capture completeness or JSON native eligibility.

On the PPN A-2 form, cell B15 uses center alignment.

All form types use the full source section path as identity. `Induk / Rincian` and `L1-D / Rincian` remain separate sheets even if their final names are the same; subsections of the same form stay on that form's sheet. Full source captions and duplicate rows are retained; short sheet names only aid navigation.

SPT forms-only uses versioned JSON in `Workbook.properties.identifier` (core document properties), not a hidden sheet. The declaration stores NPWP/year/year-basis/status, record metadata and IDs, scope, full source section names, and PDF declarations. Readers reject wrong schema/type/duplicate keys and check physical sheet names/order/visibility; the new output verifier matches all proof to the selected capture. The overwrite reader still supports old workbooks without proof through physical header/index/Audit. This evidence is not data authentication: PDF streams remain held and their size/signature/hash is checked independently.

The generic renderer uses filtered tables/freeze panes without merging data cells; approved templates retain their original styles, merges, dimensions and page layout. Generic analysis columns and template monetary slots use their respective rules, not conversion of all text to numbers. Optional numeric columns are available only for supported labels/formats and maintainable precision. Source `Decimal` values are compared against the supported 15-digit representation before derived numbers are accepted, so `float` conversion does not hide rounding first. If it fails, analysis values are left empty and source text stays intact. Source captions are stored separately when filter headers need disambiguation. Source headers that happen to equal a result suffix are also disambiguated, still producing unique table column names.

Local publication by `coretax.save_output` follows this sequence:

1. Check run scope and the physical proof of new workbooks or old workbook headers independently of `run.json`.
2. Write the new set to a staging directory. The scan lexicographically matches relative/absolute path forms before excluding staging, without following symlinks or junctions to cover unauthorized paths.
3. Re-read the set, counts, identity cell types, statuses, and workbook/correction links. Checks still run under `python -O` because they use explicit exceptions. After passing, pin SHA-256 of every selected JSON/XLSX file and the `run.json` manifest.
4. Create a backup, then compare staging and result digests after every move. Before declaring done, re-verify the whole installed workbook and the `run.json` bytes while the backup is still available. Staging-directory exclusions may point only to `.spt-export-*` owned by that same folder.
5. If replacement or final verification fails, attempt rollback. Retain staging/backup if publication or recovery does not finish. This CLI path does not guarantee an atomic multi-file transaction when the process dies or power is lost; the process-death recovery journal is the desktop path's responsibility.

New financial PDF downloads use the flat filename `LK_<record-key>_<document-key>.pdf` directly beside the Excel in the result folder, without an `attachments` subfolder. Record and document keys preserve cross-SPT uniqueness; `relative_path` remains the link target and same byte declaration, without changing the copier or Excel writer. Old proof/captures with subfolder paths remain readable without being rewritten; if new flat downloads meet old results with subfoldered PDFs, validate all old COMPLETE declarations before publication to the canonical year folder, without moving old files. Conflicts in the canonical folder are rejected.

The desktop copies the Excel set and declared COMPLETE PDFs to staging in Downloads, matches SHA-256 of every copy and holds the verified PDF streams, then re-verifies workbooks before publication. New targets use a new final folder; old targets replace only selected files through native journal/rollback. Paths must remain inside the Known Folder Downloads result after resolution; junctions/symlinks must not redirect publication outside the destination. Recovery JSON and profiles stay in LocalAppData.

Old merged results are still read through physical proof/header/index/Audit and matching resume links; wrong scope is rejected. For verified historical run layouts, the desktop chooses the canonical year folder without replacing old workbooks/PDFs; the CLI requests a new folder if the name sets differ. Layout, period-identity or old-JSON conflicts in the canonical year folder are rejected and new results stay in the private job. On targets with a separate layout that pass checks, the resume indexes valid old workbooks together with new results; job COMPLETE remains only for the current selection, not proof that old files were downloaded again. Resume replacement alone does not request consent. Replacing selected SPT/PDF files still requests consent; the worker does not list the resume in that consent list. Folder/file snapshots, fingerprinting, revalidation, native directory guards, Stop and rollback still apply on the automatic path. Consent refusal cancels all publication and does not update the resume.

If the same SPT ID already appears in a workbook name with a different literal period, the desktop validates the full scope, index links and old COMPLETE PDF declarations then chooses a new folder. Old files stay intact; the new resume indexes only the new job's results, including actual PARTIAL status. Changed tax-type/model identity or invalid old physical evidence remains rejected. This path does not equate the two periods and does not relax consent for same-filename replacement; see the [period alias evidence](period-metadata-conflict.md).

Rollback handles ordinary replacement failures and exceptions. Before the first move, the private backup is flushed and the journal and notice are written atomically. Every entry with old/new fingerprints and one-volume recovery names is stored before files are moved; the index is published last. `recover_publication` can recover a `pending` journal after process death only if scope, directories, old files, backup and installed files still match. Concurrent changes cause rejection and all evidence is retained. A `committed` journal verifies finished results without replacing them with an old version. A `restored` journal can be re-verified. See the [recovery procedure](pemulihan-publikasi.md).

Replacing multiple files remains a non-atomic filesystem transaction on power loss or storage failure. The journal helps tested process-death recovery; it does not authenticate private state against an administrator who controls the account. Do not delete recovery data to make a directory look clean. If checks reject, retain all versions, rebuild the capture into a new folder and perform private checks.

<a id="saat-mengubah-perilaku"></a>
## When changing behavior

Add synthetic fixtures for changed conditions, then verify relevant invariants: identity, scope, output bytes/values after failure, correction links, COMPLETE/PARTIAL, Stop, and process ownership. Display fixes do not need to change event or capture contracts. Resource/dependency changes must include fingerprint, allowlist and readiness-test updates when their contracts change. See [development](pengembangan.md) and the [Python policy](python-314.md).


Additional Induk PPN mapping uses calendar-valid source dates
and the previous Ganti SPT selection captured on the Correction. This selection
stays separate from the correction nominal cells. Display identities and
accounts already approved not to be shown are still recorded in the Audit.

The Badan DOM Induk may show financial-report controls, transaction
statements and signers from an inspected owner. Document grids stay in the
checkpoint, with verified PDFs published separately.
For JSON Induk, provider rotation only adds one reviewed v9 hash combination.
Control and catalog evidence from the same capture remains required.
Re-export from v3 checkpoints does not obtain v9 evidence from a new build.

