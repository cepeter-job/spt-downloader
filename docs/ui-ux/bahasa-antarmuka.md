<a id="menulis-bahasa-antarmuka"></a>
# Writing interface language

**Active baseline, 21 October 2026:** `ecbd9878aa732a379ba94ef848764f9815445003`. PR #14's request is integrated: the personal-name footer and the `app.credit` ID were removed. The catalog now contains **51 IDs**, including `app.bugreport`; the other five owner texts remain. Each period/model workbook contains only that model's forms; Ringkasan/Daftar SPT/Audit are in `resume.xlsx`. The resume may be replaced automatically after verification, while SPT/PDF that would be overwritten still require consent. See the [baseline contract](baseline-2026-10-21.md).

[Back to guide](README.md) · [B-TK-1 specification](../superpowers/specs/2026-10-13-magicpath-b-tkinter-design.md)

Settings provides **Simpan**, **Hapus login**, and **Tutup**. Simpan keeps the dialog open and only saves changes; automatic login happens on **Download SPT**. The Cek login/Batalkan cek buttons and the Alt+C shortcut were removed. `settings.origin.label` remains in the catalog, but the Satu origin is set by the application and is not a free field.

<a id="nada-yang-digunakan"></a>
## Tone used

Write as if guiding a coworker who is using the application. Get straight to what they need to know. Use everyday Indonesian that remains appropriate for work: **sudah**, **belum**, **bisa**, **coba**, **simpan**, and **buka**. Avoid repeated greetings, machine jargon, emoji, or pretending to be human by saying “I am working”.

**Explicit owner exception:** keep the humor titles and the locked word “Sedot” below. Do not remove them under general style rules. Humor is not extended to errors, data-loss threats, or replacement consent.

Natural does not mean factually loose. **Belum lengkap** remains a warning. **Password belum bisa dipastikan** is not a wrong password. Do not call data safe, tax-correct, complete for the whole year, or saved if checks have not proven it.

