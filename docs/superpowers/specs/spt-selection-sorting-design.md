<a id="desain-sorting-pemilihan-spt-jenis-masa-dan-pembetulan"></a>
# SPT selection sorting design: type, tax period, and amendment

**Status: design proposal for review; not yet an implementation.**

This PR only adds this document. It does not change application code, tests,
CI, checkpoints, scraping, export formats, or other PRs. Document
approval/merge is not proof that a feature was implemented or tested and is not
permission for live scraping.

<a id="tujuan-dan-baseline"></a>
## Goal and baseline

Owner request: when the SPT list is sorted by type, the tax periods should also
run in order January through December; within each period show Normal, then
Pembetulan 1, Pembetulan 2, and so on.

Baseline inspected: `main` at
`a3f998352b9e5f046f856333c9ecaaf667a668e8`.
`App.selection_dialog` in `spt_desktop/app.py` already has the **Jenis pajak**
header, which sorts type captions case-insensitively. The current sort does not
yet add period and amendment-number keys. This review is source-based, not a new
runtime test.

> Default contract update: the initial ordering provision in item 1 below is historical design. A later request fixed Badan → 21 → Unifikasi → PPN from the moment the dialog opens; see [current UI behavior](../../ui-ux/pola-dan-status.md). Manual sorting, chronology, and consent contracts are retained.

<a id="perilaku-yang-diusulkan"></a>
## Proposed behavior

1. When the dialog first opens, retain inventory order and an empty selection.
   The first click on **Jenis pajak** applies type A–Z, then ascending year,
   January–December periods, and the Normal model before numeric amendments.
2. Subsequent clicks only reverse the **type** order A–Z/Z–A. Year, month, and
   amendment number within the same type always stay ascending. The arrow
   indicator in the header only shows type direction; there are no new
   headers/buttons.
3. Types whose captions are equal after casefold use the same sort group. If
   all sort keys are equal, retain the original inventory order, including
   after repeated clicks or filter changes.
4. Sorting the display does not change source text, record IDs, record counts,
   scope, selection, item focus, or consent. The submission order of
   `selected_ids` still follows the original inventory, not the visual order.
5. Active filters remain in effect; sorting does not select hidden records.
   Changing the filter still clears the selection per the existing contract.
   Empty results, unknown metadata, and callbacks from an already closed dialog
   remain safe.

<a id="aturan-tahun-masa-dan-model"></a>
## Year, period, and model rules

The keys are for presentation only, not data normalization or identity
validation. Recognition must match against all supported forms; do not guess
month/year/model from number fragments, filing dates, or record IDs.

| Source value | Proposed presentation key |
| --- | --- |
| `Januari 2025` through `Desember 2025` | Four-digit year and Indonesian month index 1–12; year first, then month. |
| `2025` or `Januari - Desember 2025` | Recognized annual period; placed after all monthly periods in the same year. |
| Other ranges, ambiguous format, empty, or unrecognized year | Placed after recognized periods in the same type; retain inventory order, without sorting models from incomparable periods. |
| `Normal` | Before amendment models in the same period. |
| `Pembetulan N`, `Pembetulan ke-N`, or `Amendment N` | N is one or more ASCII digits; compare its numeric value. These forms cover existing public/synthetic captions, not a claim that all portal aliases are supported. |
| Unrecognized or empty model | After recognized models in the same period; stable by inventory order. |

Caption matching may be case-insensitive for keys; displayed values must remain
exactly as the original. `Pembetulan 01` and `Pembetulan 1` have the same numeric
rank but remain separate records, with their original relative order and
original text. `Pembetulan 0` remains an amendment, not an alias for Normal. Do
not use lexicographic ordering that places Pembetulan 10 before Pembetulan 2.

For two annual forms with the same year, both receive the same annual sort
period, without merging records or changing captions. Model is the next
comparator; ties still follow inventory order. New period forms must be extended
explicitly with synthetic fixtures, not through a free date parser or alias
guessing.

<a id="contoh-hasil"></a>
## Example results

The following example is a synthetic illustration for one SPT type and the same
year, not a scraping result or runtime evidence:

| Jenis | Masa | Model |
| --- | --- | --- |
| PPN | Januari 2025 | Normal |
| PPN | Januari 2025 | Pembetulan 1 |
| PPN | Januari 2025 | Pembetulan 2 |
| PPN | Januari 2025 | Pembetulan 10 |
| PPN | Februari 2025 | Normal |
| PPN | Februari 2025 | Pembetulan 1 |
| PPN | Desember 2025 | Normal |

Months absent from the inventory are not created. If the valid inventory
contains multiple years, Desember 2024 precedes Januari 2025. Sorting does not
extend or change the job's year scope.

<a id="batas-implementasi-mendatang"></a>
## Future implementation limits

Future changes are limited to sort keys and item movement in the selection
dialog. Preserve opaque Tk item IDs (`record-<ordinal>`), the mapping to literal
record IDs, filtering, selection, and IPC. Use the stdlib; no dependencies,
generic abstractions, or collector/controller/worker changes are needed.

Areas to review in a separate implementation PR: `spt_desktop/app.py`,
`tests/test_desktop_selection_sorting.py`, and sorting-control evidence in
source/frozen self-tests if needed. This document does not add or change those
files. It does not change scraping order, Excel/PDF naming or layout,
JSON-hybrid, checkpoint reuse, or logging.

<a id="kriteria-penerimaan-untuk-pr-implementasi-berikutnya"></a>
## Acceptance criteria for the next implementation PR

All items below are **not yet tested by this design PR**.

| ID | Required behavior evidence |
| --- | --- |
| S1 | A mix of several types and all 12 months sorted by type → year → month, not by month alphabetical order. |
| S2 | Within one period: Normal → Pembetulan 0/1/2/10 numerically, including the `ke-N` and `Amendment N` forms, leading zeroes, and stable ties. |
| S3 | An A–Z/Z–A click only reverses type; year, period, and model remain ascending. Repeated clicks do not shuffle ties. |
| S4 | Cross-year boundaries, both annual period forms, and unrecognized period/model formats follow explicit policy without changing literal values. |
| S5 | Selection, focus, filter, selected count, and special-character IDs remain correct; confirmation sends the exact subset in original inventory order. |
| S6 | Changing the filter still clears consent; empty/no-result/empty-metadata lists do not enable confirmation without a selection. |
| S7 | Source and frozen self-tests use actual Tk controls; a regression test fails on the old sorting before implementation and passes afterward. |
| S8 | The repository-required suites, source/frozen checks, and related artifacts are verified on GitHub runners; no real accounts/portals are used and CI is not changed to get GREEN. |

Implementation requires separate work: test contract → actual RED → minimal
change → GREEN and review. This document does not claim the suites already pass
for the new behavior and does not authorize automatic merge.

