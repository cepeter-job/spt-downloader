# Dokumentasi SPT Downloader

Audit kualitas terkini: [inventaris source dan keputusan](audits/2026-10-29-source-quality.md),
[batas exception](audits/2026-10-29-exception-inventory.md), dan
[register skip/xfail](test-graveyard.md).
Gate yang dipelihara: [typing dan keamanan yang dipin](audits/2026-10-29-quality-gates.md).
Tindak lanjut issue134: [kebijakan metadata, impor dan triase lint](audits/2026-11-01-issue134-hygiene.md).

Untuk memakai aplikasi atau memulihkan checkpoint, baca [README utama](../README.md).
Kontributor mulai dari [AGENTS.md](../AGENTS.md), lalu gunakan [indeks kontrak pengembangan](contracts/README.md) untuk membaca hanya topik yang diubah. Instruksi akses, privasi dan lingkungan eksekusi di AGENTS tetap berlaku; dokumentasi tidak memperluas izin.

Status integrasi, penerimaan dan backlog pada 10 Desember 2026: [snapshot proyek](status-2026-12-10.md). Gunakan [PR terbuka](https://github.com/cepeter-job/spt-downloader/pulls) dan [issue terbuka](https://github.com/cepeter-job/spt-downloader/issues) untuk status setelah tanggal tersebut.

## Mulai dari kebutuhan Anda

| Kebutuhan | Panduan utama | Isi yang dipelihara di sana |
| --- | --- | --- |
| Setup, tes dan build | [Pengembangan](pengembangan.md) | Alur PR/runner, referensi perintah Windows/Linux, lapisan tes, build dan review. |
| Menemukan fungsi yang perlu diubah | [Peta kode](peta-kode.md) | Alur CLI/desktop, pemilik data, fungsi penting dan tes terkait. |
| Versi dan dependensi | [Kebijakan Python](python-314.md) | Pin produksi, lock, migrasi worker dan batas rollback; bukan salinan setup. |
| Kontrak backend | [Arsitektur](arsitektur.md) | Scope, akses baca, proses, sumber nilai, Excel/PDF dan publikasi. |
| Menyiapkan Program Pemeriksaan | [Audit Program Generator](audit-program-generator.md) | Pilihan kertas kerja, pos, uraian, muat data live dari Coretax, sinkronisasi katalog referensi, dan simpan draf lokal. |
| Desain antarmuka | [UI/UX desain B](ui-ux/README.md) | Navigasi ke baseline, bahasa, interaksi dan checklist; bukan kontrak backend kedua. |
| Pipeline dan distribusi | [CI dan rilis](ci-dan-rilis.md) | Routing, cache, gate, artifact, provenance dan branch cleanup. |
| Error yang sedang terjadi | [Pemecahan masalah](pemecahan-masalah.md) | Gejala, tindakan aman, dan arah ke panduan rinci. |
| Mengambil log dan melaporkan bug | [Diagnostik](diagnostik.md) | Cara mengambil bukti, schema, retensi dan batas privasi. |
| Merawat data privat dan backup | [Pemeliharaan privat](pemeliharaan-privat.md) | Inventaris ruang, kepemilikan profil, retensi yang disetujui dan bukti restore. |
| Mengatasi publikasi yang terputus | [Pemulihan publikasi](pemulihan-publikasi.md) | Journal privat, pemulihan eksplisit dan penolakan file yang berubah. |
| Menyimpan release dan rollback | [Promosi dan rollback](promosi-dan-rollback.md) | Artifact main terverifikasi, provenance dan aset yang dipertahankan. |
| Melaporkan masalah keamanan | [Pelaporan privat](../SECURITY.md) | Kanal privat, tanggung jawab maintainer dan batas kontrol administratif. |
| Memeriksa portal/Excel nyata | [Penerimaan manual](penerimaan-manual.md) | Checklist operator berizin; bukan hasil acceptance yang sudah dilakukan. |

Urutan kontributor baru: pengembangan → peta kode → arsitektur area yang diubah →
tes yang relevan → CI. Untuk perubahan UI, mulai dari baseline yang ditautkan pada panduan
UI/UX; jangan membangun ulang fitur yang sudah ada. Jangan menggunakan akun nyata
untuk membuat tes otomatis lulus.

## Sumber kebenaran

Periksa kode pada commit yang sedang dikerjakan. Hitungan tes, screenshot dan
artifact hanya membuktikan revisi serta scope yang tertulis pada laporannya.

| Kontrak | Sumber yang diperiksa |
| --- | --- |
| Interpreter, uv dan resource worker | [runtime.py](../spt_desktop/runtime.py) |
| Dependensi langsung dan hash resolusi | [requirements.txt](../requirements.txt), [requirements-test.txt](../requirements-test.txt), [requirements-build.txt](../requirements-build.txt), [requirements-audit.txt](../requirements-audit.txt), dan [locks/](../locks/) |
| Default desktop, pilihan tersimpan dan consent | [app.py](../spt_desktop/app.py), [interaction.py](../spt_desktop/interaction.py) |
| Teks dan status GUI | [id-ID.xml](../resources/ui/id-ID.xml) (sumber teks), [compile_ui_copy.py](../scripts/compile_ui_copy.py), [ui_copy.py](../spt_desktop/ui_copy.py), [ui_state.py](../spt_desktop/ui_state.py) |
| Workload dan routing CI | [ci_tests.py](../scripts/ci_tests.py), [ci_route.py](../scripts/ci_route.py) |
| Pipeline dan distribusi | [windows-build.yml](../.github/workflows/windows-build.yml), [build_desktop.py](../build_desktop.py), [ci_artifact.py](../scripts/ci_artifact.py) |

Saat satu kontrak berubah, perbarui panduan pemilik topiknya dan tautkan dari
panduan lain. Jangan menyalin seluruh prosedur setup, tabel versi, hasil benchmark,
atau riwayat status PR ke beberapa tempat. Ringkasan keselamatan tetap boleh ada
pada tempat pengguna melakukan tindakan.

## Catatan teknis dan bukti historis

Berkas berikut mempertahankan analisis sumber, keputusan atau hasil pada revisi
tertentu. Status seperti “pending”, “draft”, versi lama dan jumlah tes di dalamnya
adalah catatan saat dibuat, bukan daftar pekerjaan aktif atau jaminan build terbaru.
Gunakan panduan utama untuk tindakan saat ini, lalu baca catatan ini untuk asal-usul
kontrak. URL/path lama dipertahankan; tidak ada penghapusan bukti.

### Aturan retensi

- Kontrak aktif tinggal di `docs/contracts/` dan panduan pemilik topik. Keputusan
  arsitektur yang masih mengikat tinggal di `docs/adr/`.
- Rencana (`superpowers/plans/`) dan laporan (`superpowers/reports/`) yang sudah
  selesai atau sudah digantikan tetap disimpan sebagai bukti revisi, tetapi tidak
  menjadi daftar pekerjaan aktif. Setelah dua milestone atau saat digantikan,
  ringkas keputusan yang masih berlaku ke panduan/ADR pemiliknya, lalu pindahkan
  berkas lama ke arsip atau tandai sebagai historis.
- Spesifikasi (`superpowers/specs/`) yang sudah diimplementasikan tetap historis
  kecuali isinya masih menjadi kontrak aktif; kontrak aktif dipindahkan ke
  `docs/contracts/` atau panduan pemiliknya.
- Audit (`docs/audits/`) adalah potret revisi. Temuan yang masih berlaku ditautkan
  dari panduan pemilik atau issue; temuan yang sudah selesai tetap sebagai bukti
  historis dan tidak ditulis ulang.
- Jangan menghapus bukti atau mengubah URL/path lama. Saat memindahkan berkas,
  pertahankan tautan atau tambahkan catatan arsip di indeks ini.
- Jangan menyalin prosedur setup, tabel versi, benchmark atau riwayat PR ke beberapa
  tempat; perbarui pemilik topik dan tautkan dari tempat lain.

| Topik | Catatan yang dipertahankan |
| --- | --- |
| Review audit desain/hygiene | [Koreksi dan urutan tindak lanjut issue134](audits/2026-10-28-issue134-review-follow-up.md); baseline dan status implementasi tiap tahap tetap di issue/PR. |
| Konsolidasi seluruh branch | [Disposisi 22 Oktober](audits/2026-10-22-branch-consolidation.md); [investigasi runtime aksesibilitas yang ditutup](audits/2026-10-22-tk-accessibility-candidate.md). |
| Penutupan temuan DevOps | [Peta remediasi 22 Oktober](audits/2026-10-22-devops-remediation.md); bukti head terbaru tetap pada PR #72. |
| Audit dan optimasi CI | [Audit 12 Oktober](audit-2026-10-12.md); [evaluasi 16 Oktober](audits/2026-10-16-optimization-completion.md); [evaluasi dua shard Windows](audits/2026-10-21-windows-shard-evaluation.md); [pengukuran fixture browser](audits/2026-10-21-browser-fixture-performance.md); [penyelesaian reuse browser](audits/2026-10-21-browser-fixture-completion.md). |
| Audit panduan kontributor | [Audit dokumentasi dan komentar 21 Oktober](audits/2026-10-21-developer-docs-comments.md). |
| Audit DevOps dan tindak lanjut | [Audit 22 Oktober](audits/2026-10-22-devops-audit.md); [rencana perbaikan](superpowers/plans/2026-10-22-devops-audit-repairs.md). |
| Inventaris dan period-year | [Filter sumber](inventory-year-filter.md); [acceptance filter](inventory-year-filter-acceptance.md); [grid vs auxiliary](inventory-list-binding.md). |
| Metadata periode | [Diagnostik cache](period-cache-diagnostics.md); [readiness terbatas](period-cache-readiness.md); [alias kode/label terverifikasi](period-metadata-conflict.md). |
| PPN | [Tahap DOM](ppn-dom-release.md); [integrasi native PR30](ppn-native-integration.md). |
| PPh21 dan Unifikasi | [PPh21 DOM](pph21-dom-mapping.md); [ledger native PPh21](pph21-json-native.md); [ledger native Unifikasi](unifikasi-json-native.md). |
| Badan JSON | [Proyeksi bisnis L7 dan batas kelayakan](superpowers/reports/2026-10-23-corporate-l7-semantic.md); bentuk evidence leaves lama tidak membuktikan pemetaan template. |
| Snapshot UI/UX | [20 Oktober sebelum Phase 2](ui-ux/baseline-2026-10-20.md); [21 Oktober setelah Phase 2](ui-ux/baseline-2026-10-21.md), dengan sumber dan batas ukur masing-masing. |

<details>
<summary>Spesifikasi, rencana dan laporan per revisi</summary>

Snapshot yang sudah disetujui tidak ditulis ulang agar terlihat seperti status
hari ini. Rencana lama bukan otorisasi baru untuk akses live, merge atau deployment.

### Spesifikasi

- [SPT Downloader — Windows Desktop Design](superpowers/specs/2026-10-09-windows-desktop-design.md)
- [Desain pemilihan SPT dan workbook per masa](superpowers/specs/2026-10-12-period-selection-layout-design.md)
- [Spesifikasi implementasi MagicPath B → Tkinter/ttk](superpowers/specs/2026-10-13-magicpath-b-tkinter-design.md)
- [Pilot sumber detail JSON-hybrid untuk SPT Badan dan Masa](superpowers/specs/2026-10-13-spt-json-hybrid-design.md)
- [Native JSON PPh Unifikasi](superpowers/specs/2026-10-19-unifikasi-native-json.md)
- [MagicPath B — Tahap 2: dialog pilihan SPT dan penggantian hasil](superpowers/specs/2026-10-20-magicpath-b-phase2-dialogs-design.md)
- [Desain sorting pemilihan SPT: jenis, masa, dan pembetulan](superpowers/specs/spt-selection-sorting-design.md)

### Rencana

- [SPT Downloader Windows Desktop Implementation Plan](superpowers/plans/2026-10-09-windows-desktop.md)
- [Rencana pengembangan, CI, dan persiapan Python 3.14](superpowers/plans/2026-10-12-development-ci-py314.md)
- [Rencana implementasi pemilihan SPT dan workbook per masa](superpowers/plans/2026-10-12-period-selection-layout.md)
- [MagicPath B — Tahap 1: State, Copy, dan Shell — Implementation Plan](superpowers/plans/2026-10-13-magicpath-b-tkinter-phase1.md)
- [PR consolidation implementation plan](superpowers/plans/2026-10-13-pr-consolidation.md)
- [Consolidation of PR18 and PR19 — Implementation Plan](superpowers/plans/2026-10-15-pr18-pr19-consolidation.md)
- [Diagnostik lokal untuk bugfixing — Implementation Plan](superpowers/plans/2026-10-15-safe-diagnostics.md)
- [SPT optimization completion](superpowers/plans/2026-10-16-optimization-completion.md)
- [Corporate observer missing-period repair](superpowers/plans/2026-10-19-corporate-missing-period.md)
- [Inventory/native readiness repair — trace and delivery plan](superpowers/plans/2026-10-19-inventory-native-readiness.md)
- [Masa capture and Unifikasi layout recovery](superpowers/plans/2026-10-19-masa-capture-layout-recovery.md)
- [Pagination, benchmark logging, and JSON-hybrid default implementation plan](superpowers/plans/2026-10-19-pagination-benchmark-json-default.md)
- [MagicPath B — Phase 2 Dialogs Implementation Plan](superpowers/plans/2026-10-20-magicpath-b-phase2-dialogs.md)
- [Phase 2 Dialog Performance Implementation Plan](superpowers/plans/2026-10-21-phase2-performance.md)
- [Penyelesaian prioritas 4 — fixture browser sintetis](superpowers/plans/2026-10-21-browser-fixture-completion.md)

### Laporan

- [Penerimaan otomatis sepuluh persyaratan SPT Downloader](superpowers/reports/2026-10-13-feature-acceptance.md)
- [B-TK-P1 — Bukti implementasi tahap 1](superpowers/reports/2026-10-13-ui-b-phase1-evidence.md)
- [Bukti UI B — Phase 2 dialog pemilihan dan penggantian](superpowers/reports/2026-10-20-ui-b-phase2-evidence.md)
- [Phase 2 Performance — evidence and remaining limits](superpowers/reports/2026-10-21-phase2-performance-evidence.md)
- [PR20 retirement — residual scenario disposition](superpowers/reports/2026-10-21-pr20-retirement.md)

</details>
