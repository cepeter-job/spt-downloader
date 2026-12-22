# Output, PDFs and recovery

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Output contract

Offline CLI `coretax.save_output` must pin SHA-256 for every verified staged
JSON/XLSX and the exact `run.json` manifest, compare these bytes before and
after each publication move, then revalidate the installed workbook set while
rollback backups are still available. Wrong-source identity, changed readable
ZIP bytes and changed manifest must fail with rollback; never mark a changed
publication successful. The verifier may exclude only its own same-parent
`.spt-export-*` staging directory, never an arbitrary folder. This provides
exception/rollback safety, not multi-file process-death atomicity; desktop
native write-ahead recovery remains a separate boundary.

Resume administration uses the approved sanitized `resources/resume_format.xlsx`
presentation: Ringkasan identity/year/basis/status/counts are B2/B3/B5/B6/B7:B8,
type counts start at row14 and move the mapping summary below actual types;
Daftar SPT keeps header row4 with dynamic SPTIndex rows and original links;
Audit has inventory header row3 and freeze A4, followed by dedicated mapping
and PDF headers. Rebuild chart ranges from actual counts at D13; never retain
reference data, cached counts, links, private document properties or opaque
printer settings. Shared `summary_scope` admits only the complete operator or
legacy label/header maps. Keep old workbooks readable without rewriting them;
new coordinates must be used consistently by scope verification/publication.
These presentation changes do not alter form templates or capture completion.

Resume row/column dimensions must belong to the destination worksheet. Copy
geometry separately from workbook-local style IDs and register styled dimensions
through their actual style components; unstyled columns must remain unstyled.
Verify saved/reopened column and row defaults as well as cell borders, including
explicit borders on all six cells of MPN audit message rows with blank counts.
Use the loaded approved Audit body styles even when no SPT audit body exists.
Do not repair excessive borders by applying formatting to entire columns or by
rewriting existing private workbooks during normal export.

## Desktop output policy and workbook grouping

New desktop jobs persist `desktop_output_policy=workbooks-pdfs-v1` before export. Downloads contains only selected Excel/PDF deliverables, never a copied `json/` tree. Hold and verify original private `returns/json/` evidence across publication; verify workbook/PDF scope and bytes in staging and final independently. Seals and overwrite journals select the same deliverable set; absent policy remains the historical publication/recovery contract, unknown policies refuse. When a historical Downloads result contains a JSON folder, create a fresh result without deleting or changing old evidence. CLI and private job exports retain their existing JSON evidence contract: JSON-hybrid output retains only selected capture manifests and accepted original response bytes under `json/<SPT name>/<ordinal>/<attempt>/` inside the CLI or private job output folder (and historical desktop results). New exports declare `json_output_layout=tax-kind-v1` and use the fixed names `PPh Badan`, `SPT PPh 21`, `SPT PPh Unifikasi`, `PPN` (unknown literal types use `SPT Lainnya`); retain the original ordinal for record isolation. Missing layout keeps legacy `json/<ordinal>/<attempt>/` readers compatible; reject unknown explicit layouts. Offline reexport reads the source layout and writes the new layout without deleting legacy evidence. Check existing selected paths in both layouts before replacement; duplicate private evidence cannot be hidden across tax namespaces. Keep private `returns/json/` checkpoints compatible; published manifests preserve their original bytes/references and are evidence, not standalone resumable jobs. Declare JSON separately from workbook filenames. Verify scope, record, attempt, privacy, budgets and hashes before copying from held readers, and verify staging/final bytes. Include JSON in consent snapshots, cancellation rollback and process-death recovery. Preserve earlier unselected JSON and reject changed selected evidence or case/reparse aliases. Never copy arbitrary job JSON, credentials, headers, profiles or unrelated attempts. Copying evidence does not certify capture completion or native eligibility; DOM-only jobs create no JSON directory.

