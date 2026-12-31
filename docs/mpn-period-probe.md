# MPN tax-period / page-size investigation

Run locally with a fresh owned browser:

    python coretax.py --mpn-only --mpn-direct-api --mpn-period-probe

Enter the authorized NPWP and tax year and authenticate manually. Use a
different authorized taxpayer for the next acceptance. The ordinary
all-years MPN capture must first be COMPLETE. The experimental flag then
compares read-only 50-row all-years and candidate PeriodCode OR-equality
queries with the held baseline. Scope is the existing header PeriodCode
year, never TransactionDate or PostingDate.

The report is private at mpn-period-probe/summary.json in the new run folder;
the original response bytes and receipts are separate from publication
evidence. MATCH means original IDs and typed parent contents match for this
baseline only. The experiment does not change the MPN workbook or production
scope. The CLI exit code still describes the original capture, not the
experiment. Check the summary separately; NOT_PROVEN is not success. If
the experimental directory cannot be created or its summary cannot be
written, the probe reports NOT_PROVEN in the console without overwriting a
previous receipt or changing the original capture status.

The catalog may include many ranges and malformed legacy codes; derive
candidate codes from the original PERIOD inventory, not a fixed list of
months. The candidate OR-equality serializer is known for the SPT submitted
grid, not proven for Accounting. A fresh live comparison and additional
taxpayer acceptance are required before enabling any production year filter.
If the multi-value query is unsupported, investigate single-code equality
partitions separately; do not substitute an unverified operator or silently
drop records.

Rounded terminal tests now cover list 10/25/50/100 and first-page short/empty cases.
Only an owned empty aligned probe closes a rounded candidate. Detail grids stay at
10/25/50. The prior 10-row acceptance remains the baseline; 25/50/100 and
first-page shapes need independent live verification.


## Warm-session pagination reset

A real warm Search retained First=10, Rows=10, TotalRecords=20 and Data=[].
The cause inside the portal's retained state is not established. The experiment
uses the same reviewed Document/provider ownership and a single Search action
as a diagnostic anchor; its offset and optional default date are never copied
into the first experimental query. The verified baseline query seeds First=0,
Rows=50. The original preparation response is retained privately under
preparation-cardinality, and no preparation rows enter production or experimental
inventory. Each safely decoded same-taxpayer experimental page has an explicit
receipt state; a rejected page cannot become evidence. Source pin, taxpayer,
language, scope, catalog and final-drain checks remain required.


Production warm-session recovery also treats a nonzero aligned preparation
offset as diagnostic-only. After clearing the reviewed date filter, require
a unique, enabled, owned first-page paginator action when Search still uses
a nonzero offset. Verify its original response and perform a fresh Search
with First=0 and the same unfiltered query. Only this Search can seed
production inventory. The first stale response is saved privately in
stale-preparation; reset replies are not inventory evidence. If the control
is unavailable or reset fails, remain PARTIAL. Do not manipulate persisted
browser state. Live acceptance of the control is still required.


## Direct API page size and operator follow-up

Direct API now requests 100 rows for fresh production startup through one owned
reviewed first-page list POST at offset zero after verifying the current source
pair, only when no other list requests exist on the retained document; its
original request/response and `direct-bootstrap-post-v1` origin are retained for
held replay. Rollback SPT_MPN_DIRECT_PAGE_SIZE=50 or 10 keeps the owned Search
and paginator picker path; other values refuse. Native scoped-only
bootstrap/inventory and experimental period/coverage probes remain fixed at 50
rows; detail grids stay at 10/25/50. Legacy is not changed. If a required picker
or bootstrap proof cannot be proved, the capture remains PARTIAL rather than
silently falling back.

The prior experiment matched 903/903 parent fingerprints in 20 requests at
50 rows versus 92 at 10. The multi-value OR returned only 5/73, all from the
first candidate. The expanded probe runs the following independently:

- all-years 50 comparison;
- exact single-code equality for all nonempty held year partitions and one
  empty catalog candidate (not an exhaustive scan of unused codes);
- original and reversed OR serialization;
- candidate IN array and endsWith(year) string.

Each operator is compared to the same complete all-years parent baseline,
with separate private receipts. Missing, extra, changed, wrong-code and
out-of-year rows cannot certify a match. Unsupported operators are reported
separately, and safety refusals stop the experiment. Production year
filtering remains disabled. The user is testing one authorized taxpayer
for consistency; results do not establish other taxpayers or all catalog
codes. CLI exit code remains the production capture status.


## Native year-scope acceptance (guarded bridge removed)

The transitional `--mpn-year-scoped` / `guarded-in-v1` production bridge is
removed. Its live operator findings on one authorized taxpayer/year are
retained because they derived the scoped-only guards: IN returned 73/73
parent identities in three requests (50 + 23 + empty terminal proof); single
equality matched all 73; OR variants returned only the first code and
endsWith was refused; production page size 50 matched the prior 10-row
workbook. The reduced scoped-only path then passed live COMPLETE acceptance
on 21 December 2026 (`scoped-only-in-v3`, 114 parents, empty unknown/null
partitions plus a positive complement control).

The ordinary all-years capture remains the explicit rollback and baseline:

    python coretax.py --mpn-only --mpn-direct-api --mpn-all-years

