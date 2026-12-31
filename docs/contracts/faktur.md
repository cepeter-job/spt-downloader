# Appportal and Faktur

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Owned login, CSV capture and workbook publication

Appportal invoice jobs honor background setting in fresh worker-owned
browser. If background session needs manual login, use separate owned
visible browser, transfer only Appportal-applicable cookies in worker memory,
close visible browser, and reverify portal home before capture. No
CAPTCHA/MFA automation or cookie export supported. Coretax and Appportal use
separate saved usernames with one Coretax/Satu password in Windows
Credential Manager. Hapus login removes both entries. Legacy Appportal passwords
unused. Open Detil e-Faktur CTAS through inspected portal menu.
For each month and both roles, send one read-only search POST from owned
portal document using its authenticated same-origin session. Require loaded
module to offer selected filters. Encode six reviewed scope fields
and exactly one empty `kasus` field. Parse only that response's inert HTML and
bind NPWP, period, ordered headers, and both reviewed CSV controls before
sending either CSV GET. Refuse hidden or unreviewed descendant markup in
bound identity, heading and status text. Allow only plain inline formatting
there. For two populated action cells, 15 December live diagnostics
showed one nested link per otherwise bound cell. Accept plain formatting or
one inert placeholder anchor (absent/empty href, #, or exact no-op
javascript literal) containing entire caption and no other attributes.
Never click anchor, evaluate its href or derive request from it.
Refuse foreign targets, hidden content, extra links, nested controls and unknown
attributes. Record only fixed action-markup category.
Live href/attributes weren't captured. Exact-build acceptance still required.
Seven ordered header captions must match exactly.
Only final Download header may span two columns. Header descendants
may use bounded presentation-only font and typography formatting. Refuse
hidden content, unknown classes, interactive attributes or layout styles.
On header mismatch, record only bounded header counts, spans, descendant/attribute
counts and fixed refusal reasons, never raw captions or attributes.
14 December exact-build live header refusal prompted this
compatibility candidate. Live markup and acceptance remain unverified.
Use exact two inspected routes with original
opaque control tokens. Reject redirects, changed documents or routes, and
recognized filenames contradicting requested type, NPWP, period, or role.
Recognize only reviewed attachment filename patterns. Keep POST and
GETs sequential, check Stop during pending transfers and chunk writes,
and enforce 45-second/1-MiB search and 300-second/256-MiB
download transfer bounds. Use one monotonic download deadline from request
start through chunk extraction, writing and CSV validation. Do not publish
files exceeding deadline. Capture needs no search clicks, download popups,
fallback probes, or cookie export.
Preserve original bytes of both downloads. Recognize logical CSV
headers with comma, semicolon, tab or pipe, optional supported `sep=`
directive, and at most one exact title matching bound download control.
Read separator directives using same CR, LF or CRLF boundaries as
CSV reader. Reject decoded NUL characters anywhere in payload,
including beyond header sample. Check Stop and any download deadline before and after
reading each physical CSV line, including multiline record continuations.
For Windows-1252, check Stop before screening each decoded line for controls.
Missing or invalid payload leaves only that file incomplete and still
allows verified companion. Identity or route refusal remains fatal.
For verified named destinations, build one `Faktur Gabungan.xlsx` workbook
with separate purchase and sales sheets from held, verified CSV captures in
same publication transaction. Use reviewed layout with title at A1, headers
at row 2, frozen header and role-specific widths. Match
`TAX_INVOICE_NUMBER` to `NO_FAKTUR` literally within same year, month,
and role. Retain each detail row and all unmatched records. Never select among
duplicate invoice candidates, change captured CSV bytes or write source formulas.
For worksheet display, only reviewed amount columns may receive native
numbers. Require literal ASCII decimal syntax with optional decimal comma,
at most 15 digits, no signed zero and lossless decimal round trip. Apply
reviewed zero-decimal accounting display without rounding stored value.
Purchase invoice date accepts only valid day-English-month-two-digit-year
with year matching capture scope. Both sheets accept valid eight-digit
calendar dates from March 1900 onward for detail date field. Keep sales
invoice dates, identifiers, unreviewed columns and unsupported number/date values
literal. Reopen saved workbook and verify sheet order and typed row fingerprints
before suppressing public invoice/detail CSV copies for COMPLETE captures.
Always publish audit CSV. PARTIAL jobs keep verified CSVs eligible for
publication, including on workbook failure.
Audit-only destinations receive no workbook.

## Offline coverage receipt

After publication, the worker verifies `Audit_Faktur.csv` and
`Faktur Gabungan.xlsx` with the offline receipt reader and writes the `faktur`
section of the private `scope-coverage-<NPWP>-<YEAR>.json` manifest. The audit
must have the exact eight-column header and 24 unique month/role rows. The
reader retains the full month/role matrix and applies writer filename
semantics: `LENGKAP` names both exact scoped CSV files, `KOSONG` and
`BELUM DIPROSES` name neither, and `PARTIAL` names at most one exact scoped CSV.
Complete means every row is `LENGKAP` or `KOSONG`; a complete audit also
requires the combined workbook.

