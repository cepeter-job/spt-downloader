# Redundancy and code-structure audit — 2026-12-21

## Disposition

Read-only audit at `cc203d5` (merge of #504). No behaviour, test, contract,
resource or dependency was changed; this document records measurements only.
Every number below is reproducible with AST/text scans over the tracked tree
and is asserted only as *structure*, never as a correctness claim.

Scope: 39 root `*.py`, 42 `spt_desktop/*.py`, 21 `scripts/*.py`, 487 `tests/*.py`,
288 `docs/**/*.md`. Production code (root + `spt_desktop`) is **57,892 lines**;
the four Python groups total **175,216 newline-delimited lines**. The counting
command is recorded in [§6](#6-method-and-limits).

Headline: cross-file verbatim duplication is *low*. The real cost is
**intra-file duplication, oversized units and parallel same-name implementations**
plus an architecture that is held together by deferred imports rather than an
enforced dependency rule.

## 1. Size and complexity distribution

| Metric | Value |
| --- | --- |
| Functions/classes total | 9,943 |
| > 200 lines | 43 |
| > 100 lines | 153 |
| > 50 lines | 495 |
| `ruff --select C901` (complexity > 10) | 435 |

Largest units (all of these are single units, not modules):

| Unit | Location | Lines |
| --- | --- | --- |
| `DetailJsonCapture` (class, 59 methods) | `coretax_json_capture.py:727` | 2,549 |
| `App` (class, 46 methods) | `spt_desktop/app.py:227` | 2,173 |
| `AccountingUI` (class, 46 methods) | `coretax_mpn_ui.py:188` | 1,465 |
| `KkpWindow` | `spt_desktop/kkp_window.py:109` | 732 |
| `AccountingObserver` | `coretax_mpn_browser.py:29` | 625 |
| `observe_forms` | `coretax_corporate.py:2223` | 579 |
| `_capture_table` | `coretax_browser.py:1493` | 463 |
| `MainView` | `spt_desktop/ui_views.py:28` | 466 |
| `JobController` | `spt_desktop/controller.py:104` | 410 |
| `selection_dialog` | `spt_desktop/app.py:1575` | 362 |

Largest files: `coretax_corporate_projection.py` 8,687 · `coretax_browser.py`
5,034 · `coretax_json_capture.py` 3,627 · `coretax_corporate.py` 2,820 ·
`spt_desktop/app.py` 2,399 · `coretax_json.py` 1,889 ·
`coretax_badan_template.py` 1,808 · `coretax_mpn_ui.py` 1,652.

`coretax_corporate_projection.py` alone holds 150 top-level functions including
21 `project_*` entry points and **16 parallel `*_projection_complete` gates**
(`l1a`, `l2`, `l3`, `l4`, `l6`, `l7`, `l8`, `l9`, `l10a`, `l10c`, `l11a`,
`l11b`, `l11c`, `l1d`, `induk`, `_closed_form`). It is one module carrying the
whole corporate form catalogue.

## 2. Duplication found

### 2.1 Exact duplicate function bodies — 19 groups

Only three groups are non-trivial; the rest are 2–4 line adapters
(`_cancel`, `_identity`, `_release_document`, `_state`, `_kernel`, `close`,
`__exit__`, `key`, `rule`, `poll`). Full list of consequential cases:

| Duplicate | Where | Body |
| --- | --- | --- |
| `update_scrollregion`, `request_reflow`, `reveal_focus`, `wheel`; `reflow` mostly shared | `spt_desktop/app.py` 1846/1881/1898/1913 vs **2050/2078/2095/2110**, `reflow` 1855 vs 2059 | four callbacks character-identical; `reflow` shares canvas/body sizing but selection wraps different labels and regrids `shortcut_controls` |
| `bound` / `take` closures | `coretax_json_capture.py:2051, 2220` and `2077, 2249, 2474` | 9 and 3 lines, inside one class |
| `text` / `add` closures | `coretax_corporate_projection.py:7274, 7363` and `690, 1646, 3320, 5257` | `add` repeated **4×** |
| `refuse` | `coretax_corporate.py:1306, 1482` | 5 lines |
| ISO-date → `dd-mm-YYYY` helpers `_l11c_date` / `_l3_date` | `coretax_corporate_projection.py:924-942` vs `7253-7269` | parallel but **not** a safe verbatim dedup: besides the refusal code (`unsupported_corporate_l11c_date` vs `..._l3_date`) they differ in empty-string policy (L11-C blanks `''`; active L3-B refuses it, offline A blanks it), `+07:00` grammar gating (L11-C always; L3 only with `domestic_jakarta_midnight` and not offline), and the L11-C-only year0001 blank sentinel; the L3 live-row schema spec forbids globally widening that helper, so the gates stay separate |
| `_cancel` | `coretax_attachments.py:268`, `coretax_financial_post.py:73`, `spt_desktop/output.py:27` | 2 lines, 3 modules |
| `_identity` | `spt_desktop/output.py:45`, `output_windows.py:92`, `profile_lifecycle.py:30` | `(st_dev, st_ino)`, 3 modules |
| `_release_document` | `coretax_browser.py:2840`, `coretax_mpn_browser.py:104` | 3 lines, 2 observer classes |
| `poll` / `close` | `spt_gui.py` vs `scripts/ui_delivery_performance.py:214, 228` | measurement harness copied from product |

The `app.py` case is the highest-value fix: two modal dialogs
(`selection_dialog`, `overwrite_dialog`) each re-implement a canvas-scroll /
reflow-debounce / focus-reveal / wheel binding scaffold. Four of the five
callbacks are identical; `reflow()` is only partially shared. The selection
dialog also wraps its own label tuple and regrids `shortcut_controls` between
one and two columns as the viewport narrows, so extraction must preserve that
selection-only behaviour. The comments were copied verbatim too ("Windows can
deliver obsolete/duplicate Configure messages"), which is exactly the failure
mode this duplication produces — a scroll fix in one dialog does not reach the
other.

### 2.2 Parallel same-name implementations — the deeper pattern

43 top-level names are defined in more than one module. Filtering entry points
(`main` ×25) and trivial adapters, four groups are real parallel
implementations:

**Template writers (3 modules, 4 shared names)**

| Name | `coretax_badan_template.py` | `coretax_masa_templates.py` | `coretax_pph21.py` |
| --- | --- | --- | --- |
| `template_workbook` | 46 fns in module | 20 fns | 14 fns |
| `_compact_layout` | `(sheet, form, deleted, der_row, averages)` | `(sheet, deleted)` | `(sheet, form, deleted)` |
| `_induk` | `:392` | — | `:110` |
| `_write_amount` | `(..., *, subtract, number_default)` | `_write_ppn_amount` / `_write_unifikasi_amount` | `(sheet, row, column, value)` |

Three different `_compact_layout` signatures and three amount writers over the
same openpyxl resource model. `coretax_template_cells.py` already exists as the
shared cell layer but does not own layout compaction.

**Observers (2 modules)**: `_gate(name)` is byte-identical logic with a
different diagnostic event (`masa.observer_gate` / `pph21.observer_gate`).

**Projections (2 modules)**: `_forms(...)` validates form-name catalogues with
three different signatures; `_evidence` is a *different function with the same
name* in `coretax_masa_bindings.py:140` (scalar typing) and
`coretax_masa_projection.py:73` (evidence re-wrapping) — a genuine naming
collision, not duplication.

**Accounting UI**: `AccountingUI` is a **class** in `coretax_mpn_ui.py:188`
(1,465 lines) and a **function** in `coretax_mpn_browser.py:656` that imports
the class as `owned_ui`. Two public objects, one name, one module boundary.
Callers reading `coretax_mpn_browser.AccountingUI` get a factory, not the class.

### 2.3 Duplication that is *not* present

An 8-line shingle comparison across all production files found only four file
pairs above three shared shingles: `diagnostics.py`↔`runtime.py` (18, Jaccard
0.013), `diagnostic_store.py`↔`profile_lifecycle.py` (8, 0.017),
`kkp_ews.py`↔`output.py` (6, 0.003), `coretax_badan_template.py`↔
`coretax_corporate_projection.py` (3, 0.0). The first pair is the intentional
`WORKER_FILES` / `_RUNTIME_RESOURCE_NAMES` mirror required by `AGENTS.md`;
verified in sync (`WORKER_FILES` ⊂ `_RUNTIME_RESOURCE_NAMES`; the four extras
are `build-info.json`, `locks/runtime.txt`, `runtime-ready.txt`, `tools/uv.exe`).

So: **do not start a dedup sweep across files.** The duplication is local and
concentrated.

### 2.4 Repeated domain literals

Long literals are mostly parser/refusal boilerplate, but five domain strings
recur widely and are candidates for shared constants: `TaxpayerAggregateIdentifier`
(×17), `Tahun Pajak`/`Bagian Tahun Pajak` (×14), `F. PPh KURANG/LEBIH BAYAR`
(×12), `Table capture elapsed budget exceeded` (×12), `B. LAPORAN POSISI
KEUANGAN` (×11). This is a low-risk consistency improvement, not a defect.

### 2.5 Test-suite duplication

487 test files / 112,202 lines against 57,892 production lines (1.94:1). 25
`support_*.py` owners and 17 `*_fixture.py` helpers already centralise a lot,
but the corporate native cluster still repeats request/envelope/catalog
builders: `test_corporate_l3_native.py`, `test_corporate_l4_completeness.py`,
`test_corporate_l9_details_consumer.py`, `test_corporate_l11a_native.py` and
`test_corporate_induk_completeness.py` share 13–20 eight-line shingles each
with `request()` / `envelope()` / `catalog()` re-declared per file. The
observer fixtures (`l1d_`, `l3_`, `l4_`, `l7_`, `l8_`, `l11a_`,
`masa_`, `pph21_`, `unifikasi_observer_fixture.py`) each re-declare a
`Fixture` class whose members are then cross-imported, i.e. the fixtures depend
on the test modules they were meant to isolate.

## 3. Structure audit

### 3.1 Layering is correct but only by convention

The `AGENTS.md` desktop boundary ("keep the GUI stdlib/Tk-only; isolate
Playwright/openpyxl in the owned worker") **holds today**: `app.py`,
`ui_views.py`, `kkp_window.py` and `spt_gui.py` reference neither Playwright nor
openpyxl, and `spt_desktop/worker.py` is the only top-level importer of
`spt_desktop/output.py` (which pulls `coretax`, `coretax_exporter`,
`coretax_json_capture`). `job_pruning.py` reaches `coretax` only inside a
function at line 363.

But the boundary is enforced by nothing. There is no import-linter config, no
`__all__` anywhere in the tree (0 files), and no layered-import test — the
existing `test_corporate_dom_structure.py` and
`test_issue187_cli_publication_boundary.py` do not cover it. A single top-level
`from .output import ...` in a GUI module silently drags Playwright into the
Tk process, and only the frozen-build self-test would notice.

### 3.2 Import graph: 15 two-cycles, 315 deferred imports

315 of 1,024 production imports (31%) are inside functions — the mechanism that
makes the layering above work, and also the smell that hides it.

Cycles (15): `coretax_browser` ↔ {`coretax_attachments`, `coretax_json_capture`,
`coretax_pph21_observer`, `coretax_corporate`, `coretax_l3b_pilot`,
`coretax_masa_observer`}; `coretax_masa_observer` ↔ {`coretax_corporate`,
`coretax_pph21_observer`}; `coretax_exporter` ↔ {`coretax_mpn_export`,
`coretax_inventory`}; `coretax_mpn` ↔ `coretax_mpn_period_probe`;
`coretax_mpn_browser` ↔ `coretax_mpn_ui`; `coretax_corporate_projection` ↔
`coretax_json`; `coretax_corporate_l10d` ↔ `coretax_json`;
`coretax_mpn_export` ↔ `coretax_resume_layout`.

`coretax_browser` participates in six of them. Heaviest deferred-import files:
`coretax_corporate.py` (84 deferred vs 6 top-level), `coretax_json_capture.py`
(41 vs 14), `coretax_browser.py` (37 vs 22), `coretax_mpn_browser.py` (14 vs 11).

Highest fan-out: `coretax_browser` 17, `coretax.py` 15,
`coretax_json_capture` 13, `coretax_exporter` 10. Highest fan-in:
`coretax_json` 19, `coretax_browser` 16, `coretax_build_pins` 11,
`coretax_exporter` 9.

`coretax_browser` is simultaneously the second most depended-on module and the
largest cycle hub. It is doing three jobs: portal navigation, table capture and
diagnostics/timing budgets (`_remaining_ms`, `_bounded_rpc`,
`_renderer_ceiling_ms`, `_record_preparation_overrun`, `_overlay_wait_budget`…).
Splitting out a capture/budget module would remove most of the six cycles.

### 3.3 Embedded JavaScript

~26 `*_JS` constants live as Python string literals with
`.replace('TOKEN', OTHER_JS)` composition: 26 in `coretax_browser.py`, 4 in
`coretax_corporate.py`, 1 each in `coretax_corporate_l10d.py`,
`coretax_inventory.py`, `coretax_mpn_ui.py`. `coretax_browser.py` reassigns
`TABLE_CURSOR_ADVANCE_JS` and `TABLE_VERIFIED_JS` (lines 422/463 then 519/521)
to substitute `TABLE_OVERLAY_TIMEOUT_MS` — a second definition of the same
name, which is why the module reads as if the constant exists twice. The JS is
untestable by pytest except through browser fixtures, and two *different*
`TABLE_JS` implementations exist (`coretax_browser.py` grid-matrix flattening vs
`coretax_mpn_ui.py` clone-and-strip). That divergence is currently intentional
(different grids) but is undocumented as such.

### 3.4 Quality gates vs. the code as it is

`ruff check .` passes with the committed `ruff.toml`, which selects only
F821/F822/F823, E9, W6, F401, B006/B012/B016/B018/B020 — no complexity, no
argument-count, no line-length rule. Widening the selection is cheap and
immediately exposes the size problem:

| Rule set | Findings |
| --- | --- |
| `C901` (complexity > 10) | **435** |
| `E501` (line too long) | 17,986 |
| `ARG001` (unused argument) | 646 |
| `ARG002` (unused method argument) | 252 |
| `ARG005` (unused lambda arg) | 801 |
| `F841` (unused variable) | 1 (in a test) |
| `UP017/031/034/035` | 27 |

`mypy` strict covers exactly three files (`build_info.py`, `event_messages.py`,
`ui_state.py`) — under 1% of the codebase. Nothing checks unit size, so the
2,500-line class grew unopposed.

### 3.5 Unused code

Name-based scan: **0** unused top-level functions or classes in production code.
Caveat: this cannot see unused private methods, unused parameters (see `ARG001`
above at 646) or dynamically referenced symbols. No `TODO`/`FIXME`/`XXX`/`HACK`
markers and no bare `except:` remain; `except Exception` appears 148 times in 30
production files, concentrated in the diagnosed-intentional paths
(`diagnostics.py` documents its policy in the module docstring).

## 4. Documentation footprint

288 markdown files / 3.1 MB: 84 `docs/superpowers/specs` (7,941 lines), 77
plans (5,753), 44 reports (4,510), 22 audits (4,068), 15 contracts (3,468).
There is no retirement path — every plan and report is cumulative. `AGENTS.md`
already warns to "keep detailed profiles, measurements and issue history out of
this file", but nothing applies that rule to `docs/`.

## 5. Recommendations, ranked by payoff

No change is proposed as mandatory; each is independent.

1. **Extract the Tk dialog scroll scaffold** (`spt_desktop/app.py`). One shared
   helper can own the four identical callbacks and the shared canvas/body sizing
   in `reflow()`. `selection_dialog` must keep its selection-specific `reflow()`
   work: wrapping its label tuple and regridding `shortcut_controls` between
   one and two columns as the viewport narrows. This removes the only
   verbatim-with-comments duplication in the GUI and makes the Windows
   Configure-message fix apply to both modals. Note: `AGENTS.md` requires
   behaviour tests and GitHub-runner evidence, so this is a small PR with
   UI-delivery coverage, not a drive-by edit.
2. **Split `coretax_corporate_projection.py` by form.** 8,687 lines / 150
   functions with 21 `project_*` and 16 `*_projection_complete` gates is one
   module per form hidden inside one file. The apparent date-helper duplication
   (`_l11c_date` :924 and `_l3_date` :7253) is not a safe merge: the two carry
   different reviewed empty-string, offset-grammar and year0001-sentinel gates
   (see §2.1), and the L3 live-row schema spec forbids globally widening that
   helper. Any package split should move form modules verbatim and leave the
   date/number gate helpers form-owned unless a separate hosted-regression
   change proves a shared core. Keep the current module name as a re-export shim
   (the repo already does this for `coretax_l9_pagination.py`,
   `spt_desktop/ui_copy.py`, `ui_text_xml.py`).
3. **Enforce the desktop layering** with an import-linter/manifest test asserting
   `spt_desktop.app`, `ui_views`, `kkp_window`, `controller` never import
   `playwright`, `openpyxl`, `coretax_browser` or `spt_desktop.output`
   transitively. It currently holds; nothing keeps it holding.
4. **Turn on `C901` with a per-file ignore list** capturing today's 435 as
   legacy, so new functions cannot exceed complexity 10. Do the same for unit
   length (`ruff` has no rule; `pylint too-many-lines` or a tiny AST test in the
   style of `scripts/quality_inventory.py` works).
5. **Consolidate the template trio** onto `coretax_template_cells.py`: one
   `_compact_layout(sheet, deleted, *, form=None, extras=None)` and one
   `_write_amount`. Highest structural gain after the projection split; touches
   export output, so it needs workbook-equivalence tests.
6. **Rename the `AccountingUI` collision** in `coretax_mpn_browser.py` (factory)
   vs `coretax_mpn_ui.py` (class), and move the shared `_gate` into the observer
   package's common module.
7. **Promote the five repeated domain literals** to named constants owned by the
   relevant contract module.
8. **Reduce the corporate native test cluster** to the shared builders
   (`request`/`envelope`/`catalog`) in one `support_corporate_native.py`, and
   invert the observer fixtures so tests import fixtures rather than fixtures
   importing test modules.
9. **Give `docs/` a retention rule** — e.g. completed plans/reports older than
   two milestones collapse into one decision record per area.

## 6. Method and limits

Scope line counts are newline-delimited lines from tracked files at `cc203d5`:

```bash
rev=cc203d5
for pat in '^[^/]+\.py$' '^spt_desktop/[^/]+\.py$' '^scripts/[^/]+\.py$' '^tests/.+\.py$'; do
  git ls-tree -r --name-only "$rev" \
    | grep -E "$pat" \
    | while IFS= read -r f; do git show "$rev:$f"; done \
    | wc -l
done
```

This yields 40,014 + 17,878 + 5,122 + 112,202 = 175,216 lines.

Scans used: `ast` walks for unit sizes, imports, duplicate normalised bodies and
duplicate top-level names; 8-line shingle Jaccard for cross-file block overlap;
regex for literals and hygiene markers; `ruff 0.17.8` for complexity and lint
deltas. Not measured: runtime cost, dead parameters, unused private methods,
per-module coverage, coupling metrics beyond fan-in/fan-out. Tests were not
executed — per `AGENTS.md` that evidence belongs to a GitHub runner, not this
audit.
