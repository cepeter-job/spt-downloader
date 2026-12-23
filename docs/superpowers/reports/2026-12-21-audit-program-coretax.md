<a id="analisis-program-pemeriksaan-di-coretax"></a>
# Audit Program analysis in Coretax

The inspection was performed on 21 December 2026 through the Codex browser with a logged-in user session. Scope was only the one provided case. This report retains general structure and labels. Case identity, taxpayer, officer, case period, and row contents are not recorded.

<a id="jalur-dan-batas-tindakan"></a>
## Routes and action boundaries

| Layer | What was visible |
| --- | --- |
| Manajemen Kasus → Alur Kasus | The Perutean Kasus page displayed a Sub Proses selector and one Program Pemeriksaan form component. |
| Formulir Program Pemeriksaan | The form lives in iframe `case-components/id-ID/form-render/{case}`. **Simpan** is the submit button inside the form. **Atur Ulang** is a separate button. |
| Dokumen Keluar | A separate iframe loads Program Pemeriksaan, Create Word, file selection, PDF conversion, and signing. |
| Perutean | The outer page displays the Create Audit Program action, Keterangan, Nomor Protokol, and the Lanjut button. |

The Generator boundary is preparing form contents up to Simpan. Document creation or upload, signing, and case-flow movement are out of scope.

<a id="struktur-formulir"></a>
## Form structure

| Section | Visible controls and relationships |
| --- | --- |
| Detail Kasus Pemeriksaan | Versi Dokumen is marked required. Its version list contains Normal, Perubahan, and Perubahan Selanjutnya. There are Tujuan Pemeriksaan, Wajib Pajak, NPWP, and start/end periods. Menguji Kepatuhan was visible on one case. The complete list of purposes and periods has not been verified. |
| Pemahaman Proses Bisnis Wajib Pajak | Detail Tujuan, Teknik, dan Prosedur Pemeriksaan table with Tambah Data. The table was empty during observation. |
| Pos-pos SPT yang Akan Diperiksa | Pemilihan Kertas Kerja multiselect and separate tables by working-paper type. Filled sections display Jenis SPT and Pos SPT pairs plus add/edit/delete controls. |
| General and amendment items | There are separate sections for general items, planned amendments, amendment working-paper selection, and per-type amendment items. The Normal display does not prove amendment-version rules. |
| Program Uraian Pemeriksaan | There is a separate working-paper type selector. The description table displays Jenis SPT, Pos SPT, Tujuan Pengujian, Metode, Teknik, Prosedur, and Penanggung Jawab. The visible type/item pairs also exist in the plan table. That shows a display relationship and does not yet prove automatic synchronization. There is also a general-item description section. |
| Rencana peminjaman and Lampiran | Both have Tambah Data tables. The Lampiran dialog and requirements have not been verified. |

The catalog in the Normal working-paper selector displayed 14 options. The options include Bea Meterai, Badan Bank Konvensional, Badan Bank Syariah, Badan Dana Pensiun dan Asuransi, Badan Umum/Perdagangan/Jasa, Orang Pribadi, PBB, Badan Manufaktur, Badan Surat Berharga dan Pembiayaan, Badan Properti dan Infrastruktur, Migas, PPnBM, PPN, and Pemotongan Pajak. That catalog is the display labels of one selector and does not establish codes, user permission scope, or a catalog for amendment versions.

<a id="kelayakan-api"></a>
## API feasibility

The initial browser inspection only read pages, form structure, and option lists without changing values. Tambah Data, Edit, Hapus, Atur Ulang, Create Word, Sign, and Lanjut were not executed. The submit button only proved the start of the Simpan action.

The operator then provided a Network capture from an authorized test case for one **Simpan** action. The capture shows:

| Element | Observed value |
| --- | --- |
| Request | `POST https://coretax.intranet.pajak.go.id/casemanagement/api/generichandler/save` |
| Content-Type | `application/json` |
| Envelope | `CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data`, `RequestingAction` (`Save`), `workflowComponentIdentifier`, `WorkflowStepIdentifier`, `IsReadOnlyForm`, `RequiresValidationEditableForm`, `RequiresValidationReadOnlyForm` |
| `Data` | 57 fields: 6 text fields (`DocumentVersioning`, `AuditPurpose`, `Taxpayer`, `Tin`, `StartTaxablePeriod`, `EndTaxablePeriod`) and 51 collections |
| Response | HTTP 200, `IsSuccessful: true`, `ErrorCode: 0`, `Message: null`, `Payload: null`, `DocumentId: null` |

The `Data` collections include working-paper selections, per-working-paper item tables, description tables, document-loan notes, and attachments. Visible values in the capture include version `Normal`, purpose `COMPLIANCE`, period `01012025`–`12122025`, working-paper codes `WP_ICT_CI_GTS`, `WP_VAT_VAT`, `WP_ICT_WH`, and per-row `ReturnSheetType`/`TaxReturnsAccounts` code pairs. Case identity, taxpayer, officer, and row values are not recorded in this report.

This capture proves the endpoint, method, envelope shape, and success response reported by Coretax. The response also contains no record or revision identifier.

<a id="pemeriksaan-lanjutan-jalur-baca"></a>
## Further read-only-path inspection

Read-only inspection on the logged-in browser session added the following evidence:

| Path | Observed request and response |
| --- | --- |
| Load form | `POST /casemanagement/api/generichandler/view` with `CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `MainSubProcessIdentifier`, `FormId`, `RequesterWorkflowStepIdentifier`, `RequesterFormId`. The success response contains `Payload` with `CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data`, and `Portal: false`. `Data` has the same 57 fields. |
| Routing | `POST /casemanagement/api/caserouting/view` with `{AggregateIdentifier, LanguageId: "id-ID"}`. The matching sub-process row gives `WorkflowStepIdentifier`; component `FC I.02.1_FORM002` gives `RecordId` as `workflowComponentIdentifier`. |
| Reference data | `GET /referencedata/api/currentreferencedata/id-ID/<CODE>` works from the Coretax origin. Visible catalogs include 14 `WORKING_PAPER_TYPE` codes, 21 `RETURN_SHEET_TYPE` codes, `AUDIT_METHODS_01/02`, 17 `AUDIT_TECHNIQUES_*` codes, `VERSIONING`, and `AUDIT_PURPOSE`. |
| Period | The `PERIOD` code expands month then year: `2025-01` becomes `01012025` and `2025-12` becomes `12122025`. The catalog contains 12 times 12 month pairs per year; `31122025` is absent. |

A live save test with an identical payload from the loaded form returned HTTP 200, `IsSuccessful: true`, and `ErrorCode: 0`. An immediate reload afterward returned the same collection counts. The test added no duplicate rows, so real change persistence via readback was not separately proven. Failed-validation behavior, partial `Data`, and whether Simpan advances the flow were also not proven.

The code on the PR branch provides a reviewed write API for KKP. The [KKP contract](../../contracts/kkp.md) and [access rules](../../../AGENTS.md) limit that exception to the KKP flow. Since the project owner's change on 21 December 2026, the [Audit Program contract](../../contracts/audit-program.md) adds one narrow write exception for the captured **Simpan** call. `spt_desktop/audit_program_api.py` validates the complete envelope, reads the form and routing through reviewed read paths, and sends one write call without retry. `spt_desktop/audit_program_payload.py` builds the complete payload only from the loaded record and overrides reviewed draft fields; `spt_desktop/audit_program_browser.py` binds the correct case page and form iframe. The desktop Generator still saves local drafts because the live Simpan action is not yet wired into the window.

