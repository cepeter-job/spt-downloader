# Download KKP EWS implementation plan

**Goal** — Download the original workbooks for all KKP Generator SPT types and tax objects for the selected EWS case and create a matching Excel monitor.

**Architecture** — Tk supplies the case link to a separate read-only worker. The owned browser uses the EWS session for the case inventory and original-file GETs. The worker publishes the verified workbooks and BIFF8 monitor together in a fresh Downloads run folder.

**Accepted design** — Use the verified EWS routes, literal `originFile` names and `.xlsm` extension. Derive NPWP, taxpayer name and start year from the unique validated rendered EWS case labels; reuse the latest scope-verified SPT output (same resolver as Detail Faktur), otherwise create a standalone -kkp-ews run. Each job has `KKP EWS/<job-id>/` with separate tax folders and `monitor.xls`. Honor the headless setting, using a visible browser for manual login if needed. Preserve the existing Coretax KKP Generator flow.

- [x] Write synthetic protocol, classification, filename and workbook round-trip tests. Exercise incorrect case binding, invalid filenames, collisions and incomplete downloads.
- [x] Implement the owned EWS session, exact GETs and output publication. Report missing or failed files as partial and record only verified files in the monitor.
- [x] Connect the Tools prompt, private worker start payload, progress, Stop and validated output. Extend existing Tk and frozen self-test coverage.
- [x] Update the output contract and verify the reviewed head `70ce8cf` on GitHub runners.
- [x] Verify the previous synchronized head on GitHub runners and perform the initial authorized packaged live acceptance: workflow 50006212256 (PR head 0d551c7, packaged merge commit a9a6b7c), Windows and CodeQL green. The operator completed the live test; sanitized logs show COMPLETE and headless=false, output inventory contains 1 Badan and 12 PPh 21 original workbooks and monitor.xls. The original allowlist excluded PPh 23, PPh 4 ayat 2 and PPN; this was not five-type acceptance.
- [ ] Verify the follow-up shared-catalog, scoped-output and headless changes in full CI and a new authorized packaged live test. Confirm actual EWS captions and counts for all requested tax types, headless relaunch after manual login, the selected taxpayer/year destination and monitor reconciliation.
