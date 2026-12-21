# SPT Downloader

Aplikasi lokal untuk mengambil SPT Coretax melalui akses yang diizinkan dan mengekspornya ke Excel. Tersedia antarmuka Windows dan CLI. Pengambilan data hanya memakai navigasi baca, mempertahankan identitas serta nilai sumber, dan mencatat kelengkapan hasil secara eksplisit.

**Untuk kontributor:** mulai dari [panduan pengembangan](docs/README.md) dan [peta fungsi dalam kode](docs/peta-kode.md). Panduan tersebut mencakup setup `uv`, arsitektur, pengujian di GitHub runner, CI, kebijakan Python produksi, dan penerimaan manual.

Untuk mengetahui perubahan yang sudah masuk `main`, bukti pengujian terbaru, dan pekerjaan yang masih terbuka, baca [snapshot status proyek 10 Desember 2026](docs/status-2026-12-10.md). Snapshot bukan daftar fitur yang dijanjikan atau penunjuk artifact terbaru.

## Memakai aplikasi Windows

**Status fitur:** kode ini mencakup pemilihan SPT, workbook terpisah untuk setiap masa dan Model SPT literal, PDF keuangan/auditan Badan langsung di folder Excel, template form PPh 21/26/PPN/Unifikasi, sorting jenis pajak, dan logging diagnostik lokal. **JSON** menjadi bawaan Pengaturan desktop baru; pilihan **DOM** yang sudah disimpan tetap dihormati. CLI/library tetap memakai DOM bila mode tidak diberikan; gunakan `--detail-source json-first` untuk memilih JSON-hybrid secara eksplisit. JSON primer hanya digunakan untuk format teramati yang dapat diverifikasi; format yang belum didukung memakai fallback DOM yang diaudit, bukan mengabaikan kegagalan identitas atau otorisasi. Cocokkan hasil dan artifact dengan commit/run yang akan dipakai; [catatan integrasi lama](docs/README.md#catatan-teknis-dan-bukti-historis) bukan penunjuk build terbaru. Penerimaan manual/live tetap terpisah dari tes sintetis dan build.

Unduh artifact produksi `SPTDownloader-Windows-x64-<commit>-python3.14.8-attempt<nomor>` dari run `main` yang berhasil pada [Build Windows app](https://github.com/cepeter-job/spt-downloader/actions/workflows/windows-build.yml). Cocokkan commit, run/attempt, artifact ID, dan profil Python, ekstrak seluruh isinya, lalu jalankan **SPTDownloader.exe**. GUI dan worker memakai CPython 3.14.8 x64/GIL yang sama. Lihat [cara memverifikasi artifact](docs/ci-dan-rilis.md#memverifikasi-artifact).

Distribusi baru menyertakan `build-info.json` dan `distribution-sbom.json` bersama executable, lisensi, petunjuk, laporan self-test, dan checksum. Maintainer dapat mempromosikan artifact `main` yang terverifikasi menjadi release tersimpan melalui [prosedur promosi dan rollback](docs/promosi-dan-rollback.md); keberadaan prosedur bukan bukti sebuah release sudah diterbitkan.

Aplikasi ditujukan untuk Windows 10/11 x64. Membuka GUI tidak memerlukan administrator atau Python pada PATH. Lokasi portable yang dapat dipakai adalah `%LOCALAPPDATA%\Programs\SPTDownloader`. Executable belum memiliki tanda tangan Authenticode dari penerbit; checksum dan provenance build memiliki fungsi berbeda dari tanda tangan penerbit.

1. Buka **Pengaturan** bila perlu. Pilih browser `msedge` atau `chrome`, **Sumber detail SPT**, dan preferensi background. Login selalu melalui Coretax → Satu; tidak ada pilihan origin. Masukkan akun/password pada dialog Windows untuk login tersimpan, atau biarkan akun kosong untuk login manual.
2. Masukkan **NPWP tepat 16 digit ASCII** dan **tahun pajak empat digit**. Spasi, pemisah, dan perubahan otomatis atas input tidak diterima. Klik **Mulai unduh**. Hanya satu aplikasi/job yang boleh menggunakan profil khusus ini pada saat yang sama.
3. Persiapan pertama memeriksa runtime yang sesuai atau menyiapkan CPython produksi terisolasi di `%LOCALAPPDATA%\SPTDownloader`, kemudian memasang dependensi dengan `uv` dan pemeriksaan hash. Persiapan membutuhkan akses unduhan paket/runtime; pengambilan SPT membutuhkan koneksi intranet berizin dan Edge/Chrome terpasang. Kegagalan setup dapat dicoba kembali.
4. Selesaikan CAPTCHA, MFA, atau login yang tidak dikenali pada browser aplikasi yang terlihat. Login otomatis hanya berlaku untuk form yang sudah diperiksa dan kredensial yang cocok dengan origin. Bila pemindahan sesi ke headless ditolak, browser tetap terlihat.
5. Setelah daftar SPT muncul, cari menurut jenis pajak, masa, pembetulan, atau ID. Gunakan **All**, **Pemb. Terakhir**, **SPT PPh 21**, **SPT Unifikasi**, atau **PPN** untuk menyiapkan pilihan. PPh 21 mencakup PPh Pasal 21/26; Unifikasi terpisah. Pemb. Terakhir memilih pembetulan tertinggi per jenis dan masa/tahun, atau Normal jika tidak ada pembetulan. Periksa pilihan lalu klik **Sedot SPT terpilih** untuk mengambil rincian ID yang dikonfirmasi. Menutup dialog pemilihan membatalkan pekerjaan.
6. `resume.xlsx` diperbarui otomatis tanpa konfirmasi setelah scope dan file lama lolos pemeriksaan. Jika **file SPT/PDF terpilih** sudah ada, periksa **folder yang ditampilkan dan daftar file yang akan diganti**. **Jangan ganti**, Escape, atau menutup dialog mempertahankan seluruh hasil lama dan membatalkan publikasi, termasuk pembaruan resume. **Ganti file tersebut** menyetujui penggantian pada folder itu. File masa lain yang tidak dipilih tetap tersimpan; `resume.xlsx` mengindeks seluruh workbook dalam folder yang scope-nya telah diverifikasi.
7. Tunggu status terminal. **100% berarti COMPLETE untuk pilihan yang dikonfirmasi, setelah verifikasi workbook, publikasi, dan pembersihan proses milik aplikasi.** Klik **Buka folder hasil** (atau **Buka hasil sementara** untuk PARTIAL) hanya jika lokasi hasil telah disahkan controller.

**Stop** meminta pembatalan pekerjaan; checkpoint yang tersedia tetap disimpan sebagai data belum lengkap. Aplikasi menutup proses worker/browser yang dimilikinya; worker yang tidak berhenti diterminasi setelah 15 detik. Menutup jendela utama saat pekerjaan berjalan meminta konfirmasi. Permintaan atau jawaban lama tidak melanjutkan pekerjaan yang sudah dihentikan. File SPT/PDF hasil terdahulu tidak diganti tanpa persetujuan; pembaruan resume otomatis tetap melewati pemeriksaan scope dan race.

Penulisan checkpoint saat Stop menggunakan file sementara yang di-flush sebelum penggantian atomik. Bila disk penuh atau penggantian gagal, checkpoint lama tetap dipertahankan dan hasil job tetap CANCELLED. Profil login sementara yang kepemilikannya dapat diverifikasi dibersihkan setelah proses milik aplikasi berakhir atau pada persiapan berikutnya. Profil aktif, profil utama, folder lama tanpa penanda, dan path yang berubah tetap dipertahankan; lihat [pemeliharaan data privat](docs/pemeliharaan-privat.md).

### Tools

Klik **Tools** di sebelah **Buka folder hasil** untuk membuka jendela pilihan di tengah layar. MPN dan Detail Faktur memakai input masing-masing, tanpa mengubah NPWP dan tahun pajak pada formulir SPT utama.

- **Unduh MPN** meminta NPWP dan tahun pajak di dialog tersendiri, lalu mengambil pembayaran Accounting dengan cakupan tahun pajak pilihan. Aplikasi memakai login Coretax dan meminta konfirmasi sebelum mengganti workbook MPN lama.
- **Unduh detail faktur** meminta NPWP dan tahun pajak di dialog tersendiri, lalu menjalankan pencarian Appportal Januari–Desember untuk **Penjual** dan **Pembeli** dengan filter **Semua** dan **Semua Status**. Setiap hasil berisi CSV **Faktur Penjualan** atau **Faktur Pembelian** dan CSV **Detil Objek Faktur**. Lihat `Audit_Faktur.csv` untuk hasil setiap masa dan peran, termasuk hasil kosong atau belum lengkap.

Isi **Username Appportal** pada **Pengaturan**. Login otomatis Appportal memakai password Coretax/Satu yang tersimpan di Windows Credential Manager. Browser aplikasi tetap tersedia untuk login manual atau menyelesaikan challenge.

- **Download KKP EWS** meminta tautan kasus dari **My Cases** di EWS. Selesaikan login Satu Kemenkeu jika diminta, lalu buka hasil dari aplikasi. NPWP 16 digit dan nama WP dibaca dari halaman kasus EWS. Tahun pajak memakai tahun awal Periode kasus. Jika label Periode kasus tidak ada, semua baris daftar KKP terverifikasi harus memiliki tahun pajak yang valid dan sama. Tidak perlu memilih folder. Seperti Detail Faktur, KKP EWS memakai folder bersama berdasarkan NPWP dan tahun. Hasil berada di `KKP EWS/` langsung di bawah folder tahun. Untuk hasil PARTIAL, masukkan kembali tautan kasus yang sama. Aplikasi memverifikasi file lama, menambahkan file yang belum ada, dan memperbarui monitor.xls. Hasil COMPLETE tetap dilindungi dari penggantian. File asli `.xlsm` berada di folder objek pajak sesuai katalog KKP Generator (Badan, PPh 21/26, Unifikasi, PPN/PPnBM) dan dinamai sesuai Masa Pajak (`<Masa Pajak>.xlsm`), sementara riwayat nama asli EWS (`file name`), `Jenis Pajak`, dan `Masa Pajak` dicatat di `monitor.xls`. Secara default penanda Windows Mark of the Web (`Zone.Identifier`) tetap dipertahankan; centang opsi `trust file KKP macro agar bisa dipakai langsung` di dialog tautan EWS bila ingin menghapus blokir file `.xlsm` terverifikasi secara otomatis setelah diunduh. Mode browser mengikuti Pengaturan; login manual dapat membuka browser terlihat sementara. Jika ada unduhan yang belum berhasil, statusnya `PARTIAL`.

Hasil faktur berada di `Detail Faktur\` langsung di bawah folder tahun bersama untuk NPWP yang sama. Jika belum tersedia, aplikasi membuat folder `Downloads\<NPWP> - <Nama WP>\<Tahun>\`. Unduhan ulang ditolak jika tujuan sudah ada. Jika nama belum terverifikasi, folder bertanda **Nama WP Belum Terverifikasi** hanya berisi audit dan hasil tetap `PARTIAL`. Kolom **Keterangan** menunjukkan tahap pencarian atau unduhan yang terhenti.

Setelah unduhan, `Faktur Gabungan.xlsx` memuat tab **Faktur Pembelian** dan **Faktur Penjualan**. Masing-masing mencocokkan `TAX_INVOICE_NUMBER` dan `NO_FAKTUR` secara persis untuk tahun dan masa yang sama. Setiap baris detail yang cocok membawa kolom faktur dan nama kedua CSV sumber. Baris tanpa pasangan atau dengan nomor ambigu tetap terlihat melalui kolom **Status pencocokan**. Kolom nominal yang didukung memakai angka Excel dengan tampilan akuntansi tanpa desimal. Tanggal detail dan tanggal faktur pembelian memakai tanggal Excel jika format sumbernya valid. Nomor faktur, NPWP, tanggal faktur penjualan, dan nilai dengan format atau presisi yang tidak didukung tetap berupa teks.

Pada hasil `COMPLETE`, aplikasi membaca kembali Excel dan memverifikasi barisnya sebelum menerbitkan workbook dan `Audit_Faktur.csv` saja ke folder hasil. Hasil `PARTIAL` tetap menyertakan CSV faktur dan detail yang berhasil diunduh sesuai pemeriksaan identitas hasil.

Jika unduhan terhenti, buka kembali **Unduh detail faktur** dengan NPWP dan tahun yang sama. Dengan akun Appportal tersimpan yang sama dan browser di background, aplikasi otomatis melanjutkan masa dan peran yang kedua CSV-nya lolos pemeriksaan checkpoint. Audit menandai pasangan yang dipakai ulang. Aplikasi mencari ulang kombinasi lainnya, termasuk hasil kosong sebelumnya. Jika checkpoint yang sah tidak tersedia atau login dilakukan manual, aplikasi mencari semua kombinasi dari Appportal. Penerbitan COMPLETE dengan akun yang terverifikasi menonaktifkan checkpoint untuk akun dan scope itu.

**Jalankan browser di background** juga berlaku untuk Detail Faktur. Jika login manual diperlukan, jendela browser hanya dipakai untuk login dan aplikasi memverifikasi sesi background sebelum memulai pencarian. **Hapus login** menghapus kedua username dan password bersama dari penyimpanan aplikasi.

### Log diagnostik untuk bugfixing

Buka **Pengaturan → Buka folder log** untuk melihat diagnostik lokal berotasi. Log mencatat tahap, durasi, status, dan lokasi error tanpa menyalin data SPT/kredensial atau raw stdout/stderr. Lihat [cara menggunakan log, level DEBUG, retensi, dan batas privasi](docs/diagnostik.md). Logging bukan bukti COMPLETE dan tidak mengunggah data otomatis.

### Login tersimpan

Simpan akun dan password pada **Pengaturan**, tutup dialog, lalu pilih **Mulai unduh** dengan NPWP dan tahun yang diizinkan. Login otomatis berjalan sebagai bagian unduhan melalui Coretax → Satu. Tidak ada tombol atau operasi Cek login terpisah. Akun kosong memakai login manual; CAPTCHA/MFA dan form yang tidak dikenali diselesaikan pada browser terlihat.

Password disimpan hanya di Windows Credential Manager, terikat pada origin Satu yang diizinkan. Password kosong mempertahankan entri lama; penghapusan lewat **Hapus login** meminta konfirmasi. File preferensi tidak menyimpan password, token, atau cookie. Untuk akun tersimpan, setiap unduhan memakai profil sementara baru dan mencocokkan akun sebelum mengisi form; sesi SSO yang identitasnya belum terkait akun tidak cukup untuk memulai unduhan otomatis.

Saat menutup Pengaturan atau aplikasi dengan perubahan yang belum disimpan, pilih **Simpan**, **Abaikan**, atau **Kembali**. Escape/X pada keputusan sama dengan Kembali. Kegagalan simpan mempertahankan dialog. Jika login sudah disimpan/dihapus tetapi preferensi gagal ditulis, pesan menjelaskan hasil sebagian itu; Abaikan tidak membatalkan perubahan login yang sudah berhasil.

### Bahasa sesi Coretax

Pengambilan SPT memerlukan tampilan Bahasa Indonesia (ID) dan format angka Indonesia yang dapat diverifikasi. Jika sesi tidak sesuai, buka Coretax, ubah pengaturan bahasa/angka, lalu ulangi unduhan. Aplikasi tidak mengubah pengaturan akun secara otomatis. Lihat [checklist bahasa sesi](docs/penerimaan-manual.md#bahasa-sesi-coretax).

### Setelah login manual

Rute `https://coretax.intranet.pajak.go.id/home/id-ID/` hanya menjadi petunjuk navigasi. Aplikasi membuka alamat pencarian wajib pajak yang dikenal satu kali, lalu menunggu kontrol `ObjectPermitNumber` terlihat. Homepage saja tidak membuktikan autentikasi siap. Batas lima menit adalah tenggat maksimum; pekerjaan berlanjut segera setelah kontrol pencarian terverifikasi. Mekanisme yang sama dipakai sesudah pengiriman password pada alur unduhan tanpa mencoba password untuk kedua kali.

## Migrasi folder hasil historis (offline)

Gunakan tool dari checkout pengembangan, bukan saat aplikasi atau CLI sedang
melakukan scraping/publikasi. Migrasi ini menyalin hasil dari root duplikat
dengan NPWP dan tahun yang sama ke satu root resmi yang dibuktikan
oleh resume.xlsx SPT. Nama folder saja bukan bukti bahwa isi workbook benar.
Run historis dipertahankan utuh agar tautan relatif dan data pemulihan lama
tidak rusak. Tidak ada flattening, penghapusan sumber, atau rename otomatis.

Dry-run (read-only; opsi receipt membuat satu manifest privat baru di luar
Downloads dan direktori jobs):

```powershell
python -m scripts.migrate_historical_output dry-run --downloads "$HOME\Downloads" --npwp <NPWP16> --year 2025 --target-name "<NPWP16> - <Nama resmi WP>" --receipt "$HOME\migration-plan.json"
```

Periksa manifest dan SHA256 plan secara lokal. Manifest berisi path privat dan
inventaris checksum; jangan unggah atau commit manifest. Konflik nama
case-insensitive, file/folder berbeda, receipt scope tidak valid, junction,
atau direktori staging publikasi yang belum selesai ditolak. Unit identik
tidak disalin ulang; isi folder yang berbeda tidak digabung secara rekursif.
Jika menggunakan dasar tahun submit, nyatakan `--basis submission`.

Setelah semua job dihentikan dan operator menyetujui SHA256 plan tersebut:

```powershell
python -m scripts.migrate_historical_output apply --receipt "$HOME\migration-plan.json" --approve-sha256 <SHA256-plan>
```

Setiap unit disalin ke staging baru pada volume Downloads, di-flush,
diverifikasi ulang, lalu dipindahkan tanpa replace (aktivasi hanya Windows).
Jika terhenti, gunakan receipt dan hash yang sama:

```powershell
python -m scripts.migrate_historical_output recover --receipt "$HOME\migration-plan.json" --approve-sha256 <SHA256-plan>
```

Recovery memverifikasi baseline, seluruh sumber dan unit yang telah terpasang;
unit identik dilewati, perubahan tak terduga menghentikan proses. Folder
staging yang tertinggal dipertahankan untuk pemeriksaan. Migrasi bersifat
copy-only per unit, bukan transaksi atomik seluruh pohon, dan tidak mengubah
checkpoint AppData. Verifikasi sumber dan hasil sebelum mempertimbangkan
pengarsipan alias atau perubahan struktur lebih lanjut. Migrasi ini tidak
menyelesaikan promosi nama sementara ketika belum ada root resmi terverifikasi,
dan tidak menghapus duplikasi fisik sumber secara otomatis.

## Lokasi hasil dan kerahasiaan

Downloads ditentukan melalui Windows Known Folder API, termasuk lokasi yang dipindahkan, OneDrive, jaringan, atau nama non-ASCII.

| Isi | Lokasi |
| --- | --- |
| Set Excel yang dipublikasikan desktop | `<Downloads aktual>\NPWP - NAMA WP\TAHUN PAJAK\` |
| Checkpoint dan data pemulihan desktop | `%LOCALAPPDATA%\SPTDownloader\jobs\<job-id>\` |
| Profil browser khusus desktop | `%LOCALAPPDATA%\SPTDownloader\profile\` |
| Runtime, paket, dan preferensi desktop | `%LOCALAPPDATA%\SPTDownloader\` |

Identitas folder desktop adalah NPWP 16 digit yang cocok persis, lalu tahun pajak; nama WP adalah label tampilan. SPT, Detail Faktur, dan KKP EWS memakai resolver yang sama. Jika ada satu folder NPWP, gunakan kembali folder itu tanpa mengganti nama. Jika ada beberapa folder, hanya satu folder dengan nama yang dibuktikan oleh resume.xlsx SPT yang valid dapat dipilih; scope yang bertentangan atau ambigu ditolak. Resume historis dapat digunakan sebagai bukti scope tanpa mengubah hasil lama. Promosi nama sementara dari Faktur dan penggabungan folder lama memerlukan migrasi terverifikasi tersendiri. Nama sumber tetap literal di Excel.

Windows memperlakukan `CON`, `PRN`, `AUX`, `NUL`, nama `COM`/`LPT` tertentu, dan bentuk dengan ekstensi sebagai perangkat, bukan berkas. CLI dan desktop menolak **komponen path final** yang tepat cocok dengan nama perangkat tersebut. Nama pajak seperti `CON` tetap sah bila berada di dalam folder berawalan NPWP (`<NPWP> - CON`); workbook tetap menggunakan prefiks `SPT_`. Nama sumber di metadata/Excel tidak diubah, dan penolakan tidak mengizinkan penggantian otomatis.

Saat penggantian disetujui, desktop memakai folder ekspor sebelumnya yang ditampilkan pada dialog. Aplikasi memeriksa ulang folder dan file tersebut sebelum menggantinya; perubahan sejak konfirmasi menghentikan publikasi.

Workbook, checkpoint, dan profil merupakan data rahasia lokal. Workbook tidak terenkripsi. Jangan unggah berkas tersebut, cookie, kredensial, atau tangkapan layar berisi data wajib pajak ke issue, PR, log publik, atau percakapan.

## Cakupan pengambilan

Dasar seleksi bawaan adalah **masa/tahun pajak**, bukan tahun penyampaian. SPT Desember 2025 yang disampaikan Januari 2026 termasuk ekspor tahun pajak 2025. CLI menyediakan `--year-basis submission` bila seleksi memang harus berdasarkan tanggal penyampaian.

Aplikasi membuka `/returnsheets/id-ID/taxpayer-search`, memilih NPWP yang cocok persis, menemukan daftar status yang tersedia bagi wajib pajak tersebut, lalu membaca seluruh halaman. Respons JSON yang diamati berasal dari navigasi UI itu sendiri. `TotalRecords` direkonsiliasi dengan baris yang dibaca; aplikasi tidak mengambil token autentikasi atau menjalankan request penulisan API tersendiri.

Inventaris mencakup jenis SPT, masa, dan pembetulan yang ditemukan dalam scope. Desktop kemudian mengambil rincian hanya untuk pilihan pengguna dan mencatat jumlah serta ID yang dipilih. Pilihan kosong atau ID yang tidak sah tidak otomatis menjadi pilihan semua SPT. `RecordId` yang sama pada beberapa daftar status diekspor sekali dengan asal kemunculannya dicatat. ID pembetulan berbeda tetap menjadi entri terpisah. Format tahun yang tidak dapat dibuktikan menjadi error, bukan alasan untuk membuang SPT secara diam-diam.

Setiap detail dibuka hanya melalui kontrol **View** yang dikenali. URL detail harus cocok dengan wajib pajak dan identitas SPT. Tab yang tersedia, field baca, tabel, dan paginasi yang didukung diambil; tab dinonaktifkan tidak dijelajahi. Tautan PDF laporan keuangan/auditan yang sudah terlihat sebagai href biasa pada Induk Badan terverifikasi dapat diunduh melalui GET pada origin HTTPS yang disetujui. Redirect, kontrol pembentukan dokumen, HTML, byte/ukuran/hash yang tidak valid, serta scope tidak cocok tetap ditolak atau dilaporkan PARTIAL. Hanya PDF yang dideklarasikan COMPLETE dan diverifikasi ikut dipublikasikan dengan tautan relatif pada Audit resume; metadata bukan bukti bahwa byte PDF sudah diunduh. PDF/BPE/lampiran lain, pembuatan PDF jarak jauh, dan dialog rincian per baris tetap di luar cakupan.

**COMPLETE** berarti cakupan halaman yang didukung telah direkonsiliasi; pada desktop, hasil ini berlaku untuk subset SPT yang dikonfirmasi. Status ini tidak menyatakan bahwa seluruh tahun, dokumen, atau objek database Coretax sudah diunduh. Layout yang tidak didukung, halaman gagal, batas pengujian, atau pembatalan tetap membatasi status hasil sesuai tahapnya. Baca **Ringkasan → Status** dan lembar **Audit** pada `resume.xlsx`.

## Susunan workbook

Setiap job live penuh CLI mengambil MPN setelah detail SPT, termasuk saat
inventaris SPT Dilaporkan yang sah kosong. Di desktop, pilih **Tools → Unduh MPN**.
Tahun mengikuti **masa/tahun pajak induk**, sehingga pembayaran tahun berikutnya
tetap dapat masuk. Pengambilan memilih **Debit** pada **Menampilkan Debit/Kredit**
serta **No** pada **Tampilkan Transaksi yang Dibatalkan** dan **Menampilkan
transaksi dengan nilai 0**. Inventaris hanya mencakup induk Debit yang tidak
dibatalkan dan bernilai nonnol. Mode DOM
memakai tampilan detail hanya jika identitas dan seluruh nilai presisinya cocok;
satu detail induk memakai JSON asli seluruhnya bila DOM tidak lengkap atau ambigu.
Mode JSON memakai respons XHR asli `list`/`listdetail` dari navigasi baca UI.

Audit MPN mencatat cakupan Debit dan pengecualian nilai nol, jumlah induk/detail, pembayaran terpilih, sumber DOM/JSON,
detail dikecualikan, unresolved, duplikat dan status komponen. Batas atau kegagalan
MPN membuat pekerjaan MPN atau job live penuh CLI **PARTIAL**. `--inventory-only`
dan ekspor offline capture lama tidak menambahkan cakupan MPN. Checkpoint dan
respons Accounting asli tetap privat di folder job; JSON MPN mentah tidak disalin
ke folder hasil. File MPN yang sudah ada masuk daftar persetujuan penggantian.

Resume baru mengikuti template operator: Ringkasan, Daftar SPT dan Audit, dengan
label Total Pilihan SPT, jumlah capture COMPLETE, grafik dinamis dan tautan MPN.
Layout administratif lama tetap dapat diverifikasi saat hasil lama dipertahankan.

| Berkas | Isi |
| --- | --- |
| `resume.xlsx` | Ringkasan proses saat ini, Daftar SPT, dan Audit; indeks menaut ke workbook serta lembar detail yang tepat. Pada desktop, ringkasan menyatakan pilihan pengguna. |
| `MPN_<tahun>.xlsx` | Pembayaran Accounting dari induk Debit bernilai nonnol dengan `Amount` detail negatif dan tahun pada masa pajak induk sesuai tahun job. Sheet MPN dan Audit terpisah dari hitungan SPT. |
| `SPT_Badan_<masa-tahun>_<model>.xlsx` | Normal, Pembetulan 1, Pembetulan 2, dan seterusnya memiliki file terpisah; setiap file berisi seluruh form teramati milik model itu. |
| `SPT Masa 21/SPT_21_<masa>_<model>.xlsx` | Satu file per masa literal dan model PPh Pasal 21/26, satu sheet per form/tab teramati. |
| `SPT Masa Unifikasi/SPT_Unifikasi_<masa>_<model>.xlsx` | Satu file per masa literal dan model PPh Unifikasi, satu sheet per form/tab teramati. |
| `SPT Masa PPN/SPT_PPN_<masa>_<model>.xlsx` | Satu file per masa literal dan model PPN, satu sheet per form/tab teramati. |
| `SPT_<jenis>_<masa-tahun>_<model>.xlsx` | Pemisahan masa/model yang sama untuk jenis pajak lainnya yang benar-benar tertangkap. |

**PDF laporan keuangan yang baru diunduh tersimpan langsung di folder hasil yang sama dengan Excel**, tanpa subfolder `attachments`. Nama `LK_<record-key>_<document-key>.pdf` tetap unik per SPT dan dokumen; tautan relatif pada Audit/proof mengarah ke file itu. Capture/proof lama tidak ditulis ulang atau dipindahkan. Untuk beralih dari hasil dengan PDF bersubfolder ke unduhan baru yang datar, desktop memeriksa hasil historis lalu memakai folder tahun kanonis. Jika layout lama sudah berada di folder tahun kanonis, publikasi ditolak sampai konflik diselesaikan.

**Normal dan setiap nomor pembetulan memiliki file sendiri.** Masa/model berasal dari sumber, disanitasi hanya untuk keamanan nama file; nilai literal dan nol awal tetap disimpan dalam proof. Contoh: `SPT Masa PPN/SPT_PPN_Januari 2025_Normal.xlsx` dan `SPT Masa PPN/SPT_PPN_Januari 2025_Pembetulan 1.xlsx`. Aturan ini menggantikan penggabungan model pada spesifikasi lama.

Workbook SPT jenis/masa/model **hanya berisi lembar form**; Ringkasan, Daftar SPT, dan Audit hanya berada di `resume.xlsx`. Banner judul/NPWP/tahun/tautan umum serta header/footer cetak tidak ditambahkan pada lembar form. Field sumber, teks konteks, path bagian, dan header kolom tabel tetap disimpan. Tidak ada workbook masa/jenis yang dibuat bila datanya tidak terambil. **Pertahankan seluruh hierarki folder dan jangan mengganti nama workbook** agar tautan relatif tetap berfungsi. Folder hasil dapat dipindahkan bersama. Form yang memakai template mempertahankan layout, style dan merge bawaan yang disetujui. Renderer generik memakai tabel berfilter/freeze panes. NPWP/ID tetap teks; slot moneter terverifikasi dapat memakai angka Excel sesuai aturan di bawah.

Checkpoint mempertahankan nilai sumber. Di Excel, NPWP/ID, nol awal dan teks yang menyerupai formula tetap literal. Slot moneter pada template yang didukung dapat dikonversi menjadi angka Excel hanya dengan format id-ID dan batas presisi yang terverifikasi; teks malformed atau berpresisi tidak aman tidak ditebak atau dibulatkan. Hitungan ringkasan tetap numerik. Rincian renderer dan pengecualian tampilan ada pada [kontrak Excel](docs/arsitektur.md#kontrak-excel-dan-transaksi-publikasi). Sel yang melebihi 32.767 karakter, karakter XML yang tidak didukung, atau angka numerik yang akan kehilangan presisi menghentikan ekspor secara eksplisit. Teks konteks halaman yang panjang dipecah antar-sel tanpa pemotongan. Hanya URL HTTP/HTTPS menjadi tautan aktif.

Seluruh set ditulis ke staging dan diperiksa sebelum publikasi. Workbook SPT baru menyimpan deklarasi scope/identitas/form/PDF dalam properti dokumen XLSX nonvisual `identifier`; workbook lama masih diperiksa melalui header/index/Audit fisiknya, secara independen dari `run.json`. Resume tetap membuktikan scope melalui sheet administratif. Proof pada output baru wajib cocok dengan capture terpilih dan sheet fisiknya; proof yang hilang, berubah, atau tidak sah ditolak. Pemeriksaan hasil lama mendukung format legacy tetapi tetap menolak scope lain. Metadata bukan tanda tangan digital maupun pengganti verifikasi byte/hash PDF. Benturan nama berkas tanpa membedakan kapital dan berkas tak dikenal ditolak. Kegagalan penggantian mencoba rollback serta mempertahankan data pemulihan. Proses mati atau listrik padam di tengah penggantian beberapa berkas tidak memiliki jaminan transaksi atomik. Gunakan folder baru saat mengubah scope atau memulihkan publikasi yang terblokir.

Penggantian desktop bekerja **per file SPT/PDF yang disetujui**. Workbook masa/model yang tercantum pada dialog diganti seluruhnya dengan hasil pilihan saat ini. File model atau masa lain yang tidak dipilih tetap utuh. `resume.xlsx` diperbarui otomatis hanya setelah pemeriksaan scope/fingerprint/race lolos, bukan izin untuk menimpa SPT/PDF lain. Pada publikasi desktop ke folder existing yang lolos verifikasi, resume baru mengindeks workbook sah yang dipertahankan bersama hasil baru. Indeks folder gabungan bukan bukti file lama diunduh ulang: status COMPLETE pekerjaan tetap untuk SPT yang dipilih pada proses ini.

Hasil desktop baru di Downloads hanya berisi Excel dan PDF. JSON sumber tetap disimpan di job privat untuk verifikasi/resume, tidak disalin ke folder hasil. Jika JSON lama berada di folder run historis, bukti tersebut tetap utuh saat publikasi kanonis baru. Jika JSON lama berada di folder tahun kanonis, publikasi ditolak sampai konflik diselesaikan secara terverifikasi; hasil baru tetap di job privat.

Desktop memvalidasi scope, tautan resume, dan seluruh PDF COMPLETE hasil gabungan historis sebelum publikasi format terpisah di folder tahun kanonis. Konflik layout atau identitas periode di folder kanonis memblokir publikasi; tidak ada folder timestamp baru yang dibuat. File lama tidak dihapus atau diganti saat migrasi ini. Untuk membuat ulang capture lama melalui CLI, pilih **folder output baru** melalui `--from-json ... --output ...`. Susunan lama tidak ditimpa atau dihapus secara otomatis ketika set nama berkasnya berbeda. Path output relatif maupun absolut didukung; pindahkan seluruh folder hasil bersama agar tautannya tetap utuh.

## Memakai CLI di Windows

CLI tetap memakai argumen dan checkpoint untuk menentukan cakupan serta folder output. CLI tidak memakai dialog pemilihan atau persetujuan penggantian milik desktop; pengambilan biasa tetap memproses inventaris dalam cakupan argumennya, kecuali dibatasi oleh opsi di bawah.

Pasang `uv` sesuai [kebijakan toolchain](docs/python-314.md), lalu jalankan **setup.cmd** dari checkout ini. Setelah setup berhasil, jalankan **run.cmd** untuk mengisi NPWP dan tahun secara interaktif. Login dilakukan langsung di browser terpisah; selesaikan password, CAPTCHA, atau MFA di sana, lalu tekan Enter pada terminal bila diminta.

`run.cmd` **selalu membuka browser milik CLI sendiri** dan tidak lagi memeriksa port 9235 atau memakai sesi login yang kebetulan aktif. Penggunaan ulang lewat CDP adalah opsi lanjutan yang harus diminta secara eksplisit dengan `--reuse-browser` serta `--profile` yang cocok. Jangan mengekspos endpoint debugging ke jaringan atau memakai profil pribadi.

Contoh berikut untuk **Command Prompt**. Ganti `NPWP_16_DIGIT_ANDA` dengan NPWP yang memang berwenang Anda akses; placeholder sengaja bukan NPWP valid. Tentukan folder baru di luar checkout untuk data lokal.

```bat
.venv\Scripts\python.exe coretax.py --npwp NPWP_16_DIGIT_ANDA --year 2025 --output "%LOCALAPPDATA%\SPTDownloader-CLI\run-baru" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\profile"
```

### Pagination daftar SPT di aplikasi Windows

Mode **JSON** dapat mempercepat pengambilan ulang daftar SPT Dilaporkan untuk
NPWP dan tahun yang sama. Aplikasi memakai bukti pembandingan dari cache job
privat. Jika bukti belum ada atau daftar berubah, browser mengambil daftar
dan membandingkan partisi yang punya lebih dari satu halaman untuk
pengambilan berikutnya. Mode **DOM** memakai jalur browser.

### Pilot pagination langsung SPT Dilaporkan

Tambahkan `--inventory-only --pilot-direct-pagination` pada pengambilan CLI
baru dengan profil browser khusus. Pilot membandingkan jumlah, RecordId,
dan urutan tiap halaman API dengan pengambilan browser yang sudah
direkonsiliasi. Lihat `audit[].direct_pagination_pilot` dalam
`inventory.json`. Hasil `matched` berarti semua halaman partisi cocok.
Jika pembandingan gagal, hasil browser yang sudah diverifikasi tetap dipakai,
termasuk fallback DOM yang berlaku. Pilot tidak mempercepat pengambilan ini.

Untuk mempercepat pengambilan berikutnya dengan lingkup yang sama, gunakan
`--direct-pagination-baseline "C:\lokasi-privat\inventory.json"` dengan
`inventory.json` yang direkonsiliasi dan berstatus `matched` dari pilot.
Halaman pertama tetap diverifikasi di browser. Halaman berikutnya dipakai
langsung hanya jika respons dan urutannya sama persis dengan bukti tersebut.
Perubahan data atau kegagalan validasi mengembalikan partisi ke pagination
browser. Opsi ini dapat dipakai dengan pengambilan detail atau
`--inventory-only`. Lihat `audit[].direct_pagination` untuk hasilnya;
`reason` berisi kategori tetap untuk menjelaskan fallback tanpa data sensitif.

### API MPN

Untuk mengambil **MPN saja** tanpa mengunduh daftar dan detail SPT, gunakan
`--mpn-only`. Tambahkan `--mpn-direct-api` untuk menguji transport API:

```powershell
.\.venv\Scripts\python.exe coretax.py --mpn-only --mpn-direct-api --profile "$env:LOCALAPPDATA\SPTDownloader-CLI\profile-mpn"
```

Masukkan NPWP dan tahun pajak saat diminta. Gunakan folder output baru dan
profil browser khusus. Tanpa `--mpn-direct-api`, mode ini memakai jalur browser
MPN biasa. Hasil berisi `MPN_<tahun>.xlsx`, `resume.xlsx` dan checkpoint privat,
tanpa workbook SPT. Mode ini hanya memakai Masa Pajak induk; pengambilan
ulang harus dimulai sebagai job baru, bukan `--resume`.
`--from-json` tetap tersedia untuk membangun ulang workbook secara offline
dengan bukti asli yang tersimpan.

Untuk mencoba pembacaan API MPN, tambahkan `--mpn-direct-api` pada proses CLI
live baru yang mencakup MPN dan memakai profil browser khusus. CLI memverifikasi
Cari dan satu Detail Transaksi melalui Buku Besar WP, lalu membaca halaman
lanjutan dan detail berikutnya melalui API Accounting. Ketiga filter Buku
Besar WP tetap berlaku dan lingkup tahun mengikuti Masa Pajak induk. Hasil tetap PARTIAL jika respons atau sumber Accounting belum lolos
verifikasi. Mode ini memerlukan provider Accounting yang sudah ditinjau dan
tidak berlaku untuk resume, ekspor offline, atau inventaris saja.

### Eksperimen API-first L3-B

Gunakan `--spt-badan-only --detail-source json-first --l3b-api-first`
untuk capture CLI baru dengan browser milik aplikasi. Mode opt-in ini
memverifikasi halaman pertama L3-B dan footer DOM terhadap respons asli,
kemudian mengambil halaman berikutnya langsung melalui API tanpa klik
paginator. Request harus berasal dari dokumen, identitas, dan query yang
terverifikasi; hanya offset First yang boleh berubah. Respons asli tetap
disimpan oleh observer untuk proyeksi native dan replay checkpoint.

Jika profil browser menyimpan ukuran atau posisi halaman sebelumnya,
aplikasi memeriksa query awal dan kontrol paginator pada tabel yang sama.
Aplikasi memilih ukuran 10 melalui kontrol UI, lalu menekan First bila
masih diperlukan, dengan batas reset 30 detik dalam anggaran akuisisi.
Setiap tindakan wajib menghasilkan respons baru yang terikat pada dokumen
dan identitas SPT. Paket awal berukuran lain tetap disimpan sebagai bukti
inisialisasi; jumlah dan seluruh nilai baris pada posisinya harus cocok
dengan paket native. Paket tersebut tidak dihitung sebagai baris tambahan.
Kegagalan reset atau rekonsiliasi menolak jalur native. Log
corporate.l3b_native_pagination mencatat ukuran, offset, dan total;
corporate.l3b_native_acquisition mencatat kategori l3b_native_gate.

Kontrak native corporate-l3-v1 masih menggunakan 10 baris per halaman,
maksimal 500 halaman atau batas --max-pages yang lebih rendah, anggaran
akuisisi 180 detik, transport maksimal 8 detik per request, dan batas
body 4 MiB. Pilot DOM 500 baris tidak memperluas kontrak native ini.
Seluruh SPT masih harus lulus pemeriksaan coverage, proyeksi, registry,
dan lampiran. Jika bukti tidak cukup, json-first menggunakan hasil DOM
seluruh SPT, bukan mencampur tabel JSON dan DOM. Pelanggaran identitas,
privasi, penolakan otorisasi, atau Stop tidak mengizinkan fallback.

Periksa detail_source.used dan corporate.l3b_native_acquisition pada
checkpoint/log privat. Mode default dan GUI tidak berubah. Flag ini
tidak tersedia untuk resume, offline, inventory-only, atau json-only.
Untuk L9 pada mode eksperimen yang sama, query baca setiap GroupType
diinisialisasi independen ke First=0, tanpa mengubah konfigurasi paginator
atau penyimpanan browser. Hanya ukuran 10 atau 50 yang sudah teramati pada
query asli kelompok itu digunakan; semua parameter lain dipertahankan.
Halaman lama yang valid diambil ulang setelah reset dan harus identik
hingga byte asli. Respons kosong di luar total tetap disimpan sebagai
dependency inisialisasi (bukan halaman cakupan), harus mendahului halaman
nol yang baru, dan jumlahnya harus sama dengan total kelompok. Tidak ada
penambahan endpoint atau pengurangan validasi identitas, otorisasi,
katalog, coverage, proyeksi, dan replay. Anggaran L9 120 detik untuk
semua kelompok, maksimal 8 detik per request dan batas respons 4 MiB.
L9 mode default tidak berubah.

L10-A menerima ukuran halaman asli 10 atau 50 yang terverifikasi,
dengan ukuran konsisten, offset berurutan dari nol, jumlah baris dan
total yang tepat. Semua query dan respons asli tetap terikat pada
dokumen, katalog, dan registry; validasi akhir dan replay menggunakan
kontrak yang sama. Tidak ada perubahan parameter request aktif L10-A.

L11-A juga menggunakan ukuran halaman asli 10 atau 50, konsisten per
endpoint, dan memverifikasi cakupan mulai offset nol serta duplikat asli.
Saat fallback DOM Corporate, total setiap kelompok L9 dari respons asli
yang terverifikasi wajib cocok dengan jumlah baris isi dan total DOM.
Jika berbeda, program mencoba satu reset paginator yang terinspeksi
(First atau alternatif ukuran halaman 10/50) dan membaca ulang tabel.
Grup kosong dengan total API nol boleh tanpa total paginator DOM jika
baris isi benar-benar kosong dan tabel lengkap; total yang bertentangan
tetap ditolak. Error Playwright saat recovery mempertahankan bukti PARTIAL.
Jika belum cocok, hasil PARTIAL; bukti lama tidak ditimpa atau dicampur
dengan data DOM. Checkpoint DOM lama yang bertentangan dengan bukti L9
ditolak saat resume. Konsol CLI API-first menampilkan kemajuan L3-B
pada halaman pertama, setiap 25 halaman, dan halaman terakhir; log
menyimpan jumlah halaman dan persentase bilangan bulat yang aman.

Pada mode eksperimen yang sama, L10-A, L4, dan empat grid online L11-A
menggunakan request awal yang benar-benar terobservasi dan mengambil
hanya halaman kanonik yang belum tersedia melalui API baca dalam
dokumen yang sama. Halaman awal yang sudah lengkap tidak dikirim ulang.
Query L4 juga harus membawa PeriodYear dari masa pajak terpilih dan
ukuran halaman asli 10/25/50/100/250/500; ukuran lain tetap ditolak.
Mode ini tidak mengubah ukuran halaman atau posisi paginator, tidak
mencampur JSON dan DOM, serta tetap memakai kontrak proyeksi asli.
Seed yang tidak sesuai kontrak, termasuk offset di luar total, tidak
mengotorisasi request langsung; penolakan yang dapat dipulihkan tetap
menggunakan fallback seluruh SPT. Total sumber yang berubah dalam satu
query adalah kontradiksi fatal, bukan fallback. Empat grid online L11-A
berbagi anggaran 120 detik; jika habis, fallback berlaku untuk seluruh SPT.
Default DOM dan jalur pasif tanpa flag tidak berubah.

Baseline live native #469 pada commit 74586a3: 340,51 detik end-to-end,
525 original responses, L3-B 4.654, L9 184, L10-A 31, L11-A 285 record.
Bandingkan run berikutnya dengan scope dan konfigurasi yang sama,
termasuk jumlah request, waktu akuisisi per form, projection, export,
serta hasil verifikasi seluruh SPT. Jangan klaim penghematan hanya
berdasarkan jumlah request.

Kecepatan dan keberhasilan native perlu dibuktikan pada live acceptance.

### Eksperimen pagination langsung grid Masa dan PPh 21/26

Gunakan `--detail-source json-first --masa-api-first [ppn|unifikasi|pph21|all]`
pada pengambilan CLI baru dengan browser milik aplikasi (tanpa `--spt-badan-only`
atau `--mpn-only`). Tanpa argumen tambahan, `--masa-api-first` mengaktifkan
ketiga keluarga grid yang ditinjau (`ppn`, `unifikasi`, `pph21`); nilai keluarga
tunggal membatasi eksperimen hanya pada keluarga tersebut agar pengujian bertahap
dapat dilakukan terpisah.

Untuk setiap grid berhalaman yang ditinjau (enam grid `loadndvat` PPN, lima grid
`loadwtr` PPh Unifikasi, dan tujuh grid lampiran `loadarticle2126` PPh 21/26),
observer tetap membuka tab di browser, memverifikasi header, grup, dan identitas
SPT, lalu mencocokkan total pada `.p-paginator-current` terhadap paket awal
sebelum mengambil hanya offset yang belum tersedia melalui API baca pada dokumen
yang sama. Halaman awal yang sudah lengkap tidak dikirim ulang. Tabel tata letak
Induk PPN, pohon `income-taxes` Induk Unifikasi, footer `lc-grid/footer`, prefill
Induk PPh 21/26 (`onManualClick=false`), dan `Branch ID Summary` tidak berubah.

Prasyarat: browser milik aplikasi harus memakai locale `id-ID` dan zona waktu
`Asia/Jakarta`; guard menolak grid lain sebelum request tambahan. Setiap grid
mendapat anggaran 120 detik dengan batas atas 240 detik per tab (maksimal 8 detik
per request, batas body 4 MiB, ukuran halaman asli 10/25/50/100/250/500, dan
batas `min(max_pages, 1000)`). Anggaran yang habis dilaporkan sebagai gate
`budget` dan memakai fallback DOM seluruh SPT. Semua respons langsung wajib
cocok byte-per-byte dengan paket asli observer dan tetap melewati `_pages()`,
proyeksi native, serta replay checkpoint. Penolakan bukti biasa menggunakan
fallback DOM seluruh SPT; pelanggaran identitas, otorisasi, perubahan total
dalam satu query, perbedaan byte asli, atau Stop tetap fatal. Parser total
`.p-paginator-current` kini menerima pemisah ribuan lokal (`1.234`/`1,234`) di
jalur pasif maupun langsung; hanya penolakan lama yang berubah menjadi
diterima. Kolom `No.` grid komponen PPN memakai indeks `Data` lokal halaman
(`1..len(Data)`), sedangkan Unifikasi memakai ordinal global; karena ukuran
halaman API langsung dapat lebih besar dari grid DOM 10 baris, nomor `No.` PPN
dapat berbeda dari penomoran DOM pasif meskipun kolom pajak, urutan baris, dan
jumlah baris sama. Default CLI, mode pasif tanpa flag, dan GUI desktop tidak
berubah; live acceptance pada akun berwenang tetap diperlukan sebelum mengubah
default.

### Pilot API tabel L3-B

Gunakan `--spt-badan-only --detail-source dom --pilot-l3b-direct-api`
untuk membandingkan tabel pemotongan/pemungutan PPh dalam negeri L3-B pada
pengambilan CLI baru. Periksa `direct_api_pilot` pada tabel di checkpoint
privat. Pilot membandingkan urutan dan nilai baris, jumlah baris, serta dua
jumlah dari respons footer dengan label DOM TOTAL atau JUMLAH yang terverifikasi. Data dan status kelengkapan tetap berasal
dari hasil DOM yang sudah ditangkap. Pilot dibatasi 20 halaman,
60 detik per permintaan, dan 60 detik ? (jumlah halaman + satu footer)
ditambah 5 detik untuk seluruh perbandingan. Katalog bertanggal memakai
interval waktu browser yang terikat pada dokumen yang sama.
Log diagnostik mencatat durasi dan hasil transport tiap halaman API melalui
corporate.l3b_api_page_timing dan footer melalui corporate.l3b_api_footer_timing,
tanpa merekam identitas, nilai pajak, payload, atau token.

Arti `reason` pada checkpoint privat:

| Kode | Arti |
| --- | --- |
| `exact_match` | Baris dan jumlah cocok |
| `dom_unverified` | Bentuk atau kelengkapan DOM belum terverifikasi |
| `request_unverified` | Permintaan asli atau ukuran halaman belum terbukti |
| `page_budget_or_shape` | Jumlah halaman melampaui batas atau tidak cocok |
| `catalog_unverified` | Katalog atau versi label belum terbukti |
| `owner_unverified` | Dokumen, pemilik tabel, atau lingkungan tidak cocok |
| `request_failed` | Permintaan gagal atau melewati batas waktu |
| `unverified_response` | Bentuk atau nilai respons tidak didukung |
| `count_mismatch` | Jumlah baris berbeda |
| `rows_mismatch` | Urutan atau nilai baris berbeda |
| `totals_mismatch` | Nominal TOTAL/JUMLAH berbeda |
| `pilot_error` | Kesalahan pilot; hasil DOM tetap dipertahankan |

Observer dipasang sebelum View untuk menangkap permintaan awal pada halaman detail
yang terikat. Event `corporate.l3b_observation` mencatat jumlah grid, footer,
katalog, dan request tertunda. Event `corporate.l3b_request_gate` membedakan
`page_size_invalid`, `footer_unobserved`, dan `offset_coverage` dengan jumlah
halaman yang diharapkan, teramati, kurang, dan berlebih. Tidak ada replay jika
bukti tidak lengkap.
Jika katalog TAX_TYPE_BY_OTHER_PARTIES tidak teramati, gunakan GET referensi
cache-reload yang juga dipakai observer L3 native, hanya setelah bukti grid dan
footer lengkap. Satu GET pada dokumen detail yang terikat, maksimal 8 detik
untuk transport dan 4 MiB respons, tanpa redirect. Katalog harus cocok dengan
jenis, locale, dan versi pada interval jam browser, lalu semua baris tetap
dibandingkan dengan DOM. Diagnostic corporate.l3b_catalog_acquisition mencatat
sumber passive/reacquired dan hasil verified/unverified. Indikator resource
sebelum View hanya petunjuk, bukan bukti cache atau otorisasi replay.


### Diagnosis kegagalan startup CLI

Jika CLI berhenti dengan exit code 1 sebelum inventory, periksa event phase.failed
pada log diagnostik CLI. Phase cli_driver_startup, cli_browser_startup,
cli_page_startup, cli_navigation, cli_search_probe, cli_authentication, dan
cli_search_readiness membedakan tahap yang gagal. Status HTTP, kategori route,
indikator kontrol pencarian, dan kategori transport_failure hanya dicatat jika
tersedia; unknown berarti penyebab belum terklasifikasi. Tidak ada URL privat,
pesan exception mentah, kredensial, token, atau payload yang dicatat. Diagnosis
ini tidak mengubah keputusan keamanan. Setelah login manual, CLI menunggu
redirect pencarian secara pasif hingga 15 detik, tanpa navigasi dari origin
eksternal. Jika browser tetap di route Coretax lain, paling banyak satu
navigasi pencarian diizinkan. Konflik redirect yang dikenali menunggu route
akhir tanpa mengulang navigasi. Seluruh tahap setelah Enter berbagi batas
45 detik, termasuk navigasi, redirect dan verifikasi kontrol pencarian.
Route locale yang salah dan error transport lain tetap ditolak.
cli_post_signin_action mencatat already_search, navigate, atau
redirect_collision tanpa URL atau nilai privat.

### Live test CLI khusus SPT Badan

Gunakan `--spt-badan-only --detail-source dom` untuk membatasi **detail
yang dibuka** hanya pada baris daftar SPT dengan `Jenis Pajak` persis
`PPh Badan`. Contoh:

```bat
.venv\Scripts\python.exe coretax.py --npwp NPWP_16_DIGIT_ANDA --year 2025 --year-basis period --detail-source dom --spt-badan-only --output "%LOCALAPPDATA%\SPTDownloader-CLI\badan-2025-baru" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\profile"
```

Untuk jenis selain Badan, ganti `--spt-badan-only` dengan `--spt-only
pph21`, `--spt-only unifikasi`, atau `--spt-only ppn` (`--spt-only badan`
setara dengan alias lama). Setiap scope hanya mengambil detail jenis
tersebut, melewati MPN, dan menyimpan ID terpilih yang dapat dilanjutkan
dengan `--resume`.

Untuk menguji **JSON secara ketat** tanpa fallback DOM, gunakan
`--detail-source json-only` bersama `--spt-badan-only`. Mode ini **khusus
CLI SPT Badan**; GUI tidak menampilkan opsi baru. Jika cakupan sumber JSON
belum lengkap/terverifikasi, hasil tetap **PARTIAL (exit code 2)** dan
checkpoint JSON dipertahankan, bukan mengganti data dengan nilai DOM.
Metadata daftar SPT, observasi binding form UI, dan pengunduhan PDF keuangan
tetap memakai alur read-only yang ada; `json-only` membatasi **sumber
nilai form/tabel detail SPT**, bukan seluruh interaksi browser.

Contoh PowerShell dari root checkout (variabel berisi nilai lokal yang sesuai):

```powershell
& ".\.venv\Scripts\python.exe" ".\coretax.py" `
  --npwp $npwp `
  --year 2025 `
  --year-basis period `
  --detail-source json-only `
  --spt-badan-only `
  --output $output `
  --profile $profile
```

Lanjutkan hasil tersebut memakai `--resume $output --spt-badan-only`; mode
`json-only` diambil dari `selection.json`. Selalu gunakan folder output baru
untuk membandingkan JSON-only, JSON-first, dan DOM.

Tambahkan `--diag-l11a-catalog-timing` pada run JSON-only Badan baru untuk
menghitung GET katalog L11-A sebelum dan sesudah View pertama. Lihat
[cara membaca hitungannya](docs/diagnostik.md#hitung-get-katalog-l11-a-di-cli).

CLI tetap harus membaca **metadata seluruh daftar SPT Dilaporkan** untuk
menentukan jenis dokumen yang benar. Hanya record PPh Badan yang dibuka,
tanpa mengambil detail SPT Masa atau MPN. Pilihan record yang tepat
disimpan dalam `selection.json` dengan digest inventaris dan mode sumber yang dipilih
sebelum tindakan View pertama. Jika tidak ada PPh Badan dalam inventaris,
CLI menolak alih-alih mengambil jenis lain. Hasil COMPLETE hanya
menandakan seluruh **cakupan jenis SPT yang dipilih** (pada contoh ini
PPh Badan) berhasil, bukan kelengkapan jenis SPT lain maupun MPN;
`resume.xlsx` tetap memuat audit
inventaris luas sebagai konteks.

Untuk melanjutkan job ini, gunakan `--resume FOLDER_HASIL
--spt-badan-only` (atau `--spt-only jenis-yang-sama`) dan profil browser
yang sama. Scope tersimpan secara atomik di `selection.json` bersama ID
terpilih dan juga dicatat di `run.json`; resume tanpa flag scope, atau
dengan jenis yang berbeda, ditolak sebelum browser dibuka. Resume yang
cocok hanya melanjutkan subset jenis tersebut dan tetap tidak mengambil
MPN. Jangan mengubah `inventory.json`, `selection.json`, atau `run.json`
secara manual. Gunakan folder hasil baru untuk live test pembanding.

### Penggunaan ulang browser CDP (khusus pengguna ahli)

**Normal:** gunakan `run.cmd` tanpa `--reuse-browser`; CLI meluncurkan profil terpisah yang dikelola aplikasi. Tidak ada pemeriksaan port debugging otomatis.

**Opsi lanjutan:** di Command Prompt terpisah, jalankan Microsoft Edge dengan direktori profil khusus dan **port acak**. Contoh berikut memakai lokasi instalasi Edge standar (sesuaikan bila berbeda):

```bat
start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --user-data-dir="%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile" --remote-debugging-port=0 --enable-automation --no-first-run
```

Setelah browser berjalan, lihat baris **pertama** dari `DevToolsActivePort` untuk nomor port, lalu gantikan `PORT_DARI_FILE` di perintah ekspor dengan angka itu. Baris kedua merupakan identitas debugging browser dan tidak perlu dikirim ke issue atau log.

```bat
type "%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile\DevToolsActivePort"
.venv\Scripts\python.exe coretax.py --npwp NPWP_16_DIGIT_ANDA --year 2025 --output "%LOCALAPPDATA%\SPTDownloader-CLI\run-baru" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile" --reuse-browser http://127.0.0.1:PORT_DARI_FILE
```

Opsi ini hanya menerima origin **HTTP loopback dengan port eksplisit**, berkas `DevToolsActivePort` asli yang cocok, command line Chromium dengan `--remote-debugging-port=0` dan `--user-data-dir` persis sama, serta satu default context. Jika salah satu bukti tidak tersedia, reuse ditolak dan CLI **tidak** beralih ke context lain. Port tetap tidak boleh diakses oleh perangkat lain. Pemeriksaan ini mengurangi risiko salah memilih sesi, **bukan** bukti kriptografis bila proses lokal dengan hak pengguna yang sama sudah berbahaya.

Untuk melanjutkan checkpoint CLI yang sama:

```bat
.venv\Scripts\python.exe coretax.py --resume "%LOCALAPPDATA%\SPTDownloader-CLI\run-sebelumnya" --profile "%LOCALAPPDATA%\SPTDownloader-CLI\cdp-profile" --reuse-browser http://127.0.0.1:PORT_DARI_FILE
```

Tutup browser CDP secara manual setelah ekspor. Pilihan ini tidak digunakan oleh aplikasi desktop.

### Checkpoint dan pemulihan CLI

`--resume` melanjutkan pengambilan data dari `inventory.json` dan checkpoint detail yang cocok. Untuk job desktop baru, `selection.json` mengikat hash inventaris, scope, urutan ID terpilih, dan mode DOM/JSON-hybrid sebelum detail pertama dibuka. CLI memulihkan pilihan serta mode tersebut; `--detail-source` yang bertentangan ditolak. Inventaris yang berubah dan job desktop lama tanpa manifest ditolak agar pilihan tidak meluas. Job CLI lama tanpa penanda desktop tetap didukung. Opsi tersebut berbeda dengan nama workbook `resume.xlsx`. Detail lengkap yang valid dilewati, detail yang belum lengkap dicoba kembali.

```bat
.venv\Scripts\python.exe coretax.py --resume "%LOCALAPPDATA%\SPTDownloader-CLI\run-sebelumnya" --reuse-browser http://127.0.0.1:9235
```

`--from-json` membentuk ulang seluruh set Excel secara offline tanpa membuka browser. Gunakan folder baru agar hasil lama tetap mudah diperiksa:

```bat
.venv\Scripts\python.exe coretax.py --from-json "%LOCALAPPDATA%\SPTDownloader-CLI\run-sebelumnya\run.json" --output "%LOCALAPPDATA%\SPTDownloader-CLI\hasil-pemulihan-baru"
```

`--inventory-only` mengambil daftar saja sehingga statusnya PARTIAL untuk cakupan detail penuh. `--detail-limit N` membatasi jumlah detail untuk pengujian; sisa SPT yang belum diambil membuat run tetap PARTIAL. `--max-pages` memiliki batas bawaan 1000 per daftar/tabel; batas yang menghalangi kelengkapan dilaporkan sebagai PARTIAL. Jangan mengedit checkpoint secara manual.

### Publikasi desktop yang terputus

Sebelum file lama pertama dipindahkan, desktop menyimpan backup yang di-flush, journal privat, dan notice `publication-recovery-*.json` di job asal. Bila proses mati, hentikan aplikasi lalu ikuti [pemulihan publikasi](docs/pemulihan-publikasi.md). Pemulihan memeriksa scope, identitas direktori, dan byte seluruh file sebelum mengubah hasil; file yang diedit setelah crash atau path yang dialihkan menyebabkan penolakan sambil mempertahankan bahan pemulihan. Penggantian beberapa file tetap bukan transaksi atomik terhadap listrik padam atau kegagalan media penyimpanan.

| Exit code CLI | Arti |
| --- | --- |
| `0` | COMPLETE untuk cakupan yang didukung. |
| `2` | PARTIAL. |
| `1` | Terblokir/gagal. |
| `130` | Diinterupsi. |

Kode protokol worker desktop berbeda untuk beberapa status; rujuk [arsitektur](docs/arsitektur.md#status-dan-stop) saat mengubah controller.

## Development dan verifikasi

Mulai dari [indeks kontributor](docs/README.md) untuk setup, pengujian, arsitektur,
UI/UX, CI dan toolchain. Panduan itu membedakan instruksi aktif dari arsip keputusan.
Perubahan CLI dan desktop ditinjau melalui PR menuju `main`.

Tes otomatis dan self-test memakai data sintetis, tanpa akun atau data wajib pajak.
Hasilnya tidak menggantikan [penerimaan manual berizin](docs/penerimaan-manual.md).

## Lisensi

Lisensi yang ada dipertahankan: **GNU General Public License versi 3**. Lihat [LICENSE](LICENSE).
