# Excel template and mapping

[Contract index](README.md) · [Repository rules](../../AGENTS.md)

## Merge Sedotan SPT

This offline desktop tool uses the sanitized 19-sheet KKP Gabungan WP/Pemeriksa layout in
[`resources/sedotan_spt.xlsx`](../../resources/sedotan_spt.xlsx) and a canonical
`<NPWP> - <Name>/<Year>/` download folder. The worker command also accepts the original
19-sheet layout through its explicit template argument. It uses the supported Badan form sheets
and PPh 21/26, Unifikasi (23, 4(2), and 26), and PPN monthly forms. Unifikasi 15 and 22
appear only in the template's existing source controls. It does not use PDFs or transfer
values into unlisted forms.

Each admitted workbook must pass XLSX integrity checks and match the original exporter
filename, a single complete return with physical form proof, the taxpayer, and the tax period.
Before openpyxl loads a workbook, the worker checks the locked XML-only package. It bounds
declared dimensions, physical rows and cells, expanded ranges, table extents, and workbook
totals. An out-of-bounds template or resume index stops the merge. An out-of-bounds source
return counts as unreadable; exceeding the combined source budget stops the merge.
If `resume.xlsx` exists, it must have the same scope. The selected return must agree with any
matching index entry on form type, receipt number, submission date, and successful capture.
A missing, damaged, incomplete, or ambiguous latest amendment leaves its period blank. The
worker also leaves the period blank if the required Induk layout or a present Badan L1-D
header does not match the supported layout. It leaves those returns out of `Sumber` and
keeps dependent formulas blank. The merge never substitutes an older amendment. If no returns
qualify, the result contains only the template layout, formulas, and labels for the selected year.
For `PPh Badan`, the Induk reader strictly binds both complete reviewed layouts before
copying cells: the legacy KKP anchor layout (`A6`/`A7`/`A17`/`A26`, `B6`) and the current
exporter layout (`A6`/`A7`/`A16`/`A17`/`A21`/`A26`/`A27`, `B6`) each have their own
validated label anchors and exact target/source row map. Every present source caption at a
mapped amount row must match its target meaning; the sparse legacy anchor layout may leave
intermediate captions blank, but formula or Excel error caption cells are never treated as
blank, and a compacted export with taxable income at a mapped tax or fiscal row is rejected.
Caption matching removes at most one trailing asterisk and its preceding whitespace in linear time.
A wrong-taxpayer or partially matched layout is rejected and left blank.