`resume.xlsx` contains the global summary/index/audit. Every observed tax type gets a separate workbook per literal source period/year and literal `Model SPT`: Normal, Pembetulan 1, Pembetulan 2 and subsequent amendments must never share one workbook. Periodic types remain under `SPT Masa 21`, `SPT Masa Unifikasi` and `SPT Masa PPN`. Badan uses `SPT_Badan_<period>_<model>.xlsx`; periodic and other type filenames likewise include source period and model. Each workbook contains all observed form-only sheets for its own model. Use simple form names and minimal numeric suffixes only for workbook-local collisions; preserve raw period/model strings and leading zeroes in metadata and physical proof, never group by a display-normalized amendment label. Validate old combined exports before choosing a new final folder; do not silently rewrite or delete old combined workbooks or their PDFs. Preserve the entire folder hierarchy and exact relative links; reject case-insensitive path collisions and verify NPWP/year/basis before replacing outputs. Keep raw source values and duplicates in checkpoints; numeric analysis columns are optional. PPN verified monetary slots use native Excel numbers under strict id-ID syntax and a 15-digit precision guard; period/year, identifiers and invoice columns remain literal text. Malformed or unsafe-precision monetary strings remain text rather than being guessed or rounded. PPh Pasal 21/26 uses the approved sanitized user template for observed Induk/L-IA/L-IB/L-II/L-III forms: preserve cell styles, number formats, merges, dimensions and page layout; grow data rows by copying their original styles. For these observed PPh21 forms, omit the redundant raw/extra-source display block; preserve the entire unchanged checkpoint and report unsupported or ambiguous bindings as unresolved/PARTIAL in the resume mapping audit. Unsupported PPh21 forms continue through the generic renderer. PPN and PPh Unifikasi likewise use the approved clean layouts for observed reference forms only; bind multi-level headers and repeated labels to their visible group, never guess JSON aliases. For PPN, omit the redundant extra/unmapped block from exported forms; keep source captures unchanged and report unresolved bindings in the resume mapping audit. Its observed Period display supplies the month/year header, and Status Penyampaian is not displayed. Other Masa forms retain explicit raw source evidence below the form for incomplete tables unless an approved presentation exception applies. Never ship sample taxpayer values or reference defaults (including a compensation choice) from reference templates.

## Canonical taxpayer-year publication

New desktop SPT, Detail Faktur, and KKP EWS results share
`Downloads/<NPWP> - <Nama WP>/<Tahun>/`. Resolve the literal 16-digit NPWP
independently of the display name and verify the year and year basis using
applicable SPT receipts. Reuse a unique existing root across tax years,
including a provisional Faktur-first name. If several roots match, require
exactly one with a matching SPT receipt for its display label. Corrupt scope
evidence and ambiguous roots require explicit resolution. Leave existing
display labels and historical paths in place.

After a verified COMPLETE replacement, refresh matching private cleanup
seal file claims only for the exact displaced bytes and verified installed
versions. Keep the original job's identity, run and source tree proofs.
Previously stale claims without a matching replacement, unknown edits,
incomplete runs and recovery material remain protected. A failed or
interrupted refresh retains the private capture; it never deletes output.

SPT may publish into a year folder containing independent tool outputs.
Exclude those tool folders and historical runs from canonical SPT workbook
inventory. Inspect matching historical SPT receipts and their declared PDF
proofs before the first canonical SPT publication. Retain the existing SPT
consent and recovery workflow, and refuse a conflicting canonical scope.
Detail Faktur and KKP EWS publish into their respective stable subfolders
using no-replace moves. KKP EWS can continue a verified PARTIAL result by
adding missing files and refreshing only its derived monitor. Replacing a
completed tool result requires the operator's explicit consent through the
overwrite dialog: the worker snapshots the existing folder, asks with the
folder path and file names, re-verifies the snapshot after consent, moves
the previous folder to a private sibling backup, installs the new result and
restores the backup on any failure. Declined or changed output keeps the
previous files untouched; a partial result never replaces a complete one.

## Financial PDF source and action bindings

A successful, scope-bound corporate primary capture may corroborate one PDF name from
`FinancialStatement` against a unique bound Induk POST control on the exact same detail URL.
The document must carry the live FinancialStatement `DocumentType` code `CIT_DOC_001`; other
uploads are numbered differently (AuditOpinion is `CIT_DOC_003`) and retain DOM discovery.
Missing, ambiguous or mismatched evidence retains DOM discovery. This in-memory hint grants
no request authority, does not filter controls, and is not stored in detail-source metadata.
`pdf_discovery_source` records `financial_statement` only on the observation for the
corroborated POST button. Other controls, including filters and neighboring buttons,
record `dom`. Rows marked `no_control` omit the field.

