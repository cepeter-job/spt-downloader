# Auto-clean untuk job bersegel yang outputnya sudah dihapus operator

**Status: usulan + implementasi pada PR ini; belum di-merge.**

## Latar dan bukti

Di satu host operator (`keep_jobs = 10`), terdapat 27 job privat dan 17
kandidat di luar retensi terbaru-10: 15 job COMPLETE bersegel dan 2 job lama
tanpa seal. Kedua pemicu auto-clean (saat startup GUI dan setelah worker
selesai) tercatat berjalan, tetapi keduanya mencatat
`jobs.prune_attempt` dengan `reason=no_eligible_candidates`, `removed=0`, dan
`eligible=0`. Seluruh 15 kandidat bersegel tidak lagi memiliki folder output
publikasi di Downloads (operator sudah memindahkan/menghapusnya), termasuk
job bersegel yang masih dalam retensi.

Penyebabnya adalah klasifikasi `_eligible()` di `job_pruning.py`: job
bersegel yang outputnya sudah tidak ada dikembalikan sebagai `_ABSENT`
setelah verifikasi seal/pohon sumber, lalu loop prune melewatkannya tanpa
pernah menghapus. Klasifikasi itu memang disengaja pada perubahan
sebelumnya ("absent evidence must never authorize a deletion", lihat
`test_sealed_job_with_missing_output_is_absent_not_a_failure` sebelum PR
ini), tetapi akibat praktisnya auto-clean tidak akan pernah berjalan pada
host yang secara rutin membersihkan folder Downloads: job yang outputnya
sudah dihapus operator justru adalah job yang paling aman dibersihkan
salinan privatnya. Tidak ada jalur UI lain untuk menghapusnya: pratinjau
manual hanya menghitung job `_ELIGIBLE`, dan pembersihan manual
PARTIAL/FAILED menolak job bersegel COMPLETE.

Bukti kedua: satu job COMPLETE terbaru pada host yang sama tidak memiliki
seal sama sekali, dan kegagalan pembuatan seal sebelumnya ditelan diam-diam
oleh worker (`except Exception: pass` di sekitar `seal_completed_job`)
sehingga penyebabnya tidak terlihat di log mana pun.

## Perilaku yang diusulkan

1. Outcome verifikasi keempat `_OUTPUT_GONE`: skema seal, identitas job,
   hash `run.json`, klaim file, keamanan path output, digest pohon sumber,
   dan fingerprint seal/`run.json` pasca-hash semuanya diverifikasi ulang
   dengan jalur otoritatif yang sama; hanya keberadaan folder output yang
   tidak ada. Job privat kemudian eligible untuk dihapus oleh jalur
   otomatis maupun manual (pratinjau dan eksekusi setuju), dan dihitung
   pada counter baru `output_gone` di `jobs.prune_attempt`. Folder output di
   Downloads tidak pernah disentuh oleh pruning. Ancestry output yang masih
   ada dipin di bawah `DirectoryGuard` pemanggil (ditahan sampai penghapusan
   selesai) dan ketiadaan output diperiksa ulang setelah digest pohon sumber
   dan fingerprint seal/`run.json`; output yang dibuat ulang selama
   pemeriksaan ditolak fail-closed. Batasan sisa yang disengaja: path yang
   tidak ada tidak dapat dipin, sehingga pembuatan leaf setelah pemeriksaan
   ulang terakhir tidak dapat disingkirkan sepenuhnya dari penulis eksternal;
   ancestry yang ada tidak dapat ditukar ke direktori lain tanpa ditolak.
   Pemeriksaan yang sama diulang di dalam `_remove_tree` setelah
   perbandingan inventaris final dan tepat sebelum mutasi pertama (callback
   `before_first_delete` khusus jalur output-hilang): pemindaian/hash kedua
   di dalam `_remove_tree` sama sekali tidak boleh membuka jendela baru;
   output yang dibuat ulang atau ancestry redirect yang baru muncul pada
   titik itu menolak penghapusan dan pohon privat dibiarkan utuh.
   Pemeriksaan batas tersebut terikat pada fingerprint seal dan Path output
   yang ditangkap `_eligible` dari seal yang memverifikasi penghapusan;
   pembacaan declaration segar yang tidak terikat tidak pernah dipercaya,
   dan seal yang diganti setelah perbandingan inventaris final (termasuk ke
   path hilang lain) ditolak sebelum mutasi apa pun.
