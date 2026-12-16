# Optimisasi inventory bersama generator dan penghapusan KKP

Status: implementasi terpisah dari PR #460, berbasis main 866dbe4.
Lingkup: profil waktu dan optimisasi lokal yang tidak mengurangi batas
verifikasi, bukan perubahan semantik izin tulis.

## Bukti awal

Live deletion 43/43: 1.200,74 s sesudah konfirmasi, 43 case read
(199,81 s), 86 list read (404,45 s), 43 delete (205,92 s), serta
390,56 s di luar durasi evaluasi API. Belum diketahui bagian guard dan
parsing. PR #456 menghilangkan pembacaan redundan untuk baris generate
yang sudah ada, bukan pre/post read untuk baris create baru.

## P1 dan P3 - pengukuran

Tambahkan event agregat kkp.profile pada guard sebelum/sesudah tiap
route, JSON.parse respons dalam iframe, parse_rows di Python, dan
serialisasi kanonik + hash seluruh row penghapusan (satu agregat per
inventory). Tidak mencatat nilai payload atau hash. Lihat
docs/diagnostik.md untuk hubungan durasi nested dan cara membacanya.

Benchmark lokal sintetis pada laptop operator (30 iterasi per ukuran,
data fixture server_row, tanpa akses Coretax, tanpa sesi log aktif):

| Baris | Parse create median (ms) | Parse delete median (ms) | Fingerprint saja median (ms) |
| ---: | ---: | ---: | ---: |
| 43 | 0,131 | 0,534 | 0,321 |
| 150 | 0,471 | 2,076 | 1,300 |
| 500 | 1,742 | 6,959 | 4,157 |

Fixture kecil bukan ukuran payload live, tidak menyimpulkan biaya
server atau guard live. Ulangi pengukuran pada artifact PR dengan
batch generate dan delete yang memang sudah diizinkan operator.

## P2 - redundansi dan keputusan keselamatan

Untuk N perubahan, masing-masing pre-write dan post-write read
masih diperlukan (2N, di luar preview dan polling jika ada). Kandidat
menggunakan post-read sebelumnya akan mengurangi menjadi N+1;
pada N=43 hemat 42 list read, sekitar 197,4 s API pada rata-rata
4,70 s, *jika* aman. Tetapi post-read hanya snapshot saat itu, bukan
jaminan perubahan belum terjadi sebelum write berikutnya. Pre-read
menangkap perubahan setelah callback/progress atau aktivitas pengguna
lain, termasuk perubahan status/isi draft. Tes mutasi setelah create
pertama dan sebelum delete kedua memastikan tidak ada dispatch kedua.
Menghapus pre-read memperlebar jendela TOCTOU yang memang sudah ada
antara pemeriksaan dan write; post-read tidak dapat membatalkan delete.
Tidak ditemukan kontrak server conditional-write, revision/ETag, atau
transaksi yang mengikat snapshot pada aksi berikutnya. Karena itu tidak
mengurangi pemeriksaan jaringan pada PR ini.

Optimisasi lokal: deletion menggunakan Counter observed hasil
rekonsiliasi yang sama persis dengan expected, tidak menghitung ulang
pengurangan Counter. Setelah review, generator kembali menggunakan
baseline sebagai satu sumber kebenaran; indeks set terpisah tidak
sebanding dengan manfaat pada maksimum 500 baris. Tidak ada perubahan
pada fingerprint, urutan dispatch, retry, guard, atau otorisasi.

## P4 - bukti API bulk

AGENTS.md, spt_desktop/kkp_api.py (_ROUTES dan delete), dan tes kontrak
sumber mendokumentasikan satu POST workingpaper/delete per row dengan
OwnerDataRecordId scalar dari kontrol Hapus per row. Tidak ada kontrak
bulk yang terverifikasi pada sumber repo yang diperiksa. Ini bukan bukti
bahwa server tidak memilikinya. Intranet tidak diuji dengan route dugaan,
dan belum ada inspeksi asset UI live pada PR ini. Tahap berikutnya:
operator membuka UI yang sama melalui autentikasi normal, inspeksi
read-only kontrol dan asset frontend yang sudah dimuat untuk menemukan
kontrak bulk, tanpa mengirim write. Jika ada, verifikasi pemilihan
identitas, kondisi eligibility, per-row hasil, atomicity/partial failure,
Stop, dan rekonsiliasi pada desain terpisah sebelum penggunaan live.
Jangan mencoba mengirim array ke endpoint scalar.

## Acceptance

