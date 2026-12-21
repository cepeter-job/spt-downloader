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

Pemeriksaan browser membaca halaman, struktur formulir dan daftar pilihan yang bisa dibuka tanpa mengubah nilai. Tambah Data, Edit, Hapus, Atur Ulang, Simpan, Create Word, Sign dan Lanjut tidak dijalankan. Tombol submit hanya membuktikan awal aksi Simpan. Metode HTTP, URL, format payload, versi rekaman, validasi, respons gagal/berhasil dan mekanisme baca ulang tidak dibuktikan.

Kode pada basis PR menyediakan API tulis yang ditinjau untuk KKP. [Kontrak KKP](../../contracts/kkp.md) dan [aturan akses](../../../AGENTS.md) membatasi pengecualian itu pada alur KKP. Program Pemeriksaan tidak memiliki pengecualian tersebut. Integrasi langsung memerlukan perubahan kontrak oleh pemilik proyek dan bukti dari kasus uji yang diotorisasi. Bukti yang diperlukan mencakup metode dan payload Simpan, pengikatan kasus/subproses/komponen, revisi, pilihan dan kode asli, pembuktian bahwa Simpan tidak memajukan alur, penanganan hasil tak pasti dan baca ulang rekaman yang sama. Tidak ada endpoint atau skema request yang ditetapkan dari pengamatan ini.