Financial PDFs are limited to ordinary inspected read-only links or the reviewed existing-document POST exposed by the FinancialStatement grid on the verified selected corporate Induk. POST support requires a verified Service-Worker-blocked owned context, matching loaded source pins, an inspected bound Unduh control, exact same-origin download route, final selected taxpayer identity and a single authenticated request; capture and abort the application request before one bounded stream replay. Do not broaden general POST permissions, guess document identifiers or retain authentication headers in diagnostics/checkpoints. Preserve explicit record/scope declarations, size/signature/hash checks, byte custody, cancellation and relative links; metadata alone is not a downloaded PDF. Publish only declared COMPLETE PDFs, never unrelated files in the job folder. Unsupported controls and failed downloads remain PARTIAL; do not invent API endpoints or remote generation actions. See docs/pdf-keuangan-post.md for the reviewed source contract.

Modern financial discovery is a separate, coupled header/action profile, not
generic tolerance for extra headers or title-or-aria fallback. Require the
unique visible selected main form and exact ui-grid-documents/nui-grid/p-table/
table ownership, two flat three-cell header rows, the NO./FILENAME/TINDAKAN
captions and the blank ng-filterrow with filename-only text-filter host/input
counts [0,1,0]. Read no filter values and grant no action permission to header
controls. Modern POST requires exactly one financially bound recognized table;
multiple PDF rows within that one group remain supported. Its approved caption
must have a proved local heading association; explicit caption/aria references
must agree with it. Transparent wrappers may ascend to the field's direct label,
but headings nested in adjacent fields, including an empty former financial
field, cannot lend permission. Missing, hidden, ambiguous or contradictory local
scope refuses even with an explicit ID reference. The flat PDF body row must
have one visible enabled button[type=button].ng-actbtn.p-button-secondary action,
literal aria-label=Unduh, no title/href, exactly one total i and one sole pi
download icon; preserve the existing inline-handler exclusions. Preserve the
separate legacy single-header/exact-title branch and reject unreviewed hybrids.
Modern recognition does not widen ordinary table-derived GET links; existing
approved direct links remain unchanged. Keep the same descriptors, original-node
WeakMap identity, row/document snapshots and immediate pre-click revalidation.
OtherDocuments, guessed document metadata, generation, retries, new endpoints
and general POST permission remain excluded.

Behavioral changes to these profiles require hosted regressions for closed L3
schema/date/typed provenance and actual observer/adapter/held replay/reopened
workbook, plus modern financial header/action coupling, local-scope loss with
and without explicit IDs, transparent wrappers, duplicate groups versus multiple
rows, extra icons, replaced nodes and the existing bounded POST transaction.
Keep full exact-head CodeQL, Windows shards, coverage, packaging, exact uploaded
artifact readback and packaged bootstrap gates. Source/AST inspection, value-free
operator probes and synthetic CI do not establish live acceptance: application-
owned build-matched native_verified and declared COMPLETE PDF bytes/custody must
be proved separately; neither certifies mapping or whole-run completion alone.

## Financial POST route and request guards

The inspected submitted corporate financial-POST detail also supports exactly the literal read-only query `view=true`. Reject duplicate/additional/encoded query variants, fragments and changed complete document URLs. Legacy corporate routes remain query-free. Preserve every existing request/body/authentication/source/selected-identity gate. Financial guard diagnostics expose only allowlisted module/function/line frames, never exception text, request URLs, headers or bodies.

The financial route callback records its first rejection immediately as
`pdf.request_rejected`, with only a fixed `pdf_guard` stage and sanitized error
frames. Later invalid-state checks must not replace that originating evidence.
Do not retain an exception/traceback or request material for later logging.
Stage values and safe frame lines diagnose existing checks; they grant no new
request permissions and do not certify a downloaded PDF.

The temporary captured Authorization value has a finite 65536-character budget,
including its token-type prefix; the earlier 8192-character limit rejected valid
larger interceptor headers. Missing, empty, unsafe and over-budget values remain
unsupported. Preserve the exact captured value through the same one-request
replay; never construct a credential, drop authentication or broaden POST scope.
An accepted envelope may log only `pdf.request_captured` with the fixed
`authorization_budget` category `within_8k`/`above_8k`, without a raw value or
exact length. This category confirms transport-budget diagnosis, not credential
validity, replay, native eligibility, PDF completion or publication.

## CLI driver ownership and teardown

