"""Bounded presentation contracts shared by the worker wire and desktop.

Fixed fallback prose belongs to the worker; XML is never loaded here.
Only exact known fallback messages are classified at the producer boundary.
The GUI consumes the resulting code and checked parameters, not the prose.
"""
from collections.abc import Mapping
import re
from typing import NamedTuple


class MessageSpec(NamedTuple):
    key: str
    kind: str
    stage: str | None
    status: str | None
    operation: str
    output: str
    fallback: str
    fields: tuple[str, ...]
    local: bool


MESSAGES = {
    "kkp_ews.auth": MessageSpec(
        "worker.kkp_ews.auth", 'login_required', 'authentication', None, "kkp_ews", 'none',
        'Selesaikan login Satu Kemenkeu untuk membuka kasus EWS.', (), False),
    "kkp_ews.progress": MessageSpec(
        "worker.kkp_ews.progress", 'progress', 'kkp_ews', None, "kkp_ews", 'none',
        'KKP EWS terverifikasi {verified}/{total}.', ('verified', 'total'), False),
    "kkp_ews.complete": MessageSpec(
        "worker.kkp_ews.complete", 'terminal', 'finished', 'COMPLETE', "kkp_ews", 'present',
        'Unduhan KKP EWS selesai.', (), False),
    "kkp_ews.complete_unblock_failed": MessageSpec(
        "worker.kkp_ews.complete_unblock_failed", 'terminal', 'finished', 'COMPLETE', "kkp_ews", 'present',
        'Unduhan KKP EWS selesai, tetapi sebagian file belum dapat di-unblock otomatis. Buka Properties lalu centang Unblock secara manual.',
        (), False),
    "kkp_ews.empty": MessageSpec(
        "worker.kkp_ews.empty", 'terminal', 'finished', 'COMPLETE', "kkp_ews", 'present',
        'Kasus ini tidak memiliki KKP untuk jenis pajak yang didukung.', (), False),
    "kkp_ews.partial": MessageSpec(
        "worker.kkp_ews.partial", 'terminal', 'finished', 'PARTIAL', "kkp_ews", 'present',
        'Sebagian KKP EWS belum tersedia atau gagal diunduh. Periksa monitor.xlsx.', (), False),
    "kkp_ews.partial_unblock_failed": MessageSpec(
        "worker.kkp_ews.partial_unblock_failed", 'terminal', 'finished', 'PARTIAL', "kkp_ews", 'present',
        'Sebagian KKP EWS belum tersedia atau gagal diunduh, dan sebagian file belum dapat di-unblock otomatis. '
        'Periksa monitor.xlsx lalu centang Unblock secara manual pada Properties.', (), False),
    "kkp_ews.cancelled": MessageSpec(
        "worker.kkp_ews.cancelled", 'terminal', 'finished', 'CANCELLED', "kkp_ews", 'none',
        'Unduhan KKP EWS dihentikan.', (), False),
    "kkp_ews.controller_cancelled": MessageSpec(
        "worker.kkp_ews.controller_cancelled", 'terminal', '*', 'CANCELLED', "kkp_ews", 'none',
        'Unduhan KKP EWS dihentikan.', (), True),
    "kkp_ews.blocked": MessageSpec(
        "worker.kkp_ews.blocked", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Login atau akses kasus EWS belum terverifikasi.', (), False),
    "kkp_ews.invalid": MessageSpec(
        "worker.kkp_ews.invalid", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Kasus, daftar, atau nama file KKP EWS belum dapat diverifikasi.', (), False),
    "kkp_ews.scope_locked": MessageSpec(
        "worker.kkp_ews.scope_locked", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'resume.xlsx sedang dipakai aplikasi lain. Tutup file tersebut lalu coba lagi.', (), False),
    "kkp_ews.scope_changed": MessageSpec(
        "worker.kkp_ews.scope_changed", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Lingkup resume.xlsx berubah selama unduhan KKP EWS. Coba lagi setelah hasil SPT stabil.', (), False),
    "kkp_ews.existing_output": MessageSpec(
        "worker.kkp_ews.existing_output", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Hasil KKP EWS sebelumnya tidak cocok dengan daftar atau file asli dari kasus ini.', (), False),
    "kkp_ews.existing_unverified": MessageSpec(
        "worker.kkp_ews.existing_unverified", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'File lama KKP EWS belum dapat dicocokkan ulang dengan sumber EWS. Coba lagi setelah sumber tersedia.', (), False),
    "kkp_ews.catalog": MessageSpec(
        "worker.kkp_ews.catalog", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Katalog jenis KKP tidak tersedia, tidak valid, atau ambigu. Unduhan dibatalkan.', (), False),
    "kkp_ews.taxpayer": MessageSpec(
        "worker.kkp_ews.taxpayer", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'NPWP 16 digit atau nama WP pada kasus EWS belum dapat diverifikasi. Folder hasil tidak dibuat.', (), False),
    "kkp_ews.period": MessageSpec(
        "worker.kkp_ews.period", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Periode KKP EWS tidak tersedia, tidak valid, atau ambigu. Tahun pajak tidak dapat ditentukan.', (), False),
    "kkp_ews.collision": MessageSpec(
        "worker.kkp_ews.collision", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Dua KKP EWS memiliki nama file yang sama. Unduhan dibatalkan.', (), False),
    "kkp_ews.error": MessageSpec(
        "worker.kkp_ews.error", 'terminal', 'finished', 'ERROR', "kkp_ews", 'none',
        'Unduhan KKP EWS gagal. Periksa akses EWS dan folder penyimpanan.', (), False),
    "kkp_ews.controller_error": MessageSpec(
        "worker.kkp_ews.controller_error", 'terminal', '*', 'ERROR', "kkp_ews", 'none',
        'Worker berakhir tanpa hasil KKP EWS terverifikasi.', (), True),
    "kkp_ews.my_task": MessageSpec(
        "worker.kkp_ews.my_task", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Daftar kasus My Task EWS belum dapat diverifikasi.', (), False),
    "kkp_ews.my_task_empty": MessageSpec(
        "worker.kkp_ews.my_task_empty", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Tidak ada kasus aktif di My Task EWS.', (), False),
    "kkp_ews.selection": MessageSpec(
        "worker.kkp_ews.selection", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Kasus EWS yang dipilih tidak valid.', (), False),
    "kkp_ews.selection_response": MessageSpec(
        "worker.kkp_ews.selection_response", 'terminal', 'finished', 'BLOCKED', "kkp_ews", 'none',
        'Konfirmasi pilihan kasus EWS tidak valid.', (), False),
    "kkp_ews.select_case": MessageSpec(
        "worker.kkp_ews.select_case", 'case_required', 'case', None, "kkp_ews", 'none',
        'Pilih kasus EWS dari daftar My Task.', (), False),
    "kkp_ews_upload.auth": MessageSpec(
        "worker.kkp_ews_upload.auth", 'login_required', 'authentication', None, "kkp_ews_upload", 'none',
        'Selesaikan login Satu Kemenkeu untuk membuka kasus EWS.', (), False),
    "kkp_ews_upload.progress": MessageSpec(
        "worker.kkp_ews_upload.progress", 'progress', 'kkp_ews_upload', None, "kkp_ews_upload", 'none',
        'KKP EWS terunggah {verified}/{total}.', ('verified', 'total'), False),
    "kkp_ews_upload.complete": MessageSpec(
        "worker.kkp_ews_upload.complete", 'terminal', 'finished', 'COMPLETE', "kkp_ews_upload", 'present',
        'Unggahan KKP EWS selesai.', (), False),
    "kkp_ews_upload.complete_path_unavailable": MessageSpec(
        "worker.kkp_ews_upload.complete_path_unavailable", 'terminal', 'finished', 'COMPLETE', "kkp_ews_upload", 'none',
        'Unggahan KKP EWS selesai. Folder lokal tidak dapat diverifikasi.', (), True),
    "kkp_ews_upload.partial_path_unavailable": MessageSpec(
        "worker.kkp_ews_upload.partial_path_unavailable", 'terminal', '*', 'PARTIAL', "kkp_ews_upload", 'none',
        'Status unggahan KKP EWS belum tuntas ({verified}/{total} terkonfirmasi). '
        'Folder lokal tidak dapat diverifikasi. '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.', ('verified', 'total'), True),
    "kkp_ews_upload.unconfirmed_path_unavailable": MessageSpec(
        "worker.kkp_ews_upload.unconfirmed_path_unavailable", 'terminal', '*', 'PARTIAL', "kkp_ews_upload", 'none',
        'Folder lokal tidak dapat diverifikasi. '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.', (), True),
    "kkp_ews_upload.partial": MessageSpec(
        "worker.kkp_ews_upload.partial", 'terminal', 'finished', 'PARTIAL', "kkp_ews_upload", 'present',
        'Sebagian KKP EWS sudah terunggah ({verified}/{total}), tetapi sebagian gagal. Periksa status EWS.',
        ('verified', 'total'), False),
    "kkp_ews_upload.partial_cancelled": MessageSpec(
        "worker.kkp_ews_upload.partial_cancelled", 'terminal', 'finished', 'PARTIAL', "kkp_ews_upload", 'present',
        'Unggahan KKP EWS dihentikan setelah {verified}/{total} file terunggah. Periksa status EWS sebelum mengunggah ulang.',
        ('verified', 'total'), False),
    "kkp_ews_upload.partial_uncertain": MessageSpec(
        "worker.kkp_ews_upload.partial_uncertain", 'terminal', 'finished', 'PARTIAL', "kkp_ews_upload", 'present',
        'Status unggahan KKP EWS tidak dapat dipastikan ({verified}/{total} terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.',
        ('verified', 'total'), False),
    "kkp_ews_upload.cancelled": MessageSpec(
        "worker.kkp_ews_upload.cancelled", 'terminal', 'finished', 'CANCELLED', "kkp_ews_upload", 'none',
        'Unggahan KKP EWS dihentikan.', (), False),
    "kkp_ews_upload.controller_cancelled": MessageSpec(
        "worker.kkp_ews_upload.controller_cancelled", 'terminal', '*', 'CANCELLED', "kkp_ews_upload", 'none',
        'Unggahan KKP EWS dihentikan.', (), True),
    "kkp_ews_upload.controller_uncertain": MessageSpec(
        "worker.kkp_ews_upload.controller_uncertain", 'terminal', '*', 'PARTIAL', "kkp_ews_upload", 'present',
        'Unggahan KKP EWS dihentikan; status unggahan belum dapat dipastikan ({verified}/{total} terkonfirmasi). '
        'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.',
        ('verified', 'total'), True),
    "kkp_ews_upload.blocked": MessageSpec(
        "worker.kkp_ews_upload.blocked", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Login atau akses kasus EWS belum terverifikasi.', (), False),
    "kkp_ews_upload.invalid": MessageSpec(
        "worker.kkp_ews_upload.invalid", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Kasus, daftar, atau file KKP EWS belum dapat diverifikasi.', (), False),
    "kkp_ews_upload.folder": MessageSpec(
        "worker.kkp_ews_upload.folder", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Folder KKP EWS tidak ditemukan atau tidak valid.', (), False),
    "kkp_ews_upload.scope": MessageSpec(
        "worker.kkp_ews_upload.scope", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Folder KKP EWS tidak cocok dengan NPWP dan tahun pajak kasus EWS yang terverifikasi.', (), False),
    "kkp_ews_upload.ambiguous": MessageSpec(
        "worker.kkp_ews_upload.ambiguous", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Nama file KKP EWS ambigu karena memerlukan akhiran tabrakan. Unggahan dibatalkan.', (), False),
    "kkp_ews_upload.changed": MessageSpec(
        "worker.kkp_ews_upload.changed", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'File KKP EWS berubah setelah verifikasi. Unggahan dibatalkan.', (), False),
    "kkp_ews_upload.state": MessageSpec(
        "worker.kkp_ews_upload.state", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Status unggah KKP EWS pada kasus ini tidak dapat diverifikasi.', (), False),
    "kkp_ews_upload.role": MessageSpec(
        "worker.kkp_ews_upload.role", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Akun ini belum berwenang mengunggah KKP EWS pada kasus ini.', (), False),
    "kkp_ews_upload.missing": MessageSpec(
        "worker.kkp_ews_upload.missing", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'File KKP EWS yang diunggah belum lengkap di folder terpilih.', (), False),
    "kkp_ews_upload.workbook": MessageSpec(
        "worker.kkp_ews_upload.workbook", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'File KKP EWS tidak valid atau bukan workbook macro yang didukung.', (), False),
    "kkp_ews_upload.inventory": MessageSpec(
        "worker.kkp_ews_upload.inventory", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Daftar atau ID baris KKP EWS belum dapat diverifikasi.', (), False),
    "kkp_ews_upload.pending": MessageSpec(
        "worker.kkp_ews_upload.pending", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Sebagian baris KKP EWS belum memiliki file asli di kasus ini.', (), False),
    "kkp_ews_upload.empty": MessageSpec(
        "worker.kkp_ews_upload.empty", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Kasus ini tidak memiliki KKP yang didukung untuk diunggah.', (), False),
    "kkp_ews_upload.response": MessageSpec(
        "worker.kkp_ews_upload.response", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Konfirmasi unggahan KKP EWS tidak valid.', (), False),
    "kkp_ews_upload.rejected": MessageSpec(
        "worker.kkp_ews_upload.rejected", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'EWS menolak unggahan KKP EWS.', (), False),
    "kkp_ews_upload.file": MessageSpec(
        "worker.kkp_ews_upload.file", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'File KKP EWS tidak dapat dibaca ulang.', (), False),
    "kkp_ews_upload.error": MessageSpec(
        "worker.kkp_ews_upload.error", 'terminal', 'finished', 'ERROR', "kkp_ews_upload", 'none',
        'Unggahan KKP EWS gagal. Periksa akses EWS dan folder KKP.', (), False),
    "kkp_ews_upload.controller_error": MessageSpec(
        "worker.kkp_ews_upload.controller_error", 'terminal', '*', 'ERROR', "kkp_ews_upload", 'none',
        'Worker berakhir tanpa hasil unggahan KKP EWS terverifikasi.', (), True),
    "kkp_ews_upload.my_task": MessageSpec(
        "worker.kkp_ews_upload.my_task", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Daftar kasus My Task EWS belum dapat diverifikasi.', (), False),
    "kkp_ews_upload.my_task_empty": MessageSpec(
        "worker.kkp_ews_upload.my_task_empty", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Tidak ada kasus aktif di My Task EWS.', (), False),
    "kkp_ews_upload.selection": MessageSpec(
        "worker.kkp_ews_upload.selection", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Kasus EWS yang dipilih tidak valid.', (), False),
    "kkp_ews_upload.selection_response": MessageSpec(
        "worker.kkp_ews_upload.selection_response", 'terminal', 'finished', 'BLOCKED', "kkp_ews_upload", 'none',
        'Konfirmasi pilihan kasus EWS tidak valid.', (), False),
    "kkp_ews_upload.select_case": MessageSpec(
        "worker.kkp_ews_upload.select_case", 'case_required', 'case', None, "kkp_ews_upload", 'none',
        'Pilih kasus EWS dari daftar My Task.', (), False),
    "consent.upload": MessageSpec(
        "worker.consent.upload", "upload_required", "upload", None, "kkp_ews_upload", "none",
        "Konfirmasi unggahan KKP EWS.", (), False),
    "progress.authenticated": MessageSpec(
        "worker.progress.authenticated", "progress", "authentication", None, "export", "none",
        "Sesi Coretax siap.", (), False),
    "progress.home": MessageSpec(
        "worker.progress.home", "progress", "authentication", None, "export", "none",
        "Beranda Coretax terdeteksi; membuka Pencarian WP untuk verifikasi sesi…", (), False),
    "progress.inventory": MessageSpec(
        "worker.progress.inventory", "progress", "inventory", None, "export", "none",
        "Membaca daftar SPT…", (), False),
    "progress.details": MessageSpec(
        "worker.progress.details", "progress", "details", None, "export", "none",
        "SPT diproses {processed}/{total}; terverifikasi {verified}.", ("processed", "total", "verified"), False),
    "progress.attachment": MessageSpec(
        "worker.progress.attachment", "progress", "details", None, "export", "none",
        "Lampiran L3-B: {attachment_done}/{attachment_total}.", ("attachment_done", "attachment_total"), False),
    "progress.attachment_unknown_total": MessageSpec(
        "worker.progress.attachment_unknown_total", "progress", "details", None, "export", "none",
        "Lampiran L3-B: {attachment_done} halaman; total belum diketahui.", ("attachment_done",), False),
    "progress.corporate_grid": MessageSpec(
        "worker.progress.corporate_grid", "progress", "details", None, "export", "none",
        "Lampiran {label}: {attachment_done}/{attachment_total}.",
        ("label", "attachment_done", "attachment_total"), False),
    "progress.corporate_grid_unknown_total": MessageSpec(
        "worker.progress.corporate_grid_unknown_total", "progress", "details", None, "export", "none",
        "Lampiran {label}: {attachment_done} halaman; total belum diketahui.",
        ("label", "attachment_done"), False),
    "progress.masa_grid": MessageSpec(
        "worker.progress.masa_grid", "progress", "details", None, "export", "none",
        "Grid Masa {label}: {attachment_done}/{attachment_total}.",
        ("label", "attachment_done", "attachment_total"), False),
    "progress.masa_grid_unknown_total": MessageSpec(
        "worker.progress.masa_grid_unknown_total", "progress", "details", None, "export", "none",
        "Grid Masa {label}: {attachment_done} halaman; total belum diketahui.",
        ("label", "attachment_done"), False),
    "progress.mpn_scope": MessageSpec(
        "worker.progress.mpn_scope", "progress", "mpn", None, "export", "none",
        "Memeriksa NPWP sebelum membaca MPN…", (), False),
    "progress.mpn": MessageSpec(
        "worker.progress.mpn", "progress", "mpn", None, "export", "none",
        "MPN: induk dibaca {processed}/{total}; pembayaran terpilih {verified}.", ("processed", "total", "verified"), False),
    "progress.faktur": MessageSpec(
        "worker.progress.faktur", "progress", "faktur", None, "faktur", "none",
        "Detail faktur: {processed}/{total} pencarian masa dan peran selesai.", ("processed", "total"), False),
    "progress.faktur_publish": MessageSpec(
        "worker.progress.faktur_publish", "progress", "publish", None, "faktur", "none",
        "Menyimpan CSV detail faktur ke Downloads…", (), False),
    "progress.exported": MessageSpec(
        "worker.progress.exported", "progress", "export", None, "export", "none",
        "Workbook telah diekspor dan diverifikasi.", (), False),
    "progress.publishing": MessageSpec(
        "worker.progress.publishing", "progress", "publish", None, "export", "none",
        "Menyimpan workbook ke Downloads…", (), False),
    "auth.coretax_manual": MessageSpec(
        "worker.auth.coretax_manual", "login_required", "authentication", None, "export", "none",
        "Selesaikan login/CAPTCHA/MFA di browser aplikasi. Maksimal 5 menit; otomatis lanjut setelah Pencarian WP terverifikasi.", (), False),
    "auth.headless_unavailable": MessageSpec(
        "worker.auth.headless_unavailable", "login_required", "authentication", None, "export", "none",
        "Sesi headless tidak dapat dibuka; lanjutkan di browser terlihat.", (), False),
    "auth.headless_rejected": MessageSpec(
        "worker.auth.headless_rejected", "login_required", "authentication", None, "export", "none",
        "Sesi headless tidak diterima. Lanjutkan login di browser terlihat.", (), False),
    "auth.faktur_manual": MessageSpec(
        "worker.auth.faktur_manual", "login_required", "authentication", None, "faktur", "none",
        "Selesaikan login Appportal di browser aplikasi.", (), False),
    "consent.selection": MessageSpec(
        "worker.consent.selection", "selection_required", "selection", None, "export", "none",
        "Pilih SPT yang akan disedot.", (), False),
    "consent.overwrite": MessageSpec(
        "worker.consent.overwrite", "overwrite_required", "overwrite", None, "export", "none",
        "Hasil sebelumnya ditemukan; konfirmasi penggantian berkas.", (), False),
    "consent.overwrite.faktur": MessageSpec(
        "worker.consent.overwrite", "overwrite_required", "overwrite", None, "faktur", "none",
        "Hasil sebelumnya ditemukan; konfirmasi penggantian berkas.", (), False),
    "consent.overwrite.kkp_ews": MessageSpec(
        "worker.consent.overwrite", "overwrite_required", "overwrite", None, "kkp_ews", "none",
        "Hasil sebelumnya ditemukan; konfirmasi penggantian berkas.", (), False),
    "terminal.complete": MessageSpec(
        "worker.terminal.complete", "terminal", "finished", "COMPLETE", "*", "present",
        "Selesai; hasil terverifikasi.", (), False),
    "terminal.partial": MessageSpec(
        "worker.terminal.partial", "terminal", "finished", "PARTIAL", "*", "either",
        "PARTIAL: periksa Audit workbook.", (), False),
    "terminal.portal_blocked": MessageSpec(
        "worker.terminal.portal_blocked", "terminal", "finished", "BLOCKED", "export", "none",
        "Coretax membatasi akses karena pola akses menyerupai bot. Pengambilan dihentikan; checkpoint lokal yang tersedia tetap disimpan.", (), False),
    "terminal.cancelled": MessageSpec(
        "worker.terminal.cancelled", "terminal", "finished", "CANCELLED", "export", "none",
        "Dihentikan. Checkpoint lokal tetap tersedia; tidak ada hasil COMPLETE.", (), False),
    "terminal.overwrite_timeout": MessageSpec(
        "worker.terminal.overwrite_timeout", "terminal", "finished", "BLOCKED", "export", "none",
        "Konfirmasi penggantian berkas tidak diterima dalam 10 menit. Berkas sebelumnya tidak diganti; checkpoint lokal tetap tersedia.", (), False),
    "terminal.selection_timeout": MessageSpec(
        "worker.terminal.selection_timeout", "terminal", "finished", "BLOCKED", "export", "none",
        "Pemilihan SPT tidak diterima dalam 10 menit. Tidak ada SPT yang dipilih otomatis.", (), False),
    "coretax_language_mismatch": MessageSpec(
        "download.blocked.coretax_language", "terminal", "finished", "BLOCKED", "export", "none",
        "Coretax UI tidak sedang dalam Bahasa Indonesia. Buka Coretax, ganti setting Bahasa Indonesia (ID) dengan format angka Indonesia, lalu ulangi sedot.", (), False),
    "terminal.export_error": MessageSpec(
        "worker.terminal.export_error", "terminal", "finished", "ERROR", "export", "none",
        "Ekspor terhenti. Periksa koneksi, izin Downloads, dan checkpoint lokal; tidak ada hasil COMPLETE.", (), False),
    "terminal.run_json_too_large": MessageSpec(
        "worker.terminal.run_json_too_large", "terminal", "finished", "ERROR", "export", "none",
        "Checkpoint run.json melebihi batas 128 MiB yang didukung. Checkpoint lokal tidak diperbarui; tidak ada hasil COMPLETE.", (), False),
    "terminal.faktur_identity": MessageSpec(
        "worker.terminal.faktur_identity", "terminal", "finished", "PARTIAL", "faktur", "present",
        "PARTIAL: Nama wajib pajak belum terverifikasi. Buka folder hasil untuk melihat audit.", (), False),
    "terminal.faktur_excel": MessageSpec(
        "worker.terminal.faktur_excel", "terminal", "finished", "PARTIAL", "faktur", "present",
        "PARTIAL: CSV dan audit tersedia. Excel gabungan gagal dibuat.", (), False),
    "terminal.faktur_complete": MessageSpec(
        "worker.terminal.faktur_complete", "terminal", "finished", "COMPLETE", "faktur", "present",
        "Unduhan detail faktur selesai.", (), False),
    "terminal.faktur_partial": MessageSpec(
        "worker.terminal.faktur_partial", "terminal", "finished", "PARTIAL", "faktur", "present",
        "PARTIAL: periksa Audit_Faktur.csv untuk masa atau peran yang belum lengkap.", (), False),
    "terminal.faktur_cancelled": MessageSpec(
        "worker.terminal.faktur_cancelled", "terminal", "finished", "CANCELLED", "faktur", "none",
        "Unduhan detail faktur dihentikan.", (), False),
    "terminal.faktur_refused": MessageSpec(
        "worker.terminal.faktur_refused", "terminal", "finished", "ERROR", "faktur", "none",
        "Appportal mengembalikan pencarian atau unduhan yang tidak dapat diverifikasi.", (), False),
    "terminal.faktur_checkpoint_unavailable": MessageSpec(
        "worker.terminal.faktur_checkpoint_unavailable", "terminal", "finished", "BLOCKED", "faktur", "none",
        "Checkpoint faktur tidak dapat diperbarui.", (), False),
    "terminal.faktur_error": MessageSpec(
        "worker.terminal.faktur_error", "terminal", "finished", "ERROR", "faktur", "none",
        "Unduhan detail faktur gagal. Periksa akses Appportal dan folder penyimpanan.", (), False),
    "terminal.start_permission": MessageSpec(
        "worker.terminal.start_permission", "terminal", "finished", "BLOCKED", "*", "none",
        "Worker tidak menerima izin mulai dari GUI.", (), False),
    "terminal.auth.browser_choice": MessageSpec(
        "worker.terminal.auth.browser_choice", "terminal", "finished", "BLOCKED", "export", "none",
        "Pilih Microsoft Edge atau Chrome.", (), False),
    "terminal.auth.browser_open": MessageSpec(
        "worker.terminal.auth.browser_open", "terminal", "finished", "BLOCKED", "export", "none",
        "Browser tidak dapat dibuka. Pastikan Edge/Chrome terpasang dan profil tidak dipakai.", (), False),
    "terminal.auth.sso_unbound": MessageSpec(
        "worker.terminal.auth.sso_unbound", "terminal", "finished", "BLOCKED", "export", "none",
        "Sesi SSO belum dapat dikaitkan dengan akun tersimpan. Gunakan mode login manual.", (), False),
    "terminal.auth.origin_refused": MessageSpec(
        "worker.terminal.auth.origin_refused", "terminal", "finished", "BLOCKED", "export", "none",
        "Login beralih ke origin yang tidak disetujui. Hubungi administrator.", (), False),
    "terminal.auth.manual_timeout": MessageSpec(
        "worker.terminal.auth.manual_timeout", "terminal", "finished", "BLOCKED", "export", "none",
        "Login manual belum selesai; tekan Mulai untuk mencoba lagi.", (), False),
    "terminal.auth.visible_unready": MessageSpec(
        "worker.terminal.auth.visible_unready", "terminal", "finished", "BLOCKED", "export", "none",
        "Sesi browser terlihat belum siap.", (), False),
    "terminal.auth.coretax_http_500": MessageSpec(
        "worker.terminal.auth.coretax_http_500", "terminal", "finished", "BLOCKED", "export", "none",
        "Login Coretax gagal (HTTP 500). Coba lagi nanti.", (), False),
    "terminal.faktur_auth.background_missing": MessageSpec(
        "worker.terminal.faktur_auth.background_missing", "terminal", "finished", "BLOCKED", "faktur", "none",
        "Sesi login Appportal tidak tersedia di background. Coba dengan background dinonaktifkan.", (), False),
    "terminal.faktur_auth.manual_needed": MessageSpec(
        "worker.terminal.faktur_auth.manual_needed", "terminal", "finished", "BLOCKED", "faktur", "none",
        "Appportal memerlukan login di browser terlihat.", (), False),
    "terminal.faktur_auth.manual_timeout": MessageSpec(
        "worker.terminal.faktur_auth.manual_timeout", "terminal", "finished", "BLOCKED", "faktur", "none",
        "Login Appportal belum selesai. Buka kembali Tools untuk mencoba lagi.", (), False),
    "terminal.faktur_browser.browser_launch": MessageSpec(
        "worker.terminal.faktur_browser.browser_launch", "terminal", "finished", "ERROR", "faktur", "none",
        "Browser untuk Appportal tidak dapat dibuka.", (), False),
    "terminal.faktur_browser.login_page": MessageSpec(
        "worker.terminal.faktur_browser.login_page", "terminal", "finished", "ERROR", "faktur", "none",
        "Halaman login Appportal tidak dapat dibuka.", (), False),
    "terminal.faktur_browser.login_wait": MessageSpec(
        "worker.terminal.faktur_browser.login_wait", "terminal", "finished", "ERROR", "faktur", "none",
        "Browser terputus saat menunggu login Appportal.", (), False),
    "terminal.faktur_browser.portal_menu": MessageSpec(
        "worker.terminal.faktur_browser.portal_menu", "terminal", "finished", "ERROR", "faktur", "none",
        "Menu Aplikasi Konfirmasi A tidak dapat dibuka.", (), False),
    "terminal.faktur_browser.module_menu": MessageSpec(
        "worker.terminal.faktur_browser.module_menu", "terminal", "finished", "ERROR", "faktur", "none",
        "Menu Detil e-Faktur CTAS tidak dapat dibuka.", (), False),
    "terminal.faktur_browser.module_ready": MessageSpec(
        "worker.terminal.faktur_browser.module_ready", "terminal", "finished", "ERROR", "faktur", "none",
        "Formulir pencarian Detil e-Faktur CTAS tidak siap.", (), False),
    "terminal.faktur_browser.session_read": MessageSpec(
        "worker.terminal.faktur_browser.session_read", "terminal", "finished", "ERROR", "faktur", "none",
        "Sesi Appportal dari login manual tidak dapat dibaca.", (), False),
    "terminal.faktur_browser.session_restore": MessageSpec(
        "worker.terminal.faktur_browser.session_restore", "terminal", "finished", "ERROR", "faktur", "none",
        "Sesi Appportal tidak dapat dimuat di browser background.", (), False),
    "terminal.faktur_browser.session_check": MessageSpec(
        "worker.terminal.faktur_browser.session_check", "terminal", "finished", "ERROR", "faktur", "none",
        "Halaman Appportal tidak dapat dibuka kembali di browser background.", (), False),
    "terminal.faktur_browser.browser_close": MessageSpec(
        "worker.terminal.faktur_browser.browser_close", "terminal", "finished", "ERROR", "faktur", "none",
        "Browser Appportal terputus saat pekerjaan sedang ditutup.", (), False),
    "terminal.taxpayer_search.unavailable": MessageSpec(
        "worker.terminal.taxpayer_search.unavailable", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Pengamatan jaringan tidak tersedia. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.unavailable.limited": MessageSpec(
        "worker.terminal.taxpayer_search.unavailable.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Pengamatan jaringan tidak tersedia. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_401": MessageSpec(
        "worker.terminal.taxpayer_search.http_401", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati HTTP 401 pada aktivitas browser selama pencarian. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_401.limited": MessageSpec(
        "worker.terminal.taxpayer_search.http_401.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati HTTP 401 pada aktivitas browser selama pencarian. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_403": MessageSpec(
        "worker.terminal.taxpayer_search.http_403", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati HTTP 403 pada aktivitas browser selama pencarian. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_403.limited": MessageSpec(
        "worker.terminal.taxpayer_search.http_403.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati HTTP 403 pada aktivitas browser selama pencarian. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_429": MessageSpec(
        "worker.terminal.taxpayer_search.http_429", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati HTTP 429 pada aktivitas browser selama pencarian. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_429.limited": MessageSpec(
        "worker.terminal.taxpayer_search.http_429.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati HTTP 429 pada aktivitas browser selama pencarian. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_5xx": MessageSpec(
        "worker.terminal.taxpayer_search.http_5xx", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati respons HTTP 5xx pada aktivitas browser selama pencarian. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.http_5xx.limited": MessageSpec(
        "worker.terminal.taxpayer_search.http_5xx.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati respons HTTP 5xx pada aktivitas browser selama pencarian. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.transport": MessageSpec(
        "worker.terminal.taxpayer_search.transport", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati kegagalan transport jaringan selama pencarian. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.transport.limited": MessageSpec(
        "worker.terminal.taxpayer_search.transport.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Teramati kegagalan transport jaringan selama pencarian. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.no_traffic": MessageSpec(
        "worker.terminal.taxpayer_search.no_traffic", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Tidak ada XHR/fetch baru dalam scope pengamatan yang teramati. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.no_traffic.limited": MessageSpec(
        "worker.terminal.taxpayer_search.no_traffic.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Tidak ada XHR/fetch baru dalam scope pengamatan yang teramati. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.unverified": MessageSpec(
        "worker.terminal.taxpayer_search.unverified", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Aktivitas browser teramati, tetapi hasil belum terverifikasi. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "terminal.taxpayer_search.unverified.limited": MessageSpec(
        "worker.terminal.taxpayer_search.unverified.limited", "terminal", "finished", "ERROR", "export", "none",
        "Pencarian NPWP belum menghasilkan satu baris yang terverifikasi. Aktivitas browser teramati, tetapi hasil belum terverifikasi. Pengamatan terbatas. Periksa pesan portal; pengamatan ini belum menentukan penyebab kegagalan.", (), False),
    "setup.checking": MessageSpec(
        "worker.setup.checking", "setup", None, None, "*", "none",
        "Memeriksa resource dan Python worker…", (), True),
    "setup.ready": MessageSpec(
        "worker.setup.ready", "setup", None, None, "*", "none",
        "Python dan dependensi siap.", (), True),
    "setup.python": MessageSpec(
        "worker.setup.python", "setup", None, None, "*", "none",
        "Memasang Python portable {version} x64 di workspace…", ("version",), True),
    "setup.environment": MessageSpec(
        "worker.setup.environment", "setup", None, None, "*", "none",
        "Menyiapkan environment worker terisolasi…", (), True),
    "setup.dependencies": MessageSpec(
        "worker.setup.dependencies", "setup", None, None, "*", "none",
        "Memasang dependensi menggunakan uv…", (), True),
    "controller.setup_cancelled": MessageSpec(
        "worker.controller.setup_cancelled", "terminal", "*", "CANCELLED", "*", "none",
        "Persiapan dibatalkan.", (), True),
    "controller.setup_failed": MessageSpec(
        "worker.controller.setup_failed", "terminal", "*", "ERROR", "*", "none",
        "Persiapan gagal. Periksa koneksi/proxy, izin workspace, dan kelengkapan resource aplikasi; coba lagi.", (), True),
    "controller.storage_folder_unavailable": MessageSpec(
        "settings.storage_folder.unavailable", "terminal", "*", "ERROR", "*", "none",
        "Folder penyimpanan tidak tersedia. Periksa Pengaturan.", (), True),
    "controller.start_frame_too_long": MessageSpec(
        "settings.storage_folder.start_frame_too_long", "terminal", "*", "ERROR", "*", "none",
        "Data untuk memulai pekerjaan terlalu panjang.", (), True),
    "controller.cancelled": MessageSpec(
        "worker.controller.cancelled", "terminal", "*", "CANCELLED", "*", "none",
        "Dihentikan. Checkpoint lokal dipertahankan.", (), True),
    "controller.unverified_exit": MessageSpec(
        "worker.controller.unverified_exit", "terminal", "*", "ERROR", "*", "none",
        "Worker berakhir tanpa hasil terverifikasi; checkpoint lokal dipertahankan.", (), True),
    "controller.my_cases_result_invalid": MessageSpec(
        "my_cases.error", "terminal", "*", "ERROR", "my_cases", "none",
        "Daftar kasus belum dapat dimuat. Coba lagi.", (), True),
    "my_cases.auth_http_500": MessageSpec(
        "worker.terminal.auth.coretax_http_500", "terminal", "finished", "BLOCKED", "my_cases", "none",
        "Login Coretax gagal (HTTP 500). Coba lagi nanti.", (), False),
    "controller.output_invalid": MessageSpec(
        "worker.controller.output_invalid", "terminal", "*", "ERROR", "*", "none",
        "Folder hasil tidak dapat diverifikasi; tidak ada hasil COMPLETE.", (), True),
    "kkp.auth": MessageSpec(
        "worker.kkp.auth", "login_required", "kkp", None, "kkp", "none",
        "Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.", (), False),
    "kkp.loading": MessageSpec(
        "worker.kkp.loading", "progress", "kkp", None, "kkp", "none",
        "Memuat pilihan Kertas Kerja dari Coretax…", (), False),
    "kkp.verifying": MessageSpec(
        "worker.kkp.verifying", "progress", "kkp", None, "kkp", "none",
        "Memverifikasi Kertas Kerja di Coretax…", (), False),
    "kkp.stall_warning": MessageSpec(
        "worker.kkp.stall_warning", "progress", "kkp", None, "kkp", "none",
        "Waktu tunggu browser atau portal Coretax teramati lambat. Biarkan jendela browser aplikasi terlihat dan jangan mengubah data portal selama batch; gunakan Stop jika perlu. Peringatan ini tidak melewati verifikasi atau izin apa pun.",
        (), False),
    "kkp.review": MessageSpec(
        "worker.kkp.review", "kkp_required", "kkp", None, "kkp", "none",
        "Tinjau pilihan dan pratinjau Kertas Kerja.", (), False),
    "kkp.complete": MessageSpec(
        "worker.kkp.complete", "terminal", "kkp", "COMPLETE", "kkp", "none",
        "Semua baris batch Kertas Kerja terverifikasi di Coretax.", (), False),
    "kkp.delete_complete": MessageSpec(
        "worker.kkp.delete_complete", "terminal", "kkp", "COMPLETE", "kkp", "none",
        "Penghapusan seluruh Kertas Kerja terpilih terverifikasi di Coretax.", (), False),
    "kkp.delete_empty": MessageSpec(
        "worker.kkp.delete_empty", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Kasus ini tidak memiliki draf Kertas Kerja yang dapat dihapus.", (), False),
    "kkp.delete_blocked": MessageSpec(
        "worker.kkp.delete_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Penghapusan dibatalkan karena kasus atau daftar Kertas Kerja belum dapat diverifikasi.", (), False),
    "kkp.delete_partial": MessageSpec(
        "worker.kkp.delete_partial", "terminal", "kkp", "PARTIAL", "kkp", "none",
        "Hasil penghapusan belum terverifikasi. Periksa daftar Kertas Kerja di Coretax.", (), False),
    "kkp.delete_rejected": MessageSpec(
        "worker.kkp.delete_rejected", "terminal", "kkp", "PARTIAL", "kkp", "none",
        "Coretax menolak penghapusan Kertas Kerja.", (), False),
    "kkp.delete_unacknowledged": MessageSpec(
        "worker.kkp.delete_unacknowledged", "terminal", "kkp", "PARTIAL", "kkp", "none",
        "Baris Kertas Kerja sudah tidak ada di daftar Coretax. Respons penghapusan belum terkonfirmasi.", (), False),
    "kkp.delete_declined": MessageSpec(
        "worker.kkp.delete_declined", "terminal", "kkp", "CANCELLED", "kkp", "none",
        "Penghapusan dibatalkan oleh pengguna.", (), False),
    "kkp.delete_case_closed": MessageSpec(
        "worker.kkp.delete_case_closed", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Kertas Kerja tidak dapat dihapus karena kasus sudah ditutup.", (), False),
    "kkp.delete_ews_approved": MessageSpec(
        "worker.kkp.delete_ews_approved", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Kertas Kerja tidak dapat dihapus karena sudah disetujui di EWS.", (), False),
    "kkp.delete_context_missing": MessageSpec(
        "worker.kkp.delete_context_missing", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Konteks Kertas Kerja belum tersedia atau tidak valid di Coretax.", (), False),
    "kkp.list_complete": MessageSpec(
        "worker.kkp.list_complete", "terminal", "kkp", "COMPLETE", "kkp", "none",
        "Daftar KKP yang sudah ada berhasil dimuat dari Coretax.", (), False),
    "kkp.list_blocked": MessageSpec(
        "worker.kkp.list_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Daftar KKP yang sudah ada belum dapat diverifikasi dari Coretax.", (), False),
    "kkp.catalog_complete": MessageSpec(
        "worker.kkp.catalog_complete", "terminal", "kkp", "COMPLETE", "kkp", "none",
        "Daftar Jenis KKP SPT berhasil diperbarui dari Coretax.", (), False),
    "kkp.catalog_blocked": MessageSpec(
        "worker.kkp.catalog_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Daftar Jenis KKP SPT belum dapat diperbarui dari Coretax.", (), False),
    "kkp.catalog_stale": MessageSpec(
        "worker.kkp.catalog_stale", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Pilihan katalog tidak tersedia di Coretax. Gunakan Update Jenis KKP SPT Coretax di KKP Generator.", (), False),
    "kkp.cancelled": MessageSpec(
        "worker.kkp.cancelled", "terminal", "kkp", "CANCELLED", "kkp", "none",
        "Batch dihentikan. Periksa Coretax sebelum menjalankan ulang.", (), False),
    "kkp.auth_or_consent": MessageSpec(
        "worker.kkp.auth_or_consent", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Login atau konfirmasi Kertas Kerja belum selesai.", (), False),
    "kkp.partial": MessageSpec(
        "worker.kkp.partial", "terminal", "kkp", "PARTIAL", "kkp", "none",
        "Verifikasi berhenti. Periksa baris terakhir di Coretax sebelum menjalankan ulang.", (), False),
    "kkp.verifier_blocked": MessageSpec(
        "worker.kkp.verifier_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Tab verifikasi Coretax belum siap. Pembuatan Kertas Kerja belum dimulai.", (), False),
    "kkp.inventory_blocked": MessageSpec(
        "worker.kkp.inventory_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Daftar Kertas Kerja di Coretax belum cocok. Pembuatan Kertas Kerja belum dimulai.", (), False),
    "kkp.preparation_blocked": MessageSpec(
        "worker.kkp.preparation_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Persiapan Kertas Kerja terhenti. Pembuatan Kertas Kerja belum dimulai.", (), False),
    "kkp.retry_unverified": MessageSpec(
        "worker.kkp.retry_unverified", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Batch sebelumnya belum dapat dicocokkan. Periksa baris yang belum pasti di Coretax.", (), False),
    "kkp.blocked": MessageSpec(
        "worker.kkp.blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Halaman, pilihan, atau daftar Kertas Kerja belum dapat diverifikasi.", (), False),
    "kkp.open_button_blocked": MessageSpec(
        "worker.kkp.open_button_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Tombol Buat Kertas Kerja belum dapat diverifikasi pada kasus Coretax ini.", (), False),
    "kkp.session_blocked": MessageSpec(
        "worker.kkp.session_blocked", "terminal", "kkp", "BLOCKED", "kkp", "none",
        "Sesi Coretax berakhir. Login ulang lalu jalankan kembali batch ini.", (), False),
    "kkp.controller.cancelled": MessageSpec(
        "worker.kkp.cancelled", "terminal", "*", "CANCELLED", "kkp", "none",
        "Batch dihentikan. Periksa Coretax sebelum menjalankan ulang.", (), True),
    "kkp.controller.partial": MessageSpec(
        "worker.kkp.partial_after_consent", "terminal", "finished", "PARTIAL", "kkp", "none",
        "Batch Kertas Kerja dihentikan setelah persetujuan. Periksa Coretax sebelum menjalankan ulang.", (), True),
    "kkp.stop_partial": MessageSpec(
        "worker.kkp.stop_partial", "terminal", "kkp", "PARTIAL", "kkp", "none",
        "Batch dihentikan setelah Kertas Kerja diproses. Periksa Coretax sebelum menjalankan ulang.", (), False),
    "kkp.controller.error": MessageSpec(
        "worker.kkp.controller_error", "terminal", "*", "ERROR", "kkp", "none",
        "Worker berhenti tanpa konfirmasi hasil. Periksa Coretax sebelum menjalankan ulang.", (), True),
    "audit_program.auth": MessageSpec(
        "worker.audit_program.auth", "login_required", "audit_program", None, "audit_program", "none",
        "Selesaikan login Satu Kemenkeu dan verifikasi keamanan di browser aplikasi.", (), False),
    "audit_program.loading": MessageSpec(
        "worker.audit_program.loading", "progress", "audit_program", None, "audit_program", "none",
        "Memuat data Program Pemeriksaan dari Coretax…", (), False),
    "audit_program.review": MessageSpec(
        "worker.audit_program.review", "audit_program_required", "audit_program", None,
        "audit_program", "none",
        "Data Program Pemeriksaan dari Coretax siap dimuat ke editor.", (), False),
    "audit_program.complete": MessageSpec(
        "worker.audit_program.complete", "terminal", "audit_program", "COMPLETE",
        "audit_program", "none",
        "Data Program Pemeriksaan berhasil dimuat dari Coretax.", (), False),
    "audit_program.blocked": MessageSpec(
        "worker.audit_program.blocked", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Data Program Pemeriksaan belum dapat dimuat dari Coretax.", (), False),
    "audit_program.mapping_blocked": MessageSpec(
        "worker.audit_program.mapping_blocked", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Jenis SPT atau pilihan referensi tidak dikenal. Jalankan Sync Data Coretax untuk memperbarui daftar referensi.",
        (), False),
    "audit_program.cancelled": MessageSpec(
        "worker.audit_program.cancelled", "terminal", "audit_program", "CANCELLED",
        "audit_program", "none",
        "Pemuatan data Program Pemeriksaan dihentikan.", (), False),
    "audit_program.error": MessageSpec(
        "worker.audit_program.error", "terminal", "audit_program", "ERROR",
        "audit_program", "none",
        "Pemuatan data Program Pemeriksaan gagal.", (), False),
    "audit_program.post_loading": MessageSpec(
        "worker.audit_program.post_loading", "progress", "audit_program", None,
        "audit_program", "none",
        "Mengirim Program Pemeriksaan ke Coretax…", (), False),
    "audit_program.post_review": MessageSpec(
        "worker.audit_program.post_review", "audit_program_save_required", "audit_program_save",
        None, "audit_program", "none",
        "Konfirmasi posting Program Pemeriksaan ke Coretax.", (), False),
    "audit_program.post_complete": MessageSpec(
        "worker.audit_program.post_complete", "terminal", "audit_program", "COMPLETE",
        "audit_program", "none",
        "Program Pemeriksaan berhasil diposting ke Coretax.", (), False),
    "audit_program.post_partial": MessageSpec(
        "worker.audit_program.post_partial", "terminal", "audit_program", "PARTIAL",
        "audit_program", "none",
        "Hasil posting Program Pemeriksaan belum dapat dipastikan. Periksa formulir di Coretax sebelum mengulang.", (), False),
    "audit_program.post_blocked": MessageSpec(
        "worker.audit_program.post_blocked", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Posting Program Pemeriksaan belum berhasil. Tidak ada perubahan terkonfirmasi di Coretax.", (), False),
    "audit_program.post_stale": MessageSpec(
        "worker.audit_program.post_stale", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.", (), False),
    "audit_program.post_duplicate": MessageSpec(
        "worker.audit_program.post_duplicate", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Posting berisi pos yang sama untuk kertas kerja, Jenis SPT, dan Pos SPT yang sama. "
        "Hapus atau perbaiki pos ganda di editor sebelum posting.", (), False),
    "audit_program.post_cancelled": MessageSpec(
        "worker.audit_program.post_cancelled", "terminal", "audit_program", "CANCELLED",
        "audit_program", "none",
        "Posting Program Pemeriksaan dihentikan.", (), False),
    "audit_program.post_error": MessageSpec(
        "worker.audit_program.post_error", "terminal", "audit_program", "ERROR",
        "audit_program", "none",
        "Posting Program Pemeriksaan gagal.", (), False),
    "audit_program.post_controller.cancelled": MessageSpec(
        "worker.audit_program.post_cancelled", "terminal", "*", "CANCELLED",
        "audit_program", "none",
        "Posting Program Pemeriksaan dihentikan.", (), True),
    "audit_program.post_controller.error": MessageSpec(
        "worker.audit_program.post_controller_error", "terminal", "*", "ERROR",
        "audit_program", "none",
        "Worker berakhir tanpa hasil posting Program Pemeriksaan terverifikasi.", (), True),
    "audit_program.post_controller.partial": MessageSpec(
        "worker.audit_program.post_partial", "terminal", "*", "PARTIAL",
        "audit_program", "none",
        "Hasil posting Program Pemeriksaan belum dapat dipastikan. Periksa formulir di Coretax sebelum mengulang.",
        (), True),
    "audit_program.upload_loading": MessageSpec(
        "worker.audit_program.upload_loading", "progress", "audit_program", None,
        "audit_program", "none",
        "Menyiapkan unggahan Lampiran ke Coretax…", (), False),
    "audit_program.upload_review": MessageSpec(
        "worker.audit_program.upload_review", "audit_program_upload_required",
        "audit_program_upload", None, "audit_program", "none",
        "Konfirmasi unggah Lampiran Program Pemeriksaan ke Coretax.", (), False),
    "audit_program.upload_complete": MessageSpec(
        "worker.audit_program.upload_complete", "terminal", "audit_program", "COMPLETE",
        "audit_program", "none",
        "Lampiran berhasil diunggah dan dicatat di Coretax.", (), False),
    "audit_program.upload_partial": MessageSpec(
        "worker.audit_program.upload_partial", "terminal", "audit_program", "PARTIAL",
        "audit_program", "none",
        "Hasil unggah Lampiran belum dapat dipastikan. Periksa formulir di Coretax; "
        "jangan unggah ulang berkas sebelum statusnya dipastikan.", (), False),
    "audit_program.upload_blocked": MessageSpec(
        "worker.audit_program.upload_blocked", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Unggah Lampiran belum berhasil. Tidak ada perubahan terkonfirmasi di Coretax.", (), False),
    "audit_program.upload_stale": MessageSpec(
        "worker.audit_program.upload_stale", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum mengunggah Lampiran.", (), False),
    "audit_program.upload_cancelled": MessageSpec(
        "worker.audit_program.upload_cancelled", "terminal", "audit_program", "CANCELLED",
        "audit_program", "none",
        "Unggah Lampiran dihentikan.", (), False),
    "audit_program.upload_error": MessageSpec(
        "worker.audit_program.upload_error", "terminal", "audit_program", "ERROR",
        "audit_program", "none",
        "Unggah Lampiran gagal.", (), False),
    "audit_program.upload_controller.cancelled": MessageSpec(
        "worker.audit_program.upload_cancelled", "terminal", "*", "CANCELLED",
        "audit_program", "none",
        "Unggah Lampiran dihentikan.", (), True),
    "audit_program.upload_controller.error": MessageSpec(
        "worker.audit_program.upload_controller_error", "terminal", "*", "ERROR",
        "audit_program", "none",
        "Worker berakhir tanpa hasil unggahan Lampiran terverifikasi.", (), True),
    "audit_program.upload_controller.partial": MessageSpec(
        "worker.audit_program.upload_partial", "terminal", "*", "PARTIAL",
        "audit_program", "none",
        "Hasil unggah Lampiran belum dapat dipastikan. Periksa formulir di Coretax; "
        "jangan unggah ulang berkas sebelum statusnya dipastikan.", (), True),
    "audit_program.sync_loading": MessageSpec(
        "worker.audit_program.sync_loading", "progress", "audit_program", None,
        "audit_program", "none",
        "Memperbarui daftar referensi Program Pemeriksaan dari Coretax.", (), False),
    "audit_program.sync_complete": MessageSpec(
        "worker.audit_program.sync_complete", "terminal", "audit_program", "COMPLETE",
        "audit_program", "none",
        "Daftar referensi Program Pemeriksaan berhasil diperbarui dari Coretax.", (), False),
    "audit_program.sync_blocked": MessageSpec(
        "worker.audit_program.sync_blocked", "terminal", "audit_program", "BLOCKED",
        "audit_program", "none",
        "Daftar referensi Program Pemeriksaan belum dapat diperbarui dari Coretax.", (), False),
    "audit_program.sync_cancelled": MessageSpec(
        "worker.audit_program.sync_cancelled", "terminal", "audit_program", "CANCELLED",
        "audit_program", "none",
        "Pembaruan daftar referensi Program Pemeriksaan dihentikan.", (), False),
    "audit_program.sync_error": MessageSpec(
        "worker.audit_program.sync_error", "terminal", "audit_program", "ERROR",
        "audit_program", "none",
        "Pembaruan daftar referensi Program Pemeriksaan gagal.", (), False),
    "audit_program.controller.cancelled": MessageSpec(
        "worker.audit_program.cancelled", "terminal", "*", "CANCELLED",
        "audit_program", "none",
        "Pemuatan data Program Pemeriksaan dihentikan.", (), True),
    "audit_program.controller.error": MessageSpec(
        "worker.audit_program.controller_error", "terminal", "*", "ERROR",
        "audit_program", "none",
        "Worker berhenti tanpa hasil pemuatan data Program Pemeriksaan terverifikasi.", (), True),
    "audit_program.sync_controller.cancelled": MessageSpec(
        "worker.audit_program.sync_cancelled", "terminal", "*", "CANCELLED",
        "audit_program", "none",
        "Pembaruan daftar referensi Program Pemeriksaan dihentikan.", (), True),
    "audit_program.sync_controller.error": MessageSpec(
        "worker.audit_program.sync_controller_error", "terminal", "*", "ERROR",
        "audit_program", "none",
        "Worker berhenti tanpa hasil pembaruan daftar referensi Program Pemeriksaan terverifikasi.", (), True),
}

DETAIL_FALLBACK_CODES = {
    reason: 'progress.detail_fallback.' + reason
    for reason in ('unsupported_tax', 'forms_unavailable', 'capture_incomplete',
                   'adapter_ineligible', 'projection_incomplete', 'coverage_incomplete')
}
DEFAULT_DETAIL_FALLBACK_CODE = 'progress.detail_fallback'
DETAIL_FALLBACK_TEXT = {
    DEFAULT_DETAIL_FALLBACK_CODE: 'Sumber JSON beralih ke DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
    DETAIL_FALLBACK_CODES['unsupported_tax']: 'Sumber JSON tidak didukung untuk SPT ini; memakai DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
    DETAIL_FALLBACK_CODES['forms_unavailable']: 'Form JSON tidak tersedia; memakai DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
    DETAIL_FALLBACK_CODES['capture_incomplete']: 'Tangkapan JSON belum lengkap; memakai DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
    DETAIL_FALLBACK_CODES['adapter_ineligible']: 'Data JSON belum memenuhi syarat; memakai DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
    DETAIL_FALLBACK_CODES['projection_incomplete']: 'Proyeksi JSON belum lengkap; memakai DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
    DETAIL_FALLBACK_CODES['coverage_incomplete']: 'Cakupan JSON belum lengkap; memakai DOM. SPT diproses {processed}/{total}; terverifikasi {verified}.',
}
for _code, _text in DETAIL_FALLBACK_TEXT.items():
    MESSAGES[_code] = MessageSpec(
        'worker.' + _code, 'progress', 'details', None, 'export', 'none',
        _text, ('processed', 'total', 'verified'), False)

UNKNOWN_CODE = 'message_unavailable'
UNKNOWN_KEY = 'worker.message.unavailable'
MESSAGE_KEYS = frozenset(spec.key for spec in MESSAGES.values()) | {UNKNOWN_KEY}
VERSION_PATTERN = re.compile(r'[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}')


def _values(event: Mapping[str, object], spec: MessageSpec) -> dict[str, str | int] | None:
    values: dict[str, str | int] = {}
    for field in spec.fields:
        if field == 'label':
            from .ui_state import ATTACHMENT_LABELS
            label = event.get('attachment')
            if not isinstance(label, str) or label not in ATTACHMENT_LABELS:
                return None
            values[field] = label
            continue
        raw = event.get('message_version' if field == 'version' else field)
        if field == 'version':
            if not isinstance(raw, str) or not VERSION_PATTERN.fullmatch(raw):
                return None
            values[field] = raw
            continue
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0 or raw > 10**12:
            return None
        values[field] = raw
    return values


def _attachment_message_matches(event: Mapping[str, object], unknown_total: bool,
                                allowed_labels: frozenset[str]) -> bool:
    from .ui_state import ATTACHMENT_MODES
    label = event.get('attachment')
    if not isinstance(label, str) or label not in allowed_labels:
        return False
    done = event.get('attachment_done')
    if type(done) is not int or done < 0:
        return False
    total = event.get('attachment_total')
    if unknown_total:
        if total is not None:
            return False
    elif type(total) is not int or total < done:
        return False
    verified = event.get('attachment_verified')
    if verified is not None and (type(verified) is not int or verified < 0
                                 or (total is not None and verified > total)
                                 or verified > done):
        return False
    mode = event.get('attachment_mode')
    if mode is not None and (not isinstance(mode, str) or mode not in ATTACHMENT_MODES):
        return False
    return not any(key in event for key in ('processed', 'total', 'verified', 'scanned'))


def _matches(event: Mapping[str, object], spec: MessageSpec, operation: str, local: bool) -> bool:
    if (operation not in ('export', 'faktur', 'kkp', 'kkp_ews', 'kkp_ews_upload', 'audit_program', 'my_cases')
            or spec.local != local or spec.operation not in ('*', operation)):
        return False
    if (event.get('type') != spec.kind or event.get('status') != spec.status
            or (spec.stage != '*' and event.get('stage') != spec.stage)):
        return False
    output = event.get('output')
    if (spec.output == 'none' and output is not None
            or spec.output == 'present' and (not isinstance(output, str) or not output)):
        return False
    attachment_keys = {
        'worker.progress.attachment', 'worker.progress.attachment_unknown_total',
        'worker.progress.corporate_grid', 'worker.progress.corporate_grid_unknown_total',
        'worker.progress.masa_grid', 'worker.progress.masa_grid_unknown_total',
    }
    if spec.key in attachment_keys:
        from .ui_state import CORPORATE_REVIEWED_GRID_LABELS, MASA_GRID_LABELS
        unknown_total = spec.key.endswith('unknown_total')
        if spec.key.startswith('worker.progress.corporate_grid'):
            allowed_labels = CORPORATE_REVIEWED_GRID_LABELS
        elif spec.key.startswith('worker.progress.masa_grid'):
            allowed_labels = MASA_GRID_LABELS
        else:
            allowed_labels = frozenset({'L3-B'})
        if not _attachment_message_matches(event, unknown_total, allowed_labels):
            return False
    return _values(event, spec) is not None


def valid_message_code(event: Mapping[str, object], operation: str, *, local: bool = False) -> bool:
    """Allow only known codes in their exact operation/event/status context."""
    code = event.get('message_code')
    if not isinstance(code, str):
        return False
    if code == UNKNOWN_CODE:
        return event.get('type') in ('progress', 'login_required', 'terminal',
                                    'selection_required', 'overwrite_required', 'upload_required',
                                    'case_required',
                                    'kkp_required', 'audit_program_required',
                                    'audit_program_save_required',
                                    'audit_program_upload_required', 'setup') and (
            local or event.get('type') != 'setup')
    spec = MESSAGES.get(code)
    return spec is not None and _matches(event, spec, operation, local)


def annotate_message(event: Mapping[str, object], operation: str, *, local: bool = False) -> dict[str, object]:
    """Attach a fixed code at the trusted producer boundary, preserving fallback."""
    packet = {key: value for key, value in event.items()
              if key not in ('message_code', 'message_version')}
    message = packet.get('message')
    if local and isinstance(message, str) and packet.get('type') == 'setup':
        match = re.fullmatch(r'Memasang Python portable ([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}) x64 di workspace…', message)
        if match:
            packet['message_version'] = match[1]
    existing = event.get('message_code')
    if isinstance(existing, str) and existing in MESSAGES:
        spec = MESSAGES[existing]
        if _matches(packet, spec, operation, local):
            return {**packet, 'message_code': existing}
    for code, spec in MESSAGES.items():
        if _matches(packet, spec, operation, local):
            values = _values(packet, spec)
            if values is not None and message == spec.fallback.format(**values):
                return {**packet, 'message_code': code}
    packet.pop('message_version', None)
    return {**packet, 'message_code': UNKNOWN_CODE}


def message_presentation(event: Mapping[str, object], operation: str) -> tuple[str, dict[str, str | int]]:
    """Resolve a catalog key only for the active operation and event context."""
    code = event.get('message_code')
    if not isinstance(code, str):
        return UNKNOWN_KEY, {}
    spec = MESSAGES.get(code)
    if spec is None or not _matches(event, spec, operation, spec.local):
        return UNKNOWN_KEY, {}
    values = _values(event, spec)
    return (spec.key, values) if values is not None else (UNKNOWN_KEY, {})
