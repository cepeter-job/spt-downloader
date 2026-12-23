# Arsitektur dan kontrak yang harus dipertahankan

[Kembali ke dokumentasi](README.md)

Aplikasi memiliki mesin capture/export yang dipakai bersama oleh CLI dan desktop. Desktop menambahkan pengelolaan runtime, kredensial, kepemilikan proses, progres, dan publikasi ke Downloads. Perubahan antarmuka tidak boleh memperluas kewenangan mesin capture.

## Peta modul

Untuk menelusuri fungsi dan tes saat mulai mengubah kode, gunakan [peta kode](peta-kode.md).
Bagian ini menjelaskan tanggung jawab modul; bagian berikutnya menetapkan kontraknya.

| Modul | Tanggung jawab |
| --- | --- |
| `coretax.py` | Entry point CLI, autentikasi manual CLI, orkestrasi, verifikasi set workbook, staging, dan rollback publikasi lokal. |
| `coretax_browser.py` | Inventaris daftar, pengamatan respons UI, pemeriksaan origin/identitas, navigasi View, paginasi, serta checkpoint detail. |
| `coretax_resume.py` | Manifest pilihan desktop terikat hash inventaris/scope/urutan/mode; pemulihan CLI tanpa memperluas pilihan. |
| `coretax_inventory.py`, `coretax_json_capture.py` | Bukti filter periode dan katalog, serta pengamatan/penyimpanan respons JSON yang terikat pada record dan percobaan capture. |
| `coretax_exporter.py` | Validasi scope dan nilai, deduplikasi ID, susunan workbook, serta tautan relatif. Tidak membuka browser. |
| `coretax_json.py`, `coretax_masa_json.py` dan modul observer/projection terkait | Binding respons native ke identitas/scope dan proyeksi form; kelayakan diperiksa terpisah dari pilihan mode. |
| `coretax_masa_templates.py`, `coretax_pph21.py`, `coretax_badan_template.py` | Renderer template terverifikasi, angka moneter dan aturan tampilan per jenis/form. |
| `coretax_attachments.py`, `coretax_financial_post.py`, `coretax_pdf.py` | Penemuan href/kontrol PDF yang didukung, POST dokumen yang sudah ada, unduhan terbatas, deklarasi, serta verifikasi byte melalui stream yang tetap dipegang. |
| `spt_gui.py`, `spt_desktop/app.py` | Entry point dan GUI Tkinter, pengaturan, tombol, serta self-test source/frozen. |
| `spt_desktop/controller.py`, `events.py` | Protokol progres/terminal, otorisasi start, Stop, dan pemrosesan event pada thread GUI. |
| `spt_desktop/interaction.py` | Permintaan/jawaban pilihan SPT dan penggantian hasil yang terikat pada job; payload privat terpisah dari sinyal stdout/stdin. |
| `spt_desktop/runtime.py` | Pemilihan interpreter, resource worker eksplisit, fingerprint, setup dependensi, dan verifikasi kesiapan. |
| `spt_desktop/worker.py` | Proses terisolasi untuk autentikasi dan capture/export. |
| `spt_desktop/faktur.py` | Pencarian Appportal per bulan dan peran, binding hasil HTML, unduhan CSV portal, serta audit kelengkapan. |
| `spt_desktop/auth.py`, `credentials.py` | Login pada form yang diperiksa, challenge manual, serta Windows Credential Manager berbasis origin. |
| `spt_desktop/windows.py` | Instance lock dan Windows Job Object untuk kepemilikan pohon proses. |
| `spt_desktop/profile_lifecycle.py` | Profil login sementara dengan penanda identitas dan lease proses; pembersihan konservatif setelah proses berakhir. |
| `spt_desktop/paths.py`, `output.py`, `output_windows.py` | Known Folders, pemeriksaan folder/handle native, verifikasi salinan, serta publikasi Excel dan PDF ke Downloads. |
| `spt_desktop/diagnostics.py`, `diagnostic_store.py` | Event diagnostik dengan field yang diizinkan, antrean terbatas, serta berkas log berotasi. |
| `spt_desktop/build_info.py`, `publication_recovery.py` | Identitas build publik yang divalidasi dan journal pemulihan publikasi privat sebelum pemindahan output. |
| `scripts/ci_route.py`, `ci_tests.py`, `ci_artifact.py` | Routing CI, bukti cakupan tes per runner/shard, dan pemeriksaan isi/hash artifact distribusi. |
| `build_desktop.py` | Paket GUI tipis, bundel `uv`, allowlist resource, dan pemeriksaan executable hasil build. |

GUI memakai stdlib/Tkinter dan tidak mengimpor Playwright atau openpyxl ke prosesnya. Worker memasang dependensi pada runtime terisolasi. `WORKER_FILES` merupakan allowlist eksplisit; modul worker baru harus ditambahkan di sana bersama tes kontraknya. Jangan menggantinya dengan penyalinan direktori rekursif, karena checkout dapat berdampingan dengan profil, hasil, atau environment lokal.

## Coretax KKP Generator

Tombol alat ringkas di jendela utama membuka form batch terpisah dan memakai
pilihan browser, mode browser, dan akun Satu Kemenkeu dari Pengaturan. URL kasus dikirim lewat stdin worker.
Worker memverifikasi sesi sebelum membuka URL Komponen yang Disematkan, lalu
mengikat iframe daftar `closing-conference` milik kasus dan komponen yang sama
serta menunggu tombol **Buat Kertas Kerja** sebagai tanda komponen siap.
Tombol itu tidak pernah diklik. Sejak 14 Desember 2026 seluruh pembacaan dan
pembuatan memakai API working-paper Coretax sendiri (`spt_desktop/kkp_api.py`)
di dalam iframe tersebut dengan sesi operator; token tidak pernah keluar dari
halaman. Jalur lama yang mengisi formulir dan mengklik **Membuat** sudah
dihapus.

Katalog bawaan berisi label hasil pembaruan referensi Coretax untuk kelima
jenis SPT (Badan Rupiah, Badan Dolar, PPh 21/26, Unifikasi, dan PPN) dan
langsung tersedia pada profil baru. Jika ada beberapa jenis kertas
kerja atau objek, operator memilih secara eksplisit; tidak ada pilihan jamak
Unifikasi otomatis. Data lokal yang sah tetap menggantikan daftar bawaan per
jenis SPT; pilihan yang masih sah dipertahankan saat memuat ulang. Tombol **Update Jenis KKP SPT Coretax** di jendela KKP
menggunakan URL Komponen yang Disematkan yang sama dan membaca data referensi
untuk semua jenis SPT yang didukung dengan filter yang sama seperti formulir.
Katalog berhasil dimuat ulang tanpa meninggalkan jendela KKP; pembaruan gagal
mempertahankan katalog sebelumnya. **List KKP yang Sudah Ada** membaca
inventory lengkap kasus yang terikat pada wajib pajak, termasuk baris yang
tidak memenuhi syarat penghapusan, lalu menampilkan label di panel kanan.
Mode list tidak menjalankan create, context update atau delete, tidak meminta
persetujuan tulis, dan tidak menggunakan filter periode/pilihan SPT.
Daftar kosong adalah hasil sukses yang sah. Hanya caption yang lewat kanal
privat job dengan receipt terikat digest; tidak ada ID sumber atau payload
di stdout/log. Preview dibersihkan jika pengambilan gagal atau URL berubah.
Saat jenis pajak belum tercantum di katalog, pilihannya diambil dari data
referensi saat menyiapkan pratinjau. Pilihan SPT tampil di kiri dan daftar
pratinjau serta hasil tetap di kanan.

Pratinjau memuat satu baris Badan untuk rentang terpilih dan satu baris per
bulan dan objek terpilih untuk setiap jenis Masa. Rentang maksimal 12 bulan
inklusif boleh melintasi tahun (contoh Oktober 2024 - September 2025).
Untuk Badan, rentang tahun buku tetap satu baris; dua kandidat kode tahun
awal/akhir diperiksa terhadap caption persis dalam referensi PERIOD aktif.
Jika kode hilang atau ambigu, batch ditolak sebelum konfirmasi dan penulisan.
Daftar dan pratinjau hapus KKP lintas tahun menggunakan caption referensi
asli, bukan tebakan tahun dari kode. PPh 21, Unifikasi, dan PPN
mendukung satu, beberapa, atau seluruh objek yang tersedia dalam satu jenis
kertas kerja. Tidak ada pembatasan khusus kombinasi Unifikasi; objek harus
unik dan cocok dengan referensi Coretax terkini. Proses bisnis
Pemeriksaan, pemilik Audit, dan komentar kosong berlaku untuk seluruh batch.
Baris yang sudah ada dikenali dengan kode persis dari daftar lengkap kasus.
Satu konfirmasi pada daftar lengkap mengizinkan satu permintaan `create` untuk
setiap baris yang belum ada. Jika pembacaan terakhir daftar sebelum `create`
mencapai batas waktu 30 detik, worker boleh mengulang pembacaan sekali dengan
cek Stop, iframe kasus, dan sesi yang sama. Daftar lengkap harus tetap sama
sebelum `create` dan bertambah tepat satu baris yang cocok sesudahnya.
Baris yang sudah ada ikut diverifikasi melalui pemeriksaan daftar lengkap
sebelum atau sesudah `create`. Jika semua baris sudah ada, worker memeriksa
daftar lengkap sekali setelah konfirmasi sebelum menyatakan COMPLETE.
Permintaan tulis dikirim sekali. Perubahan lain, hasil ambigu, atau Stop
mengakhiri batch.

