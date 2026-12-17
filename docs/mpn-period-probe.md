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
experiment. Check the summary separately; NOT_PROVEN is not success.

The catalog may include many ranges and malformed legacy codes; derive
candidate codes from the original PERIOD inventory, not a fixed list of
months. The candidate OR-equality serializer is known for the SPT submitted
grid, not proven for Accounting. A fresh live comparison and additional
taxpayer acceptance are required before enabling any production year filter.
If the multi-value query is unsupported, investigate single-code equality
partitions separately; do not substitute an unverified operator or silently
drop records.

Rounded terminal tests now cover 10/25/50 and first-page short/empty cases.
Only an owned empty aligned probe closes a rounded candidate. The prior
10-row acceptance remains the baseline; 25/50 and first-page shapes need
live verification.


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
