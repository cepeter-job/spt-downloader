# Download KKP EWS implementation plan

**Goal** — Download the original Badan and PPh 21 workbooks for the selected EWS case and create a matching Excel monitor.

**Architecture** — Tk supplies the case link to a separate read-only worker. The owned browser uses the EWS session for the case inventory and original-file GETs. The worker publishes the verified workbooks and BIFF8 monitor together in a fresh Downloads run folder.

**Accepted design** — Use the verified EWS routes, literal `originFile` names and `.xlsm` extension. The run contains `KKP/SPT Badan`, `KKP/SPT PPh 21` and `KKP/monitor.xls`. Preserve the existing Coretax KKP Generator flow.

- [x] Write synthetic protocol, classification, filename and workbook round-trip tests. Exercise incorrect case binding, invalid filenames, collisions and incomplete downloads.
- [x] Implement the owned EWS session, exact GETs and output publication. Report missing or failed files as partial and record only verified files in the monitor.
- [x] Connect the Tools prompt, private worker start payload, progress, Stop and validated output. Extend existing Tk and frozen self-test coverage.
- [x] Update the output contract and verify the reviewed head `70ce8cf` on GitHub runners.
- [ ] Verify the review follow-up head on GitHub runners and perform authorized packaged live acceptance.