Setelah pembuatan dimulai dan batch gagal atau terhenti, **Coba lagi** muncul
di sebelah **Load dan Buat KKP**. Worker baru membaca ulang daftar
untuk kasus, wajib pajak, dan urutan pilihan yang sama. Baris yang ditemukan
ditandai **Sudah ada**. Jika baris yang mungkin sudah dikirim masih belum
ditemukan, periksa statusnya di Coretax sebelum melanjutkan. Baris yang
ditolak secara eksplisit dapat kembali ditawarkan. Setiap kelanjutan
memerlukan konfirmasi baru.

Status COMPLETE KKP menyatakan rekonsiliasi batch dan tidak menerbitkan
workbook.

Jika URL Komponen yang Disematkan kosong, kedua tombol **Load dan Buat KKP**
dan **Pilih dan Hapus KKP** menampilkan pesan merah di bawah kolom URL,
tanpa membuka browser atau memulai worker. Pesan hilang saat URL diisi;
URL yang tidak sesuai kontrak tetap ditolak.

**Pilih dan Hapus KKP** memuat draf Audit lokal dari kasus yang sama.
Operator memilih satu atau beberapa baris (Ctrl/Shift), atau seluruh draf
yang memenuhi syarat melalui checklist Pilih Semua KKP, lalu mengonfirmasi jumlah.
Worker mengikat pilihan ke ID pemilik KKP dari Coretax. Sebelum setiap
penghapusan, kasus dan inventaris lengkap diperiksa ulang. Setiap permintaan
dikirim sekali dan diverifikasi sebelum melanjutkan baris berikutnya.
Batch berhenti pada penolakan, perubahan inventaris, atau hasil tidak pasti;
baris sebelumnya tetap terhitung terverifikasi. Tidak ada penghapusan ulang
otomatis. COMPLETE hanya jika semua baris yang dikonfirmasi terverifikasi.
Popup **hapus kkp selesai** muncul sekali setelah COMPLETE yang cocok
dengan seluruh pilihan terkonfirmasi. PARTIAL, CANCELLED, ERROR, BLOCKED
atau hasil yang tidak cocok tidak memunculkan popup sukses.
Jika daftar sudah cocok dan respons belum terkonfirmasi, status tetap PARTIAL
dan baris ditandai **Tidak ada di daftar**. Jawaban **Tidak** langsung
membatalkan permintaan. Worker menjelaskan secara terpisah jika kasus tertutup,
KKP telah disetujui di EWS, atau konteks Kertas Kerja belum tersedia.

## Download KKP EWS

Tombol ringkas **Download KKP EWS** meminta tautan kasus **My Cases** dan
meneruskannya lewat izin start privat.
Worker mengikuti pengaturan headless dengan profil milik aplikasi dan login Satu
Kemenkeu; browser terlihat hanya diperlukan untuk login manual. Di tab kasus yang sama, detail-assignment mengikat identitas kasus dan
daftar `excelfiles.ewsfiles`. Download-file mengambil `originFile` dengan
`typeField=ORIGINAL`. Sesi tetap di browser. Worker memeriksa nama yang aman
sebelum unduhan dan mengikat file yang diterima pada respons GET tersebut.

NPWP 16 digit dan nama WP diambil dari halaman kasus EWS. Tata letak Informasi Penugasan mendukung nilai input readonly/disabled yang terlihat dan terikat pada label tepat. Kedua identitas harus berasal dari kontrol terverifikasi bila menggunakan tata letak ini. Diagnosis metadata mencatat status NPWP, nama WP, periode dan bentuk sumber tanpa identitas atau nilai mentah.

Periode kasus menentukan tahun awal. Contoh sintetis `01122025` berarti 2025 dan `102024-092025` berarti 2024. Jika label Periode kasus tidak ada, gunakan `taxYear` dari `result.excelfiles.ewsfiles` yang terikat pada kasus yang sama. Daftar harus terisi dan setiap baris, termasuk baris tanpa file atau baris dengan jenis pajak yang tidak didukung, harus memiliki tahun bilangan bulat 1900–2100 yang sama. Label Periode kosong, tidak valid, atau bertentangan tetap memblokir pekerjaan. Periode di tabel Kertas Kerja berlaku untuk masing-masing baris.

Seperti Detail Faktur, gunakan resolver NPWP dan tahun bersama, dengan pemeriksaan scope resume.xlsx bila tersedia. Hasil diterbitkan di `Downloads/NPWP - Nama WP/Tahun/KKP EWS/`. Retry PARTIAL memeriksa monitor dan membandingkan file lama dengan unduhan dari kasus EWS yang sama. Publikasi hanya menambah file yang belum ada dan memperbarui monitor. Hasil COMPLETE tetap dilindungi. Filter mengikuti daftar SPT dan objek pajak dari katalog KKP Generator, termasuk PPh final, seluruh objek Unifikasi, PPh 26, serta PPN/PPnBM. Badan Rupiah/Dolar digabung jika mata uang tidak diketahui. PPh 26 disimpan sekali karena objeknya ada di dua jenis SPT.
Folder pajak hanya dibuat jika berisi minimal satu file asli `.xlsm` yang berhasil
diverifikasi (tidak membuat folder SPT kosong). File yang disimpan dinamai sesuai label `Masa Pajak` dari `taxPeriodCode` (dengan pembeda jenis pajak/nomor urut bila dalam satu folder ada masa yang sama, atau mempertahankan `originFile` yang tervalidasi bila `taxPeriodCode` kosong/tidak terbaca), sedangkan monitor BIFF8 `monitor.xls` (`no`, `file name`, `Jenis Pajak`, `Masa Pajak`) tetap mencatat nama asli `originFile` untuk file asli `.xlsm`
yang berhasil diverifikasi. Secara default aliran alternatif Windows `:Zone.Identifier` dipertahankan; hanya bila operator mencentang opsi opt-in per pekerjaan pada dialog tautan EWS (`unblock=True`), worker menghapus aliran `:Zone.Identifier` setelah verifikasi paket `.xlsm` selesai tanpa mengubah isi file utama. Perubahan KKP tetap dilakukan oleh operator di portal. Tombol ringkas **Upload KKP
EWS** memverifikasi folder KKP terpilih terhadap `statusUpdate` tingkat atas
kasus (`FIRST_UPDATE` ke `firstFile`, `FINAL_UPDATE` ke `finalFile`), meminta
konfirmasi privat berisi daftar file, lalu mengirim satu POST
`upload-assignment` per file terverifikasi tanpa retry otomatis.

## Detail faktur Appportal

Menu **Aplikasi Konfirmasi A → Detil e-Faktur CTAS** memuat `objekfakturct/index.php`
ke dalam `portal/index.php`. Pada pengamatan live, halaman modul yang dibuka
langsung tidak memuat jQuery dan tombol **Cari** tidak mengirim pencarian.
Melalui menu portal, **Cari** mengirim POST baca ke `hasil_oracle.php` dan
menampilkan fragmen HTML. Field lingkup pencarian adalah `thpj`, `masa`,
`faktur`, `pkpm`, `status`, dan `npwp`. Probe struktur live 10 Desember
2026 pada dua peran mengonfirmasi satu field tambahan `kasus` yang kosong.
Probe memakai identitas sintetis dan membatalkan POST sebelum dikirim.
Worker memeriksa bahwa modul menawarkan filter yang diminta, lalu mengirim
enam field tersebut dan satu `kasus` kosong melalui sesi browser milik worker.
Setiap POST berjalan sendiri dari dokumen portal yang sudah diverifikasi.
Worker memeriksa status, tipe dan URL respons tanpa mengikuti redirect.
Fragmen tidak dipasang ke halaman. Parser mencocokkan NPWP, judul masa,
dan teks sumber judul kolom dalam urutan yang diperiksa.

Setelah identitas dan periode hasil terverifikasi, diagnostik
`faktur.result_shape` dan `faktur.result_cell_shape` mencatat jumlah sel,
posisi, colspan/rowspan, klasifikasi label tetap serta jumlah kontrol unduhan
yang dikenal (maksimum 12 sel). Tidak ada teks bebas, HTML, identitas wajib
pajak, URL, atau nilai token unduhan yang dicatat. Diagnostik ini tidak
mengubah kontrak hasil maupun membuka akses ke unduhan yang belum terverifikasi.