Use the same authorized taxpayer, year and browser profile for consistency
checks; compare MPN workbook cells, qualified identities and evidence custody
against the all-years run. Keep original files private; do not copy raw
records to public result folders or PR comments. The read-only period and
coverage probes below remain available for investigation and do not change
production scope.


## Scoped-only coverage prerequisite

After those native year-scope operator findings, investigate candidate complement operators:

    python coretax.py --mpn-only --mpn-direct-api --mpn-all-years --mpn-coverage-probe

Use the same authorized taxpayer and year. First complete the ordinary
all-years capture. Four independently owned, read-only list experiments
then compare exact original parent identities and typed fingerprints:

| Probe | Expected partition |
| --- | --- |
| not-in-year | Non-null parents not in the selected year candidate codes |
| not-in-known-control | Unknown non-null parents plus parents from deliberately omitted observed codes |
| not-in-known | Non-null parents outside all syntactically valid catalog codes |
| is-null | Parents with null or missing PeriodCode |

The previous held live data derives 7,043 valid catalog codes, 5,946
unclassified codes, 830 non-null complement parents, 12 positive-control
parents, no unknown non-null parents and no null parents. Those numbers
describe only the previous run; all lists and expected counts are derived
from current originals, not hardcoded. The large catalog query is about
78 KB on that baseline; its server support is not yet established.
A positive control prevents a broken always-empty operator from appearing
successful. A null/unknown-positive sample is still required to verify
those cases. Do not fabricate a taxpayer record or change any data.

Each probe has separate private original bytes and receipts under
mpn-coverage-probe, rechecked against held original baseline fingerprints.
summary.json reports aggregate MATCH/MISMATCH/NOT_PROVEN, operator counts,
hash/custody status and remaining contracts. Production capture and workbook
are unchanged; CLI exit code describes the all-years capture. Even MATCH
does not authorize scoped-only. If a filter is unsupported, the probe reports
it rather than broadening the request or accepting a silent fallback.
Stop on identity or other safety failures. The ordinary all-years production
mode remains available as the explicit rollback; the transitional guarded
year-scoped mode has been removed. The coverage probe is independent of the
scoped-only acquisition below. The scoped-only desktop default passed live
operator and detail-bootstrap acceptance on 21 December 2026 (one authorized
taxpayer/year, COMPLETE, v3 proof); this is operator evidence, not CI and not
cross-taxpayer generality.


## Native scoped-only

The Windows **Tools → Unduh MPN** dialog uses scoped-only acquisition for
the entered tax year. The CLI supports an explicit scoped-only run:

    python coretax.py --mpn-only --mpn-direct-api --mpn-scoped-only

The same explicit flags work for a fresh combined SPT+MPN CLI run without
`--mpn-only`; `--mpn-direct-api` is required and combined runs keep the
ordinary all-years default unless `--mpn-scoped-only` is passed.

To explicitly run all-years acquisition, use the CLI with `--mpn-all-years`
and omit `--mpn-scoped-only`.

Use page size 50. The initial owned all-years page is a bootstrap only;
no full all-years inventory is captured. With the current reviewed Accounting
provider pair and a fresh owned document with no list traffic, request that
page with one read-only same-origin POST. The request uses id-ID, descending
PostingDate, and the non-cancelled, nonzero Debit filters. This path requires
no dropdown selection, date clear, or Search click. When eligibility is absent
before dispatch, use the observed Search path. A refused POST stays PARTIAL
without a second startup attempt. From the original PERIOD catalog,
read notIn (all known codes except the selected year and an observed
out-of-year control when available), notIn (all valid known codes), and
isNull. Require matching original positive-control fingerprints and
complete empty unknown/null inventories. The native IN parent inventory
must exactly match the selected-year parents and fingerprints from the
inverse query. Both queries use independently verified pagination.

After direct startup, every selected parent uses the reviewed fixed detail
query from its verified scoped page. When the observed Search first page
contains an in-year parent, its completed
Detail Transaksi is reused and that parent must be first in the scoped
list. If the initial page contains only other years, the current pinned
Accounting provider uses the reviewed list-first detail query on each
parent from the verified scoped page. An unreviewed provider or failed
guard leaves the result PARTIAL. An empty selected year requires both
queries to agree. Existing v1 receipts retain their original replay rules.
A completely empty bootstrap refuses because the control cannot be proved.
No automatic fallback, browser storage manipulation or source rewriting.

Private scoped-only proof contains the original bootstrap and three independent
guard receipts, held during export and replay with the selected list/detail
originals. The original guard pages share a 32 MiB response budget across
acquisition, proof validation, and replay. Stop is checked before retaining
more originals or updating receipts. New captures and workbook acquisition
markers use `scoped-only`. Direct startup uses the v3 private receipt with
its exact query, original bytes and reviewed provider pair. Existing workbook
markers and the v1 and v2 Search receipt formats remain readable. MPN data
rows and their source provenance should match the
all-years baseline; Audit sheet intentionally records the smaller parent
count and scoped acquisition. On the previous dataset the expected IN
inventory is three requests, unknown/null two each, plus the positive
control and one bootstrap page. Live control size and end-to-end speed
must be measured. The packaged 2024 acceptance exercised the direct bootstrap
with the selected year absent from the first page. The live witness contained
no null or malformed periods. Nonempty unknown/null partitions still refuse
scoped publication.
