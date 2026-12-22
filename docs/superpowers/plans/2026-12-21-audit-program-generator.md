# Rencana implementasi Audit Program Generator

**Basis Git** `0b3bccacd37d82e259b1f57a24f1318896e646c8`

[Laporan pemeriksaan Coretax](../reports/2026-12-21-audit-program-coretax.md)

## Pilihan implementasi

Integrasi API Coretax memungkinkan pembacaan pilihan dinamis dan penyimpanan langsung setelah ditinjau. [Kontrak Audit Program](../../contracts/audit-program.md) mengizinkan satu panggilan **Simpan** sempit melalui `POST /casemanagement/api/generichandler/save`, ditambah jalur baca formulir dan perutean yang ditinjau. Pemeriksaan read-only menangkap bentuk `generichandler/view`, `caserouting/view`, katalog referensi dan kode `PERIOD`. Uji simpan dengan payload identik mengembalikan sukses dan baca ulang dengan jumlah koleksi yang sama; persistensi perubahan nyata belum terbukti terpisah. `spt_desktop/audit_program_api.py` memvalidasi payload lengkap, membaca rekaman dan mengirim satu panggilan tanpa retry. `spt_desktop/audit_program_payload.py` menimpa field draf yang ditinjau pada `Data` lengkap yang dimuat. `spt_desktop/audit_program_browser.py` mengikat halaman kasus dan iframe formulir yang tepat.

PR ini membuat editor draf lokal dengan pilihan yang diamati di Coretax dan tombol **Buka Kasus di Coretax** untuk operator. Operator mengisi, memeriksa dan menekan **Simpan** di formulir resmi ketika siap. **Simpan** pada jendela desktop hanya menyimpan berkas JSON lokal pilihan operator.

## Status integrasi

Modul API, pembentuk payload dan pengikat iframe sudah ditambahkan untuk jalur baca yang ditinjau dan panggilan **Simpan** sempit. Jendela desktop belum memasang aksi Simpan langsung karena alur konfirmasi dan pengujian penerimaan live masih perlu ditinjau. Tes sintetis baru harus dijalankan melalui GitHub runner dan dikaitkan dengan head PR.

## Implementasi

1. Tulis kontrak dan tes sintetis untuk model draf. `spt_desktop/audit_program.py` memiliki katalog dan versi draf, validasi URL kasus Coretax yang tepat, validasi periode dan baris, serta `load_draft(path)` dan `save_draft(path, draft)`. Simpan versi dokumen, tujuan, awal/akhir, pilihan kertas kerja, pos, uraian dan catatan secara literal. Gunakan berkas sementara di folder tujuan dan replace setelah penulisan selesai. Tolak berkas tidak dikenal atau rusak sebelum mengganti editor.
2. Tulis tes pilihan dan penyimpanan jendela. `spt_desktop/audit_program_window.py` menggunakan Tk/stdlib, tema desktop dan satu top-level nontransient. Buka dari Tools melalui `App.show_audit_program()`. Bagi editor menjadi Kasus dan Kertas Kerja, Pos dan Uraian, dan Catatan. Operator memilih kertas kerja, kemudian menambahkan, mengubah atau menghapus baris lokal sesuai jenis SPT dan pos. Versi yang ditampilkan adalah metadata draf. Tidak ada pemetaan otomatis ke panel Perubahan atau pengisian identitas wajib pajak.
3. Pasang copy di `resources/ui/id-ID.xml` dan verifikasi daftar Tools serta properti jendela dalam `spt_gui.self_test`. Tombol buka kasus memakai peramban sistem setelah validasi URL. Tidak ada worker, login aplikasi, panggilan API, perekaman payload atau dispatch penulisan Coretax dalam PR ini.
4. Perbarui panduan desktop dan indeks dokumentasi. Jalankan tes sintetik sumber, self-test GUI sumber/beku dan paket Windows melalui GitHub. Kaitkan hasil dengan SHA PR. Uji perilaku menggunakan berkas sementara dan data sintetis, termasuk penyimpanan ulang, periode terbalik, URL luar cakupan, pembukaan draf rusak, dan penutupan jendela tanpa pekerja portal.

## Kriteria penerimaan

- Tools membuka satu jendela biasa yang dapat dimaksimalkan dan mengangkat jendela yang sudah ada saat dipilih lagi.
- Pilihan kertas kerja, pos dan uraian tetap terlihat sebelum Simpan. Simpan dan Buka Draf Lokal mempertahankan nilai dan urutan. Pembatalan dialog file atau kegagalan pembacaan tidak menghilangkan isian aktif.
- Pesan sukses Simpan menyatakan draf lokal tersimpan. Tindakan Coretax tetap dilakukan operator di peramban yang berwenang.
