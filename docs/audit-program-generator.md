# Audit Program Generator

Buka **Tools → Audit Program Generator**. Jendela Tk nontransient ini dapat
dimaksimalkan dan memakai tema desktop yang sama dengan Coretax KKP Generator.

## Nilai awal

Saat jendela dibuka, editor mengisi nilai awal berikut:

- **Versi Dokumen**: `Normal`.
- **Tujuan Pemeriksaan**: `Menguji Kepatuhan` (satu pilihan yang tersedia).
- **Masa dan Tahun Pajak Awal/Akhir**: `TTTT-01` dan `TTTT-12` dari tahun pada
  formulir utama, atau tahun berjalan bila tahun utama tidak valid. Kedua isian
  tidak dapat diubah.
- **Kertas Kerja**: seluruh 14 kertas kerja terpilih secara awal dan pilihan
  tidak dapat diubah.
- **Pos dan Uraian** serta **Catatan Pendukung**: kosong.

Ini sejalan dengan Coretax KKP Generator yang memakai bulan awal `01`, bulan
akhir `12`, dan tahun dari formulir utama/tahun berjalan. Nilai awal hanya
mengisi draf lokal; operator tetap dapat mengubah isian lain sebelum menyimpan.

## Fungsi antarmuka

### Kepala jendela dan status

- **Teks cakupan** menjelaskan bahwa **Simpan Template** menulis isian editor ke
  JSON lokal, **Muat Data dari Coretax** membaca formulir Program Pemeriksaan,
  dan **Simpan** aktif setelah data live dimuat. Penyimpanan ke kasus tetap
  dilakukan melalui formulir resmi Coretax.
- **Baris status** menampilkan pesan validasi, hasil simpan/buka draf, progres
  pemuatan live, permintaan login, dan alasan penolakan yang tetap.

### Tab Kasus dan Kertas Kerja

- **Tautan Alur Kasus Coretax**: hanya menerima tautan HTTPS
  `case-management/id-ID/case-routing/{uuid}` yang sudah diperiksa. Tautan ini
  mengikat kasus untuk pemuatan live dan validasi draf. Mengubah tautan setelah
  pemuatan live berhasil membatalkan status data live dan menonaktifkan
  **Simpan** sampai pemuatan berikutnya berhasil.
- **Versi Dokumen**: pilihan `Normal`, `Perubahan`, dan `Perubahan Selanjutnya`.
  Nilai awal `Normal`. Versi adalah metadata draf; pemuatan live hanya menerima
  profil `Normal`/`COMPLIANCE` yang didukung jalur baca.
- **Tujuan Pemeriksaan**: pilihan `Menguji Kepatuhan`. Nilai awal sudah terisi.
- **Masa dan Tahun Pajak Awal/Akhir**: format `TTTT-BB`. Nilai awal terisi dan
  tidak dapat diubah. Periode akhir harus sama atau setelah periode awal.
- **Kertas Kerja**: daftar pilihan ganda 14 kertas kerja. Seluruh pilihan terisi
  secara awal dan tidak dapat diubah. Pilihan menentukan kertas kerja yang boleh
  dipakai oleh setiap pos. Urutan pilihan dipertahankan saat draf disimpan dan
  dibuka kembali.

### Tab Pos dan Uraian

- **Tabel pos** menampilkan kolom Kertas Kerja, Jenis SPT, dan Pos SPT.
- **Tambah Pos** membuka dialog pos. Dialog meminta kertas kerja yang sudah
  dipilih, Jenis SPT, Pos SPT, Tujuan Pengujian, Metode Pemeriksaan, Teknik
  Pemeriksaan, Prosedur Pemeriksaan, dan Penanggung Jawab. **Terapkan**
  memvalidasi lalu menambah atau mengganti baris; **Tutup** atau `Escape`
  membatalkan tanpa mengubah daftar.
- **Ubah Pos** aktif hanya saat satu baris dipilih. **Hapus Pos** menghapus
  baris terpilih. Keduanya dinonaktifkan saat dialog pos masih terbuka atau
  pemuatan live sedang berjalan.
- **Teknik Pemeriksaan** menerima beberapa teknik yang dipisahkan titik koma
  atau baris baru. Label dan kode yang dikenal dapat dipakai; kode yang tidak
  dikenal ditolak saat pemetaan payload.