The workbook check enforces sheet order `Faktur Pembelian`,
`Faktur Penjualan`, the fixed six source headers, bounded source filenames,
CSV-kind/column agreement, and year/month/role consistency. A data row cannot
belong to a `KOSONG` audit pair. `Cocok` requires both CSV names;
`Faktur tidak ditemukan` is detail-only; `Detil tidak ditemukan` and
`Nomor faktur kosong` are invoice-only; `Nomor faktur ambigu` names exactly one
side. Every named CSV must match the retained audit row. Join-key requirements
follow the audit-named CSV kinds: any Faktur CSV requires
`TAX_INVOICE_NUMBER`, any Detail CSV requires `NO_FAKTUR`, and a populated
complete workbook cannot bypass those checks with only the six source columns.
For `Cocok` rows, the verifier resolves both key columns from the validated
header and requires nonblank text-literal cells with exactly equal values;
numeric coercion such as `0007` versus `7`, and whitespace-only keys, are
rejected. Header and data cells are read as typed cells, so formula and error
cells are not accepted as literal data; text cells that begin with `=` remain
valid strings. The all-`KOSONG`, zero-data workbook remains the sole
six-column exception.

Audit and workbook parsing, SHA-256 hashing and `fstat` size binding use the
same held binary stream. The consolidation gate also pins `Detail Faktur`
directory identity and keeps both file handles until KKP publication exits.
Faktur workbook package checks use a separate bounded profile rather than the
shared Sedotan limits: at most 25,000 rows per sheet, 64 columns, 1,200,000
cells per rectangular range, 2,400,000 workbook cells, 10,000,000 XML elements
and 256 MiB uncompressed package bytes. This admits the reviewed 7,000-by-45
writer boundary without relaxing KKP/Sedotan safeguards. Manifest digests and
byte counts bind the verified published bytes; the manifest itself is not
proof. KKP Konsolidasi requires a complete Faktur receipt and matching
manifest digests, sizes and audit counts. Faktur checkpoints remain
resume-only evidence and are not this published-output receipt.

Never guess opaque download arguments, probe alternate endpoints, or treat
unknown table as empty. Empty claim requires verified control-free
`tidak ada data` cell or reviewed explicit list of other periods with unique
valid months excluding requested month. Publish
under `Detail Faktur/<job-id>` within latest same-NPWP/year SPT result after
checking held `resume.xlsx`. If no result exists, use regular SPT
taxpayer/year tree with invoice-only timestamped run folder. Keep its suffix
outside SPT overwrite/recovery namespace. If no positively bound name
available, explicitly unverified name folder receives only audit with
PARTIAL status. Keep captured CSVs private in that case. Incomplete CSV
or interrupted search cannot make year COMPLETE. Record only fixed failure
stages, bounded structural categories, and sanitized classes in diagnostics.
Keep HTML, tokens, attachment names, and taxpayer values out of logs. Hosted
synthetic tests and exact-build live acceptance must each establish
independent evidence for direct transport.
Coretax login, selection, workbook, and publication contracts remain separate.

## Automatic continuation

**Unduh detail faktur** automatically checks for private checkpoint after
worker proves Appportal account through successful saved login in
its owned background browser. Reuse also requires exact NPWP/year,
reviewed search filters and contract version. Manual or visible login
searches all combinations without reading or advancing checkpoint.
Version `faktur-v2` requires full-stream decoded NUL validation. Older
checkpoints trigger fresh capture because file digests don't prove
that validation.

One private workspace index points to latest attempt for that scope.
Keep names and file digests with owning job. If no eligible checkpoint
exists, search all 24 combinations. Scope lease serializes checkpoint
writers through publication. OS releases lease on worker exit.
Persist pair atomically after verifying both CSVs. During continuation,
copy pair from prior private job only when both exact files still match
stored digests. Keep original names and bytes. Search missing, unreadable,
changed or incomplete pairs again in full. Empty results and month
hints never skip search. Old jobs without valid marker supply no checkpoint
evidence. Downloads workbooks, audits and CSVs supply no checkpoint proof.

Carry verified pairs into current attempt before starting any search.
If all 24 pairs reusable, rebuild result from previously authorized
local files after same-account login without redundant portal search.
Mark retained audit rows LENGKAP with continuation note. Apply all
existing name, Stop, workbook verification and overwrite checks. Contradictory
taxpayer name blocks run and invalidates checkpoint while preserving
original files. Completed publication retires checkpoint. Private
retirement marker in owning job prevents reuse even if sharing locks
block index removal and manifest invalidation. Stopped or PARTIAL attempt
retains private files and may continue while checkpoint and
original files remain available.

## CSV encoding

Faktur capture and workbook generation share strict encoding and CSV layout
checks. Preserve portal bytes and digest. UTF-8 and BOM-bound UTF-16
remain primary encodings. Limit Windows-1252 to observed
Detil Objek Faktur layout with ASCII header and one literal NO_FAKTUR
column. Require no BOM, invalid UTF-8 bytes and no valid UTF-8 multibyte
sequences before considering legacy layout. Decode every legacy byte
strictly and refuse undefined bytes or forbidden controls. Refusals stay
PARTIAL with fixed diagnostics. Verified companion export remains
eligible. Do not rewrite, substitute or log source text.