Konfirmasi operator pada 11 Desember 2026: hasil Penjual untuk masa tanpa
faktur dapat berisi tujuh sel tanpa kontrol unduhan dan label
`hanya ada di masa 02, 03, ...` (daftar masa lain). Kontrak menerima daftar
bulan eksplisit 01?12 yang unik, tidak memuat masa yang sedang diminta,
dan berada pada sel biasa tanpa kontrol unduhan. Notasi elipsis pada
dokumentasi bukan bagian dari label yang diterima. Setiap masa dan peran
tetap dicari sendiri; daftar tersebut bukan bukti unduhan untuk masa lain.
Label tak dikenal, daftar bertentangan atau kontrol tak terverifikasi tetap
ditolak. Bukti ini berasal dari konfirmasi operator, bukan penerimaan
live atas implementasi baru.

Worker memeriksa kedua kontrol sebelum mengambil CSV lewat
`download_oracle1.php` dan `download_oracle_detil.php`. Nilai `enwp1` berasal
dari masing-masing kontrol dan hanya dipegang di memori. Nama lampiran harus
mengikat jenis berkas, NPWP, tahun, masa, dan peran. Worker mengambil kedua CSV
secara berurutan dengan byte asli, batas ukuran dan waktu, serta pemeriksaan
Stop. Audit membedakan unduhan lengkap, hasil kosong terverifikasi, hasil
PARTIAL, dan scope yang belum diproses. Penerimaan live transport ini
memerlukan pengujian EXE dari revisi yang sama.

Jika mode background memerlukan login manual, worker memverifikasi sesi yang
baru masuk di browser background sebelum membuka modul. Untuk hasil, worker
memakai folder tahun berdasarkan NPWP yang sama, di subfolder Detail Faktur.
Nama portal bukan kunci identitas. Resolver memakai kembali satu root NPWP yang
ada; untuk duplikasi, hanya satu root dengan label terbukti oleh resume.xlsx
SPT yang sah dapat dipilih. Bukti scope historis dibaca tanpa dipindahkan.
Jika nama belum terverifikasi dan tidak ada bukti SPT yang sesuai, hanya audit
PARTIAL yang dipublikasikan. Penggabungan serta perubahan label folder lama
memerlukan migrasi terverifikasi tersendiri.

## Bukti JSON SPT

Hasil mode JSON-hybrid menyimpan manifest capture dan byte respons asli yang
dideklarasikan record terpilih di `json/<nama SPT>/<ordinal>/<attempt>/` dalam folder hasil
SPT untuk CLI dan penyimpanan job privat. Publikasi desktop baru ke Downloads
hanya berisi Excel dan PDF; bukti JSON asli tetap diverifikasi dan disimpan di
job privat. Jika run historis memiliki folder JSON, bukti lama dipertahankan.
Konflik JSON di folder tahun kanonis menolak publikasi tanpa menghapus bukti lama. Metadata job mencatat
`desktop_output_policy=workbooks-pdfs-v1`; job lama tetap dapat dipulihkan.
Nama tetap folder bukti privat adalah
`PPh Badan`, `SPT PPh 21`, `SPT PPh Unifikasi`, dan `PPN`; jenis lain memakai
`SPT Lainnya`. Ordinal asli tetap memisahkan setiap record. Metadata run baru
mendeklarasikan `json_output_layout=tax-kind-v1`; tanpa field ini pembaca memakai
layout lama `json/<ordinal>/<attempt>/`. Layout eksplisit lain ditolak. Ekspor
ulang membaca layout sumber dan menghasilkan layout baru, tanpa menghapus bukti
lama; kedua lokasi bukti terpilih diperiksa sebelum penggantian. Penyimpanan checkpoint
privat `returns/json/` tetap kompatibel; hanya prefix lokasi salinan publikasi
yang berubah. Isi manifest tetap literal, termasuk reference checkpoint asal;
salinan ini merupakan bukti, bukan job mandiri untuk resume. Deklarasi `output_json`
terpisah dari `output_files` Excel. Verifikasi identitas/scope, hash, privasi dan
budget tetap wajib sebelum penyalinan dari stream yang dipegang serta sesudah
staging/publikasi. Snapshot persetujuan dan journal pemulihan mencakup JSON;
attempt lama yang tidak dipilih tetap dipertahankan saat overwrite. File job lain
tidak disalin, mode DOM murni tidak membuat folder JSON, dan keberadaan salinan
tidak mengubah status PARTIAL maupun kelayakan native.

## Identitas, scope, dan provenance

`validate_scope` menerima NPWP tepat 16 digit ASCII. Nol awal merupakan bagian dari identitas. Tahun pajak berada dalam rentang 1900 sampai 2100; input GUI/CLI harus memenuhi bentuk empat digit. Jangan menerapkan `strip()`, menghapus pemisah, mengonversi NPWP menjadi angka, atau memilih kecocokan sebagian untuk membantu input yang salah.

Scope terdiri dari NPWP, tahun, dan `year_basis`. Bawaan `period` memakai masa/tahun pajak; `submission` memakai tanggal penyampaian. Metadata periode yang tidak dapat ditafsirkan secara terverifikasi menjadi error. Pola periode migrasi hanya ditafsirkan sesuai pola teramati yang divalidasi, dan nilai aslinya tetap disimpan.

Rantai provenance yang dijaga:

1. Pencarian kembali ke origin HTTPS dan path pencarian yang diizinkan sebelum NPWP dimasukkan.
2. Tepat satu baris dipilih, dengan sel NPWP sama persis dan nama wajib pajak berasal dari baris tersebut.
3. URL daftar membuktikan identitas wajib pajak. Inventaris baru hanya mengikuti satu navigasi SPT Dilaporkan yang teramati dan terikat ke wajib pajak yang sama. Halaman awal setelah Pilih boleh berupa draft, tetapi daftar draft/arsip/status lain tidak dipindai. Navigasi Dilaporkan yang hilang, ambigu atau berpindah identitas tidak disertifikasi sebagai daftar kosong.
4. Respons daftar harus memiliki skema yang didukung, status sukses eksplisit, dan jumlah baris yang cocok dengan DOM. `TotalRecords` direkonsiliasi dengan seluruh halaman.
5. Kontrol View yang dikenali membuka detail; URL detail harus memuat segmen identitas wajib pajak dan SPT yang dipilih.
6. Checkpoint detail harus cocok dengan scope, ID, metadata, posisi/halaman daftar, serta provenance inventaris sebelum digabungkan.

`RecordId` yang berulang pada beberapa status digabungkan hanya bila metadata konsisten; `source_occurrences` mempertahankan asal kemunculannya. Pasangan periode kode/label hanya boleh diterima dengan katalog sumber yang valid, segar dan tidak ambigu; nilai setiap kemunculan tetap literal. [Catatan period-alias](period-metadata-conflict.md) menjelaskan batas bukti tersebut. Pembetulan dengan ID berbeda tetap berbeda. Konflik metadata tanpa bukti ekuivalensi tetap kegagalan validasi, bukan dasar memilih salah satu nilai.

Rekonsiliasi lintas-status tetap diperlukan untuk membaca bukti lama; inventaris
baru tidak memperluas scope ke arsip. Manifest pilihan dan checkpoint lama tidak
ditulis ulang agar terlihat berasal dari pemindaian Dilaporkan yang baru.

Metadata scope per-record yang tidak tersedia pada capture lama tidak dapat membuktikan NPWP secara independen. Jangan menyimpulkan provenance legacy yang tidak tersimpan. Capture baru membawa metadata scope; pemeriksaan yang tersedia tetap wajib dilakukan saat ekspor ulang.

Binding periode native menerima kode sumber literal yang sama persis atau caption
terverifikasi yang sudah didukung. Nilai metadata inventaris/checkpoint tidak
dinormalisasi. Pemeriksaan custody respons, batas bulan dan tahun scope tetap
mendahului penerimaan; kode tahunan Badan tetap Januari sampai Desember dan
rentang Masa tetap tidak didukung. Kode periode pada payload utama harus cocok
dengan kode literal pilihan meskipun bukti listing belum tersedia. Perbedaan
kode/tahun tetap kontradiksi identitas, bukan dasar memperbaiki caption atau
menyatakan fallback berhasil.

Katalog grid PPh21/Unifikasi dapat memakai pemilihan versi bertanggal hanya bila
interval jam browser milik percobaan capture membuktikan pilihan yang sama pada
kedua batas dan setiap cutoff di dalamnya. Metadata opsional manifest versi 1
diambil sebelum View dan setelah drain akhir, lalu diteruskan ke packet serta
checkpoint tanpa mengubah byte respons. Replay tidak membaca jam mesin saat ini.
Metadata tersimpan yang rusak, berbeda percobaan, atau tercampur antar-packet
ditolak sebelum fallback. Ketiadaan bukti mempertahankan batas dukungan lama;
aturan kode unik dropdown Model/PERIOD tidak dilonggarkan.

