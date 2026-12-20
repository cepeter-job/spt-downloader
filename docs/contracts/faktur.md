# Appportal and Faktur

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Owned login, CSV capture and workbook publication

Appportal invoice jobs honor the background setting in a fresh worker-owned
browser. If the background session requires manual login, use a separate owned
visible browser, transfer only cookies applicable to Appportal in worker memory,
close the visible browser, and verify the portal home again before capture. No
CAPTCHA/MFA automation or cookie export is supported. Coretax and Appportal use
separate saved usernames with a single Coretax/Satu password in Windows
Credential Manager. Hapus login removes both entries. Legacy Appportal passwords
are unused. Open Detil e-Faktur CTAS through its inspected portal menu.
For each month and both roles, send one read-only search POST from the owned
portal document using its authenticated same-origin session. Require the loaded
module to offer the selected filters. Encode the six reviewed scope fields
and exactly one empty `kasus` field. Parse only that response's inert HTML and
bind the NPWP, period, ordered headers, and both reviewed CSV controls before
sending either CSV GET. Refuse hidden or unreviewed descendant markup in
bound identity, heading and status text; allow only plain inline formatting
there. For the two populated action cells, the 15 December live diagnostics
showed one nested link per otherwise bound cell. Accept plain formatting or
one inert placeholder anchor (absent/empty href, #, or an exact no-op
javascript literal), containing the entire caption and no other attributes.
Never click the anchor, evaluate its href or derive a request from it.
Foreign targets, hidden content, extra links, nested controls and unknown
attributes remain refusals. Record only the fixed action-markup category.
The actual live href/attributes were not captured; exact-build acceptance
remains required. The seven ordered header captions must match exactly;
only the final Download header may span two columns. Header descendants
may use bounded presentation-only font and typography formatting, but not
hidden content, unknown classes, interactive attributes or layout styles.
Record only bounded header counts, spans, descendant/attribute counts and
fixed refusal reasons on header mismatch, never raw captions or attributes.
The 14 December exact-build live refusal at the header check motivates this
compatibility candidate; actual live markup and acceptance remain unverified.
Use the exact two inspected routes with the original
opaque control tokens. Reject redirects, changed documents or routes, and
recognized filenames that contradict the requested type, NPWP, period, or role.
Recognize only the reviewed attachment filename patterns. Keep the POST and
GETs sequential, check Stop while transfers are pending and while writing
chunks, and enforce the 45-second/1-MiB search and 300-second/256-MiB
download transfer bounds. Use one monotonic download deadline from request
start through chunk extraction, writing and CSV validation; do not publish
a file that exceeds the deadline. No search clicks, download popups, fallback probes,
or cookie export are needed for capture.
Preserve the original bytes of both downloads. Recognize logical CSV
headers with comma, semicolon, tab or pipe, an optional supported `sep=`
directive, and at most one exact title matching the bound download control.
Read separator directives using the same CR, LF or CRLF boundaries as the
CSV reader. Reject decoded NUL characters anywhere in the payload, not just
in the header sample. Check Stop and any download deadline before and after
reading each physical CSV line, including continuations of multiline records.
For Windows-1252, check Stop before screening each decoded line for controls.
A missing or invalid payload leaves only that file incomplete and still
allows its verified companion. An identity or route refusal remains fatal.
For verified named destinations, build one `Faktur Gabungan.xlsx` workbook
with separate purchase and sales sheets from the held, verified CSV captures in the
same publication transaction. Use the reviewed layout with title at A1, headers
at row 2, frozen header and role-specific widths. Match
`TAX_INVOICE_NUMBER` to `NO_FAKTUR` literally within the same year, month,
and role. Retain each detail row and all unmatched records. Never select among
duplicate invoice candidates, change captured CSV bytes or write source formulas.
For worksheet display, only the reviewed amount columns may receive native
numbers. Require literal ASCII decimal syntax with an optional decimal comma,
at most 15 digits, no signed zero and a lossless decimal round trip. Apply the
reviewed zero-decimal accounting display without rounding the stored value.
The purchase invoice date accepts only a valid day-English-month-two-digit-year
whose year agrees with the capture scope. Both sheets accept valid eight-digit
calendar dates from March 1900 onward for the detail date field. Keep sales
invoice dates, identifiers, unreviewed columns and unsupported number/date values
literal. Reopen the saved workbook and verify sheet order and typed row fingerprints
before suppressing the public invoice/detail CSV copies for COMPLETE captures.
Always publish the audit CSV. PARTIAL jobs keep the verified CSVs eligible for
publication, including on workbook failure.
Audit-only destinations do not receive a workbook.
Never guess opaque download arguments, probe alternate endpoints, or treat an
unknown table as empty. An empty claim requires a verified control-free
`tidak ada data` cell or a reviewed explicit list of other periods with unique
valid months that excludes the requested month. Publish
under `Detail Faktur/<job-id>` within the latest same-NPWP/year SPT result after
checking the held `resume.xlsx`. When no result exists, use the regular SPT
taxpayer/year tree with an invoice-only timestamped run folder. Keep its suffix
outside the SPT overwrite/recovery namespace. If no positively bound name is
available, the explicitly unverified name folder receives only the audit with
PARTIAL status. Keep any captured CSVs private in that case. An incomplete CSV
or interrupted search cannot make the year COMPLETE. Record only fixed failure
stages, bounded structural categories, and sanitized classes in diagnostics.
Keep HTML, tokens, attachment names, and taxpayer values out of logs. Hosted
synthetic tests and exact-build live acceptance must establish their own
evidence for the direct transport. The
Coretax login, selection, workbook, and publication contracts remain separate.

