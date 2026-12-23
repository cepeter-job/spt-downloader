<a id="pdf-laporan-keuangan-melalui-post"></a>
# Financial statement PDF via POST

[Back to architecture](arsitektur.md)

The Induk Badan can display existing documents through the **Unduh** button,
without a permanent PDF href. A `blob:` URL is created in the browser after the
response is received; that URL is not a reusable source address for the next
session.

<a id="binding-sumber-yang-ditinjau"></a>
## Reviewed source binding

In corporate bundle `525.ec1edffbb4a91d20.js`, the `rshshr-citr-main-form`
component attaches the `FinancialStatement` collection to
`ui-grid-documents`. The `buttonDownloadClick` event hands the row to
`onDownloadDocuments`; the handler builds `DocumentId` from the row and
`TaxpayerAggregateIdentifier` from the selected taxpayer. A service in bundle
`main.cccfdb820c20596c.js` sends POST `/documentmanagement/api/download` with a
blob response. The interceptor adds authentication and `Request_From`, and may
replace the taxpayer identity in the portal configuration.

| Bundle | Reviewed SHA-256 |
| --- | --- |
| `525.ec1edffbb4a91d20.js` | `fcd6d4a9244d6562a294675e802732562a9510621fbb9abbe651fa4de143048d` |
| `main.cccfdb820c20596c.js` | `696ac66dc2897c937c7df7b466382dffdf25651837a20e0a4d4235787f3c9afd` |

The same handler also serves other attachments. The endpoint name, Unduh text,
icon, file extension, or blob URL alone does not prove financial-statement
ownership. Static source inspection explains client intent; real download
results still require session, identity, and byte checks on every retrieval.

<a id="batas-adapter"></a>
## Adapter boundaries

The collector must first successfully read the visible Induk panel bound to the
current tab/view. If the Induk wait fails, Audit records a panel failure and
PARTIAL attachments; the POST flow has not yet run. Distinguish this condition
from a control/build refusal or a PDF response after discovery.

The panel wait uses one 30-second deadline. Each locator read gets the remaining
available time, at most one second, with a Stop check before every read. A
final read that completes after the deadline must not allow capture. This
avoids repeated 100 ms micro-limits on a busy Induk without extending the total
deadline or loosening panel binding. After the deadline expires, one structure
probe has a separate one-second limit; its result only aids diagnosis and does
not allow download.

The adapter enables only buttons bound to the financial-statement table on the
Induk Badan being verified. The bundle used by the page must match the pins
above. Unsupported controls or builds remain PARTIAL. Details from SPT
Dilaporkan use the observed path
`/returnsheets/id-ID/corporate-income-tax-return/{taxpayer}/{record}/ICT_RCIT/{context}`.
The adapter binds the taxpayer and record positions to the verified selection;
context must be one UUID segment already present in the active URL. Context is
not constructed or guessed. Those submitted details support the observed
read-mode query literally `?view=true`, in addition to the already supported
no-query form. Duplicates, extra parameters, alternative encodings, other
capitalization, and values other than `true` are rejected. The old route
`corporatereturnsheets/{taxpayer}/{record}` remains supported without a query.
Other route/form types, fragments, extra segments, or complete URL navigation
after discovery do not allow POST. `Request_From` must remain exactly equal to
the document URL, including the read-mode query. This flag grants no POST
permission for other endpoints or scopes. Browser contexts owned by the
desktop/CLI are created with the Service Worker blocked so requests cannot
bypass inspection routes. POST in reuse/CDP contexts whose policy is not proven
remains unsupported; ordinary hrefs can still pass through the existing GET
inspection.

Application requests are captured and canceled before being sent. The adapter
checks the POST method, main frame, exact origin and path, the two reviewed
body fields, final taxpayer identity, and a `Request_From` matching the active
details. Duplicate requests, scope switches, and other write actions cancel the
retrieval. Required authentication body and headers live only temporarily in
memory; they do not enter logs, checkpoints, or research reports.

One replay uses the same authenticated browser and the existing PDF stream
reader. Redirects are refused, the accepted document size is limited to 20 MiB,
the MIME must be PDF, and the signature, trailer, and SHA-256 must be valid.
The reader limit is not a guarantee that the browser performs no internal
network buffering. Stop is still checked before the request, during reading,
and before storage. Temporary routes, readers, and request envelopes are
always cleaned up.

The route callback records the first refusal as `pdf.request_rejected` before
follow-up errors report invalid state. The `pdf_guard` field accepts only six
fixed stages: `context`, `route`, `count`, `body`, `authentication`, and
`replay`. Allowed module/function/line frames point to the initial check;
field, value, final-identity, and header checks stay separate so the refusal
location can be distinguished without recording its value. Exception messages,
raw tracebacks, URLs, headers, bodies, filenames, and identifiers are not
stored. Exceptions are summarized while the callback is still running, without
retaining them for later logs. This event is diagnosis evidence only; all
request permissions and COMPLETE byte requirements still apply, and Stop
remains cancellation.

Temporary Authorization values are limited to **65536 characters**, including
the token-type prefix. The previous local 8192-character limit refused larger
interceptor headers; this is an application memory budget, not a token size
defined by [OAuth RFC 6749](https://www.rfc-editor.org/rfc/rfc6749.html#section-5.1).
Missing, empty, unsafe-character, or over-budget headers are still refused.
Captured values must be passed exactly on the same single replay; the adapter
does not create/change credentials or grant additional POST permission.
Presence, size, and syntax checks have separate error frames.

After all envelope validations pass, `pdf.request_captured` records only the
fixed category `authorization_budget=within_8k` or `above_8k`. Exact lengths,
headers, and tokens are not recorded. This capture event may precede
duplicate-request, replay, response, or byte failures; only a COMPLETE PDF
declaration with matching bytes/hash and custody proves the download result.

Only bytes that pass every check become a COMPLETE declaration. Filenames,
relative links, stream retention, copy checks, and publication use the same PDF
contract as ordinary hrefs. Failures or unknown controls remain PARTIAL. The
adapter grants no general POST permission, creates no remote documents, and
does not guess document identifiers.

<a id="verifikasi"></a>
## Verification

Synthetic Edge fixtures on GitHub runners verify control binding,
authentication, single replay, wrong scope/body/build refusals, redirects,
invalid bytes, size limits, and Stop. Synthetic results and CI artifacts do
not prove that a real account successfully downloaded a financial statement.
The authorized operator still checks live results through [manual
acceptance](penerimaan-manual.md), without sending taxpayer data or credentials
to the repository.

