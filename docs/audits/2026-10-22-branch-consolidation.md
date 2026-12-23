<a id="disposisi-seluruh-branch-pada-22-oktober-2026"></a>
# Disposition of all branches on 22 October 2026

[Back to documentation](../README.md)

The review started from `main` at `44969fcd73534153f5b656ec5ee9f5c8f11f42f4`.
The owner asked that all unmerged work be resolved through merge, consolidation,
or closure, after which branches are deleted. This table records the decisions
for 27 branch names other than `main` found locally or on origin. Actual merge,
run, and deletion status is recorded on the consolidation PR; this document does
not turn historical test results into evidence for the combined tree.

<a id="perubahan-yang-dibawa-ke-main"></a>
## Changes brought into main

| Reviewed branch / head | Disposition | Retained content |
| --- | --- | --- |
| `feat/ui-delivery-completion` / `dd3407b` | Consolidation PR #71 | Simpan/Abaikan/Kembali decisions, partial Credential Manager handling, login captions, initial dialog size, and layout scheduling. |
| `fix/coretax-login-dom-badan-feedback` / `9f82db7` | Consolidation PR #74 | Dilaporkan inventory, Badan workbook rules, login-check failure abort, and panel/PDF diagnostics. |
| `fix/external-audit-followup-20261022` / `1494361` | Consolidation PR #75 | Correctness lint and coverage reports, workflow contracts, correct artifact/release download media types, and self-test callback binding. |

All three heads were included as merge parents so history and review evidence
remain traceable. Acceptance-checklist conflicts preserved the code-exchange
failure rule from PR #74 together with the **Cek login** caption from PR #71. The
PR #75 callback changes and PR #71 self-test captions were retained together.
Production runtime and the worker allowlist were not changed by this merge.

<a id="investigasi-yang-ditutup"></a>
## Closed investigations

| Branch / head | Disposition | Reason |
| --- | --- | --- |
| `feat/tk-accessibility-candidate` / `26cbec9` | Keep documentation; close PR #73 without adopting the implementation | Runtime qualification failed/blocked: two real Tk errors, reader/password privacy, High Contrast, opening target, 200%, and DPI transitions had not passed. |
| `feat/tk-display-diagnostic` / `fe73e40` | Close investigation and delete ref | The display workflow and exception diagnostics produced no verified product fix. The results were already recorded in the candidate audit. |

The [candidate audit](2026-10-22-tk-accessibility-candidate.md), historical
operator procedures, specs, and plans are retained as failure evidence and
remaining limits. Links to the experimental implementation use fixed commits;
scripts, native runtime, workflows, and candidate tests do not become production
features through this documentation consolidation. The experimental source is
also stored in a verified local recovery bundle before branch deletion.

<a id="branch-lama-yang-sudah-tergabung"></a>
## Old branches already merged

The following five heads are ancestors of the main baseline.

| Branch | Local head | Evidence |
| --- | --- | --- |
| `codex/badan-form-mapping` | `98de5a8` | Ancestor of main and head of PR #63. |
| `codex/corporate-scrape-pdf` | `58d1c22` | Head of PR #64; already consolidated into main history. |
| `codex/login-check-blocked-request` | `2f6d325` | Head of merged PR #62. |
| `feat/spt-badan-json-first` | `4f010ed` | Head of merged PR #18. |
| `fix/dom-default` | `ba16476` | Head is the main commit for PR #47. |

For the following thirteen branches, the full patch from merge-base to local
head is identical to the squash-commit patch on main according to
`git patch-id --stable`. Individual commits that are not ancestors are not lost
changes.

| Branch | Local head | PR / squash on main |
| --- | --- | --- |
| `diagnostics/induk-panel-timeout` | `ac820a9` | #55 / `df8e758` |
| `feat/default-spt-type-order` | `1403296` | #32 / `b8bd3dd` |
| `feat/inventory-year-filter` | `0375cd4` | #34 / `10b0da6` |
| `feat/unified-satu-login` | `3c2b63c` | #33 / `1fb7e6c` |
| `feat/unifikasi-native-json` | `f338f4d` | #40 / `af3f1bf` |
| `fix/corporate-missing-period-metadata` | `8872bf7` | #42 / `cb5acdf` |
| `fix/inventory-list-binding` | `b76fb05` | #35 / `5202112` |
| `fix/inventory-native-readiness` | `7eb08de` | #44 / `bd08b53` |
| `fix/masa-capture-layout-recovery` | `2cc65a1` | #43 / `7822e79` |
| `fix/pagination-benchmark-json-default` | `bee47c7` | #41 / `2b03463` |
| `fix/period-metadata-conflict` | `b5d10e7` | #49 / `977b068` |
| `fix/pph21-dom-mapping` | `1224cc1` | #36 / `4482063` |
| `fix/ppn-numeric-layout` | `75622bf` | #29 / `b0598db` |

<a id="ref-pemulihan-yang-dapat-dipensiunkan"></a>
## Recovery refs that can be retired

| Branch | Head | Evidence / disposition |
| --- | --- | --- |
| `pr18-flat-pdf-verified-merge-bc3cc40b0059` | `d510043` | Tree identical to second parent `bc3cc40`, which is an ancestor of main. |
| `pr18-ppn-unifikasi-merge-5815f74` | `26f72fa` | Tree identical to second parent `8a7ee83`, which is an ancestor of main. |
| `pr18-template21-merge-f842` | `794f773` | Tree identical to second parent `f842a33`, which is an ancestor of main. |
| `fix/masa-template-capture-contract` | `acf77a1` | PR #20 was deliberately closed and superseded; history is retained for recovery. |

The [PR #20 retirement report](../superpowers/reports/2026-10-21-pr20-retirement.md)
maps 31 old scenarios, three characterization tests extracted through PR #60,
and one negative government-alias coverage limit that remains recorded. The old
implementation is not re-merged. Every ref in the table has a local recovery
copy; bundles are not published because they may carry local history that is not
part of the product distribution.

<a id="verifikasi-dan-batas-yang-tetap-berlaku"></a>
## Verification and limits that remain in force

The combined tree must pass all Windows tests, the portable subset, lint,
dependency audit, workflow checks, source/frozen self-tests, executable
bootstrap, and artifact readback by ID and hash. All product execution stays on
GitHub runners. Branch deletion happens after merge is confirmed; worktrees and
private recovery files are retained.

The consolidation does not claim that live Coretax/Excel acceptance, signing,
reader/password accessibility, actual 200%/mixed DPI, or the sub-100 ms opening
target have passed. The login-check transport cause, the live PDF control form,
and the initial Induk delay still require new evidence. Old L9 captures without
owner metadata are not given guessed mappings. These limits remain recorded in
the related audits and acceptance checklist.

