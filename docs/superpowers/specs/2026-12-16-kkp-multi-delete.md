# Pemilihan jamak penghapusan KKP

Status: catatan desain retrospektif untuk PR #460; belum di-merge.
Permintaan operator memperluas pemilihan dari satu draf ke beberapa draf
atau semua draf yang memenuhi syarat. Perubahan AGENTS.md disengaja untuk
mencerminkan cakupan tersebut; tidak memperluas jenis aksi Coretax lain.

## Kontrak keselamatan

- Daftar tetap terikat pada satu kasus Audit, wajib pajak yang sama,
  status draf yang diizinkan, identitas valid, dan kombinasi unik.
- Checklist Pilih Semua KKP memilih baris pratinjau yang memenuhi syarat, bukan
  seluruh KKP di Coretax. Tidak ada penghapusan saat pemilihan.
- Konfirmasi default Tidak menunjukkan jumlah pilihan. Jawaban memuat
  indeks unik yang valid dan digest pratinjau; worker mengikatnya ke
  identitas asli. Tidak ada wildcard atau konfirmasi implisit.
- Urutan stabil; sebelum setiap penghapusan, verifikasi ulang kasus dan
  inventaris lengkap. Kirim satu permintaan dan rekonsiliasi tepat satu
  pengurangan yang diharapkan. Tidak ada retry otomatis untuk hasil
  penghapusan yang belum pasti.
- Pada perubahan inventaris, penolakan, ketidakpastian atau Stop, jangan
  lanjutkan baris berikutnya. Pertahankan jumlah penghapusan terverifikasi;
  baris berikutnya yang belum pasti harus diperiksa operator.
- COMPLETE hanya jika semua pilihan terverifikasi. Log hanya agregat,
  tanpa ID, isi KKP, atau data wajib pajak.

## Bukti dan batas penerimaan

Live penghapusan tunggal lulus pada build 4d7998a. Live pratinjau build
fbaa1b0 menemukan 61 dari 61 baris eligible; tidak menghapus baris.
Tes sintetis mencakup semua pilihan, subset, digest usang, indeks
duplikat, penolakan dan perubahan inventaris setelah penghapusan pertama,
serta pelaporan progress/terminal. Live penghapusan jamak build fbc3b9a lulus untuk batch 3/3 dan 43/43,
masing-masing dengan terminal COMPLETE, exit 0, dan semua API delete HTTP 200.
Rincian waktu tercatat di docs/diagnostik.md.
