# Scraping audit follow-up (2026-12-29)

Disposition of the Confirmed findings from the external scraping-function audit
(`audit-spt-downloader-scraping-function`). Each item states what shipped and
what deliberately did not; nothing here changes publication or PARTIAL gates.

## Implemented

- **API-1 page-size probe**: after the seed page verifies, L3-B probes one
  larger size (100, then 50) and adopts it only when the probe keeps the seed
  rows, the paged total, and exact original-packet byte equality. Probing only
  starts at `total >= 100` so multi-page tests do not collapse.
- **API-2 transport retry**: `send_with_retry` repeats only read requests
  marked `retry=True` on transient outcomes (timeout, transport, 408/425/429,
  5xx) with exponential backoff plus jitter; `Retry-After` is honored up to
  30 s (larger values fall back to backoff). Mutating POSTs are never retried.
- **API-3 token headroom**: `tokenHeadroomMs` defaults to 60000; an expiring
  token raises `observer.expiring` and the CLI exits 3.
- **API-4 DGT checksum calibration**: `dgt_code`/`_dgt_code_matches` live in
  `coretax_portal_request.py` (vectors match `spt_desktop/kkp_api.py`).
  Calibration runs only when the observed request actually carried
  `x-dgt-code`; without the header the state stays `unobserved` so synthetic
  page traffic cannot force a verdict. A mismatch refuses direct mode with
  `dgt_code_mismatch`.
- **API-5 pacing (partial)**: direct tail and L3-B tail loops sleep 50-250 ms
  of jitter between page reads (`_DIRECT_PAGE_JITTER_MS`,
  `_L3B_PAGE_JITTER_MS`). See "Deliberately not implemented" for AIMD.
- **API-6 transport limits**: `DEFAULT_TRANSPORT_LIMITS` (4 MiB body,
  8 s headers, 8 s idle-body, 30 s total) replaces ad-hoc payload fields in
  `_fetch_direct_page`.
- **API-7 bounded retry on tail pages (partial)**: fail-closed semantics stay
  (one failed page abandons the whole tail), but each offset read now goes
  through `send_with_retry(retry=True)` so transient failures get bounded
  retries before the tail is abandoned.
- **SEC-2 shared rate limiter**: `configure_max_rps`/`rate_limit_acquire`
  implement one shared token bucket (0.1-120 rps; 0 disables). Every retry
  attempt acquires a token. The CLI exposes `--max-rps` with default 0
  (disabled) so behavior does not change without an explicit, measured choice.
- **SCR-1 measured ETA**: the L3-B tail loop measures throughput from the
  first five pages and abandons the native path early with the
  `eta_exceeded` gate when the projected finish cannot fit the remaining
  capture budget. `l3b_native_gate` in `spt_desktop/diagnostics.py` admits
  the new fixed value.
- **SCR-2 portal path summary**: the CLI summary prints a
  `Portal path summary` line with per-source page counts and fallback reasons,
  making a silent portal-side move to the DOM path visible.

## Deliberately not implemented (recorded, not silently dropped)

- **API-5 AIMD concurrency**: no additive-increase/multiplicative-decrease
  concurrency control. Direct reads stay sequential; adding concurrency would
  change request ordering evidence without live measurement.
- **API-7 partial tail reuse**: a verified partial tail is not reused across
  runs (no prefix continuation, no first-run baseline). The paginator
  synchronization and response-sequence contracts make safe reuse a larger
  change; fail-closed abandonment stays.
- **SCR-1 per-grid persistence**: the ETA measurement is per acquisition, not
  persisted per grid across runs.
- **SCR-3 listener polling**: unchanged. With synchronous Playwright, page
  event listeners only run while the main thread yields, so the
  `page.wait_for_timeout(100)` polling loop is structurally required, not a
  defect.

## Roadmap (not actionable locally)

- **REL-1**: needs a real recorded live fixture to harden against portal
  redeploy drift; capture requires an authorized live session.
- **CODE-1..3**: larger refactors (module splits/interface reshaping) deferred
  to keep this change small and reviewable.
- **SEC-1**: certificate-pinning style verification requires signed
  certificate material and infrastructure outside this repository.
- **API-8**: obsolete; the described code path no longer exists.
