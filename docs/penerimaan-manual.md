<a id="penerimaan-manual-coretax-dan-excel"></a>
# Coretax and Excel manual acceptance

[Back to documentation](README.md)

Use this checklist after the build and synthetic tests pass. It is **not yet an executed acceptance result**. Actual portal testing requires an operator with legitimate access, a specified NPWP and year, and permission for read operations within that scope. Do not take accounts from CI, someone else's personal browser, or fabricated sample data to claim live success.

For the current packaged operator session covering the Audit Program generator, resume reader, Masa JSON-first grids, monitor/concurrency, KKP EWS upload and saved-login/Faktur/MPN/checkpoint gates, use the consolidated [live-acceptance runbook](live-acceptance-runbook.md) together with this checklist and the [verification contract](contracts/verification.md).

<a id="catatan-sebelum-mulai"></a>
## Notes before starting

Record the build/commit, run ID and artifact ID if from GitHub, Python profile, date, Windows/browser/Excel versions, and operator name in the appropriate private notes. The NPWP/year scope and real SPT references stay in private notes, not in public issues or PRs. Public reports need only reference the internal report number and results without taxpayer identity.

- [ ] The artifact is deliberately selected and passes [distribution verification](ci-dan-rilis.md#memverifikasi-artifact); the version in the [Python policy](python-314.md) matches the checked build.
- [ ] The operator is actually authorized to access the NPWP/year to be checked.
- [ ] NPWP entered as exactly 16 digits, including leading zeros; the year basis is understood.
- [ ] The dedicated application browser, intranet connection, login origin, and Downloads are available.
- [ ] Old results are stored separately and are not an overwrite target.

<a id="login-dan-kesiapan"></a>
## Login and readiness

- [ ] The GUI opens without administrator rights and runtime preparation completes or shows an actionable error.
- [ ] Account/password entered only in the local dialog. They do not appear in preferences, GUI messages, or logs that will be shared.
- [ ] Settings only save/remove login; there is no Cek login/Batalkan cek button. Start download with the saved account using a new session and match the account before filling the form.
- [ ] CAPTCHA/MFA is completed directly by the user. An unrecognized form requires manual login; there is no attempt to guess the submit button.
- [ ] After manual login, the search page with the NPWP control is visible and work continues as soon as it is ready.

<a id="inventaris-dan-detail"></a>
## Inventory and details

- [ ] The NPWP and taxpayer name in the search results match the authorized scope.
- [ ] The new inventory reads only SPT Dilaporkan; archive lists and other statuses are not scanned. The Dilaporkan source count matches the Audit scan. Old checkpoints keep their original coverage statement.
- [ ] Sample at least one SPT per available type, different Masa periods where available, and amendments with different IDs. Use data that actually exists, not newly created types/periods.
- [ ] The View sample opens the correct taxpayer and SPT; metadata, Masa/year, status, and amendment identity match the source page.
- [ ] Supported tabs, fields, and tables are captured, including subsequent table pages. Footers/totals are not repeated as extra rows due to pagination.
- [ ] SPT types or years absent from the scope are not given fictitious files/data.
- [ ] Unrecognized layout, page errors, or data changing mid-run appear as a limit/problem, not a false COMPLETE.

Financial/audit report PDFs may only be taken from ordinary read hrefs or the supported [Unduh FinancialStatement control](pdf-keuangan-post.md) on a verified Badan Induk. Match the declaration, bytes/hash and relative links on the resume Audit; metadata alone is not a download. Other PDFs/BPE/attachments, document generation, and per-row drill-down dialogs remain out of scope. Do not press submit buttons, SPT cancellations, emails, or document generation to complete this checklist.

- [ ] On a Badan sample that has a financial report PDF, the application downloads it automatically from the Induk; the file opens and its contents match the authorized source document.
- [ ] PDF links in Excel/resume point to the same COMPLETE file; download failures or unsupported build/controls remain PARTIAL, with no empty PDF or false certification.

<a id="stop-dan-pemulihan"></a>
## Stop and recovery

Run the Stop scenario as an agreed separate run; do not interrupt another person's work.

- [ ] Stop at the chosen stage keeps the local checkpoint and does not show COMPLETE/100%.
- [ ] Late events do not restart work or turn it into success.
- [ ] Application-owned browser/workers are closed; other personal applications/browsers keep running.
- [ ] If a worker does not respond, cleanup after the 15-second deadline is observable with no application-owned process left behind.
- [ ] Recovery from the appropriate checkpoint or offline export to a new folder produces truthful status and does not alter earlier results.

Locked-file failures or power loss do not need to be created on real data. Use synthetic fixtures for failure injection; if a natural failure occurs, save the private recovery directory and re-export to a new folder.

<a id="pemeriksaan-excel-dan-publikasi"></a>
## Excel and publication checks

- [ ] **Buka folder hasil** (or **Buka hasil sementara** on a legitimate PARTIAL) opens the result folder validated by the controller in the actual Downloads, including OneDrive/non-ASCII locations used by the operator.
- [ ] The folder uses the NPWP, correct taxpayer name, year, and new run identity.
- [ ] The result distribution folder contains the expected workbook set; recovery JSON and profiles are not copied.
- [ ] `resume.xlsx` has the appropriate Ringkasan, Daftar SPT, Audit, status, and counts.
- [ ] Each type uses a workbook per literal **Masa/year and SPT Model**: Normal and different amendments do not share a workbook. All forms in one workbook belong to that model; type folders and relative links follow the [output contract](arsitektur.md#kontrak-excel-dan-transaksi-publikasi). Nonexistent types/periods are not created.
- [ ] The SPT workbook contains only forms, with no extra Ringkasan/Daftar SPT/Audit/banner/print header/footer; source fields and column headers remain.
- [ ] NPWP/ID and leading zeros stay literal. Verified monetary slots follow supported numeric values/formats; malformed values or unsafe precision are not guessed. Re-match against the source, not only the cell display.
- [ ] On the observed Badan, approved accounting/percentage ranges display correctly; L2 uses numeric percentage fractions, and the L1-D accumulated-depreciation deduction displays negative with the source value still stored.
- [ ] The L9 LAINNYA group totals bind to the correct table in new captures that retain the group owner. Old captures without owner evidence remain reported as unmapped.
- [ ] L11-B shows the DER label, total average debt/equity references, and the two-decimal ratio calculated by Excel. Check references when the table grows; missing/unsafe operands or zero equity produce no fabricated ratio and have a PARTIAL reason on Audit.
- [ ] Additional blocks removed from L2/L3/L4/L11-A/L11-B do not remove checkpoints or unmapped counts on Audit.
- [ ] Compare Badan results with the approved clean-display reference: Induk two columns, L8 three columns, table body follows rows containing values (including zero), one slot for an empty table, and headers/separators/totals remain. Check footers, merges and DER after tables are compacted or extended; source_total and proof still match the capture.
- [ ] All Badan accounting uses zero decimals; stored numeric values stay equal to the source, including fractions. DER ratios and percentage displays keep two decimals.
- [ ] Resume index links point to the correct workbook, sheet, and amendment; SPT are not given generic backlinks to the resume.
- [ ] Within the same scope, only an existing resume is updated without a dialog; existing selected SPT/PDF still request consent. Refusal cancels publication without changing the resume or old files.
- [ ] Copying the whole folder to another test location keeps working relative links without renaming files.
- [ ] COMPLETE appears only when inventory/details and publication are verified; partial results keep a status and limitation note.

<a id="menyatakan-hasil"></a>
## Recording results

Use one result per scenario: **passed**, **failed**, **blocked**, or **not tested**. Record visible differences, stage, build version, and a checkable private-note reference. Do not copy identity, page contents, cookies, or passwords into the public summary.

Production acceptance must record the commit, artifact ID, and the GUI and managed-worker versions actually used. Passing on one machine/scope does not prove the whole portal or all SPT types. Production configuration migration may merge after all automatic gates pass; the **manual acceptance** status remains untested until the operator performs it on all consolidated features/UI.


<a id="bahasa-sesi-coretax"></a>
## Coretax session language

Use a separate application browser profile and the same authorized test data.
Repeat testing with the account's default ID and EN languages, without changing account
settings through the scraper. Record the route and effective display language, and the visible number
format; browser locale alone is not proof. If ID navigation still
shows EN or a different number format, do not consider the session verified.
Use an ID session with Indonesian number format before repeating export.
Compare JSON-first, DOM, and JSON-only modes (PPh Badan only) within the same
scope: SPT counts, identity, source values and typed numbers, sheets/formulas,
status, provenance, and result seal. Save evidence privately. Normalization
failures must not be treated as empty results or COMPLETE. Synthetic
tests do not directly prove Coretax account language/format changes.