Direct, action-oriented guidance that does not blame the user aligns with the [Windows writing guidelines](https://learn.microsoft.com/en-us/windows/apps/design/style/writing-style). Indonesian word choices and owner exceptions are decisions of this project.

<a id="aturan-praktis"></a>
## Practical rules

One message carries one main point. The title answers what happened. The body explains the impact or next step, usually one or two sentences. Buttons name the action, not **Ya**, **Lanjut**, or **OK** when the consequence is unclear.

Use sentence case; labels/buttons have no period, full sentences use a period. The word “Anda” need not appear in every sentence. Do not add “mohon”, “silakan”, “harap”, or “dengan demikian” just to sound polite. Locked owner texts keep their original capitalization and punctuation.

Do not promise unknown times. **Menyimpan hasil unduhan** is more accurate than **Sebentar lagi selesai**. The 5-minute login deadline applies to a manual login occasion, not an estimate of job duration. Consent has a 600-second deadline on the worker; that does not mean the GUI knows an exact countdown. The 15-second worker termination limit is not a promise that the whole window will definitely close within 15 seconds.

Tax terms and filenames that help searching are retained: NPWP, tax year, masa, amendment, `resume.xlsx`, and **Audit**. The tax year is not the reporting year. Table metadata values stay literal. COMPLETE applies to the current selection and supported scope, not a complete copy of all of Coretax.

<a id="tiga-lapis-teks"></a>
## Three layers of text

**Main display:** language for getting the work done. Example: “Hasil unduhan belum lengkap. Lihat lembar Audit di resume.xlsx untuk rinciannya.”

**Optional details:** status codes, stages, or safe context needed for support. No passwords, tokens, cookies, SPT contents, or raw exceptions. The `PARTIAL` code may appear here, but not as the only result label. Paths/IDs required by consent dialogs stay only in the local window, not public logs.

**Developer/reviewer documentation:** `job_id`, `request_id`, schema, exit code, cleanup, runtime, and invariants. Do not leak the sentence “the controller must finish” to the user screen. Example-data watermarks and the MagicPath scenario selector are not production application functions.

<a id="teks-khusus-yang-tidak-diganti"></a>
## Special texts that are not changed

| ID | Exact text |
| --- | --- |
| `app.title` | Coretax SPT downloader : kalau bisa ribet, kenapa dibikin gampang |
| `settings.background.label` | jalankan proses sedot di background |
| `results.location_hint` | Hasil Sedot berada di folder Downloads Windows |
| `app.subtitle` | Coretax → Excel · for personal use only |
| `app.bugreport` | bugreport : sharmila@kemenkeu.go.id |
| `selection.confirm` | Sedot SPT terpilih |
| `selection.mpn` | Sedot MPN |

The title must be present in the caption and one real `Title.TLabel`, not only inserted into metadata. `results.location_hint` appears exactly once. The checkbox retains the `headless` binding. Sources: [requested text tests](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/tests/test_desktop_requested_text.py) and [selection tests](https://github.com/cepeter-job/spt-downloader/blob/ecbd9878aa732a379ba94ef848764f9815445003/tests/test_desktop_selection_gui.py).

<a id="kosakata-yang-konsisten"></a>
## Consistent vocabulary

| Technical term | User text | Note |
| --- | --- | --- |
| Export scope | Data yang akan diunduh | After inventory, the user selects SPT. |
| Login origin | Login melalui Coretax → Satu | The origin remains application-owned; there is no free URL or site choice in Settings currently. |
| Credentials | Akun dan password; login tersimpan | **Hapus login** removes the application entry with confirmation; **Simpan** saves changes. |
| Headless | Gunakan checkbox pemilik yang dikunci | Add: “Jika memungkinkan. Browser tetap muncul saat perlu login.” |
| Workbook | File Excel | Original names and subfolders are unchanged. |
| Checkpoint | Data sementara | Does not promise automatic continuation or that one was always created. |
| COMPLETE | Selesai | Only after the controller approves the subset result. |
| PARTIAL | Belum lengkap | Not “selesai dengan catatan” or a green checkmark. |
| Verified, SPT count | Lengkap | A capture completeness check, not tax correctness. |
| Unverified | Partial | Not automatically failed or unprocessed. |
| Job summary | Ringkasan unduhan | NPWP/year, selection count only when known. |

<a id="katalog-teks-inti"></a>
## Core text catalog

This table copies existing ID values, not an inventory of widgets all of which are used. Text in source outside the catalog and its label replacements must be reviewed together with self-tests.

| ID | Text |
| --- | --- |
| `form.title` | Masukkan NPWP dan tahun pajak |
| `form.help` | Setelah daftar muncul, pilih SPT yang ingin diunduh. |
| `form.npwp.label` | NPWP (16 digit) |
| `form.npwp.help` | Ketik 16 angka, tanpa spasi, titik, atau tanda hubung. |
| `form.npwp.error` | Isi NPWP dengan 16 angka (0–9), tanpa pemisah. |
| `form.year.help` | Gunakan tahun pajak, bukan tahun pelaporan. |
| `form.year.error` | Gunakan 4 angka, dari 1900 sampai 2100. |
| `action.start` | Download SPT |
| `action.stop` | Hentikan unduhan |
| `action.open_result` | Buka folder hasil |
| `action.open_partial` | Buka hasil sementara |
| `action.new` | Unduh SPT lain |
| `action.details` | Lihat rincian |
| `settings.origin.label` | Situs login |
| `settings.account.label` | Nama pengguna |
| `settings.password.help` | Kosongkan jika tidak diganti |
| `settings.delete` | Hapus login |
| `download.exported.title` | File Excel sudah dibuat |
| `download.complete.title` | File Excel sudah siap |
| `download.complete.body` | Hasil untuk SPT yang dipilih sudah disimpan dan diperiksa. |
| `download.partial.title` | Hasil unduhan belum lengkap |
| `download.stopping.title` | Menghentikan unduhan… |
| `download.cancelled.title` | Unduhan dihentikan |
| `download.error.title` | Unduhan belum berhasil |

<a id="id-lainnya-pada-katalog-yang-sama"></a>
### Other IDs in the same catalog

The following rows complete the 51-ID catalog, including implemented dialogs. Name/count placeholders must follow the `copy_text` checks; do not turn unknown values into zero.

| ID | Exact text |
| --- | --- |
| `selection.title` | Pilih SPT yang akan diunduh |
| `selection.help` | gunakan SHIFT untuk ngeblok SPT, dan CTRL untuk memilih multi SPT<br><br>Pilih SPT yang ingin diunduh. Rincian hanya diambil setelah Anda mengonfirmasi pilihan. |
| `selection.search.label` | Cari jenis pajak, masa, pembetulan, atau ID SPT |
| `selection.empty` | Daftar ini tidak memuat SPT yang bisa dipilih. |
| `selection.focused_id` | ID SPT yang disorot |
| `selection.keyboard_hint` | Pilih beberapa SPT dengan Ctrl atau Shift. Urutkan jenis: Alt+J. |
| `selection.summary` | {selected} SPT dipilih · {visible} dari {inventory} SPT ditampilkan. |
| `selection.no_match` | Tidak ada SPT yang cocok dengan pencarian. |
| `selection.filter_reset` | Pencarian berubah. Pilih lagi SPT yang akan diunduh. |
| `download.details.body` | {processed} dari {total} SPT sudah diproses. Kelengkapan {verified} SPT sudah diperiksa. |
| `download.publish.title` | Menyimpan hasil unduhan |
| `overwrite.title` | Ganti hasil sebelumnya? |
| `overwrite.folder.label` | Folder hasil sebelumnya |
| `overwrite.help` | File dalam daftar ini akan diganti seluruhnya. Isi file lama tidak digabung dengan hasil baru. |
| `overwrite.files_count` | {count} file akan diganti. |
| `overwrite.keep_hint` | Pilih Jangan ganti untuk menghentikan publikasi dan mempertahankan hasil sebelumnya. |
| `overwrite.context_missing` | Folder hasil sebelumnya belum tersedia. Keputusan penggantian belum dikirim. |
| `overwrite.decline` | Jangan ganti |
| `overwrite.confirm` | Ganti file tersebut |
| `settings.background.help` | Jika memungkinkan. Browser tetap muncul saat perlu login. |
| `settings.dirty.title` | Perubahan belum disimpan |

The active source is `spt_desktop/ui_copy.py` at the baseline commit, not the proposed ID list in historical specs. Changes to the same copy ID must stay aligned; do not create new IDs just because wording is improved.

<a id="sumber-detail-browser-dan-bantuan-yang-sudah-tersedia"></a>
## Detail source, browser, and help already available

Current Settings captions: **Sumber detail SPT**, the **DOM** / **JSON** values, and **Buka folder log**. The mode's internal values are `dom` / `json-first`, not `json-hybrid`. The new JSON-hybrid desktop default does not change the CLI/library default without the option (DOM) and does not overwrite a valid saved choice. Do not show “semua data berasal dari JSON”, call a fallback a JSON success, or promise speed without evidence. Capture mode is not permission to bypass login/CAPTCHA/MFA.

The legacy Tk widget shows the internal `msedge` / `chrome` values. The Qt Settings dropdown shows the catalog labels `settings.browser.edge` and `settings.browser.chrome`, with `msedge` / `chrome` retained as item data. `app.bugreport` is only contracted help text, not a button that automatically sends email or logs.

<a id="pesan-bersyarat-bukan-dugaan"></a>
## Conditional messages, not guesses

If the detail counter is valid: “{processed} dari {total} SPT sudah diproses. Kelengkapan {verified} SPT sudah diperiksa.” Do not insert empty values as `0` or use inventory unit counts as the SPT total. The terminal carries no file/PDF manifest: do not build PDF counters from estimates.

For partial results, **Buka hasil sementara** appears only together with the title **Hasil unduhan belum lengkap** and the Audit explanation. “Sementara” does not mean automatically updated or guaranteed to be completed later. Without controller-approved output, the open button is unavailable.

Result hint: “Simpan seluruh folder hasil beserta subfoldernya. Jangan mengganti nama file agar tautannya tetap berfungsi.” Badan financial/audit PDFs are included only when available through supported links and they pass checks. BPE/other attachments are not promised. Remove the old sentence that excluded all PDFs; do not replace it with a promise that all PDFs are available.

Replacement: “File di bawah akan diganti seluruhnya dengan hasil pilihan kali ini. SPT lain yang sebelumnya berada dalam file yang sama tidak ikut dipertahankan. File lain yang tidak tercantum tetap ada.” Do not claim data merging or that all old results definitely remain. In an existing folder that passes verification, the new `resume.xlsx` indexes new results together with retained valid workbooks. The current download status still states only this job's selection; do not describe the entire index contents as newly downloaded data.


On double-save failure, do not say “Tidak ada perubahan tersimpan” without evidence. Use “Sebagian perubahan mungkin belum tersimpan. Periksa akses penyimpanan Windows, lalu simpan lagi.” The dialog stays open. Cancellation uses “Data sementara yang sudah dibuat tetap disimpan di komputer”, not a guarantee that a checkpoint always exists.

<a id="pemeriksaan-naskah"></a>
## Copy review

Read the text in a normal voice. Does the user know what to do? Remove jargon, repetition, unhelpful new slogans, automatic apologies, and unprovable promises. Keep the locked owner exceptions. After text changes, check button width, wrap, shortcuts, focus, and compact mode. Do not pass a message that reads well but has the wrong meaning. Tests/self-tests that bind old labels are updated explicitly together with the implementation, not deleted to pass the change.

