# SPT detail pagination page-size policy design

Date: 2026-12-30
Issue: #672

## Intent

Set the reviewed page-size policy for SPT detail-grid capture:

- DOM detail capture prefers 50 rows per page.
- JSON/native L3-B acquisition prefers a direct API page size of 100.
- Use a direct API page-size request only where the existing packet custody and validation path can prove the result. Otherwise retain the current observed-seed or DOM method.

The policy comes from two authorized aggregate-only L3-B benchmark passes on one 4,654-row return. It is not a claim that every portal grid supports the same sizes.

## Scope

In scope:

- `_capture_dom_detail()` production table capture in `coretax_browser.py`.
- The L3-B native JSON probe policy in `coretax_l3b_native.py` and its existing acquisition flow.
- Synthetic tests and owning contracts.

Out of scope for this change:

- SPT inventory list page size and direct-tail baseline page size.
- Inventory/list restoration, which must preserve each checkpoint's saved page size.
- MPN, My Cases, KKP/EWS, Faktur, Audit Program, and other portal scrapers.
- Non-L3-B SPT JSON grids: L4, L9, L10-A, L11-A, Masa, PPh21, PPN, and Unifikasi.

Those out-of-scope JSON and portal paths require separate capability evidence and small reviewed changes.

## Approaches considered

### 1. Change every scraper and every JSON grid to 100/50 in one PR

Rejected. Current contracts for several JSON grids explicitly require the observed natural seed size and forbid synthesized queries. MPN allows only 10/25/50, My Cases is fixed at 10, and inventory direct tails require the exact baseline page size. A broad change would mix unsupported request shapes, checkpoint compatibility, and unrelated portal contracts.

### 2. Change only L3-B

Rejected by the selected scope. The DOM policy should apply to all SPT detail tables because production already routes every detail table through one `_capture_dom_detail()` loop and one `capture_table()` helper.

### 3. Staged evidence-backed policy

Selected. Apply the known DOM-50 policy to all SPT detail tables and make the already-reviewed L3-B JSON-100 preference explicit. Preserve all fallback and custody behavior. Benchmark other JSON grids and portal scrapers before changing their contracts.

## Design

### DOM policy

Add a production policy constant in `coretax_browser.py`:

```python
DETAIL_TABLE_PAGE_SIZE = 50
```

`_capture_dom_detail()` passes this value as `max_page_size` for every visible detail table. Remove the special L3-B assignment of 500. The L3-B structure check and progress callback remain unchanged.

`maximize_page_size()` retains its existing semantics: choose the largest visible numeric option whose value is at most the caller's cap. If the portal offers only 10 or 25, the collector uses that supported option. It never synthesizes a dropdown choice. If no option at or below the cap exists and the current selection remains above it, detail capture fails closed rather than retaining an unproved larger page.

The low-level `capture_table(max_page_size=...)` helper keeps its existing default of 100 and accepts explicit caps. Production detail capture passes `DETAIL_TABLE_PAGE_SIZE` explicitly. Existing tests for 100/250/500 remain valid because they test helper behavior, not the production detail policy.

### JSON L3-B policy

Keep the existing seed/reset and probe architecture:

1. Verify the natural/reset seed at `Rows=10`, `First=0`.
2. Probe the preferred direct size 100.
3. If 100 is rejected by transport, envelope, total, cardinality, prefix, ordering, identity, projection, or custody checks, probe 50.
4. If no larger probe is adopted, use the current 10-row plan and ETA guard.

Make the constants explicit:

```python
_NATIVE_PREFERRED_PAGE_SIZE = 100
_NATIVE_FALLBACK_PROBE_SIZES = (50,)
_NATIVE_PROBE_SIZES = (_NATIVE_PREFERRED_PAGE_SIZE, *_NATIVE_FALLBACK_PROBE_SIZES)
```

This is primarily a policy clarification because the current probe tuple already starts with 100. It does not remove rejected-probe receipts or change fallback behavior.

### Safety and compatibility

- No taxpayer values, captures, credentials, or private paths enter commits or public issue text.
- Stop, cancellation, deadline, PARTIAL, source-total reconciliation, duplicate/order checks, and whole-record DOM fallback remain authoritative.
- Inventory restoration still verifies the saved `list_page_size`; this change does not rewrite checkpoints.
- Other JSON grids continue to replay their observed seed size until a separate reviewed probe/adoption design exists.
- GitHub Actions remains the automated pytest/browser evidence. Authorized live acceptance is separate and required before claiming live success.

## Verification

- Update synthetic DOM page-size tests to distinguish:
  - production `capture_detail()` now selects at most 50;
  - direct `capture_table(..., max_page_size=500)` helper tests still exercise large-cap cursor behavior.
- Keep L3-B JSON tests for 100 adoption and 100 -> 50 -> 10 fallback.
- Run the relevant CI shards on the exact PR head.
- After CI, perform authorized live acceptance on the reviewed build and bind evidence to the exact head/run.

## Follow-up

Use temporary code outside the Git worktree for aggregate-only capability benchmarks of non-L3-B SPT JSON grids and other portal scrapers. Each supported page-size change gets its own issue/PR with contract updates, synthetic tests, CI, and live acceptance.
