# Audit Program Generator

Buka **Tools → Audit Program Generator**. Jendela dapat dimaksimalkan seperti Coretax KKP Generator.

1. Pada **Kasus dan Kertas Kerja**, tempel tautan **Alur Kasus** Coretax. Pilih versi dokumen, isi tujuan dan periode `TTTT-BB`, lalu pilih kertas kerja yang diperlukan.
2. Pada **Pos dan Uraian**, gunakan **Tambah Pos**. Pilih kertas kerja, isi jenis SPT dan pos, lalu lengkapi tujuan, metode, teknik, prosedur dan penanggung jawab sesuai kebutuhan. Gunakan **Ubah Pos** atau **Hapus Pos** untuk meninjau daftar. Jika pilihan kertas kerja berubah, periksa kembali setiap pos yang dikaitkan dengannya.
3. Gunakan **Catatan Pendukung** untuk proses bisnis, rencana peminjaman dokumen dan catatan lampiran. Lampiran berupa catatan lokal.
4. Klik **Simpan** untuk memilih berkas draf JSON. Gunakan **Buka Draf Lokal** untuk melanjutkan draf yang sama. Simpan berkas di lokasi yang berwenang untuk isi kasus dan jangan masukkan draf nyata ke Git.
5. **Buka Kasus di Coretax** membuka tautan kasus di peramban. Masukkan dan periksa pilihan di formulir resmi, lalu klik **Simpan** di Coretax ketika siap.

Versi yang dipilih adalah metadata draf. Periksa sendiri bagian yang tersedia pada versi dokumen dan kasus yang sedang dipakai. Draf tidak mengisi formulir portal, mengunggah lampiran, membuat dokumen atau meneruskan kasus. Kontrak [Audit Program](contracts/audit-program.md) mengizinkan satu panggilan **Simpan** Coretax yang sempit. Modul `audit_program_api.py`, `audit_program_payload.py` dan `audit_program_browser.py` sudah menyiapkan jalur baca formulir, pemetaan payload dan pengikatan iframe, tetapi jendela masih menyimpan draf lokal sampai aksi Simpan langsung beserta konfirmasinya dipasang dan diuji. [Analisis Coretax](superpowers/reports/2026-12-21-audit-program-coretax.md) · [Rencana](superpowers/plans/2026-12-21-audit-program-generator.md)
