# Pemeriksaan kontrak sumber secara offline (#409, #436)

Baseline pemeriksaan: main d653440 (10 Desember 2026), termasuk #432,
#433, #439 dan #440. Ini adalah alat pengembangan, bukan fitur EXE,
bukan pemeriksaan Coretax secara langsung, dan bukan jalur penerimaan
sumber, proyeksi atau publikasi baru.

## Menjalankan laporan

Pada checkout repository yang bersih dan lingkungan pengujian yang sudah
disiapkan sesuai [panduan pengembangan](pengembangan.md), jalankan dari
direktori repository:

```powershell
.\.venv\Scripts\python.exe -m scripts.offline_source_contracts
```

Gunakan runner Windows yang disiapkan untuk tes Edge terisolasi. Tes browser
yang dipilih menggunakan fixture sintetis dan routing yang sudah ditinjau,
bukan sesi Coretax asli. Tidak ada login, kredensial, data wajib pajak,
capture privat, permintaan tambahan ke portal, atau replay live. Jangan
mengganti fixture dengan hasil capture privat. Perintah tidak menerima nama
file, parameter sumber atau selector tes dari pengguna.

Laporan JSON versi 1 memuat kode pemeriksaan, keluarga pajak, mode, kategori,
role build kontrak, minimum kasus, jumlah kasus terpilih/terverifikasi, dan
status tetap. Satu kasus terverifikasi hanya jika setup, call dan teardown
masing-masing lulus tepat sekali. Skip, xfail, xpass, kasus kurang dari
minimum, fase hilang, laporan ganda dan koleksi ambigu tidak terverifikasi.
Kegagalan assertion dilaporkan sebagai failed; kegagalan koleksi/interupsi
tidak boleh menghasilkan exit 0. Exit 0 berarti seluruh pemeriksaan
**sintetis yang terpilih** lulus, bukan status COMPLETE atas SPT. Exit 1
berarti tidak terverifikasi; argumen tidak didukung menghasilkan exit 2.

Fingerprint SHA-256 dihitung dari file sumber fixture/tes yang disebutkan
secara eksplisit serta resource build-pin yang ditinjau; line ending checkout
dinormalisasi. Ini adalah identitas input laporan, bukan digest asset yang
dimuat oleh browser atau bukti bahwa build live sah. Fixture pendukung
transitif, runtime dan dependency tidak dinyatakan tercakup oleh fingerprint;
gunakan SHA commit dan lock yang persis sama untuk reproduksi. Laporan tidak
menyalin URL, payload, node ID parametrik, nilai, traceback, waktu atau path
lokal. Tidak membaca pin overlay pengguna. Harness pytest yang sudah ada
tetap mengisolasi profil build pin. Tidak ada penulisan file laporan secara
otomatis.

## Inventaris kontrak dan pemilik

Daftar selector tetap ada di
[scripts/offline_source_contracts.py](../scripts/offline_source_contracts.py).
Itu mengagregasi validator dan regresi yang sudah ada, bukan menggandakan
aturan produksi. Perubahan daftar perlu review; pertahankan tes penuh yang
tidak masuk laporan ringkas.