The Qt **Buat KKP Konsolidasi** action applies the stricter
[workspace readiness gate](desktop.md#coretax-workspace). It requires every
latest return from the verified submitted inventory and a complete MPN workbook.
A required workbook missing physical proof or an unambiguous supported layout
blocks consolidation instead of leaving that period blank. The `resume.xlsx`
comparison groups recognized year-bound period and amendment aliases without
changing source labels, filenames, or record IDs. A row at the required
amendment must be `OK` and match the workbook's form type, receipt number, and
submission date. Duplicate equivalent rows, an unrankable model in a required
period, or a higher amendment block consolidation. An older subset index may
omit the required row. The worker holds and hashes the resume index
with the source workbooks and MPN. It reads only workbook and MPN cells; PDF
completion stays outside this mapping gate.

The worker writes a new workbook, keeps the source files and template, and reuses the
template's styles, table slots, and calculations. In the WP/Pemeriksa layout, source amounts
go into the WP schedules and existing Pemeriksa formulas calculate from those inputs.
An existing destination is not replaced by default. The desktop GUI asks for explicit
default-no overwrite consent and binds the decision to the existing file's SHA-256. The
worker refuses protected `resume.xlsx`, `MPN_<year>.xlsx`, and `SPT_*.xlsx` inputs even after
consent. Authorized publication uses a private staging backup and write-ahead replacement
journal. Rollback never deletes the installed replacement before verified old-output
restoration: it renames the replacement into the journaled staged slot and restores the
backup at the destination. Rollback and restart recovery hold and reverify the old output
under Windows deny-write/delete custody through staged-slot and journal cleanup. A failed
open or verification keeps the staged replacement and journal. If backup custody is lost
before restoration, the replacement is reinstated at the destination when possible and
otherwise retained in the private journaled slot. Recovery runs under an exclusive parent lock
and held directory guard before ordinary destination admission, accepts only fixed
journal-owned staging, backup, and staged children, reconciles committed, displaced,
partial-move, or rolled-back transactions by exact file identity and digest, and fails closed
while retaining files on an unknown, missing, or swapped consented target.
The year-end PPN comparison requires a numeric December balance and does not use earlier
months in its place. An admitted Badan return can still supply WP Induk values if L1-D is
absent or lacks required amounts. The WP Akun block keeps literal L1-D blanks. In the
examiner block, a truly blank Nonobjek/Final/adjustment cell on an account whose commercial
basis is reported is arithmetic zero. The leaf first preserves a numeric source, then uses
zero only when the source is blank and the commercial WP basis is numeric; a nonblank
invalid amount and a missing account (blank commercial basis) still publish a blank. For
the 5314/5320/5321 detail schedules, a blank base `H/I` adjustment is likewise zero, while
enabled Aset/Jamuan detail corrections in `F/G` remain part of the `H/I` detail totals.
The detail leaf stays strict so a failed detail guard cannot be masked by the zero
fallback. Account subtotal guards then require the commercial account basis, and examiner
fiscal income and tax stay blank only when that basis or a required total is absent. The
Aset/Jamuan correction switches default off, so on first generation the examiner amount
chain equals the WP values for a complete L1-D; an enabled approved correction intentionally
creates an examiner difference. A reported zero remains a valid input.
Missing-period formulas suppress results that would otherwise display zero. The worker
refuses overflow instead of truncating rows or silently
changing formula ranges. It also refuses duplicate populated L1-D accounts, populated
accounts without a matching template slot for every value, formula/error cells in L1-D
amount columns, duplicate displayed fiscal loss years, and losses with amounts outside the
four displayed years. Older L7 placeholder rows
with only blank or zero amounts are skipped. The `Sumber` table lists admitted workbooks.
The desktop reports success after the new file is published and opens it only on **Yes**.

### Optional MPN reconciliation

The worker checks for `MPN_<year>.xlsx` directly in the selected year folder. A
present export must pass locked package and physical proof checks, match the selected
NPWP and period-based tax year, be `COMPLETE`, and fit the 508 payment slots in
[`resources/sedotan_spt_mpn.xlsx`](../../resources/sedotan_spt_mpn.xlsx).
An unreadable, mismatched, partial, or oversized export blocks publication.
An absent export leaves the original 19-sheet layout and shows
`Merge Berhasil, MPN belum di download, apabila ingin integrasi MPN, download MPN dan remerge ulang`.

Payment detail starts at `MPN!B121` and preserves the 15 source columns in order.
Amounts that cannot be represented exactly as Excel numbers stay literal and
suppress nominal totals. Category totals use literal KAP, accounting type,
accounting detail, and period. Cross-year detail and payments with no supported
classification remain visible under `Tidak dialokasikan`.

For a KAP `411127` (PPh Pasal 26) SPT setoran (`TaxReturn`, detail `N`/`A`), the
worker parses the three-digit Kode Jenis Setoran (KJS) from the structured
`Nomor Transaksi`, whose ASCII digits are `KAP(6) + KJS(3) + masa(8) + nomor`.
The 8-digit masa is the tax period as `MM awal + MM akhir + YYYY`: a single month
duplicates the month (`01012025` = Januari 2025), while `01032025` is a
Januari-Maret range. It is a masa-range code, not a calendar `DDMMYYYY` date. The
owner is admitted only when the number full-matches with ASCII `[0-9]`, the
embedded KAP equals the literal row KAP, the embedded masa exactly equals the
independently verified row `period_code`, that masa is one valid single month
(months 01-12, start month == end month), and the tax period is 2025 or later.
KJS `100` is PPh 26 from SPT Masa PPh Pasal 21/26 and books to
`PPh 26 SPT 21/26`; KJS `110` is PPh 26 selain PPh Pasal 21/26 from SPT Masa
Unifikasi and books to `PPh 26 Unifikasi` (PER-10/PJ/2024 KAP-KJS book p. 11; the
current PER-8/PJ/2026 annex keeps the same 100/110 mapping).

The split is scoped to tax periods from 1 January 2025, when PER-10/PJ/2024 took
effect. Earlier periods remain under PER-09/PJ/2020 as amended by PER-22/PJ/2021,
where `411127/100` had a different return meaning; pre-2025 411127 payments keep
the unallocated fallback rather than applying the current mapping to legacy data.

Non-SPT KJS (`300` tagihan/ketetapan; `500`, `520`, `521` pengungkapan and
sanksi), unstructured, non-ASCII or KAP-mismatched transaction numbers, an
embedded masa that contradicts the verified row period, an impossible or
multi-month period, pre-2025 periods, non-TaxReturn rows, and a period that is not
one exact monthly code all resolve to `Tidak dialokasikan`. The overlap guard
therefore leaves both PPh 26 MPN amounts blank for every month covered by an
ambiguous or multi-month 411127 detail period within the selected year, including
both endpoints; annual totals and comparisons that depend on those blank amounts
also stay blank. Rows already reconciled through MPN detail (the B-1/DBP/Faktur
PPN LN match and the `CF`/`AIP`/`BT`/`NOTC` adjustment and notice codes) keep
their existing provenance and are not re-defaulted by the KJS rule. The full
KAP/KJS list, repeated KJS suffix patterns, and the unmapped-code extension
workflow are in the [KAP/KJS Coretax reference](../kap-kjs-coretax.md).

The WP/Pemeriksa layout also appends reconciliation sections to Induk, Badan,
PPh 21, PPh 23, PPh 4(2), PPh 26, and PPN. The legacy layout receives the MPN sheet.
MPN stays separate from the `Sumber` SPT counts. A PPN LN payment links to `Faktur`
only on a unique one-to-one match of month, literal reference, and numeric PPN
amount with the source debit sign reversed. Unmatched payments remain visible
for review. The worker reads back the MPN and appended schedules before publishing.
Badan review cells such as `D100` wrap their arithmetic in numeric guards
(`COUNT(...)`/`ISNUMBER`) and stay blank until the required inputs are present,
so a missing examiner value publishes a blank review cell instead of `#VALUE!`.
Optional Akun split/adjustment leaves default a truly blank source cell to zero
only when the account's commercial WP basis exists; nonblank invalid text stays
blank. Detail adjustment rows apply the same blank-only rule to base `H/I`
inputs and retain enabled Aset/Jamuan corrections, so ordinary blank L1-D splits
do not collapse the subtotal and Badan/Induk chain without discarding an
approved correction.

## Corporate approved templates, controls and footer bindings

Approved L7 year header accepts only exact literal annual `0112YYYY` source code or existing exact `Januari - Desember YYYY` caption, reconciled with single captured table's complete header set. Monthly/partial-year and malformed periods do not qualify. Preserve literal period/model and captured body/footer values; footer ownership, accounting and PARTIAL gates unchanged.

Corporate presentation exceptions: `resources/corporate_format.xlsx` is approved sanitized default for its twelve reference appendices; copy only observed forms and do not fabricate an Induk layout. Exclude only literal L10-B/L10-D from new corporate workbooks, never from checkpoints or retained physical proof/index namespaces. Repeated corporate table headers require observed owner/group metadata, not financial values or source order. Keep ambiguous content visible and mapping counts truthful, except explicitly approved clean L6/L7/L10-A/L10-C presentation: omit their raw appendices while retaining checkpoints and unresolved audit counts. L6 B2:B8 and writable L7 C1:I13 cells use rupiah accounting; preserve merged labels. Corporate footer mapping preserves literal account codes, inspected colspan/label ownership and captured totals, including all three L3 footer rows and final L1-D total at reference row 101. All observed approved Unifikasi reference forms, including Induk, omit redundant raw display appendices while retaining checkpoints and unresolved counts; DAFTAR-I rates use numeric percentage fractions and preserve blank spacer. Preserve blank separator before BPNR and exactly one empty row before LAMPIRAN-I total, following observed body rows. PPN A-2 cell B15 uses centered alignment. These display rules do not relax capture completion or native eligibility gates.

Additional approved corporate presentation rules: L2/L3/L4/L11-A/L11-B also omit redundant raw display appendices while preserving checkpoints and truthful unresolved counts. L11-C DOM has narrower reviewed exception: under exact 16-column header/one-row physical footer structure, blank A cell plus TOTAL spanning B:F may bind to reference merged A:F JUMLAH label. Do not rewrite source footer or permit unreviewed other-form alias. Suppress duplicated L11-C page/raw display only if remaining fields are exactly recognized HEADER TaxPeriodYear and CollectorTin controls (or neither), with no duplicate owners, and exactly one source table is fully mapped. Record both as reviewed-redundant yet unmapped in Audit; keep unknown controls and rejected footer/table shape visibly raw and PARTIAL. Apply user-approved accounting ranges and L2 percentage formats without converting identifiers, dates, job titles or headings. Verified percentage points become Excel fractions under strict id-ID and precision checks. In verified L1-D balance-sheet owner, exact subtraction caption `Dikurangi: Akumulasi penyusutan aset tetap dan inventaris` displays safely parsed amount as negative absolute value; retain its literal source value in checkpoints. L9 accepts observed `KELOMPOK LAINNYA` caption only with its inspected component/outer-group ownership; never infer missing legacy ownership from table order. L11-B DER references uniquely bound captured debt/capital average totals, follows inserted rows, and divides only valid numeric inputs with nonzero capital. Missing/unsafe/zero operands remain unqualified without invented zero results or fabricated unmapped-source counts. Preserve requested DER labels and merges.

Observed Corporate DOM L2/L3-A/L11-B TOTAL footer display exception is independent of L11-C. Bind only exact capture header sets, one complete source footer, original physical spans, reviewed form/block/label ownership and matching reference JUMLAH target: L2 block 1 [1,5,1,1,1] / A9:F9, L2 block 2 [1,5,1,2,1,2] / A22:F22, L3-A [1,4,1,1,2,1] / A4:E4, L11-B debt block [3,1x13] / A13:C13, L11-B capital block [1x14] / A23 and L11-B borrowing-cost block [1x5] / A32. L2/L3-A source A prefix must be literally blank before TOTAL; L11-B has literal TOTAL in its first cell. Do not accept lowercase, altered colspan/prefix, unapproved form, truncated body, additional footer, or source mutation. Audit unmapped counts remain truthful. L3-B has separate capture-completeness gate and its verified partial rows may not be certified as complete table. DER may reference only successfully written, safe captured debt and capital averages with nonzero capital; never derive from fabricated zero/default values.

Latest approved corporate clean presentation: Induk now uses operator-approved two-column layout and L8 approved three-column table, with only static captions/styles in source. This supersedes earlier generic-Induk restriction. Induk/L1-D/L8/L9 also omit redundant raw display appendices, retaining checkpoints and truthful unresolved counts. Compact only known template body ranges to populated captured rows (zero and False are content); keep one body slot for empty table, intentional separators, headers, captured totals, merges and styles. Map before compaction and move verified DER references with both removed and inserted rows. L1-D omits its first three title/identity rows plus empty row before its first header; metadata remains in checkpoint/proof. All corporate accounting defaults to zero decimal places, including existing reference accounting cells and newly bound monetary cells; retain exact stored numeric values without rounding. DER ratios and percentage displays keep their existing two-decimal formats. These are presentation exceptions only; native eligibility and capture/PDF completion gates unchanged.

Owned L8 DOM capture records raw body cells, colspans and rowspans atomically under exact `rshshr-citr-l8-form` / `rsh-citr-l8-form-grid1` owner and observed group. Single-page `[1,2]` heading cells may merge B:C; ordinary cells and footer remain three columns. Reject contradictory/missing span proof, foreign ownership and unsupported rowspans; never pad legacy two-cell rows or infer their columns from labels/positions. Preserve raw captures and unresolved counts. Approved Induk presentation uses populated C/D/E/F section headings and one blank separator after identity, safe numeric monetary slots with zero-decimal accounting, literal identity/choice fields, tariff caption without its numeric choice prefix, and reviewed title/borders/width. L6/L8 use approved thin borders. Resume Audit gives mapping counts dedicated field/table/row header without changing inventory headings, existing row markers, PDF links or completion semantics.

Reviewed Induk C-section binds its two additional monetary amounts only by exact group, blank field name and full captured question caption, separately from similarly named radio choices. Keep duplicate/foreign/unsafe bindings unresolved. Give only populated groups section headings; C heading is unbordered and D/E/F headings use horizontal rules. Keep approved tariff position at end, first captured L9 total bold, and empty L10-C monetary body slot in zero-decimal accounting. Reviewed L2/L3/L6/L8/L9/L10-A omissions add `reviewed_redundant_fields`/`reviewed_redundant_tables` counts to mapping reports and Audit note; those counts remain included in unmapped totals and never promote COMPLETE. New DOM business-field capture excludes actual paginator descendants. Never classify legacy unnamed values as paginator proof. Three reviewed-but-unqualified L11-B unnamed controls retain their unresolved counts until informative source evidence is available; preserve DER availability gates. Recovery fixtures use two-second synthetic budget with slow healthy read, failed middle panel, later-panel recovery and Stop propagation. Production's shared 30-second readiness deadline and diagnostic budget unchanged.

## Corporate L1-D account row growth

Source-proven full L1-D profit table has35 slots including account5322. Its approved34-slot reference may grow only at verified internal account position after exact component/group, ten-column, account/group sequence and reference-merge checks. Plan against copied post-growth merge geometry before mutating sheet; retain existing totals, subsequent blocks, styles and final compaction. Do not append5322 after totals or change sanitized resource.

## Row compaction benchmark (#410)

Hosted baseline on `9cf1b453` (run `51279410659`, attempt 1, `windows-2022`, Python 3.14.8, openpyxl 3.1.5, 3/3 samples per case) measured fragmented deletion cost tracking contiguous-run count: alternating-5000 (2,500 runs) 77.2 s Corporate / 81.0 s Masa, sparse-10000 (1,000 runs, 9,000 rows) 39.2 s / 71.9 s, contiguous-100 (1 run) 0.001 s / 0.007 s, and no-delete control made no calls. Peak minus baseline RSS stayed at or below 7.6 MiB. Disposition: optimization is justified as separate follow-up, sharing low-level removal primitive first; do single-pass relocation only if measured benefit remains.
`run-row-compaction-benchmark.yml` workflow runs current Corporate `_compact_layout`/`_remove_rows` and Masa `_compact_rows` paths on synthetic sheets for contiguous (100 rows), alternating (1,000 and 5,000), sparse (10,000) and no-delete (10,000) cases. Each fixture has header row 1, body rows `2..rows+1` and footer row `rows+2`, so footer formula range is `C2:C{rows+1}` and expected surviving row count is `rows+2-len(deleted)`. Import production engine module before RSS baseline, tracemalloc and timer, so reported sample measures only compaction. Run each sample in its own process, report deletion/run counts, native RSS and ordinary timings, and persist before next sample starts under per-job budget; traced samples are separate. `tests/test_row_compaction_parity.py` checks saved/reopened values, int/float/bool/formula/blank types, nondefault fonts/fills/alignment/protection/borders (including merged edges), number formats, merged ranges, row dimensions and footers for both engines, pins literal formula references after compaction and reopen, and covers whole/partial merge intersections and unsafe deletions. Do not make production compaction change from benchmark alone; keep caller-specific deletion policy separate.

Fragmented multi-run compaction in `coretax_template_cells` validates deleted-row content and every merge intersection before mutating; `_validate_deleted_rows` scans existing cells without materializing blanks, and validated layouts run that nonmutating preflight before accounting format changes. After preflight succeeds, validated Masa compaction replays legacy `sheet[row]` materialization of deleted rows across current sheet width, preserving successful-path geometry such as a deleted widest merge and its saved worksheet dimension. Bulk survivor remap runs only when every surviving row below the first deleted row already has cells across the current sheet width after that materialization, making openpyxl `delete_rows` cell materialization a no-op; sparse styled-extent sheets fall back to repeated `_remove_rows` so legacy used range, saved worksheet dimension and reopened geometry stay identical. Bulk remap relocates cells, row dimensions and fully surviving merges by the count of deleted rows above them; single contiguous runs keep `_remove_rows`. Cells retain literal formula text, moved survivor merges are unmerged and remerged as before, and merges wholly inside deleted rows are removed. The hosted benchmark compares matched `legacy-runs` repeated `_remove_rows` and `bulk-remap` arms on a fully populated synthetic fixture in isolated child processes; parity tests cover multi-row merge relocation, deleted merges, sparse styled-extent fallback, deleted widest-merge Masa predecessor parity, and atomic multi-run refusal through raw cells and saved/reopened geometry. Hosted evidence for a candidate is recorded below only from its exact-head run.

## Resume reader benchmark (calamine spike)

`resume-reader-benchmark.yml` hosted workflow measures synthetic resume-like workbook index reads (48 and 480 records, per-record detail sheets) in isolated processes: openpyxl read-only index scan, python-calamine index scan, and openpyxl normal-mode hyperlink read-back. The calamine arm cross-checks sheet names and every cell value against the openpyxl read-only result before timing. Hyperlink verification stays on openpyxl; calamine does not expose hyperlinks, styles or formulas, so it can only ever replace read-only index scans, never `verify_workbook` read-back. Do not swap production readers from benchmark numbers alone; any adoption needs its own contract change, agreement tests on real workbook shapes and the normal verification gates. `python-calamine` is pinned in `requirements-test.txt` for this benchmark only; production `requirements.txt` stays openpyxl-only.

## Masa compaction and percentage cells

Approved compact Masa presentation: bind against original reference coordinates, then remove only declared empty body capacity. Keep populated rows (including zero and False), one body slot for empty table, intentional separators, captured totals, merges, styles, row dimensions, widths and page layout. PPN Induk omits original blank rows 8 and 25. PPh21 L-IA/L-IB omit one extra blank row before first header; reuse external group/footer separators rather than adding duplicate spacer. L-IA verified percentage points become safe numeric Excel fractions with 15-digit precision guard; invalid values stay literal and unresolved. PPN/PPh21 accounting defaults to zero decimals without rounding stored values. Checkpoints, proof, native eligibility and PARTIAL gates remain unchanged. Binding tests can isolate original geometry; independent saved export tests must exercise final compaction without suppressing it.

PPh21 L-IA and Unifikasi DAFTAR-I use shared percentage parser in `coretax_template_cells.py`. Blank stays empty; only ordinary numbers or ASCII digits with optional decimal comma in 0–100 range may become numeric fractions. Check maximum 15 source-coefficient digits before division, decimal equality after float conversion, and Excel normal minimum bound for nonzero results. Underflow, subnormal and unsafe precision remain literal and unresolved; do not change checkpoints or separate Badan percentage grammar.

## Issue #385 consolidated mapping boundary

L2/L10-A native header extensions consume only existing exact two projected header controls (unique names, owner and captions, literal year/identity). Generate rows before unchanged form heading; resolve only their exact historical display-only reason at export, never change saved section facts, independent source contracts or DOM omissions. Other unresolved tables/fields continue to block complete mapping. L11-A IV.B uses existing projected scalar values only. Raw Induk/L11-B evidence table counts may be annotated separately after exact root/header/typed-row validation; these remain in unresolved counts and cannot clear unproved semantic controls. L10-C controls use additive corporate-l10c-controls-v2 descriptor only on exact independently reviewed 2026-12-07 provider tuple; original v1 descriptor/ledger and unsupported control-value profiles remain PARTIAL. Bind all three control values to original typed parent/form evidence and independently require same fields and ledger destinations. Emit only proved Ya/Tidak choices, not arbitrary coercions, and never manufacture transaction footer. Pin rotation is not new semantic proof. L11-B adds corporate-l11b-hydrated-controls-v3 on same independently reviewed provider tuple, with original parent TaxPeriodYear/CollectorTin and boolean IsDocumentListForm projected independently in producer and source contract. Generate two header rows before constructing DER references, so those references follow same captured footer amounts; append question and exact conditional instruction only for Ya. Keep legacy facts, raw tables, DER precision, and all previous gates unchanged. Induk D11 uses additive corporate-induk-submitted-rate-v4 descriptor only after existing v3 structure and loaded exact reviewed providers, owned rate dropdown and capture-owned reference provider checks. Bind passive CIT_TAX_RATE singleton originals from same attempt, never request catalogue or read browser cache/selected values. Frontend sorts by code and prefixes its option description; admit only unique TX01?TX04 options with explicit open-ended null validity, safe unprefixed descriptions and exact original code. Preserve original code, option path, sequences, snapshot hash and independent field/ledger contract. Missing or unsupported catalog evidence retains old partial display; custody contradictions still fail closed. No tax computation or rate percentage inference. Additive corporate-induk-submitted-dependent-v5 descriptor preserves v4 tariff and v3 fixed-point contracts. Under same exact reviewed structure and provider tuple, separately admit C2/C3/E16 only when original typed selectors and nonnegative whole-Rupiah amounts agree with all reviewed callback operands. Exact zero numeric token (including 0.0) with absent/null corresponding attachment and no owner is stable; never infer zero from missing amount. Active C2 requires strong L4 owner, original stored total and both admitted footer request profiles where present, including unfiltered original Induk callback. Active C3 requires its nonempty original L4 body and equal saved TotalGrossIncome. Active E16 is not admitted without reviewed L13-C owner. No new requests, no calculation or source completeness relaxation. Preserve v3 inactive profile, original operand lexemes, absence/null, footer hashes and independent digest checks. Additive corporate-induk-submitted-fiscal-v6 descriptor requires owned disabled D7/D9 controls as well as v5 structure. Use original exact whole-Rupiah amounts, not newly computed output. D7 requires inactive L13-A/B selectors, absent/null corresponding roots and zero amounts, no solely reset, and saved fiscal income equal to before-tax income less those deductions. D9 additionally requires either inactive absent L7/zero carried loss or independently admitted current stable-negative L7 owner and matching original current-year carried-loss total. Retain original typed predicates, missing/null roots, operands and independent field/ledger digest. Validate submitted thousand truncation and zero floor, including negative income; never replace conflicting saved value. Active L13-A/B, unsupported L7 profiles and other Induk captions remain unresolved. Preserve v1?v5 checkpoints and source completeness. Additive corporate-induk-submitted-amendment-v7 descriptor requires two owned disabled F18 amounts plus structural absence of replacement checkbox/label on exact reviewed submitted template. Explicit original false ReplacementPrevious and IsShowReplacementPrevious are intentional blank/omission, not rendered unchecked answer. Preserve signed exact whole-Rupiah F18a original prior amount, with Normal restricted to explicit zero. F18b requires original exact current minus previous on Amendment; Normal requires explicit null, never numeric zero. Preserve legacy inactive null slot once, retain all typed originals and independent field/ledger checks. Unsupported flags, lifecycle, hidden true values and conflicts remain unresolved. Do not request previous returns or infer amounts; preserve v1?v6 checkpoint descriptors. Final retained-evidence classification separate.


### #385 final audit disposition

Do not conflate retained JSON custody with worksheet mapping. Classify exact raw Induk/L11-B tables only when one complete original typed table matches one pending table (apart from its unresolved complete flag); reject malformed number tokens, duplicate paths/tables, changed metadata and unexpected footers. Keep historic unmapped counts and COMPLETE/PARTIAL gates; report retained subset and other pending tables/rows separately. For 27 approved Induk reference slots, record identity-only rendered, bound_blank, unbound, ambiguous or rejected dispositions after actual exporter writes. Bound blank does not invent choice, unbound optional identity is not automatically defect, and all 27 bound slots are not certification of every portal control. D11 missing catalog remains unresolved. Distinguish DER formula availability from unproved exact DER presentation. Audit only; no source/pin/checkpoint or financial behavior relaxation. Final live acceptance still required.

### #426 reviewed DOM attachment headers

For L2/L3/L4/L6/L7/L9/L10-A/L10-C/L11-A/L11-B/L11-C, bind exact reviewed DOM section and two unique HEADER controls before rendering text year and 16-digit taxpayer identity above existing heading. Refuse unknown source/owner/caption/value/layout or already mapped controls; preserve source evidence, unrelated unresolved identities and native projection gates. Shift original cells/merges intact and construct L11-B DER references after header insertion. No change to capture, excluded forms or source admission.


### #426 reviewed DOM attachment-specific controls

After exact DOM header admission and reviewed complete table mapping, bind L10-C Question and L11-B IsDocumentListForm only by original unique owner, selected Ya/Tidak caption and matching string 1/0, plus unique full question text in source section. L11-B conditional instruction requires observed matching page text; append after existing DER/formula rows without changing operands. L11-A IV.B unnamed controls bind only exact original group/caption, with no competing named identity. Preserve date strings, blank expense controls and explicit numeric zero; do not calculate totals. Reuse reviewed recap placement and preserve native projection contracts, all unresolved fields, original tables and source evidence. No live source access, new admission, or capture behavior changes.

## Masa saved-checkpoint mapping

Masa template audit (9 December saved-checkpoint replay): PPh21 accepts exact English TaxPeriod caption with existing MM-YYYY guard and Indonesian amendment tooltip only on row 5 of its own Pasal 21/26 block. Unifikasi accepts exact Indonesian amendment column tooltip on existing reference header. Preserve original values and template geometry. Known PPN/Unifikasi omitted display identities are separately counted using exact field/group/caption signatures, unique ownership and value-shape guards. Their historical unmapped counts and PARTIAL status remain unchanged; unnamed or unproved controls remain genuinely unresolved. Never convert retained-evidence or unresolved mapping into COMPLETE merely to improve summary statistics.

## PPN and Corporate Induk Excel controls (16 December 2026)

PPN DOM Induk renders exact existing Section X signing and filing-deadline dates as captured literals after validating their calendar dates. Observed amendment may also render its unique original Ganti SPT sebelumnya checkbox, independently of existing numeric correction amount. Keep reviewed identity, declaration and banking display omissions. Missing, duplicate or unsupported new controls remain unresolved.

Original Corporate DOM Induk with inspected document-grid ownership may render reviewed accounting method, financial-statement controls, final-tax eligibility choice, H21 transaction controls, and signed declaration fields. Keep document grids outside Excel and preserve separately verified PDF. Unbound composite companions and undisplayed banking values remain in checkpoint. Do not change L3/L8 reviewed omissions or invent ratio when L11-B denominator is zero.