2. Job pra-seal tetap `_ABSENT`, tidak pernah dihapus, bukan kegagalan, dan
   kini dihitung pada counter baru `no_seal`. Bukti yang ada tetapi tidak
   lolos verifikasi (seal rusak/diganti, pohon sumber berubah, ancestry
   dialihkan, fingerprint bergeser) tetap `_REFUSED` dan dilaporkan sebagai
   `verification_failed`.
3. `jobs.prune_attempt` mencatat `output_gone` dan `no_seal` pada semua
   jalur keluar (termasuk `disabled`, `no_candidates`, dan kegagalan luar),
   sehingga alasan nol penghapusan dapat dibaca langsung dari log.
   `output_gone` menghitung kandidat yang lolos verifikasi lewat jalur
   output-hilang (subset `eligible`) pada saat verifikasi, bukan penghapusan
   yang berhasil; penghapusan yang gagal setelah verifikasi tetap
   menghitungnya dan alasan agregat menjadi `verification_failed`.
4. Kegagalan pembuatan seal kini tercatat sebagai `jobs.seal_failed` pada
   level `WARNING` dengan enum `reason` tetap: `ineligible`,
   `run_not_object`, `run_mismatch`, `recovery_present`,
   `downloads_mismatch`, `no_published_files`, `target_escape`,
   `missing_resume`, dan `error`. Untuk `error`, hanya ringkasan tipe error
   diagnostics yang ikut; tidak ada ID job, path, atau pesan bebas.
   `seal_completed_job()` tetap mengembalikan `False` untuk semua kegagalan
   dan tidak pernah menggantikan hasil ekspor yang sudah terverifikasi.

## Yang tidak berubah

- Job tanpa seal, PARTIAL/FAILED, recovery-bearing, aktif, tidak dikenal,
  terkunci, atau dialihkan tetap dilindungi; batas retensi newest-N dan
  pengecualian job aktif sama.
- Jalur pembersihan manual PARTIAL/FAILED tidak diubah dan tetap tidak
  pernah menyentuh job bersegel.
- Output publikasi yang masih ada wajib cocok byte-per-byte dengan klaim
  seal; perubahan apa pun tetap penolakan.

## Pengujian

Tes offline yang diperbarui/ditambahkan pada PR ini: job bersegel dengan
output hilang kini terhapus (termasuk seluruh subtree output yang hilang),
pratinjau dan eksekusi setuju untuk output hilang, output yang dibuat ulang
selama hashing ditolak fail-closed, ancestry output yang dipin tidak dapat
diganti selama pemeriksaan (Win32), output yang dibuat ulang atau ancestry junction
yang baru muncul selama hash kedua di dalam `_remove_tree` ditolak sebelum
mutasi pertama dengan pohon privat tetap utuh, kontrak konfirmasi manual
`allowed_ids=preview['candidate_ids']` dengan kandidat yang baru eligible
setelah pratinjau tetap tidak tersentuh, counter `output_gone` tetap
dihitung saat penghapusan gagal, counter
`output_gone`/`no_seal` pada `jobs.prune_attempt`, dan setiap alasan
`jobs.seal_failed` termasuk jalur galat internal serta jalur sukses tanpa
event. Keluarga tes penolakan output-hilang yang sudah ada (seal rusak,
identitas salah, path kabur, pohon rusak, ancestry dialihkan) tetap
dipertahankan. Hosted CI tetap menjadi otoritas seluruh shard.