| Keluarga/form | Kontrak asli dan bukti terpisah |
| --- | --- |
| Badan Induk | Role main/cit/vendor; identitas, lifecycle dan primary yang terikat request. Deklarasi proyeksi dan template tetap independen; #409 menambah invariant urutan 10 triple owner/control/caption. |
| Badan L1-D, L2, L3, L4, L6, L7, L8, L9, L10-A, L10-B, L10-C, L11-A, L11-B, L11-C | Kontrak per-form berada di coretax_corporate_projection.py dan coretax_json.py; observer coretax_corporate.py memiliki bukti struktur sendiri. Tes per-form, source ledger, catalogue, jumlah, optional/absent/null, DTO, dan workbook tetap wajib dalam CI penuh. L10-B adalah non-display contract; tidak boleh dianggap worksheet kosong yang sukses. L10-C/L11-B dan Induk menjadi contoh terpilih; daftar laporan bukan sertifikasi setiap field. |
| Badan DOM | Tes header L2/L3/L4/L6/L7/L9/L10-A/L10-C/L11-A/L11-B/L11-C dan penolakan control memeriksa binding asli, layout dan mapping terpisah. Ini bukan pengganti live DOM-only #406. |
| PPh 21/26 | Role main/l1 (alias 803 dan 353 yang ditinjau); coretax_pph21_observer.py, coretax_pph21_projection.py, coretax_pph21_json_bindings.py. Induk, L-IA, L-IB, L-II, L-III dan Branch ID Summary opsional. Endpoint, row count, field/control, footer, dan workbook diuji dengan sumber sintetis; legacy lima tab tetap berlaku. |
| PPN | Role main/l2; coretax_masa_observer.py, coretax_masa_bindings.py, coretax_masa_projection.py. INDUK, A-1, A-2, B-1, B-2, B-3, C; tab/grid/primary/callback footer dan lifecycle/enum kalender. Build readiness bukan admission. |
| Unifikasi | Role main/l3; modul Masa yang sama, INDUK, DAFTAR-I, DAFTAR-II, LAMPIRAN-I; lima grid, pilihan declaration, reference custody dan binding request. |
| Bersama | coretax_json_capture.py, coretax_browser.py, coretax_exporter.py dan spt_desktop/output.py memiliki ownership, Stop, checkpoint dan publikasi. Tes status dan custody yang sudah ada menjaga COMPLETE/PARTIAL; tidak ada output privat baru. |

Kategori required-field, type, enum, ownership, build, catalog,
required-grid, count, control, mapping dan incomplete menunjukkan kontrak
yang diuji, bukan klaim bahwa perubahan kategori tertentu terjadi di portal.
Optional-null tidak sama dengan valid-empty; reviewed-omission tidak sama
dengan mapping lengkap; unknown/unsupported tetap ditolak oleh validator
asli. Kasus Branch ID Summary baru membuktikan missing key serta tipe
string/null/boolean yang tidak sah tidak dapat memberi native eligibility,
tanpa mengubah data sumber. Semua proof native dan DOM diberi mode
terpisah; hasil keduanya tidak saling menggantikan.

## CI dan pemeliharaan

Tes baru test_induk_identity_parity, test_offline_source_contracts dan
test_offline_source_drift_fixtures berada di koleksi pytest normal, bukan
jalur alternatif. Rute CI non-docs tetap full, seluruh shard Windows
menjalankan partisi koleksi yang ada, dan check aggregate serta coverage
tetap berlaku. Tes laporan memeriksa selector, fingerprint, determinisme,
privacy dan penolakan evidence tidak lengkap. Laporan ringkas dijalankan
secara terpisah ketika diperlukan agar tidak menggandakan eksekusi browser
di setiap shard. Tidak ada perubahan routing, ambang coverage, allowlist
worker, resource, build, scraper, template, output atau release.

Jika Coretax benar-benar berubah, operator harus terlebih dahulu memperoleh
bukti sumber asli yang baru melalui tindakan read-only yang terpisah dan
diotorisasi. Identifikasi form/role/endpoint, owner, tipe/enum, control,
required/optional, catalogue, total dan mapping yang berubah. Jangan
menyalin data privat ke repository; buat reproduksi sintetis minimum
berdasarkan bukti yang telah ditinjau. Review kontrak yang berubah, tambah
tes positif dan negatif, pertahankan refusal dan independent DOM/native
acceptance, kemudian jalankan laporan dan full CI pada commit yang sama.
Tidak ada penerimaan otomatis hash, endpoint, schema atau mapping dari
laporan; laporan offline tidak dapat mendeteksi deployment upstream yang
belum diobservasi. #381, #384, #406, #156 dan #434 tetap memiliki
acceptance independen.
