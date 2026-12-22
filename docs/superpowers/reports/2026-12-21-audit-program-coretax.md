# Analisis Program Pemeriksaan di Coretax

Pemeriksaan dilakukan pada 21 Desember 2026 melalui browser Codex dengan sesi pengguna yang sudah masuk. Cakupan hanya satu kasus yang diberikan. Laporan ini menyimpan struktur dan label umum. Identitas kasus, wajib pajak, petugas, periode kasus dan isi baris tidak dicatat.

## Jalur dan batas tindakan

| Lapisan | Yang terlihat |
| --- | --- |
| Manajemen Kasus → Alur Kasus | Halaman Perutean Kasus menampilkan pemilih Sub Proses dan satu komponen formulir Program Pemeriksaan. |
| Formulir Program Pemeriksaan | Formulir berada di iframe `case-components/id-ID/form-render/{case}`. **Simpan** adalah tombol submit di dalam formulir. **Atur Ulang** adalah tombol terpisah. |
| Dokumen Keluar | Iframe terpisah memuat Program Pemeriksaan, Create Word, pemilihan berkas, konversi PDF dan tanda tangan. |
| Perutean | Halaman luar menampilkan tindakan Create Audit Program, Keterangan, Nomor Protokol dan tombol Lanjut. |

Batas Generator adalah persiapan isi formulir sampai Simpan. Pembuatan atau unggah dokumen, tanda tangan dan perpindahan alur kasus berada di luar cakupan.

## Struktur formulir

| Bagian | Kontrol dan hubungan yang terlihat |
| --- | --- |
| Detail Kasus Pemeriksaan | Versi Dokumen ditandai wajib. Daftar versinya memuat Normal, Perubahan dan Perubahan Selanjutnya. Ada Tujuan Pemeriksaan, Wajib Pajak, NPWP dan periode awal/akhir. Menguji Kepatuhan terlihat pada satu kasus. Daftar lengkap tujuan dan periode belum diverifikasi. |
| Pemahaman Proses Bisnis Wajib Pajak | Tabel Detail Tujuan, Teknik, dan Prosedur Pemeriksaan dengan Tambah Data. Tabel kosong pada pengamatan. |
| Pos-pos SPT yang Akan Diperiksa | Multiselect Pemilihan Kertas Kerja dan tabel terpisah menurut jenis kertas kerja. Bagian yang terisi menampilkan pasangan Jenis SPT dan Pos SPT serta kontrol tambah/edit/hapus. |
| Pos-pos umum dan perubahan | Terdapat bagian terpisah untuk pos umum, perubahan rencana, pemilihan kertas kerja perubahan dan pos perubahan per jenis. Tampilan Normal tidak membuktikan aturan versi perubahan. |
| Program Uraian Pemeriksaan | Ada pemilihan jenis kertas kerja tersendiri. Tabel uraian menampilkan Jenis SPT, Pos SPT, Tujuan Pengujian, Metode, Teknik, Prosedur dan Penanggung Jawab. Pasangan jenis/pos yang terlihat juga ada di tabel rencana. Itu menunjukkan hubungan tampilan dan belum membuktikan sinkronisasi otomatis. Ada juga bagian uraian pos umum. |
| Rencana peminjaman dan Lampiran | Keduanya memiliki tabel Tambah Data. Dialog dan ketentuan lampiran belum diverifikasi. |

Katalog pada pemilih kertas kerja Normal menampilkan 14 pilihan. Pilihannya meliputi Bea Meterai, Badan Bank Konvensional, Badan Bank Syariah, Badan Dana Pensiun dan Asuransi, Badan Umum/Perdagangan/Jasa, Orang Pribadi, PBB, Badan Manufaktur, Badan Surat Berharga dan Pembiayaan, Badan Properti dan Infrastruktur, Migas, PPnBM, PPN dan Pemotongan Pajak. Katalog tersebut adalah label tampilan dari satu pemilih dan tidak menetapkan kode, cakupan izin pengguna atau katalog untuk versi perubahan.

## Kelayakan API

Pemeriksaan browser awal hanya membaca halaman, struktur formulir dan daftar pilihan tanpa mengubah nilai. Tambah Data, Edit, Hapus, Atur Ulang, Create Word, Sign dan Lanjut tidak dijalankan. Tombol submit hanya membuktikan awal aksi Simpan.

Operator kemudian memberikan tangkapan Network dari kasus uji yang diotorisasi untuk satu aksi **Simpan**. Tangkapan tersebut menunjukkan:

| Unsur | Nilai yang teramati |
| --- | --- |
| Request | `POST https://coretax.intranet.pajak.go.id/casemanagement/api/generichandler/save` |
| Content-Type | `application/json` |
| Envelope | `CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data`, `RequestingAction` (`Save`), `workflowComponentIdentifier`, `WorkflowStepIdentifier`, `IsReadOnlyForm`, `RequiresValidationEditableForm`, `RequiresValidationReadOnlyForm` |
| `Data` | 57 field: 6 field teks (`DocumentVersioning`, `AuditPurpose`, `Taxpayer`, `Tin`, `StartTaxablePeriod`, `EndTaxablePeriod`) dan 51 koleksi |
| Respons | HTTP 200, `IsSuccessful: true`, `ErrorCode: 0`, `Message: null`, `Payload: null`, `DocumentId: null` |

Koleksi `Data` mencakup pilihan kertas kerja, tabel pos per kertas kerja, tabel uraian, catatan peminjaman dokumen dan lampiran. Nilai yang terlihat pada tangkapan antara lain versi `Normal`, tujuan `COMPLIANCE`, periode `01012025`–`12122025`, kode kertas kerja `WP_ICT_CI_GTS`, `WP_VAT_VAT`, `WP_ICT_WH`, serta pasangan kode `ReturnSheetType`/`TaxReturnsAccounts` per baris. Identitas kasus, wajib pajak, petugas dan nilai baris tidak dicatat di laporan ini.

Tangkapan ini membuktikan endpoint, metode, bentuk envelope dan respons sukses yang dilaporkan Coretax. Respons juga tidak memuat identifier rekaman atau revisi.

## Pemeriksaan lanjutan jalur baca

Pemeriksaan read-only pada sesi browser yang sudah masuk menambahkan bukti berikut:

| Jalur | Request dan respons yang teramati |
| --- | --- |
| Muat formulir | `POST /casemanagement/api/generichandler/view` dengan `CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `MainSubProcessIdentifier`, `FormId`, `RequesterWorkflowStepIdentifier`, `RequesterFormId`. Respons sukses memuat `Payload` dengan `CaseAggregateIdentifier`, `CaseSubProcessIdentifier`, `FormId`, `Data` dan `Portal: false`. `Data` memiliki 57 field yang sama. |
| Perutean | `POST /casemanagement/api/caserouting/view` dengan `{AggregateIdentifier, LanguageId: "id-ID"}`. Baris sub-proses yang cocok memberi `WorkflowStepIdentifier`; komponen `FC I.02.1_FORM002` memberi `RecordId` sebagai `workflowComponentIdentifier`. |
| Data referensi | `GET /referencedata/api/currentreferencedata/id-ID/<CODE>` bekerja dari origin Coretax. Katalog yang terlihat mencakup 14 kode `WORKING_PAPER_TYPE`, 21 kode `RETURN_SHEET_TYPE`, `AUDIT_METHODS_01/02`, 17 kode `AUDIT_TECHNIQUES_*`, `VERSIONING` dan `AUDIT_PURPOSE`. |
| Periode | Kode `PERIOD` mengulang bulan lalu tahun: `2025-01` menjadi `01012025` dan `2025-12` menjadi `12122025`. Katalog memuat 12 kali 12 pasangan bulan per tahun; `31122025` tidak ada. |

Uji simpan langsung dengan payload identik dari formulir yang dimuat mengembalikan HTTP 200, `IsSuccessful: true` dan `ErrorCode: 0`. Muat ulang segera setelahnya mengembalikan jumlah koleksi yang sama. Uji itu tidak menambah baris duplikat, sehingga persistensi perubahan nyata lewat baca ulang belum terbukti terpisah. Perilaku validasi gagal, `Data` parsial dan apakah Simpan memajukan alur juga belum terbukti.

Kode pada basis PR menyediakan API tulis yang ditinjau untuk KKP. [Kontrak KKP](../../contracts/kkp.md) dan [aturan akses](../../../AGENTS.md) membatasi pengecualian itu pada alur KKP. Sejak perubahan pemilik proyek pada 21 Desember 2026, [kontrak Audit Program](../../contracts/audit-program.md) menambahkan satu pengecualian tulis sempit untuk panggilan **Simpan** yang tertangkap. `spt_desktop/audit_program_api.py` memvalidasi envelope lengkap, membaca formulir dan perutean melalui jalur baca yang ditinjau, serta mengirim satu panggilan tulis tanpa retry. `spt_desktop/audit_program_payload.py` menyusun payload lengkap hanya dari rekaman yang dimuat dan menimpa field draf yang ditinjau; `spt_desktop/audit_program_browser.py` mengikat halaman kasus dan iframe formulir yang tepat. Generator desktop tetap menyimpan draf lokal karena aksi Simpan langsung belum dipasang ke jendela.