Sebelum memilih versi grid, katalog ordinary PPh21/Unifikasi dan COUNTRY_CODE
corporate mengikuti urutan cache sumber untuk seluruh Details. Default adalah
CodeDescription literal dalam urutan UTF-16 stabil. Hanya ParameterData baris
mentah pertama dengan substring tepat `"DisplayIndex":` yang mengaktifkan
sort DisplayIndex; subset aman menerima satu keluarga integer JSON aman atau
string literal, tanpa koersi tipe. Kelompok Code dibentuk sesudah sort, sedangkan
bukti kandidat dan path terpilih tetap memakai urutan/indeks respons asli.
ParameterData dipertahankan dalam provenance. Metadata malformed atau key yang
tidak terbukti tetap unsupported; waktu replay, dropdown Model/PERIOD dan
perizinan request tidak berubah.
Kontradiksi language eksplisit pada katalog/detail diperiksa sebelum fallback
metadata, termasuk packet tanpa form teramati. Kode ordinary berulang pada
PPh21/Unifikasi memerlukan `reference_order_build` pada Induk: hash positif
vendor termuat yang menyediakan comparator. Observer mengukur sekali melalui
pembaca asset berbatas yang ada; asset absen tidak di-fetch. Proof absen tetap
kompatibel untuk kode unik, proof salah tetap unsupported, dan digest terverifikasi
disimpan bersama provenance nilai terpilih. Projector murni hanya menyatakan
`requires_vendor`; tidak mengklaim browser telah memuat asset.
Proof vendor ini memerlukan script yang terhubung atau resource ber-initiator
script. Entry fetch/preload saja tidak cukup; pemeriksaan dan pembaca hash
berbatas berjalan dalam satu evaluasi. Pembaca source generik tidak diubah.

Sampel lingkungan akhir juga dapat memompa event jaringan. Request baru pada
batas itu membuat capture PARTIAL meskipun responsnya sudah dikeluarkan oleh
filter MIME; hitungan pending dari timeout sebelumnya tetap dipertahankan.
Byte terlambat tidak dibaca. Grammar tanggal, source pin, batas dukungan dan bukti
runner dicatat pada [laporan katalog bertanggal](superpowers/reports/2026-10-23-dated-reference-catalogs.md).

Setiap primary PPN, termasuk Normal, harus menyatakan ReturnSheetStatusCode=SUBMITTED: status hilang tidak eligible, kontradiksi fatal sebelum fallback. Proyeksi pilihan PPN `AskedTo` membuktikan nilai akhir dari lifecycle sumber. Ekspor A1 saja tidak cukup: blok kalender harus mencakup nilai ekspor awal dan akhir, atau predicate quartet invoice/fasilitas yang terbukti, atau interval attempt milik capture yang seluruhnya belum melewati batas tahun/periode pembukuan. Predicate null fasilitas memakai kode literal AS.09-01/AS.09-02. Cabang Normal nonnegative merekonsiliasi dua operand tersimpan terhadap empat/enam komponen VAT berurutan sebelum memakai saldo akhir; sumber atau operasi tidak aman tetap fallback. Helper saldo bersama hanya menerima pecahan langsung yang tepat dalam binary64, selain subset integral, dan setiap operasi antara harus tepat serta dalam batas presisi. FORWARD_REFUND tanpa bukti event clear, kalender aktif dan Normal-negative belum didukung. Semua nilai/path asli, clock luar PeriodYear dan audit tetap dipertahankan. Lihat [ledger dan rencana pilihan PPN](superpowers/plans/2026-10-23-ppn-choice-invariants.md).

## Batas akses baca

Manifest capture dapat menyimpan bukti opsional `component_lifetime` untuk
transisi SPA dari pemilik list submitted yang terlihat ke pemilik corporate
yang unik. Context harus milik worker dengan Service Worker diblokir; capture
menahan Document asli dan tepat satu navigasi main frame ke URL terpilih dengan
`?view=true`. Pemeriksaan akhir masuk ke fence drain yang sama dengan clock,
agar request terlambat tidak mendapat COMPLETE. Detour atau penggantian
Document yang diketahui tetap fatal. POST pengganti laporan keuangan yang
persis dikenali hanya memasang veto tanpa membaca body/header atau menambah
izin request. Replay memvalidasi attempt/record/URL, menolak override per
descriptor dan bukti packet yang tercampur, lalu menyalin metadata tervalidasi.
Capture lama tanpa bukti tetap dapat dibaca; metadata saja tidak memberikan
kelayakan native L1-D atau membuktikan mapping/PDF.

Cabang native L1-D juga memerlukan tiga pin corporate/main/vendor yang termuat,
rute literal submitted `?view=true`, model sumber yang cocok, Induk teramati
lebih dahulu, klasifikasi luar BC04 dan boolean IsMigrated eksplisit. Observer
memeriksa satu form L1-D yang terlihat, tiga komponen tabel, rantai grid keuangan
pertama dan kelompok accordion A/B melalui pemeriksa struktur corporate yang
sama. Ketiga pin memerlukan bukti provider script, bukan fetch/preload saja;
rantai ancestor p-table dan wrapper keuangan pertama harus memuat tabel yang
benar-benar diperiksa. Header, colspan footer dan source_structure boleh dibaca; nilai body,
footer dan input tidak dibaca dari DOM. Adapter memakai CurrentFormData.L1dFormData
setelah encoding PreviousFormData tervalidasi, memproyeksikan kode/mask/total yang
terbukti dan mengikat provenance ke respons/container/path asli. Bukti hilang
memakai fallback seluruh record; kontradiksi lifetime/encoding tetap fatal.
Replay memerlukan custody manifest yang sama. Pemetaan Induk, PDF keuangan dan
form corporate lain tetap mempunyai gate tersendiri.

Helper murni L11-A dipisahkan dari bukti admission, observer dan dispatcher.
Subset current-only memerlukan predecessor null, empat inventori halaman lengkap,
Facilities/Recapitulation dan lima struktur tabel tanpa footer. Index sumber,
identitas dan tahun tetap literal; PartnerName teks tidak diubah menjadi uang.
Enam biaya dijumlahkan berurutan dengan pemeriksaan setiap intermediate, lalu
clamp nol hanya pada hasil akhir sebelum rekonsiliasi total. Input biaya null
tetap kosong pada tampilan dan tersimpan sebagai null dalam provenance.
Dua belas field IV.B tetap canonical serta belum terpetakan; template dan
rentang format yang disetujui tidak berubah.

Integrasi native L11-A memakai marker corporate-l11a-v1, tiga pin provider
script termuat, lifetime SPA segar, route submitted literal ?view=true, Induk
sebelumnya dan flag IsDeclareEntertainmentExpense numerik1 pada outer/current
untuk proof lama. Marker opsional `visibility_binding=current-induk-enabled-v1`
mengizinkan outer yang absen bila current numerik1 dan tab/panel/form aktif yang
tepat dibuktikan ulang sesudah observasi. Outer null, nol, boolean atau string,
current hilang dan marker eksplisit yang tidak dikenal tetap unsupported.
PreviousFormData wajib eksplisit dan tidak boleh memuat predecessor L11A
nonnull. Observer mengikat lima grid beserta seluruh grup/header/ancestry,
termasuk IV/IV.A, sebelum dan sesudah empat paginator miliknya. Adapter hanya
mengizinkan request tujuh field yang diinspeksi, kapasitas10, empat inventori
Data/TotalRecords lengkap serta lima GET singleton atau pasangan literal
DEDUCTION_METHOD,TYPE_OF_FULFILLMENT. Tidak membaca nilai bisnis DOM/cache atau
meminta katalog tambahan. Path Payload/catalog/detail asli tetap dipertahankan
meskipun urutan dua katalog dalam payload berbeda. Tipe katalog yang dibandingkan
wajib diminta endpoint asalnya; marker salah tetap merupakan bentuk unsupported.
Overlap singleton/pasangan yang sama mengikat seluruh empat sampai enam route
yang telah ditinjau beserta semua sequence suksesnya. Pilih sequence asli paling
awal per jenis secara deterministik dan simpan provenance setiap route; respons
sekunder gagal atau tidak terikat tidak boleh tersembunyi. Katalog bertipe sama
yang berubah lintas endpoint tetap fatal sebelum fallback,
termasuk metadata, urutan
duplicate, jenis JSON dan token angka. Identitas/snapshot/count grid diketahui
juga fatal tanpa binding; count dibedakan per endpoint dan query selain First.
Profil `corporate-l11a-entertainment-only-v1` dapat dipakai saat observer tidak
melihat permintaan katalog L11-A dan tidak ada paket katalog L11-A dalam capture.
Profil ini mensyaratkan `Facilities` eksplisit `null`, Entertainment berisi data,
serta tiga grid server lain terbukti lengkap dengan total nol dan `Data` kosong.
Aturan provider, kepemilikan form, cakupan halaman, provenance dan rekonsiliasi
rekap yang sama tetap berlaku. Bukti katalog yang hanya sebagian tetap tidak
memenuhi syarat.
L3 dan L11-A memeriksa paket auxiliary masing-masing. Tidak mengubah template,
dua belas field IV.B unresolved, batas capture/PDF atau syarat penerimaan live.