## Automatic continuation

**Unduh detail faktur** automatically checks for a private checkpoint after
the worker proves the Appportal account through a successful saved login in
its owned background browser. Reuse also requires the exact NPWP/year,
reviewed search filters and contract version. Manual or visible login
searches all combinations without reading or advancing the checkpoint.
Version `faktur-v2` requires full-stream decoded NUL validation. Older
checkpoints trigger fresh capture because their file digests carry no proof
of that validation.

One private workspace index points to the latest attempt for that scope.
Keep names and file digests with the owning job. If no eligible checkpoint
exists, search all 24 combinations. A scope lease serializes checkpoint
writers through publication and the OS releases it on worker exit.
Persist a pair atomically after verifying both CSVs. During continuation,
copy a pair from the prior private job only when both exact files still match
their stored digests. Keep original names and bytes. A missing, unreadable,
changed or incomplete pair is searched again in full. Empty results and month
hints never skip a search. Old jobs without a valid marker supply no checkpoint
evidence. Downloads workbooks, audits and CSVs supply no checkpoint proof.

Carry verified pairs into the current attempt before starting any search.
If all 24 pairs are reusable, rebuild the result from previously authorized
local files after same-account login without a redundant portal search.
Mark the retained audit rows LENGKAP with a continuation note. Apply all
existing name, Stop, workbook verification and overwrite checks. A contradictory
taxpayer name refuses the run and invalidates the checkpoint while preserving
the original files. A completed publication retires the checkpoint. A private
retirement marker in the owning job rules out reuse even if sharing locks
prevent index removal and manifest invalidation. A stopped or PARTIAL attempt
retains its private files and may be continued while its checkpoint and
original files are available.

## CSV encoding

Faktur capture and workbook generation share strict encoding and CSV layout
checks. Preserve the portal bytes and their digest. UTF-8 and BOM-bound UTF-16
remain the primary encodings. Windows-1252 is limited to the observed
Detil Objek Faktur layout with an ASCII header and one literal NO_FAKTUR
column. Require no BOM, invalid UTF-8 bytes and no valid UTF-8 multibyte
sequences before considering that legacy layout. Decode every legacy byte
strictly and refuse undefined bytes or forbidden controls. Refusals stay
PARTIAL with fixed diagnostics and the verified companion export remains
eligible. Do not rewrite, substitute or log source text.
