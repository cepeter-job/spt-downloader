# SPT detail page-size policy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Set production SPT detail DOM capture to 50 rows per page and make L3-B JSON/native preference for 100 rows explicit without changing fallback/custody rules.

**Architecture:** One production DOM policy constant feeds the existing `capture_table(max_page_size=...)` cap; the low-level helper remains generic. L3-B JSON keeps its existing seed/probe/tail architecture, with the preferred and fallback probe sizes named explicitly. Inventory, MPN, My Cases, KKP/EWS, and non-L3-B JSON grids remain unchanged.

**Tech Stack:** Python, Playwright browser fixtures, pytest on GitHub Actions, Markdown contracts.

**Spec:** `docs/superpowers/specs/2026-12-30-spt-detail-page-size-design.md`

## Global Constraints

- Use English for code comments, docs, issues, and PR text.
- Do not include taxpayer rows, NPWP, record IDs, captures, credentials, private paths, or benchmark run directories in commits or PR text.
- Preserve Stop/cancellation priority, source-total reconciliation, duplicate/order checks, PARTIAL behavior, byte custody, and DOM fallback.
- Do not change inventory list restoration or saved `list_page_size` compatibility.
- Do not run pytest as local evidence; GitHub Actions exact-head CI is the automated test authority. Local checks are limited to source/diff sanity and do not prove tests pass.
- Do not merge until the operator explicitly says to merge.

## Review Focus

- A detail grid with only 10/25 options must use the largest offered size at or below 50.
- A detail grid currently showing 100 or 500 must be downsized through the inspected dropdown, not by a synthesized request.
- A detail grid with no option at or below 50 while currently above 50 must fail closed rather than retain the larger page.
- L3-B JSON probe 100 failure must retain the existing 100 -> 50 -> 10 fallback and rejected-probe evidence.
- Explicit low-level `capture_table(..., max_page_size=250/500)` tests must keep testing helper behavior.
- Old inventory checkpoints with saved page sizes must restore their own size; this policy applies to new detail table capture, not list restoration.

---

### Task 1: Production DOM detail cap is 50

**Files:**

- Modify: `coretax_browser.py` near `TABLE_CAPTURE_BUDGET_SECONDS` and `_capture_dom_detail()`
- Test: `tests/test_corporate_dom_page_size.py`
- Test: `tests/test_browser.py` only if its existing 50-option assertion needs a policy reference

**Interfaces:**

- Produces: `coretax_browser.DETAIL_TABLE_PAGE_SIZE = 50`
- Consumes: existing `capture_table(..., max_page_size=...)` and `maximize_page_size(..., max_page_size=...)`.

- [ ] **Step 1: Update production-detail expectations in `tests/test_corporate_dom_page_size.py`.**

Change tests that call `capture(page)` / `driver.capture_detail()` so they expect the production cap 50:

- The 4,654-row L3-B production path selects 50, makes 94 page events, and records `sizeChanges == [50]`.
- The same test's explicit `capture_table(..., max_page_size=500)` second half remains unchanged.
- The progress fixture with total 1,201 expects 25 pages and progress values `[1, ..., 25]`.
- The bounded-option production cases use options around 10/25/50 and assert the largest option ≤50.
- Generic/non-L3-B production tests expect cap 50 rather than 100.
- The one-page partial test expects 50 retained rows after one page.
- The Stop test expects `sizeChanges == [50]`.

Do not change tests that call `capture_table(..., max_page_size=500/250/100)` directly.

- [ ] **Step 2: Add a focused policy regression if no updated test already names the constant.**

Assert `driver.DETAIL_TABLE_PAGE_SIZE == 50` in `tests/test_corporate_dom_page_size.py`.

- [ ] **Step 3: Implement the constant and production call.**

In `coretax_browser.py`, add:

```python
DETAIL_TABLE_PAGE_SIZE = 50
```

