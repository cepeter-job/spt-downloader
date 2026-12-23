<a id="desain-pemilihan-spt-dan-workbook-per-masa"></a>
# SPT selection and per-masa workbook design

Approved by the user via chat on 12 October 2026 after pulling `feat/windows-desktop` to `013dd19`. This design limits revisions to the existing capture, export, and desktop flows.

**Latest publication boundary:** PR #6 covers Tasks 1–2. PDF, authentication/text, and PDF base/context follow-up are verified at product head `89a3830d65bae04660f90d75992f06c78003088f` in draft PR #8; the PR is not yet merged. Task 5 was reopened after initial documentation and the user approved the PDF regression/fix. Five failures were reproduced, the fix was reviewed, and then all 608 Windows tests passed. Execution evidence remains bound to that product head; live portal acceptance is not yet proven. See the [plan](../plans/2026-10-12-period-selection-layout.md) and [ten-requirement matrix](../reports/2026-10-13-feature-acceptance.md).

<a id="kontrak-output"></a>
## Output contract

- Keep `resume.xlsx` as the selected-process index/audit with relative links. After the desktop replacement, the new index summarizes the current selection; old workbooks outside the selection that remain stored do not automatically enter the new index.
- `SPT Masa 21`, `SPT Masa Unifikasi`, and `SPT Masa PPN` have separate folders, each with exactly one workbook per literal source masa. Normal and all selected amendments for the same masa are in that workbook, with different descriptive sheets.
- SPT Badan stays in `SPT_Badan.xlsx`, with one sheet per observed form/section, such as Induk and L1-D. Distinguish Normal/Amendment and use collision-safe ordinals. Do not create unobserved forms. The full section path becomes the identity so sections from two different parents are not merged.
- Use flat filterable fields/tables, frozen headers, column widths, and source evidence. Preserve raw IDs/values, duplicate rows, captions, and amendment origin exactly. Add analysis numbers only after their precision is validated; source text is unchanged.
- Task 3 PDF: download only existing financial/audit report PDF links that have been inspected as a read action on the Badan Induk. Do not create remote documents or guess API URLs. Use the authorized browser context, exact HTTPS origin, redirect-free GET, and size/deadline/signature/footer/hash limits. Metadata alone is not PDF bytes. Only COMPLETE declarations bound to the selected SPT are published; unsupported controls or failures remain PARTIAL.
- PDF target resolution follows the browser's native href, including the document base; the raw-href guard remains in force. Record scope and observed document URL are checked before GET, including on the JS turn that starts the fetch. A detail change after scan or before fetch does not authorize a stale request.

<a id="interaksi-desktop-pada-implementasi-tugas-2"></a>
## Desktop interaction in Task 2 implementation

- Start with inventory only. The dialog displays observed SPT by type, masa, and Normal/Amendment, with search and no default selection. **Sedot SPT terpilih** is enabled only after the user selects. Details are fetched only for confirmed IDs; a subset may be COMPLETE for that declared subset.
- Selection/replacement replies are bound to the job and single-use. Empty selections, stale replies, and invalid IDs do not become a select-all-records choice. Stop or closing the selection dialog cancels the work. The dialog does not block; polling and widget callbacks stay on the Tk main thread.
- If prior results exist, the dialog shows the latest recognized export folder and the list of files to replace. **Jangan ganti**, Escape, or closing the dialog rejects replacement. **Ganti file tersebut** approves the displayed folder/files, with a re-check before publication.
- Replacement applies per Excel file: the selected masa/type workbook is replaced entirely, including when the old file contains other SPT in the same masa/type. Other masa workbooks remain intact. NPWP/year/basis scope, folder/file identity, path collisions, and symlink/junction are still checked. Staging, rollback, and recovery data do not guarantee atomic transactions when the process dies or power is lost.

This consent dialog and protocol are desktop-only. The CLI still determines scope via arguments/checkpoints and does not use desktop dialog decisions.

<a id="autentikasi-dan-teks-persis-yang-diterapkan-pada-tugas-4"></a>
## Authentication and exact text applied in Task 4

- The early-form readiness gap was reproduced through a synthetic fixture. Bounded waiting occurs only while the form is not ready; a ready form still passes through the same strict recognition. Preserve origin/account/control/action binding, the manual path for challenge/unknown, and the prohibition on logging secrets. Do not claim the unchanged post-login loop was fixed.
- Real header and OS caption: `Coretax SPT downloader : kalau bisa ribet, kenapa dibikin gampang`
- Background setting: `jalankan proses sedot di background`
- Output description: `Hasil Sedot berada di folder Downloads Windows`, replacing the old hierarchy hint without removing setup information. Self-test reads real widgets, not only caption strings; the build rejects missing/wrong attestation.
- Keep the existing personal-use subtitle and credits.

<a id="verifikasi-dan-batas-bukti"></a>
## Verification and evidence limits

Historical RED/GREEN evidence for selection/overwrite is recorded in [Task 2](../plans/2026-10-12-period-selection-layout.md#tugas-2-capture-sesuai-pilihan-dan-dialog-overwrite); the two Python profiles in the old evidence are not the latest active profile. On run `38360875900`, the GUI/worker production CPython 3.14.8/GIL passed 608 Windows tests and 367 portable tests/241 deselected; source/frozen, worker preparation/reuse, and artifact `11794902211` were verified by hash and tree matching the head. All ten contracts are mapped in the acceptance report; test-group counts overlap. New fixtures remain synthetic; there was no local product execution for this work.

The automated byte/origin/redirect/cancellation/PDF-custody contracts, authentication readiness/binding, global text, and real Task 3–4 header were run. This does not prove all portal layouts, the authenticity of PDF report contents, server ACLs, all keyboard/focus behavior, Windows accessibility, or large-inventory performance. Authorized live acceptance remains separate from automated acceptance.

The login DOM probe in the initial design timed out; at that design stage there was no real taxpayer capture or credential submission. Afterward, the user provided a private JSON capture inspected locally read-only outside the repo; that data was not uploaded or made into a fixture. There was no live portal access for this Task 3–5 verification. Portal recognition and financial controls require real evidence before they can be declared live-acceptance passed. Commit/push followed the approved scope, without merge/auto-merge. The Badan JSON-first pilot as a new DOM alternative started after Task 5 closed, not as a replacement for this contract.

