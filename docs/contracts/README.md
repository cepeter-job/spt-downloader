# Development contract index

Start with [AGENTS.md](../../AGENTS.md) and the [code map](../peta-kode.md). Open only the sections that govern your change, including related gates when a change crosses boundaries. These pages retain the detailed rules formerly in the root instructions. They include dated decisions and evidence; historical profiles and measurements do not override later reviewed rules or establish current acceptance. If they appear to conflict, verify the current code, tests and reviewed decision before widening any boundary.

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
| Tk copy, selection, subprocess/worker isolation, consent or update notice | [Desktop runtime and UI](desktop.md), [change and merge discipline](verification.md#change-and-merge-discipline) |
| Attachment progress and Corporate L3-B pilot | [Attachment progress](attachment-progress.md) |
| KKP catalog, inventory, creation or selected-draft deletion | [KKP](kkp.md); for telemetry only, [runtime diagnostics](diagnostics.md#kkp-runtime-pressure) |
| Audit Program draft, captured Simpan envelope or direct-save boundary | [Audit Program](audit-program.md) |
| Download KKP EWS case binding, read-only downloads, workbook naming or publication | [Download KKP EWS](kkp-ews.md) |
| Appportal login, Faktur CSV capture, workbook or publication | [Faktur](faktur.md) |
| Private job retention, seals, storage dashboard or deletion | [Private maintenance](maintenance.md) |
| CI, exact build evidence or CLI/manual acceptance | [Verification](verification.md), [CI and release](../ci-dan-rilis.md), [manual acceptance](../penerimaan-manual.md) |

Update the relevant guide when a contract changes. Keep cross-references here rather than duplicating implementation details in `AGENTS.md` or introducing additional auto-loaded instruction files.
