<a id="rencana-implementasi-audit-program-generator"></a>
# Audit Program Generator implementation plan

**Git basis** `0b3bccacd37d82e259b1f57a24f1318896e646c8`

[Coretax inspection report](../reports/2026-12-21-audit-program-coretax.md)

<a id="pilihan-implementasi"></a>
## Implementation choice

Coretax API integration enables reading dynamic options and direct saving after review. The [Audit Program contract](../../contracts/audit-program.md) allows one narrow **Simpan** call via `POST /casemanagement/api/generichandler/save`, plus reviewed form-read and routing paths. Read-only inspection captures the `generichandler/view` and `caserouting/view` forms, reference catalogs, and `PERIOD` codes. A save test with an identical payload returned success and a readback with the same collection count; persistence of real changes has not been separately proven. `spt_desktop/audit_program_api.py` validates the complete payload, reads records, and sends one call without retry. `spt_desktop/audit_program_payload.py` overwrites the reviewed draft fields on the loaded complete `Data`. `spt_desktop/audit_program_browser.py` binds the case page and the correct form iframe.

This PR creates a local draft editor with options observed in Coretax and a **Buka Kasus di Coretax** button for the operator. The operator fills in, checks, and presses **Simpan** on the official form when ready. **Simpan** in the desktop window only saves a local JSON file chosen by the operator.

<a id="status-integrasi"></a>
## Integration status

The API module, payload builder, and iframe binder have been added for the reviewed read path and the narrow **Simpan** call. The desktop window does not yet attach a direct Simpan action because the confirmation flow and live acceptance testing still need review. New synthetic tests must run through GitHub runners and be bound to the PR head.

<a id="implementasi"></a>
## Implementation

1. Write the contract and synthetic tests for the draft model. `spt_desktop/audit_program.py` holds the catalog and draft version, validates the exact Coretax case URL, validates periods and rows, and provides `load_draft(path)` and `save_draft(path, draft)`. Preserve the document version, purpose, start/end, working-paper selections, positions, descriptions, and notes literally. Use a temporary file in the destination folder and replace after writing completes. Reject unknown or corrupt files before replacing the editor.
2. Write window selection and save tests. `spt_desktop/audit_program_window.py` uses Tk/stdlib, the desktop theme, and one nontransient top-level. Open it from Tools via `App.show_audit_program()`. Divide the editor into Case and Working Papers, Position and Description, and Notes. The operator selects working papers, then adds, changes, or deletes local rows according to the SPT type and position. The displayed version is draft metadata. There is no automatic mapping to the Changes panel or filling of taxpayer identity.
3. Add the UI copy to `resources/ui/id-ID.xml` and verify the Tools list and window properties in `spt_gui.self_test`. The open-case button uses the system browser after URL validation. There is no worker, application login, API call, payload recording, or Coretax write dispatch in this PR.
4. Update the desktop guide and documentation index. Run source synthetic tests, source/frozen GUI self-tests, and the Windows package through GitHub. Bind results to the PR SHA. Test behavior using temporary files and synthetic data, including re-saving, reversed periods, out-of-scope URLs, opening a corrupt draft, and closing the window without portal workers.

<a id="kriteria-penerimaan"></a>
## Acceptance criteria

- Tools opens one normal, maximizable window and raises the existing window when selected again.
- Working-paper, position, and description selections remain visible before Simpan. Simpan and Buka Draf Lokal preserve values and order. Canceling the file dialog or a read failure does not clear active entries.
- The Simpan success message states the local draft was saved. Coretax actions remain performed by the operator in the authorized browser.