Owned Windows Playwright driver startup temporarily defaults
`NODE_USE_SYSTEM_CA=1` through the stdlib-only `coretax_transport` manager wrapper.
Use existing trusted Windows CAs with the pinned supported Node runtime; do not
disable TLS checks, install/export real certificates, change proxy policy or
mutate machine settings. Preserve every pre-existing explicit value and updates
to a different value; a same-value write during entry is indistinguishable from
the owned default. Serialize nested/concurrent startup and restore the temporary
default on success/error/Stop. Keep CLI/desktop local factory names patchable,
CLI teardown registered before entry, and original context-manager exit
semantics. Register this owner in WORKER_FILES and verify frozen/managed bytes.
The runner's synthetic certificate fixture must remove only its own exact
temporary entries. All source/context/Document/MPN GET and capture/publication
gates remain independent; native trust configuration grants no extra requests.

## CLI Playwright manager teardown

Register the CLI Playwright manager teardown before entering it: initialization
can acquire its driver transport before an error or Stop. Contain early teardown
failures, retain original exit 1/130 and durable checkpoints, and attempt every
later owned cleanup. Never close a reused browser context.

## Bounded `run.json` checkpoints

All CLI and desktop `run.json` writers serialize compact UTF-8 JSON
(`ensure_ascii=False`, separators `(',', ':')`) and fail closed with
`run.json exceeds the supported 128 MiB checkpoint bound` when encoded bytes
exceed 128 MiB. Every in-repo `run.json` reader uses the same bound, strict
UTF-8 decoding (no UTF-16/32 auto-detection) and fixed error: CLI scope,
`--from-json`, resume aggregate and legacy resume reads, publication recovery,
and desktop maintenance/pruning. The CLI and desktop report the refusal as a
typed terminal failure with the fixed `run_json_too_large` diagnostic reason;
it is deterministic, so the operator should not retry the same capture.
Compaction changes only JSON whitespace; keys, values and evidence are
unchanged, and historical pretty-printed files below the bound remain readable.
Publication digest and rollback checks still bind the exact written bytes.
Explicit historical exceptions stay documented: `scripts/migrate_legacy_checkpoint.py`
may read a legacy aggregate up to 512 MiB, and decode its historical encoding,
to migrate it; the migrated candidate must still fit the shared 128 MiB bound
before replacement. Benchmark tooling overrides the cap only in its measuring
child process. See `coretax_run_json.py`.

## CLI failure and Stop recovery

CLI live failure/Stop recovery writes only a normally validated PARTIAL run.json
after the existing checkpoint/physical-workbook scope and selected-JSON checks,
through the existing guarded atomic checkpoint; never retry save_output from
an error handler. Invalid runs and storage failures preserve the last durable
checkpoint and existing workbooks. Keep fixed public/checkpoint error messages
and sanitized diagnostics. Close every CLI-owned page/context/driver in reverse
ownership order, including after failed acquisition; never close reused external
contexts. Ordinary cleanup failures cannot mask an active error or Stop, and a
cleanup failure after normal work cannot report CLI success. Stop during cleanup
or checkpoint recovery retains exit130; ordinary failure retains exit1. These
rules do not weaken capture/custody/publication checks or alter desktop outcomes.

## Financial POST build pin snapshot

Resolve the financial POST CIT and MAIN pin pairs from one effective bundle
snapshot after discovering the inspected control. Hold that mapping through
loaded-script verification, click and replay. A subsequent attempt may see a
new overlay. Pin resolution grants no POST and requests no refresh. Retain
exact loaded resource evidence, document/record binding and the existing
read-only POST gates. Report only fixed failure categories.

## Historical checkpoint migration (offline)

Use scripts/migrate_legacy_checkpoint.py only on an inactive private desktop
job. Dry run is the default; explicit --apply requires verified backup outside
the jobs tree before same-directory atomic replacement. Limit the legacy
aggregate to 512 MiB and each record to 64 MiB; the candidate must pass the
existing 128 MiB streaming verifier. Reconcile the saved selection, ordered
identities and each return checkpoint with original manifest/body custody.
Rebuild the full Unifikasi catalogue ledger from held source and use the
existing reference catalogue receipt before removing duplicate provenance.
Preserve all other metadata, original return checkpoints, source packets,
PDFs and selection. Do not create a pruning seal or change deletion rules.
Historical corporate v1 replay alone can select the exact reviewed December 7
CIT/MAIN/VENDOR tuple; current live pins are not widened or persisted.
Retain all current corporate projection and completeness gates. Unknown
versions, changed evidence or unsupported layouts refuse the migration.
See docs/historical-checkpoint-migration.md.