In `_capture_dom_detail()`, initialize `max_page_size = DETAIL_TABLE_PAGE_SIZE` for every table and delete the L3-B branch that assigns 500. Keep `is_l3b` for the progress callback and structure handling.

- [ ] **Step 4: Run local diff sanity only.**

Run:

```powershell
git diff --check
```

Expected: no whitespace errors. Do not represent this as pytest evidence.

- [ ] **Step 5: Commit the DOM policy and tests.**

```powershell
git add coretax_browser.py tests/test_corporate_dom_page_size.py tests/test_browser.py
git commit -m "fix: cap SPT detail DOM pages at 50 rows"
```

---

### Task 2: Name L3-B JSON preferred page size

**Files:**

- Modify: `coretax_l3b_native.py`
- Test: `tests/test_corporate_l3b_api_first.py`

**Interfaces:**

- Consumes: existing `_NATIVE_PROBE_SIZES` tuple and `native_l3b_probe_query()`.
- Produces: `_NATIVE_PREFERRED_PAGE_SIZE = 100` and `_NATIVE_FALLBACK_PROBE_SIZES = (50,)` while preserving `_NATIVE_PROBE_SIZES == (100, 50)`.

- [ ] **Step 1: Confirm existing tests pin the behavior.**

`test_native_probe_adoption_fallback_and_replay` already covers:

- successful 100 adoption;
- rejected 100 then successful 50;
- rejected 100 and 50 then 10-row fallback.

Add only a small constant assertion if the existing parametrized test does not make the preferred value obvious.

- [ ] **Step 2: Make the policy explicit in `coretax_l3b_native.py`.**

Replace the bare tuple definition with named preferred/fallback constants and derive `_NATIVE_PROBE_SIZES` from them. Do not alter validation ranges, probe order, request keys, or fallback logic.

- [ ] **Step 3: Run local diff sanity.**

Run:

```powershell
git diff --check
```

Expected: no whitespace errors.

- [ ] **Step 4: Commit the JSON policy clarification.**

```powershell
git add coretax_l3b_native.py tests/test_corporate_l3b_api_first.py
git commit -m "refactor: make L3-B JSON 100-row preference explicit"
```

---

### Task 3: Update contracts, push, and open PR

**Files:**

- Modify: `docs/contracts/inventory.md`
- Modify: `docs/contracts/diagnostics.md`
- Modify: `docs/contracts/native-corporate.md`
- Add: `docs/superpowers/specs/2026-12-30-spt-detail-page-size-design.md`
- Add: `docs/superpowers/plans/2026-12-30-spt-detail-page-size.md`

- [ ] **Step 1: Update current contract statements.**

- `inventory.md`: replace the current L3-B DOM allowance of up to 500 with the production detail cap of 50; preserve historical dated notes as history.
- `diagnostics.md`: add a current 2026-12-30 policy note that production detail DOM capture uses 50, while explicit helper caps and historical experiments remain documented.
- `native-corporate.md`: state the L3-B seed remains 10 and the reviewed direct probe preference is 100, followed by 50 and the 10-row fallback.

- [ ] **Step 2: Commit docs.**

```powershell
git add docs/contracts/inventory.md docs/contracts/diagnostics.md docs/contracts/native-corporate.md docs/superpowers/specs/2026-12-30-spt-detail-page-size-design.md docs/superpowers/plans/2026-12-30-spt-detail-page-size.md
git commit -m "docs: record SPT detail page-size policy"
```

- [ ] **Step 3: Push and open PR against `main`.**

Use issue `#672` in the PR body. Include aggregate benchmark rationale, files changed, test/CI status, live-acceptance pending status, residual risks, and the follow-up benchmark scope.

- [ ] **Step 4: Watch exact-head GitHub Actions.**

Do not merge on local checks. If CI fails, fix on the same branch and push; bind the final report to the passing exact head/run/attempt.

- [ ] **Step 5: Hand off for authorized live acceptance.**

After CI is green, provide the exact PR head and ask the operator whether to run live acceptance. Do not merge until the operator says `merge`.