Helper murni L8 memproyeksikan delapan baris fisik dan satu footer dari root
CalculationFacilitiesIncomeTaxRateReduction; helper ini belum memberikan
kelayakan native, observer, dispatch atau izin transport. Subset ICT_RCIT/id-ID
memerlukan tahun numerik literal original MainFormData.TaxYear dan outer
PeriodYear yang sama dalam 2020..2100, operand integral nonnegatif aman tanpa
signed zero, omzet paling banyak 4,8 miliar serta research nol. Share tangkapan
harus cocok dengan mask ribuan taxable utama; pajak 11%/nol dan total tangkapan
wajib rekonsiliasi tanpa mengganti nilai. Provenance mempertahankan token/path
original, tujuan sel dan kontribusi kedua pajak terhadap footer. ExchangeRateValue
opsional numerik/null hanya merupakan bukti kontrol parent yang tidak dipakai.
Caller tetap harus membuktikan input original sama dengan input final stabil,
rate internal grid sebesar 1 dan lifetime/route Rupiah yang sesuai. Invariant rate 1 pada
grid segar tidak membuktikan stabilitas main, cache callback, readiness async
atau admission native. Renderer, template, raw capture dan Audit tetap utuh.
Lihat [rencana L8 murni](superpowers/plans/2026-10-24-corporate-l8-pure.md).

Integrasi native L8 terpisah memakai tiga provider script corporate/main/vendor,
id-ID/Asia/Jakarta, route submitted literal `?view=true` dan Induk sebelumnya.
Capture mempersenjatai pengamatan struktur sebelum View: tidak ada root Badan
atau host L7/L13A/L13B, termasuk yang tersembunyi. Identitas root yang kemudian
muncul harus tetap unik dan tersambung; pelepasan/replacement/duplikasi tetap
fatal setelah reinsertion, sedangkan host dependen yang sempat muncul tetap
unsupported. Budget 4096 record/node dapat membuat bukti tidak tersedia. Tidak
ada pembacaan input, body/footer bisnis atau state Angular. Sampling akhir
tetap di dalam fence respons terlambat; observer/handle dilepas saat cleanup.
Metadata opsional `corporate_l8_lifetime` dimiliki manifest dan memerlukan bukti
component lifetime lama. Replay memvalidasi seluruh binding serta kesamaan
antar-paket; descriptor override atau bukti hadir yang rusak tetap fatal.

Adapter L8 membatasi current fresh rupiah: rate outer/main TX03, annual literal
numerik 1/12, kedua predecessor eksplisit null dan lima flag visibility literal
numerik nol pada kedua owner. Root dependen harus tidak hadir, termasuk menolak
null yang belum dipetakan. Net integral nonnegatif aman harus sama dengan fiscal
net; empat total pengurang harus nol dan taxable harus cocok dengan truncation
ribuan. Helper murni tetap memeriksa seluruh share/pajak/footer asli. Semua path
operand/control original mengikat response sequence dan container asal; outer
PeriodYear tetap pada Payload. Tidak ada fetch katalog/timer quietness, perubahan
template atau izin transport baru. Cabang lain memakai fallback satu record;
capture, mapping Induk, PDF dan penerimaan live tetap terpisah. Lihat
[desain native L8](superpowers/specs/2026-10-26-corporate-l8-native-design.md).

Helper murni L3 belum memberikan kelayakan native atau izin transport baru.
Ia memproyeksikan body A dari current source dan body B dari page metadata yang
sudah dinormalisasi caller, dengan alias aktif IncomeTax/WithholdingSlipsNumber/
WithholdingSlipsDate dan nomor baris lokal per halaman. Footer B berasal dari
payload footer yang ditangkap serta operand model kredit luar negeri; body B
tidak dijumlahkan sebagai pengganti footer. Subset aritmetika integral memeriksa
setiap operand/intermediate lima belas digit. Provenance menyimpan token sumber,
jenis sumber/page dan destination, termasuk kontrol yang kemudian ditimpa atau
tidak ditampilkan. Dua field standalone tetap literal dan belum terpetakan;
observer, custody katalog/footer, native dispatch, Induk dan PDF tetap terpisah.
Tanggal kosong string pada A mengikuti konversi null yang eksplisit. Pada B,
null tetap kosong, tetapi string kosong ditolak karena consumer tanggalnya berbeda.

Integrasi native L3 memakai marker terpisah corporate-l3-v1: lifetime SPA milik
capture yang masih segar, route submitted literal ?view=true, Induk sebelumnya,
encoding predecessor eksplisit dan flag IsIncomeTaxOverseas numerik1 pada outer
serta current MainFormData untuk proof lama. Marker current-induk-enabled-v1
memakai batas absent-outer/current-numerik1 dan observasi aktif ulang yang sama
dengan L11-A; tidak mengisi atau menormalisasi field sumber yang hilang.
Observer membuktikan tiga provider script termuat dan
hash, dua grid/ui-grid/p-table/form beserta grup/header/span, lalu hanya memutar
paginator B yang dimiliki. Tidak ada pembacaan nilai bisnis DOM atau cache.
Adapter mengikat request B sepuluh baris dan footer yang benar-benar diamati,
menyimpan payload decoded asli beserta event untuk provenance, serta memerlukan
empat GET katalog singleton yang diinspeksi. Urutan comparator/version dan path
ordinal katalog asli dipertahankan; katalog hilang tidak di-fetch. Kontradiksi
identitas/snapshot B/footer dan locale/snapshot katalog tetap fatal sebelum
fallback. Skema Index grid generik lama tidak dilonggarkan. Final drain, Stop,
custody JSON, dua field belum terpetakan, Induk/PDF dan penerimaan live terpisah.

Consumer halaman native L3/L11-A menerima envelope Data/TotalRecords dengan
Index opsional yang harus literal null. Metadata ini dipertahankan sebagai
provenance bertipe tanpa memengaruhi Index bisnis di setiap baris. Index envelope
nonnull, field tambahan lain dan Result-only tetap unsupported; kontrak grid
generik dan request sepuluh baris tidak berubah.


Proyeksi semantik L7/L11-C menerima URL submitted literal tanpa query untuk
checkpoint lama, atau URL identik dengan `?view=true` seperti aksi View yang
diinspeksi. Route proof harus tetap persis sama dengan frame respons. Perubahan
ini mempertahankan pemeriksaan identitas, status submitted, sumber, query lain
dan route history yang sudah ada.

Proyeksi bisnis Badan L7 berada di `coretax_corporate_projection.py`, terpisah dari
observer struktur dan pemeriksaan custody pada adapter. Cabang native memerlukan
dua source pin yang termuat, rute submitted literal, sumber current serta field
`PreviousFormData` yang hadir dengan encoding didukung, baris tahun berjalan,
angka integral aman, dan enam total tangkapan yang cocok dengan consumer sumber.
Baris/nol awal/duplikasi tetap literal; penyesuaian laba nol pada baris pertama
tahun berjalan mencatat nilai asal dan kontribusi Induk pada provenance. Bentuk
tak didukung memakai fallback seluruh record. Binding lama tanpa marker semantik
tetap berupa evidence leaves; itu bukan bukti pemetaan template. Status pengujian,
artefak, batas cabang dan pekerjaan lain tercatat pada
[laporan L7](superpowers/reports/2026-10-23-corporate-l7-semantic.md).

Cabang semantik L11-C terpisah memakai pin corporate/main/vendor yang termuat, rute submitted rupiah biasa, struktur offline enam belas kolom dan footer fisik dengan prefix nomor kosong. Enam total tangkapan harus cocok dengan operasi integral berurutan yang aman; source tidak diganti hasil hitungan. Tanggal terbatas pada subset ISO tervalidasi di Asia/Jakarta, dengan Number dan Number2 tetap berbeda. Label negara hanya berasal dari GET COUNTRY_CODE id-ID yang benar-benar teramati, ber-byte custody dan berurutan pada attempt yang sama; tidak ada fetch buatan atau pembacaan cache. Katalog tambahan yang tidak dipakai L7/legacy tetap melewati seluruh pemeriksaan keselamatan dan snapshot tanpa menjadi respons bisnis tak terikat. Bentuk tak terbukti tetap fallback seluruh record. Lihat [rencana dan ledger L11-C](superpowers/plans/2026-10-23-corporate-l11c-semantic.md).

`ListObserver` mengamati respons JSON dari tindakan UI milik browser. Ia menyimpan respons terakhir dan nomor urut yang terus bertambah, bukan seluruh riwayat respons dalam RAM. Ia tidak membaca cookie/header autentikasi dan tidak menjalankan request API penulisan tersendiri.

