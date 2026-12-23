# Audit Program Generator

Open **Tools → Audit Program Generator**. The window can be maximized like the Coretax KKP Generator.

1. Under **Kasus dan Kertas Kerja** (Case and Working Paper), paste the Coretax **Case Flow** link. Select the document version, enter the purpose and period `TTTT-BB`, then select the required working papers.
2. Under **Pos dan Uraian** (Position and Description), use **Tambah Pos** (Add Position). Select the working paper, enter the SPT type and position, then complete the purpose, method, technique, procedure, and responsible person as needed. Use **Ubah Pos** (Edit Position) or **Hapus Pos** (Delete Position) to review the list. If the selected working paper changes, recheck every position linked to it.
3. Use **Catatan Pendukung** (Supporting Notes) for business process, document borrowing plan, and attachment notes. Attachments are local notes.
4. Click **Simpan** to choose a JSON draft file. Use **Buka Draf Lokal** (Open Local Draft) to continue the same draft. Save the file in an authorized location for case content and do not commit real drafts to Git.
5. **Buka Kasus di Coretax** (Open Case in Coretax) opens the case link in the browser. Enter and check the selections in the official form, then click **Simpan** in Coretax when ready.

The selected version is draft metadata. Check the sections available in the document version and the case in use. The draft does not fill the portal form, upload attachments, generate documents, or advance the case. The [Audit Program](contracts/audit-program.md) contract permits one narrow Coretax **Simpan** call. The `audit_program_api.py`, `audit_program_payload.py`, and `audit_program_browser.py` modules already prepare the form-read path, payload mapping, and iframe binding, but the window still saves a local draft until the direct Save action and its confirmation are installed and tested. [Coretax Analysis](superpowers/reports/2026-12-21-audit-program-coretax.md) · [Plan](superpowers/plans/2026-12-21-audit-program-generator.md)
