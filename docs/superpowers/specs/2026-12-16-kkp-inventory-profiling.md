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


## Follow-up penjadwalan Chromium, konsolidasi RPC dan HTTP body

Live build 870c653 dihentikan 16:56:01 WIB, CANCELLED 3/51,
tanpa timeout atau refusal API pada run ini. Tiga siklus
terverifikasi 72,767 / 117,967 / 74,846 s. Setelah konfirmasi,
13 API selesai (4 case, 6 list, 3 delete), 26 guard selesai:
guard residual 93,371 s, renderer guard 0,0036 s; API residual
45,688 s, fetch 144,166 s, body await 95,209 s.
48 dari 51 pilihan belum dihapus berdasarkan 3 hasil verified;
preview baru tetap wajib sebelum konfirmasi.

P1: bundle Playwright runtime memuat default chromiumSwitches
--disable-background-timer-throttling,
--disable-backgrounding-occluded-windows, --disable-renderer-backgrounding.
Jangan menduplikasi flags atau mematikan sandbox. Benchmark sintetis
Edge lokal (venv Playwright 1.65.2, n=5 per mode, seluruh route
dipenuhi fixture lokal, sandbox aktif): median guard 1,42 ms headless
dan 1,62 ms headed; 3 RPC 8,26/9,18 ms, prototipe 1 RPC
5,48/6,33 ms. Kedua dokumen visible/focused. Tes jendela sintetis
CDP meminta normal/minimized; median guard 1,40/0,95 ms (n=10).
Keduanya masih melaporkan visible/focused; minimization/occlusion
yang sebenarnya tidak terbukti oleh tes ini. Tidak mereproduksi
latensi detik live; lingkungan dan runtime production berbeda.
Tambahkan observasi pasif visibility dan focus pada awal/akhir
API, tanpa mengubah prioritas proses, flag launch, atau focus user.

P2: prototipe TEST-ONLY pada fixture sintetis memeriksa original
ElementHandle, route parent, URL child, dan binding sebelum/sesudah
fetch child dalam satu RPC. Tes menolak duplicate iframe dan
perubahan route sebelum request. Potensi teoritis 2 RPC guard
lebih sedikit per API (8 per siklus 4 API), tetapi perubahan realm
eksekusi, cancellation dan refusal setelah dispatch harus dikaji.
Belum diaktifkan pada production, bahkan read route; jangan
menyatakan kontrak Coretax sudah terverifikasi. Production masih
menggunakan guard sebelum/sesudah dan frame.evaluate seperti semula.

P3: perlu membedakan transfer body dari keterlambatan scheduling
atau text decoding. Tambahkan observasi Resource Timing pasif
dengan korelasi unik kandidat URL internal, initiator fetch dan
rentang waktu, tanpa URL/isi respons pada log. responseChars
bukan byte; encoded/decoded byte hanya bila tersedia. TTFB tidak
identik dengan waktu server; bodyAwaitResidual bukan CPU murni.
Bila resource entry tidak tersedia/ambigu, laporkan status tanpa
angka buatan. Tidak ada request atau RPC tambahan.

P4: source, kontrak scalar OwnerDataRecordId dan history tetap
tidak memberi bukti bulk. Sesi live sudah ditutup; belum ada
frontend terautentikasi untuk inspeksi read-only. Jangan menebak
endpoint, menguji write, atau mengirim ulang data lama.
P5: fingerprint/parsing masih milidetik; tidak ada optimisasi
yang layak atau perubahan rekonsiliasi.

Acceptance berikut: preview baru, pilih batch yang dimaksudkan;
bandingkan visibility/focus, resource_state, body network vs
body-await residual, guard residual dan API residual; evaluasi
apakah pola berubah antar kondisi browser. Catat incomplete
atau unmatched resource timing secara eksplisit.


## Pilot konsolidasi read-only

Sinkronisasi main e75f71a (#459) memindahkan transport browser
ke coretax_portal_request.py. Konflik profiling diselesaikan
dengan satu shared script; profil hanya ketika request.profile
tepat true, rawResponse SPT tetap memakai kontrak #459.

Pilot SPT_KKP_COMBINED_READ_RPC=1 default OFF, hanya empat route
read-only (case/list/reference/period). Tetap gunakan original
ElementHandle; Python mengecek Stop, cached parent/URL/detached
sebelum dan sesudah RPC. Renderer mengecek route parent dan
binding serta child URL, mempertahankan identitas dokumen,
menjalankan shared transport dengan primitive child window
dan memeriksa ulang sebelum menerima respons. Tidak ada dynamic
eval, injeksi script element atau token yang keluar dari browser.
Write/context tetap pada jalur lama dan tidak ada fallback
otomatis saat pilot menolak. Revalidasi inventory/case dan
rekonsiliasi batch tidak berubah.

Tes synthetic real Edge membandingkan method, body, authorization,
request_from, languageid, checksum, Origin/Referer, dan hasil
pada semua tujuh route; memastikan tiga write route tidak memilih
pilot; menolak duplicate/route change sebelum/sesudah RPC, token
hilang/kedaluwarsa, Stop dan bounded list retry. Tidak melakukan
live request. Sebelum opt-in live, uji preview/katalog read-only
tanpa konfirmasi penghapusan. Mode log combined_read memisahkan
hasil pengukuran dari legacy. Untuk penghapusan normal, pilot
tetap OFF sampai acceptance read-only terverifikasi.


## Acceptance dan default combined read

Live exact build f2262898 (PR head bf35664), headless, 45/45
terhapus COMPLETE, inventory 0, exit 0, 27,192 s setelah consent.
183 API HTTP200/ok, 180 setelah consent: 135 combined read,
45 legacy delete; no retries, no dropped events or sequence gaps.
Legacy delete guards juga cepat, sehingga perbandingan lintas
sesi tidak mengisolasi efek konsolidasi.

Benchmark A/B sintetis di laptop kantor dengan runtime production
Python 3.14.8, Playwright 1.66.0, Edge 159.0.4402.55, sandbox on,
headless, visibility visible, focus false. Tiga browser independen;
dalam masing-masing browser, same context/page/iframe dan fixture,
3 pasangan warmup per route, lalu 20 pasangan per route dengan
urutan AB/BA bergantian, 60 pasangan per route (240 total,
480 API terukur). Semua request dipenuhi fixture atau diblokir;
service workers blocked. Tidak ada live request. Fixture chars:
case 51410, list 58535 (45 baris), reference 155567, period 895.
Ukur end-to-end _call termasuk guard; periksa method, body, header
Authorization/request_from/languageid/X-DGT-CODE/Origin/Referer
dan hasil identik tiap pasangan. Median legacy/combined (ms):
case 9,495/7,559 (-20,40%), list 16,515/13,130 (-20,49%),
reference 15,555/13,015 (-16,32%), period 6,831/4,764 (-30,26%).
P95 legacy/combined (ms): 12,683/9,669; 23,111/16,069;
19,272/15,640; 9,098/6,771. Combined menang 224/240 pasangan.
Semua median per route membaik pada tiap putaran.
Benchmark ini tidak mereproduksi throttle live yang lambat
dan bukan A/B terhadap server Coretax.

Aktifkan combined read secara default setelah bukti live dan
benchmark di atas. Override SPT_KKP_COMBINED_READ_RPC=0 memilih
legacy, =1 memilih combined, nilai lain tidak diteruskan
oleh worker_environment dan tidak mengubah default.
Tidak ada fallback otomatis, tidak menggabungkan write atau
mengurangi pembacaan inventory, tidak mengubah consent/retry.