Synthetic browser tests menguji event JSONL aktual untuk create/delete
list, waktu numerik, count, tidak ada identitas/token, dan satu request.
Tes konkurensi memeriksa pemblokiran write berikutnya setelah inventory
berubah. CI dan profiling live perlu diverifikasi pada head terbaru.


## Follow-up review dan bukti live 16 Desember

Generate COMPLETE 61/61, 121,026 s sesudah konfirmasi, guard total
2,623 s (2,17%), API list 21,057 s dan API create 89,182 s.
Snapshot delete 16:22:32 WIB: 4/61 sudah direkonsiliasi, delete kelima
HTTP 200 dan pembacaan post-delete sudah mendapat HTTP 200 tetapi
guard setelahnya belum tercatat. Rata-rata 4 siklus 120,33 s; API case
20,33 s, list 19,68 s, delete 18,63 s; guard sebelum/sesudah sekitar
4,73/4,76 s per panggilan; fingerprint rata-rata 2,07 ms.
Bukti ini tidak menunjukkan hang atau retry, tetapi latensi API dan
RPC browser yang jauh lebih tinggi daripada sesi generate. Penyebab
transport/server/host spesifik belum diketahui. Jangan mengubah
proses live yang sedang berjalan atau mengurangi pemeriksaan untuk
mengatasi latensi tersebut.

Profiling tetap INFO untuk acceptance tanpa konfigurasi tambahan.
Review mengangkat risiko bounded queue: log generate lengkap 1.432
event berurutan tanpa dropped, dan snapshot deletion berikutnya
(16:23:08 WIB, 5 verified) 151 event berurutan tanpa dropped. Belum
ada bukti queue pressure pada kedua sesi; risiko jika beban logger
berbeda tetap ada. Periksa sequence/dropped pada setiap run.
Tes baru menutup jalur guard sebelum dan sesudah API yang menolak.
Consent generate mencatat jumlah baris rencana terkonfirmasi termasuk
baris Sudah ada (0 jika ditolak), bukan jumlah request create.


## Follow-up pemisahan latensi P1-P5

Snapshot live pada 16:27:12 WIB menunjukkan 7/61 deletion terverifikasi
dengan seluruh panggilan API yang selesai berstatus ok. Host saat
pengukuran: RAM bebas 1.334 dari 7.937 MB, CPU load 13%, 8 logical
cores. Snapshot tunggal tidak membuktikan tekanan RAM/CPU sebagai
penyebab. Jangan mengubah prioritas proses, browser, atau jaringan
saat job berlangsung.

P1/P2: ukur round-trip ElementHandle.evaluate di Python, waktu fungsi
binding di renderer, residual, cek route/Stop, dan cek status/URL frame.
Pembacaan sublangkah dicatat pada event guard yang sudah ada, tanpa
RPC tambahan. Semua pemeriksaan dan short circuit refusal dipertahankan.

P3: ukur Frame.evaluate round-trip di Python; dalam script yang sama
ukur total script, fetch sampai header, pembacaan body, dan total fetch
termasuk failure. Residual adalah selisih elapsed, bukan IPC murni.
Jangan menjumlahkan komponen nested; lihat docs/diagnostik.md.

P4: pencarian ulang kontrak source, riwayat commit KKP, dan nama asset
KKP/workingpaper/Coretax JS/HAR di Downloads tidak menemukan bukti
bulk yang baru. Tidak membuka atau menempelkan debugger pada browser
live yang sedang menghapus KKP. Belum ada asset frontend live yang
diperiksa; perlu inspeksi read-only pada sesi terpisah setelah job
selesai. Jangan menebak endpoint, mengirim array pada route scalar,
atau menguji write untuk menemukan kontrak.

P5: dengan 61 perubahan, menghapus pre-read setelah baris pertama
secara hipotetis mengurangi 122 menjadi 62 list read; berdasarkan
snapshot 19,68 s/list, 60 list read setara sekitar 1.181 s waktu API
saja. Namun pre-read mendeteksi perubahan bersamaan sebelum dispatch
kedua; tes create/delete yang ada membuktikan kebutuhan ini. Tanpa
conditional write/revision yang diverifikasi, tetap 2N pre/post
reads. Tidak menghapus guard yang mengikat setiap panggilan API.
Optimisasi aman berikutnya harus didasarkan pada hasil profil baru,
bukan pada mengorbankan revalidasi atau mengasumsikan bulk.

Acceptance: jalankan build baru pada batch generate/delete yang
diizinkan setelah job saat ini selesai; cocokkan event API dan guard,
bandingkan p50/p95/total residual versus fetch, serta cek dropped dan
sequence. Artifact lama tidak memuat pengukuran granular baru.
