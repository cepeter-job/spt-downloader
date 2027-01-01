# Development contract index

Use this index to select the contracts that govern a change, including related
gates when it crosses boundaries. [AGENTS.md](../../AGENTS.md) applies across
the repository. Historical profiles and measurements don’t override later
reviewed rules or establish current acceptance. If rules seem to conflict,
verify current code, tests and the reviewed decision before widening a boundary.

| Changing… | Read… |
| --- | --- |
| Scope, login/session reuse, SPT Dilaporkan, list/View restoration, inventory acceleration | [Inventory and access](inventory.md) |
| Corporate native admission, selector or source pins, catalogs, projector, replay or #382 | [Corporate native](native-corporate.md); for acceptance, [#382 verification](verification.md#corporate-382-verification-and-acceptance) |
| PPh21, PPN or Unifikasi native source, catalogs or build pins | [Masa native](native-masa.md); for shared catalog ordering, [Corporate native](native-corporate.md#component-lifetimes-l1-d-and-catalog-ordering) |
| Corporate L3-B API-first or L9 experimental acquisition | [Corporate opt-in pilots](pilots.md) and [Corporate native](native-corporate.md) |
| DOM table pagination, timeouts, diagnostic events or opt-in probes | [Capture diagnostics and DOM pagination](diagnostics.md); for tab and panel readiness, [inventory](inventory.md#tab-and-panel-readiness) |
| Accounting/MPN scope, UI binding, catalogs, pagination or physical proof | [MPN](mpn.md) and [MPN diagnostics](diagnostics.md#issue-143-diagnostics-boundary) |
| Excel form slots, footers, compact layouts or unresolved mapping | [Mapping](mapping.md) and [workbook grouping and verification](output.md) |
| Financial PDFs, CLI/desktop publication, rollback or held checkpoint migration | [Output, PDFs and recovery](output.md), [publication recovery](../pemulihan-publikasi.md) |
| Qt workspace, selection or consent | [Coretax workspace](desktop.md#coretax-workspace), [selection and consent](desktop.md#selection-and-consent) |
| Desktop copy, XML validation or frozen copy | [Change and merge discipline](verification.md#change-and-merge-discipline) |
| Desktop subprocess, worker isolation or bootstrap | [GUI and worker isolation](desktop.md#gui-and-worker-isolation), [isolated worker and bootstrap verification](verification.md#isolated-worker-and-bootstrap-verification) |
| Desktop update notice | [Public update notification boundary](desktop.md#public-update-notification-boundary) |
| Attachment progress and Corporate direct-grid pilot | [Attachment progress](attachment-progress.md) |
| KKP catalog, inventory, creation or selected-draft deletion | [KKP](kkp.md); for telemetry only, [runtime diagnostics](diagnostics.md#kkp-runtime-pressure) |
| Audit Program draft, captured Simpan envelope, Lampiran upload or Coretax posting workflow | [Audit Program](audit-program.md) |
| KKP EWS case binding, downloads, workbook naming, publication or confirmed upload | [KKP EWS](kkp-ews.md) |
| Appportal login, Faktur CSV capture, workbook or publication | [Faktur](faktur.md) |
| Private job retention, seals, storage dashboard or deletion | [Private maintenance](maintenance.md) |
| CI, exact build evidence, merge discipline or CLI/manual acceptance | [Verification](verification.md), [CI and release](../ci-dan-rilis.md), [manual acceptance](../penerimaan-manual.md), [live-acceptance runbook](../live-acceptance-runbook.md) |

Update relevant guide when contract changes. Keep cross-references here. Don’t duplicate implementation details in `AGENTS.md` or add auto-loaded instruction files.