Pemulihan daftar menahan handle identitas Document yang pertama kali commit pada
route/path/query submitted yang diinspeksi. Notifikasi router pada Document yang
sama dapat diterima; reload atau perpindahan route/query/taxpayer tetap ditolak,
termasuk detour yang kembali ke URL asal. Request document main-frame berikutnya
langsung memveto attempt, juga saat pengambilan handle memompa event. Request
grid post-commit tetap ditahan secara terbatas selama pengambilan identitas,
tetapi wait/View memerlukan identitas yang terbukti. Probe tidak membaca nilai
bisnis dan tetap memeriksa Stop; handle dilepas pada retry, failure dan close.
Fresh marker, request lama yang dikecualikan, batas 128 pending, error terminal,
satu retry khusus timeout, metadata dan RecordId tidak dilonggarkan.
RPC identitas boleh masih pending sesudah goto selesai. Hanya wait respons yang
menunggu keadaan itu dalam deadline yang sama, sambil memeriksa Stop, route,
request, filter dan error terminal. Identitas terlambat/tidak selesai ditolak
sebagai kegagalan ownership tanpa retry; respons yang belum datang sesudah
identitas terbukti tetap memakai aturan retry timeout lama. Token attempt
mencegah callback lama memasang handle atau mengubah flag attempt berikutnya,
termasuk setelah close/reset. Flag pending bertahan sampai validasi selesai.
Periksa token lagi sesudah RPC validasi sebelum callback mengubah state gagal,
juga untuk notifikasi berulang. Deadline akuisisi berakhir setelah validasi
tepat waktu; batas tunggu loading-overlay yang terpisah tetap dipertahankan.
State dan error filter dibaca ulang setelah RPC; tiap record/metadata dan sumber
tepat sebelum View diperiksa lagi. Klik memakai elemen View yang ditahan sebelum
persiapan JSON, lalu handle dilepas tanpa menutupi Stop/error awal. Navigasi View
pada tab yang sama tetap dinilai oleh guard detail dan lifecycle yang sudah ada.

Capture memakai kontrol baca yang sudah dikenali: pencarian wajib pajak, Pilih, navigasi status, View, tab, accordion, ukuran halaman, serta paginasi. Tombol submit, batal SPT, kirim email, pembuatan dokumen, dan aksi baris yang tidak dikenal tidak boleh dijadikan fallback. Bila selector View berubah, hasil tetap terblokir/parsial sampai layout baru diperiksa dan fixture regresinya tersedia.

PDF keuangan/auditan didukung melalui href baca biasa atau kontrol Unduh pada grid FinancialStatement yang teramati pada Induk Badan terverifikasi. [Adapter POST](pdf-keuangan-post.md) memverifikasi source pin, kepemilikan kontrol serta request akhir, membatalkan request aplikasi sebelum satu replay stream terbatas, dan menolak perpindahan scope/redirect. Identitas, origin, byte, ukuran, signature/hash dan custody tetap diperiksa; metadata saja bukan unduhan. PDF/BPE/lampiran lain, pembuatan dokumen jarak jauh dan drill-down per baris tetap di luar cakupan. Tab dinonaktifkan tidak dijelajahi. Capture detail harus memiliki field atau tabel terstruktur yang bermakna; halaman kosong atau layout tak dikenal tidak disertifikasi lengkap.

## Kredensial dan autentikasi desktop

