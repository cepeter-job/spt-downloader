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