### Tab Catatan Pendukung

- **Pemahaman Proses Bisnis Wajib Pajak**, **Rencana Buku, Catatan, dan Dokumen
  yang Akan Dipinjam**, dan **Catatan Lampiran** adalah catatan lokal draf.
  Ketiganya tidak dikirim oleh pembentuk payload; baris asli dari Coretax tetap
  dipertahankan saat payload disusun. Pemuatan live tidak mengisi catatan lokal.

### Tombol bawah

- **Simpan Template**: menggantikan tombol **Buka Draf Lokal**. Tombol ini
  memvalidasi isian editor lalu menulis nilai yang sedang tampil ke berkas JSON
  template. Tautan kasus, kertas kerja, dan pos boleh kosong; nilai yang diisi
  tetap harus valid. Template tidak mengubah data Coretax.
- **Muat Data dari Coretax**: memvalidasi tautan kasus, meminta konfirmasi bila
  ada perubahan belum disimpan, lalu menjalankan worker milik aplikasi. Worker
  memakai pengaturan **jalankan proses sedot di background**: bila aktif,
  browser berjalan headless; bila nonaktif, browser terlihat. Worker login
  melalui sesi aplikasi, mengikat halaman kasus dan iframe formulir, membaca
  rekaman melalui jalur baca yang ditinjau, lalu mengirim satu draf tervalidasi
  ke editor. Tidak ada panggilan tulis Coretax. Saat berjalan, tombol
  **Hentikan Proses** muncul dan kontrol editor, termasuk isian kasus,
  dinonaktifkan sampai selesai. Draf ditahan sementara dan baru diterapkan
  setelah bukti terima cocok dan worker melaporkan terminal `COMPLETE` tanpa
  Stop; kegagalan, pembatalan, atau Stop mempertahankan draf sebelumnya.
- **Sync Data Coretax**: memvalidasi tautan kasus lalu menjalankan worker
  `audit_program` dengan mode `sync_catalog` dan pengaturan browser/background
  yang sama dengan pemuatan live. Worker hanya memanggil jalur baca referensi
  yang ditinjau, menyimpan katalog keterangan lengkap ke berkas ruang kerja
  `audit-program-catalog.json`, dan tidak mengirim draf atau penulisan Coretax.
  Editor memuat ulang katalog hanya setelah terminal `COMPLETE` tanpa Stop;
  kegagalan, pembatalan, atau Stop mempertahankan katalog sebelumnya. Katalog
  bawaan ada di `resources/audit-program-catalog-default.json`.
- **Simpan**: hanya aktif setelah **Muat Data dari Coretax** berhasil memuat
  data sekali untuk tautan kasus yang sama. Tombol ini memvalidasi draf,
  meminta lokasi berkas JSON, lalu menulis draf secara atomik. Tombol ini tidak
  menulis ke Coretax.

## Batas data live

Pemuatan live memetakan versi `Normal`, tujuan `COMPLIANCE`, periode
`TTTT-BB`, pilihan kertas kerja, serta baris rencana dan uraian Normal ke draf
editor. Kedua daftar pilihan kertas kerja harus sama; kode yang dikenal
dipetakan kembali ke label tampilan, kode yang tidak dikenal ditolak. Koleksi
rencana atau uraian Normal yang tidak kosong untuk kertas kerja yang tidak
dipilih juga ditolak agar pemetaan tidak diam-diam kehilangan baris. Baris pos
umum, baris perubahan, identitas wajib pajak, lampiran, dan catatan lokal tidak
diubah oleh pemetaan ini. Payload **Simpan** Coretax tetap dibangun hanya dari
rekaman yang dimuat dan menimpa field draf yang ditinjau. Kontrak
[Audit Program](contracts/audit-program.md) mengizinkan satu panggilan
**Simpan** Coretax yang sempit; jendela desktop masih menyimpan draf lokal
sampai aksi Simpan langsung beserta konfirmasinya dipasang dan diuji.
[Analisis Coretax](superpowers/reports/2026-12-21-audit-program-coretax.md)
· [Rencana](superpowers/plans/2026-12-21-audit-program-generator.md)