Kredensial desktop hanya boleh diambil dari Windows Credential Manager untuk `LOGIN_ORIGIN` Satu yang tetap dan identifier akun terpilih. Pengguna tidak memilih URL origin. Preferensi allowlist menyimpan browser, headless, identifier dan mode sumber detail; nilai `login_origin` dipaksa ke konstanta aplikasi. Akun kosong memilih login manual tanpa membaca credential tersimpan. Password, token dan cookie tidak masuk file preferensi atau event GUI. Urutan tindakan pengguna ada pada [README](../README.md#login-tersimpan); caption/fokus Pengaturan ada pada [pola UI](ui-ux/pola-dan-status.md#pengaturan-dan-login-tersimpan).

Login tersimpan mengikat elemen/form yang telah diperiksa. Origin, identitas kontrol, dan tujuan submit hasil resolusi browser diperiksa kembali sebelum setiap aksi kredensial, dengan pemeriksaan Stop pada batas yang sama. Perubahan form, tujuan, challenge, atau field yang tidak dikenal memerlukan login manual pada browser terlihat.

Rute home Coretax adalah isyarat untuk menuju pencarian, bukan bukti autentikasi. Kontrol pencarian wajib pajak yang terlihat menjadi marker kesiapan. Autentikasi berjalan melalui `authenticate_owned` saat Mulai unduh. Setiap unduhan dengan akun tersimpan menggunakan profil sementara baru dan mencocokkan identifier sebelum mengisi form; sesi SSO yang belum terkait akun tersebut ditolak untuk login otomatis. Akun kosong memakai alur manual. Tidak ada operasi pemeriksaan kredensial terpisah, command `--check-login`, atau penerimaan event `login_check` pada controller.

Profil sementara `login-check` dari versi lama tetap dapat dibersihkan oleh reaper setelah kepemilikan dan akhir proses terverifikasi. Schema diagnostik lama tetap dapat dibaca, tetapi alur produk baru tidak memancarkan operasi tersebut.

Jangan meneruskan exception browser atau Credential Manager mentah ke log GUI. Diagnostics dapat mengandung sumber halaman, identifier, URL proxy, atau rahasia. Jangan mewariskan flag debug kredensial Playwright.

## Status dan Stop

Run data membedakan kelengkapan inventaris, detail, tabel, dan keseluruhan run. Flag harus berupa boolean yang benar; nilai seperti string `"true"` tidak diterima sebagai bukti COMPLETE. Inventaris parsial, error capture, detail belum lengkap, tabel parsial, dan duplikasi ID eksplisit menghalangi klaim lengkap.

| Kanal | Status/kode |
| --- | --- |
| CLI | COMPLETE `0`, PARTIAL `2`, terblokir `1`, interupsi `130`. |
| Worker ekspor desktop | COMPLETE `0`, PARTIAL `2`, BLOCKED `3`, CANCELLED `4`, ERROR `1`. |

Jangan menyamakan exit code CLI dengan worker. Controller memerlukan event terminal yang sesuai dengan `job_id`, operasi, exit code, hasil yang diverifikasi, dan selesainya pembersihan proses. Exit `0` saja tidak berarti berhasil. Progres tahap merupakan informasi pekerjaan; persentase 100 hanya muncul pada COMPLETE final.

Worker menunggu izin `start` melalui protokol parent. Anak proses Windows dibuat suspended, dimasukkan ke Job Object, baru dilanjutkan. Ini penting karena launcher virtualenv dapat membuat interpreter anak sebelum kode Python mulai berjalan. Memindahkan assignment ke dalam worker akan membuka celah kepemilikan proses.

Stop memiliki prioritas atas start/progres yang terlambat. Pembatalan kooperatif diperiksa di batas capture dan publikasi; `CaptureCancelled` melewati penanganan `Exception` per-record. Setelah tenggat 15 detik, controller menutup pohon proses miliknya. UI tetap memproses pembaca sampai EOF, kemudian menguras event akhir. Semua callback Tk berjalan pada thread utama. Jangan menghentikan browser pribadi atau proses lain di mesin.

## Kontrak Excel dan transaksi publikasi

`coretax_exporter` memvalidasi scope, completion dan nilai sebelum menghasilkan workbook. Checkpoint tidak diubah oleh renderer. Identitas dan teks biasa tetap literal, termasuk nol awal dan string yang menyerupai formula. Slot moneter terverifikasi pada template dapat ditulis sebagai angka Excel dengan aturan id-ID dan pemeriksaan presisi sebelum konversi; teks malformed atau presisi tidak aman tetap literal, bukan ditebak/dibulatkan. Hitungan turunan tetap numerik. Nilai yang melanggar batas representasi Excel ditolak. Hanya URL HTTP/HTTPS menjadi hyperlink aktif.

Set hasil terdiri dari `resume.xlsx` dan workbook per jenis pajak, masa/tahun sumber literal, dan `Model SPT` literal. Normal dan setiap nomor pembetulan selalu memiliki file terpisah. Folder masa tetap `SPT Masa 21`, `SPT Masa Unifikasi`, dan `SPT Masa PPN`; Badan dan jenis lainnya juga menyertakan masa/model pada nama file. Ringkasan, Daftar SPT, dan Audit hanya berada di resume; setiap file SPT berisi seluruh form teramati milik modelnya tanpa banner/tautan umum/header/footer cetak tambahan. Sheet memakai nama form sederhana dan suffix angka minimal untuk benturan lokal; caption sumber lengkap tetap dipertahankan. Tautan resume relatif mengikat file model dan sheet pertama yang tepat. Benturan nama file tanpa membedakan kapital ditolak berdasarkan identitas jenis/masa/model asli, bukan label pembetulan turunan.

Ketika publikasi mempertahankan workbook lama, indeks resume mencakup seluruh workbook yang terverifikasi dalam folder, sedangkan laporan pemetaan pada Audit hanya mencakup pengambilan terbaru. Proof workbook versi 1 tidak menyimpan laporan pemetaan lama. Periksa checkpoint asal untuk menilai pemetaan file yang dipertahankan; laporan yang tidak tercantum tidak membuktikan nol field belum terpetakan atau pemetaan COMPLETE.

PPh Pasal 21/26 memakai template yang disetujui hanya untuk Induk, L-IA, L-IB, L-II, dan L-III yang teramati. Form tersebut tidak menampilkan blok sumber mentah tambahan. Checkpoint tetap utuh; field/header/kelompok ambigu, footer tidak didukung, dan tabel tidak lengkap tetap dilaporkan belum terpetakan/PARTIAL pada Audit resume untuk pengambilan tersebut. Form yang tidak didukung tetap memakai renderer generik. Penghilangan blok tampilan tidak mengubah kelengkapan capture atau kelayakan native JSON.

Template Badan yang telah disanitasi berada di `resources/corporate_format.xlsx`; `coretax_badan_template.py` menyalin hanya lampiran referensi yang benar-benar teramati. Referensi tampilan bersih yang disetujui operator menambahkan Induk dua kolom dan L8 tiga kolom melalui caption/style statis dalam source, tanpa menyalin workbook pribadi. Induk mengikat field melalui identitas field, caption dan kelompok yang unik; L8 memerlukan kelompok dan header teramati yang sesuai. Nama literal L10-B/L10-D dikecualikan dari workbook baru, bukan dari checkpoint. Pembacaan proof dan tautan workbook lama memakai namespace sheet fisik yang tersimpan, tanpa menerapkan pengecualian baru pada file lama.

Induk hanya mengikat field dan tidak memiliki blok worksheet untuk tabel dokumen. Tabel grid dokumen di bawah `I. LAMPIRAN LAINNYA` (header `NO.`, `NAMA DOKUMEN`, `TINDAKAN`, satu baris per dokumen) memang sengaja tetap belum terpetakan: `_induk()` mencatat setiap tabel Induk sebagai `complete=False` pada laporan pemetaan, sehingga baris tersebut muncul sebagai belum terikat pada Audit resume. Ini bukan kehilangan data dan bukan kegagalan tangkapan. Dokumen PDF-nya diunduh terpisah dan dinyatakan COMPLETE sebagai attachment (`output_attachments`), tidak disalin ke sheet Induk. Tabel Induk tidak boleh ditambahkan ke template Induk dua kolom hanya untuk menghapus hitungan `unmapped_tables`/`unmapped_rows`; Anotasi yang mengubahnya menjadi COMPLETE tanpa izin terpisah tidak diperbolehkan. Provisi yang sama berlaku untuk field HEADER yang redundan dan untuk semua tabel Induk lain yang belum memiliki slot yang disetujui.

Pemetaan tabel memerlukan header yang sesuai; header berulang L1-D/L9 juga memerlukan komponen pemilik dan kelompok dari `source_structure`. Metadata itu hanya ditambahkan setelah kepemilikan form DOM teramati, tidak memberikan kelayakan native JSON. Checkpoint lama tanpa pembeda struktur tidak boleh diperkaya dengan tebakan urutan atau nilai. Baris ambigu, footer tidak didukung, dan field tanpa slot tetap terlihat sebagai bukti mentah dengan laporan pemetaan belum lengkap. Nilai moneter id-ID yang aman memakai angka Excel; angka dengan presisi tidak aman tetap literal. Total berasal dari footer tangkapan, bukan penjumlahan ulang.

Footer Badan memakai posisi fisik dan colspan sumber. Label total boleh berada setelah sel kosong di dalam rentang merge template yang sama, tetapi label bertentangan atau colspan tidak sesuai tetap ditolak. Kode akun footer L1-D dipertahankan sebagai teks; total terakhir tetap pada baris 101 untuk kapasitas referensi. L3 mendukung tiga footer teramati: JUMLAH, KREDIT PAJAK LUAR NEGERI, dan JUMLAH KREDIT PAJAK, tanpa menghitung ulang nilainya. Pertumbuhan baris menggeser footer bersama layout.

Sesuai pengecualian tampilan yang disetujui, Induk, L1-D, L2, L3, L4, L6, L7, L8, L9, L10-A, L10-C, L11-A, dan L11-B tidak menampilkan blok tambahan/belum dipetakan maupun salinan teks halaman. Checkpoint tetap utuh dan Audit pada resume tetap melaporkan field/tabel/baris yang belum terikat; penghilangan tampilan tidak menjadikannya COMPLETE. L11-C DOM mengikat hanya footer satu baris dengan prefix kosong, label TOTAL pada colspan B:F, dan struktur 16 kolom yang cocok dengan template JUMLAH A:F; sumber literal tidak diubah. Dua kontrol HEADER yang redundan dicatat sebagai belum terpetakan di Audit, tanpa menambahkan ulang teks halaman jika tepat satu tabel L11-C terpetakan penuh dan kontrol HEADER tidak duplikat. Header, footer, atau field lain yang tidak didukung tetap ditampilkan sebagai bukti mentah, dan tidak dianggap COMPLETE. Lampiran Badan lainnya tetap menampilkan bukti mentah yang belum didukung.

Pengecualian DOM yang terbatas pada L2, L3-A dan L11-B mengizinkan hanya
label TOTAL yang ditangkap dalam satu footer dengan header yang benar,
colspan fisik teramati, serta label JUMLAH dan merge yang sesuai pada
referensi. L2 Tabel 1 memakai [1,5,1,1,1] ke A9:F9 dan Tabel 2
[1,5,1,2,1,2] ke A22:F22; L3-A [1,4,1,1,2,1] ke A4:E4.
L11-B memakai [3,1x13] ke A13:C13, [1x14] ke A23, dan
[1x5] ke A32. Nama label sumber dan bukti colspan tidak ditulis
ulang; perubahan bentuk, ejaan, prefix atau owner tetap gagal tertutup.
Form L3-B yang baru menangkap sebagian halaman tetap tidak boleh dipetakan
sebagai COMPLETE walaupun footer L3-A kini didukung. DER hanya merujuk
angka total rata-rata utang/modal yang telah dipetakan dan diverifikasi.

Kapasitas body tabel referensi dipadatkan menjadi jumlah baris tangkapan yang berisi nilai, dengan satu slot body untuk tabel kosong. Nol dan False tetap merupakan isi. Hanya rentang body yang diketahui boleh dipadatkan; header, total tangkapan, pemisah, merge dan style tetap dipertahankan. Footer dan formula DER mengikuti pemadatan maupun pertumbuhan. L1-D menghilangkan tiga baris judul/identitas tampilan beserta satu baris kosong sebelum header pertama; metadata sumber tetap berada dalam checkpoint dan proof workbook. Induk menghilangkan field kosong tanpa mengisi default; satu baris pemisah identitas/perhitungan tetap ada bila kedua blok berisi data. Seluruh accounting Badan memakai nol desimal sesuai ketentuan operator terbaru, termasuk style referensi dan slot moneter baru. Nilai numerik tersimpan tetap persis tanpa dibulatkan; rasio DER dan tampilan persentase tetap memakai dua desimal. Pemadatan tidak mengubah jumlah/source_total atau bukti kelengkapan capture.

Rentang moneter yang disetujui pada L1-D, L2, L3, L6, L7, L9, L10-A, L11-A, dan L11-B memakai format akuntansi pada sel yang dapat ditulis. Header, kode, dan nilai yang tidak aman tetap literal. Persentase L2 pada kolom yang terikat ke header persentase memakai pecahan numerik dengan pemeriksaan sintaks dan presisi; pemberian format persen pada sel teks tidak mengubah teks menjadi angka. Penambahan baris menyalin format aslinya dan mempertahankan merge label.

Normalisasi negatif L1-D hanya berlaku untuk caption pengurang akumulasi penyusutan yang cocok tepat pada kelompok sumber yang terverifikasi. L9 menerima caption kelompok `LAINNYA` dan `KELOMPOK LAINNYA` di bawah pemilik komponen yang sesuai; capture lama tanpa bukti pemilik tetap belum terpetakan. Nilai sumber dan checkpoint tidak diubah oleh aturan tampilan tersebut.

PERHITUNGAN DER pada L11-B merujuk total rata-rata utang dan modal yang teramati dan berhasil dipetakan secara unik. Referensi rumus mengikuti perpindahan baris ketika tabel tumbuh. Rasio hanya tersedia bila kedua operand numerik aman dan modal bukan nol. Operand hilang/tidak aman atau modal nol menghasilkan alasan DER parsial tersendiri pada audit, tanpa menambah hitungan field/tabel/baris sumber yang belum terpetakan secara fiktif.

Pada Unifikasi, seluruh form referensi yang disetujui dan teramati, termasuk Induk, memakai tampilan bersih tanpa blok mentah tambahan. Checkpoint dan hitungan unresolved tetap dipertahankan. Kolom tarif DAFTAR-I menyimpan pecahan Excel berformat persen; nilai sumber `2,50` menjadi `0.025`, bukan `2.5`. Spacer tidak diperlakukan sebagai tarif/footer. Pertahankan pemisah kosong sebelum kelompok BPNR dan tepat satu baris kosong sebelum total LAMPIRAN-I; posisi mengikuti jumlah baris data yang teramati. Aturan tampilan ini tidak mengubah kelengkapan capture atau kelayakan native JSON.

Pada form PPN A-2, sel B15 memakai perataan tengah.

Identitas form seluruh jenis memakai path bagian sumber lengkap. `Induk / Rincian` dan `L1-D / Rincian` tetap menjadi sheet terpisah walaupun nama akhirnya sama; subbagian pada form yang sama tetap berada di sheet form itu. Caption sumber lengkap dan baris duplikat tetap disimpan; nama pendek sheet hanya membantu navigasi.

SPT forms-only memakai JSON berversi dalam `Workbook.properties.identifier` (core document properties), bukan sheet tersembunyi. Deklarasi menyimpan NPWP/tahun/dasar tahun/status, metadata dan ID record, scope, nama bagian sumber lengkap, serta deklarasi PDF. Pembaca menolak schema/tipe/key duplikat yang salah dan memeriksa nama/urutan/visibility sheet fisik; verifier output baru mencocokkan seluruh proof dengan capture terpilih. Pembaca overwrite masih mendukung workbook lama tanpa proof melalui header/index/Audit fisik. Bukti ini bukan autentikasi data: stream PDF tetap dipegang dan ukuran/signature/hash-nya diperiksa secara independen.

Renderer generik memakai tabel berfilter/freeze panes tanpa menggabungkan sel data; template yang disetujui mempertahankan style, merge, dimensi dan page layout aslinya. Kolom analisis generik dan slot moneter template memakai aturan masing-masing, bukan konversi semua teks menjadi angka. Kolom numerik opsional hanya tersedia untuk label/format yang didukung dan presisi yang dapat dipertahankan. Nilai `Decimal` sumber dibandingkan dengan representasi 15 digit yang didukung sebelum angka turunan diterima, agar konversi ke `float` tidak lebih dulu menyembunyikan pembulatan. Bila tidak lolos, nilai analisis tidak diisi dan teks sumber tetap utuh. Caption sumber disimpan terpisah bila header filter perlu disambiguasi. Header sumber yang kebetulan sama dengan suffix hasil disambiguasi juga tetap menghasilkan nama kolom tabel yang unik.

Publikasi lokal oleh `coretax.save_output` mengikuti urutan berikut:

1. Periksa scope run serta proof fisik workbook baru atau header workbook lama secara independen dari `run.json`.
2. Tulis set baru ke direktori staging. Pemindaian menyamakan bentuk path relatif/absolut secara leksikal sebelum mengecualikan staging, tanpa mengikuti symlink atau junction untuk menutupi path yang tidak sah.
3. Baca ulang set, jumlah, tipe sel identitas, status, serta tautan workbook/pembetulan. Pemeriksaan tetap berjalan dengan `python -O` karena menggunakan exception eksplisit. Setelah lolos, pin SHA-256 setiap berkas JSON/XLSX yang dipilih dan manifest `run.json`.
4. Buat backup, lalu bandingkan digest berkas staging dan hasil setiap pemindahan. Sebelum menyatakan selesai, verifikasi ulang keseluruhan workbook terpasang dan byte `run.json` saat backup masih tersedia. Pengecualian direktori staging hanya boleh mengarah ke `.spt-export-*` milik folder itu sendiri.
5. Bila penggantian atau verifikasi akhir gagal, coba rollback. Pertahankan staging/backup bila publikasi atau pemulihan tidak selesai. Jalur CLI ini tidak menjamin transaksi atomik lintas beberapa file ketika proses mati atau listrik padam; journal pemulihan proses mati merupakan tanggung jawab jalur desktop.

Unduhan PDF keuangan baru memakai nama file datar `LK_<record-key>_<document-key>.pdf` langsung berdampingan dengan Excel di folder hasil, tanpa subfolder `attachments`. Kunci record dan dokumen menjaga keunikan lintas SPT; `relative_path` tetap menjadi target tautan dan deklarasi byte yang sama, tanpa mengubah penyalin atau writer Excel. Proof/capture lama dengan path bersubfolder tetap dapat dibaca tanpa ditulis ulang; bila unduhan datar baru bertemu hasil lama dengan PDF bersubfolder, validasi semua deklarasi COMPLETE lama sebelum publikasi ke folder tahun kanonis, tanpa memindahkan file lama. Konflik pada folder kanonis ditolak.

Desktop menyalin set Excel serta PDF COMPLETE yang dideklarasikan ke staging di Downloads, mencocokkan SHA-256 setiap salinan dan memegang stream PDF yang diverifikasi, lalu memverifikasi ulang workbook sebelum publikasi. Target baru memakai folder final baru; target lama mengganti hanya file terpilih melalui journal/rollback native. Path harus tetap berada dalam Downloads hasil Known Folder setelah resolusi; junction/symlink tidak boleh mengalihkan publikasi ke luar tujuan. JSON pemulihan dan profil tetap berada di LocalAppData.

Hasil gabungan lama tetap dibaca melalui proof/header/index/Audit fisik serta tautan resume yang cocok; scope yang salah ditolak. Untuk layout run historis yang terverifikasi, desktop memilih folder tahun kanonis tanpa mengganti workbook/PDF lama; CLI meminta folder baru bila set nama berbeda. Konflik layout, identitas periode atau JSON lama pada folder tahun kanonis ditolak dan hasil baru dipertahankan di job privat. Pada target dengan layout terpisah yang lolos pemeriksaan, resume mengindeks workbook lama yang sah bersama hasil baru; COMPLETE job tetap hanya untuk pilihan saat ini, bukan bukti file lama diunduh ulang. Penggantian resume saja tidak meminta consent. Penggantian file SPT/PDF terpilih tetap meminta consent; worker tidak mencantumkan resume pada daftar consent tersebut. Snapshot folder/file, fingerprint, revalidation, native directory guards, Stop dan rollback tetap berlaku pada jalur otomatis. Penolakan consent membatalkan seluruh publikasi dan tidak memperbarui resume.

Bila ID SPT yang sama sudah berada pada nama workbook dengan periode literal berbeda, desktop memvalidasi seluruh scope, tautan indeks dan deklarasi PDF COMPLETE lama lalu memilih folder baru. File lama tetap utuh; resume baru hanya mengindeks hasil job baru, termasuk status PARTIAL yang sebenarnya. Identitas jenis pajak/model yang berubah atau bukti fisik lama yang tidak valid tetap ditolak. Jalur ini tidak menyamakan dua periode dan tidak mengendurkan consent untuk penggantian nama file yang sama; lihat [bukti alias periode](period-metadata-conflict.md).

Rollback menangani kegagalan penggantian biasa dan exception. Sebelum pemindahan pertama, backup privat di-flush dan journal serta notice ditulis atomik. Setiap entri dengan fingerprint lama/baru dan nama pemulihan satu volume disimpan sebelum file dipindahkan; index dipublikasikan terakhir. `recover_publication` dapat memulihkan journal `pending` setelah proses mati, hanya bila scope, direktori, file lama, backup dan file terpasang tetap cocok. Perubahan bersamaan menyebabkan penolakan dan seluruh bukti dipertahankan. Journal `committed` memverifikasi hasil yang sudah selesai, tanpa menggantinya dengan versi lama. Journal `restored` dapat diverifikasi ulang. Lihat [prosedur pemulihan](pemulihan-publikasi.md).

Penggantian beberapa berkas tetap bukan transaksi filesystem atomik saat listrik padam atau kegagalan penyimpanan. Journal membantu pemulihan process death yang diuji; ia tidak mengautentikasi private state terhadap administrator yang menguasai akun. Jangan menghapus data pemulihan untuk membuat direktori terlihat bersih. Bila pemeriksaan menolak, pertahankan semua versi, rebuild capture ke folder baru dan lakukan pemeriksaan privat.

## Saat mengubah perilaku

Tambahkan fixture sintetis untuk kondisi yang berubah, lalu verifikasi invariant yang relevan: identitas, scope, byte/nilai output setelah gagal, tautan pembetulan, COMPLETE/PARTIAL, Stop, dan kepemilikan proses. Perbaikan tampilan tidak perlu mengubah kontrak event atau capture. Perubahan resource/dependensi harus disertai pembaruan fingerprint, allowlist, dan tes readiness bila kontraknya berubah. Lihat [pengembangan](pengembangan.md) dan [kebijakan Python](python-314.md).


Pemetaan tambahan Induk PPN memakai tanggal sumber yang valid secara kalender
dan pilihan Ganti SPT sebelumnya yang tertangkap pada Pembetulan. Pilihan ini
tetap terpisah dari sel nominal pembetulan. Identitas tampilan dan rekening
yang sudah disetujui untuk tidak ditampilkan tetap dicatat dalam Audit.

Induk Badan DOM dapat menampilkan kontrol laporan keuangan, pernyataan
transaksi dan penandatangan dari pemilik yang telah diperiksa. Grid dokumen
tetap berada pada checkpoint, dengan PDF terverifikasi diterbitkan terpisah.
Untuk Induk JSON, rotasi penyedia hanya menambah satu kombinasi hash v9 yang
ditinjau. Bukti kontrol dan katalog dari pengambilan yang sama tetap wajib.
Ekspor ulang dari checkpoint v3 tidak memperoleh bukti v9 dari build baru.
