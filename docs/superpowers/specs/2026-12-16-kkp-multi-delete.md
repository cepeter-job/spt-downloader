<a id="pemilihan-jamak-penghapusan-kkp"></a>
# KKP multi-delete selection

Status: retrospective design note for PR #460; not yet merged. The operator
request expands selection from one draft to several drafts or all eligible
drafts. The AGENTS.md change is intentional to reflect that scope; it does
not expand to other Coretax action types.

<a id="kontrak-keselamatan"></a>
## Safety contract

- The list remains bound to one Audit case, the same taxpayer, allowed
  draft statuses, valid identity, and unique combinations.
- The Pilih Semua KKP checklist selects eligible preview rows, not every
  KKP in Coretax. No deletion happens at selection time.
- The confirmation defaulting to Tidak shows the selection count. The
  answer contains valid unique indices and the preview digest; the worker
  binds them to the original identity. There are no wildcards or implicit
  confirmation.
- Stable order; before each deletion, re-verify the case and complete
  inventory. Send one request and reconcile exactly one expected reduction.
  There is no automatic retry for an uncertain deletion result.
- On inventory change, rejection, uncertainty or Stop, do not continue to
  the next row. Keep the verified deletion count; the next uncertain row
  must be checked by the operator.
- COMPLETE only if all selections are verified. Logs are aggregate only,
  without IDs, KKP contents, or taxpayer data.

<a id="bukti-dan-batas-penerimaan"></a>
## Evidence and acceptance limits

Live single deletion passed on build 4d7998a. Live preview on build
fbaa1b0 found 61 of 61 eligible rows; it deleted no rows. Synthetic tests
cover all-selection, subset, stale digest, duplicate indices, rejection and
inventory change after the first deletion, plus progress/terminal reporting.
Live multi-deletion on build fbc3b9a passed for batch 3/3 and 43/43, each
with terminal COMPLETE, exit 0, and all delete APIs HTTP 200. Timing details
are recorded in docs/diagnostik.md.

