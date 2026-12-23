# Pemeriksaan auto-clean saat startup GUI

**Status: implemented dan di-merge pada PR #345; perilaku output-hilang
diperbarui oleh PR #407.**

## Latar historis

Baseline historis pada `origin/main` (`4567dd5`): satu-satunya pemicu
auto-clean adalah
`JobController._finish()` (`spt_desktop/controller.py:325-339`), yaitu setelah
worker selesai. `App.__init__()` (`spt_desktop/app.py:257-260`) hanya menjadwalkan
`_refresh_storage()`, yang bersifat read-only. Jika aplikasi dibuka ulang dalam
keadaan sudah ada job lama yang memenuhi syarat (misalnya worker pernah gagal
dimulai atau aplikasi ditutup sebelum `worker.finished`), tidak ada pemeriksaan
auto-clean sampai jobs baru selesai.

## Perilaku yang diimplementasikan

Usulan berikut diimplementasikan pada PR #345; perilaku output-hilang
mengikuti pembaruan PR #407.

1. Setelah jendela GUI dibangun, App menjadwalkan satu pemeriksaan auto-clean
   asynchronous pada event loop Tk. Pemeriksaan hanya berjalan untuk App yang
   benar-benar memiliki `JobController` (bukan self-test dengan controller
   sintetik).
2. Thread **non-daemon** memanggil `prune_published_jobs(workspace, downloads,
   keep_jobs, exclude=<job aktif>)`. `keep_jobs == 0` melewati pemeriksaan.
3. Kegagalan mendapatkan folder Downloads atau kesalahan OSError/ValueError/
   TypeError/RuntimeError ditelan dengan aman: startup tidak boleh gagal karena
   housekeeping, dan tidak ada status job yang diubah.
4. Tidak ada penghapusan PARTIAL/FAILED, tidak ada penghapusan job aktif, dan
   tidak ada dialog/konfirmasi baru. `prune_published_jobs` tetap melakukan
   verifikasi seal + batas retensi yang sama: output publikasi yang masih ada
   diverifikasi byte-per-byte terhadap klaim seal, sedangkan output yang sudah
   hilang harus lolos verifikasi ketiadaan dan ancestry sebelum penghapusan.
5. Inventory manual (`inspect_job_storage`) tetap read-only saat startup.
6. `_dispose()` **tidak** melakukan join pada thread Tk; menutup jendela tetap
   responsif. Karena thread non-daemon, proses tetap menunggu sampai
   `prune_published_jobs()` selesai; tidak ada proses yang keluar di tengah
   `_remove_tree()`.

## Yang tidak berubah

- Verifikasi publikasi, batas `run.json` bersama 128 MiB
  (`RUN_JSON_MAX_BYTES` / `_MAX_RUN_BYTES`), batas terpisah 128 KiB seal dan
  2 KiB terminal marker, `keep_jobs`, dan segel tidak dilonggarkan. Hanya job
  privat yang dihapus sesuai aturan retensi dan guard; Downloads tidak pernah
  dihapus.
- Job bersegel COMPLETE yang kehilangan folder publikasi tetap dapat dihapus
  setelah skema seal, hash `run.json`, digest pohon sumber, klaim file,
  keamanan path dan fingerprint seal/`run.json` diverifikasi ulang, termasuk
  validasi ulang ketiadaan/ancestry segera sebelum penghapusan pertama. Job
  dengan output yang masih ada wajib cocok byte-per-byte dengan klaim seal;
  bukti yang ada tetapi tidak lolos verifikasi tetap dilindungi.
- Event diagnostik `jobs.prune_attempt` dan hitungan `jobs.incomplete_cleanup`
  dicatat oleh PR #346.

## Pengujian

Tes GUI sintetik:
`test_gui_close_does_not_block_on_startup_prune` memastikan `_dispose()`
kembali cepat saat thread startup non-daemon masih berjalan (`daemon is
False`), lalu tes melepas worker dan melakukan join secara terpisah. Startup
dengan controller milik sendiri memanggil `prune_published_jobs` tepat sekali
dengan `keep_jobs` dan `exclude` yang benar; `keep_jobs == 0` tidak
memanggilnya; self-test dengan controller injeksi tidak memanggilnya;
`delete_incomplete_jobs` tidak pernah dipanggil saat startup. Hosted CI tetap
menjadi otoritas seluruh shard.
