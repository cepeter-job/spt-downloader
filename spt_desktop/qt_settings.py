"""Qt settings using the shared preferences and Windows Credential Manager."""

from datetime import datetime

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QMessageBox, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from . import diagnostics
from .credentials import (
    LOGIN_ORIGIN, delete_appportal_username, delete_login, read_appportal_username,
    save_appportal_username, save_login,
)
from .desktop_preferences import DETAIL_SOURCE_LABELS, load_preferences, save_preferences
from .job_maintenance import delete_incomplete_jobs, inspect_job_storage
from .job_pruning import preview_published_jobs, prune_published_jobs
from .paths import StorageFolderError, downloads_folder, validate_storage_folder
from .qt_interactions import RowPickerDialog
from .qt_workspace import action_button, compact_combo, plain_label
from .ui_copy import copy_text, format_text
from .ui_style import build_theme_stylesheet, load_themes


_STORAGE_FIELDS = (
    ('total', 'total.job'), ('complete', 'complete'), ('partial', 'partial'),
    ('failed', 'gagal.dibatalkan'), ('protected', 'protected.auto.clean'),
    ('retained', 'retained'), ('oversized', 'oversized'), ('size', 'ruang.data.privat'),
)


def _settings_combo():
    return compact_combo(QComboBox())


def _mib(size):
    return f'{size / (1024 * 1024):.1f}'


def _changed(item):
    try:
        return datetime.fromtimestamp(item['modified_ns'] / 1_000_000_000).strftime('%Y-%m-%d %H:%M')
    except (OSError, ValueError, OverflowError):
        return copy_text('settings.message.tidak.tersedia')


class _SettingsLayout:
    def __init__(self, parent, workspace, preferences, apply_preferences, clear_scope, open_logs, *,
                 controller, executor):
        super().__init__(parent)
        self.workspace = workspace
        self.preferences = preferences
        self.apply_preferences = apply_preferences
        self.clear_scope = clear_scope
        self.controller = controller
        self.executor = executor
        self.credential_account = preferences['identifier']
        self.pending_vault_change = None
        self.prompt = None
        self.close_workspace = False
        self.maintenance_busy = False
        self.maintenance_picker = self.maintenance_prompt = None
        self._maintenance_task = self._storage_future = None
        try:
            self.appportal_account = read_appportal_username() or ''
        except OSError as error:
            diagnostics.record('settings.failed', level='ERROR', error=error)
            self.appportal_account = ''

        self.setWindowTitle(copy_text('settings.window.title.pengaturan.spt.downloader'))
        self.resize(640, 440)
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.preferences_page = QWidget()
        self.tabs.addTab(self.preferences_page, self.windowTitle())
        outer.addWidget(self.tabs)
        layout = QVBoxLayout(self.preferences_page)
        form = QFormLayout()
        self.identifier = QLineEdit(self.credential_account)
        self.identifier.setMaxLength(256)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.appportal = QLineEdit(self.appportal_account)
        self.browser = _settings_combo()
        self.browser.addItem(copy_text('settings.browser.edge'), 'msedge')
        self.browser.addItem(copy_text('settings.browser.chrome'), 'chrome')
        self.browser.setCurrentIndex(self.browser.findData(preferences['browser']))
        self.detail_source = _settings_combo()
        for name, label in DETAIL_SOURCE_LABELS.items():
            self.detail_source.addItem(label, name)
        self.detail_source.setCurrentIndex(self.detail_source.findData(preferences['detail_source']))
        self.theme = _settings_combo()
        theme_labels = {
            'light': copy_text('settings.theme.light'),
            'dark': copy_text('settings.theme.dark'),
        }
        for theme in load_themes():
            theme_labels.setdefault(theme, theme.replace('-', ' ').title())
        for theme, label in theme_labels.items():
            self.theme.addItem(label, theme)
        self.theme.setCurrentIndex(self.theme.findData(preferences['theme']))
        self._applied_theme = preferences['theme']
        self.theme.currentIndexChanged.connect(self._theme_selected)
        self.keep_jobs = QSpinBox()
        self.keep_jobs.setRange(0, 100)
        self.keep_jobs.setValue(preferences['keep_jobs'])
        for key, widget in (
            ('settings.field.label.akun.username', self.identifier),
            ('settings.field.label.password.baru', self.password),
            ('settings.appportal.username', self.appportal),
            ('settings.field.label.browser', self.browser),
            ('settings.field.label.sumber.detail.spt', self.detail_source),
            ('settings.theme.label', self.theme),
            ('settings.field.label.jumlah.cache.job.0.nonaktif', self.keep_jobs),
        ):
            label = plain_label(copy_text(key))
            label.setBuddy(widget)
            widget.setAccessibleName(label.text())
            form.addRow(label, widget)
        layout.addLayout(form)
        layout.addWidget(plain_label(copy_text('settings.appportal.shared_password')))
        self.headless = QCheckBox(copy_text('settings.background.label'))
        self.headless.setChecked(preferences['headless'])
        layout.addWidget(self.headless)
        layout.addWidget(plain_label(copy_text('settings.background.help')))
        layout.addWidget(plain_label(copy_text('settings.storage_folder.label')))
        self.storage = preferences['storage_folder']
        self.storage_path = QLineEdit(readOnly=True)
        self.storage_path.setAccessibleName(copy_text('settings.storage_folder.label'))
        self._set_folder(self.storage)
        storage_row = QHBoxLayout()
        storage_row.addWidget(self.storage_path, 1)
        storage_row.addWidget(action_button('settings.storage_folder.choose', self._browse))
        storage_row.addWidget(action_button('settings.storage_folder.reset', lambda: self._set_folder('')))
        layout.addLayout(storage_row)
        layout.addWidget(plain_label(copy_text('settings.storage_folder.help')))
        layout.addStretch()
        self._build_maintenance_page()
        self.status = plain_label(copy_text('settings.status.akun.tersimpan.dipakai.saat.mulai'))
        outer.addWidget(self.status)

        actions = QHBoxLayout()
        actions.addWidget(action_button('workspace.open_logs', open_logs))
        actions.addStretch()
        self.delete_login_button = action_button('settings.delete', self._confirm_remove)
        actions.addWidget(self.delete_login_button)
        self.save_button = action_button('settings.widget.simpan', self._save)
        actions.addWidget(self.save_button)
        self.close_button = action_button('settings.widget.tutup', self.reject)
        self.close_button.setDefault(True)
        actions.addWidget(self.close_button)
        outer.addLayout(actions)
        self._maintenance_timer = QTimer(self, interval=100)
        self._maintenance_timer.timeout.connect(self._poll_maintenance)
        self.finished.connect(self._finish_settings)
        self._refresh_storage()

    def _build_maintenance_page(self):
        page = self.maintenance_page = QWidget()
        self.tabs.addTab(page, copy_text('settings.widget.dashboard.penyimpanan.job'))
        layout = QVBoxLayout(page)
        form = QFormLayout()
        self.storage_values = {}
        for field, key in _STORAGE_FIELDS:
            value = plain_label(copy_text('settings.storage.checking'))
            caption = copy_text(f'settings.storage.label.{key}')
            value.setAccessibleName(caption)
            form.addRow(caption, value)
            self.storage_values[field] = value
        layout.addLayout(form)
        layout.addWidget(plain_label(copy_text('settings.widget.protected.dapat.termasuk.complete.partial')))
        layout.addStretch()
        self.refresh_storage = action_button('settings.widget.perbarui.penggunaan.storage', self._refresh_storage)
        self.prune_complete = action_button('settings.widget.bersihkan.cache.job', self._inspect_complete)
        self.remove_incomplete = action_button('settings.widget.hapus.job.partial.gagal', self._inspect_incomplete)
        for button in (self.refresh_storage, self.prune_complete, self.remove_incomplete):
            button.setAutoDefault(False)
            layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)


class _StorageMaintenance:
    def _refresh_storage(self):
        if self.maintenance_busy:
            return
        if self._storage_future is not None:
            self._storage_future.cancel()
        active_id = self.controller.job_id if self.controller.active else None
        self._storage_future = self.executor.submit(
            inspect_job_storage, self.workspace, self.preferences['keep_jobs'], active_id=active_id)
        for label in self.storage_values.values():
            label.setText(copy_text('settings.storage.checking'))
        self._maintenance_timer.start()

    def _show_storage(self, snapshot):
        for field, label in self.storage_values.items():
            if snapshot is None:
                value = copy_text('settings.storage.unavailable')
            elif field == 'size':
                prefix = 'approximate' if snapshot['scan_complete'] else 'lower_bound'
                value = format_text('settings.storage.size_display', prefix=copy_text(f'settings.storage.{prefix}'),
                                    size=_mib(snapshot['estimated_bytes']))
            else:
                value = str(snapshot[field])
            label.setText(value)

    def _poll_maintenance(self):
        if self._storage_future is not None and self._storage_future.done():
            future, self._storage_future = self._storage_future, None
            self._show_storage(self._result(future))
        if self._maintenance_task is not None and self._maintenance_task[0].done():
            (future, receive), self._maintenance_task = self._maintenance_task, None
            receive(self._result(future))
        if self._storage_future is None and self._maintenance_task is None:
            self._maintenance_timer.stop()

    @staticmethod
    def _result(future):
        try:
            return future.result()
        except (OSError, RuntimeError, TypeError, ValueError):
            return None

    def _submit(self, receive, work, *args, **kwargs):
        self._maintenance_task = self.executor.submit(work, *args, **kwargs), receive
        self._maintenance_timer.start()

    def _maintenance_start_allowed(self):
        if self.maintenance_busy or self.controller.active or self.prompt is not None:
            return False
        if self._dirty():
            self.status.setText(copy_text('settings.dialog.body.simpan.atau.abaikan.perubahan.pengaturan'))
            return False
        return True

    def _set_maintenance_busy(self, busy, text):
        self.maintenance_busy = busy
        self.status.setText(text)
        for widget in (self.preferences_page, self.save_button, self.delete_login_button, self.close_button,
                       self.refresh_storage, self.prune_complete, self.remove_incomplete):
            widget.setEnabled(not busy)

    def _inspect_complete(self):
        if not self._maintenance_start_allowed():
            return
        keep = self.preferences['keep_jobs']
        if not keep:
            self.status.setText(copy_text('settings.dialog.body.ubah.jumlah.cache.job.ke'))
            return
        try:
            downloads = downloads_folder()
        except (OSError, ValueError):
            self.status.setText(copy_text('settings.dialog.body.folder.downloads.windows.tidak.dapat'))
            return
        excluded = self.controller.job_id
        self._set_maintenance_busy(True, copy_text('settings.status.memeriksa.job.lama.yang.aman'))

        def preview(result):
            if not self._preview_ready(result, 'settings.dialog.body.sebagian.job.belum.dapat.diverifikasi'):
                return
            total, candidates = result['eligible_jobs'], tuple(result['candidate_ids'])
            if not total or len(candidates) != total or len(set(candidates)) != total:
                key = ('settings.dialog.body.kandidat.job.tidak.cocok.dengan' if candidates or total
                       else 'settings.dialog.body.tidak.ada.job.lama.bersegel')
                self._set_maintenance_busy(False, copy_text(key))
                return
            message = format_text('settings.dialog.body.total.job.lama.memenuhi.syarat',
                                  total=total, value2=_mib(result['estimated_bytes']))

            def confirm(approved):
                if not approved or self.controller.active:
                    self._set_maintenance_busy(False, copy_text('settings.status.pembersihan.job.dibatalkan'))
                    return
                self.status.setText(copy_text('settings.status.memangkas.hanya.job.lama.yang'))
                self._submit(lambda outcome: self._cleanup_finished(outcome, sealed=True),
                             prune_published_jobs, self.workspace, downloads, keep,
                             exclude=excluded, allowed_ids=candidates, report=True)

            self._confirm_maintenance(self, 'settings.dialog.title.konfirmasi.pemangkasan.job', message, confirm)

        self._submit(preview, preview_published_jobs, self.workspace, downloads, keep, exclude=excluded)

    def _inspect_incomplete(self):
        if not self._maintenance_start_allowed():
            return
        self._set_maintenance_busy(True, copy_text('settings.status.memeriksa.job.partial.gagal.secara'))
        self._submit(self._choose_incomplete, inspect_job_storage, self.workspace, self.preferences['keep_jobs'],
                     active_id=None)

    def _preview_ready(self, result, incomplete_key):
        if result is None:
            key = 'settings.message.pratinjau.gagal.dan.tidak.ada'
        elif self.controller.active:
            key = 'settings.dialog.body.pembersihan.dibatalkan.selama.scraping.berjalan'
        elif not result['scan_complete']:
            key = incomplete_key
        else:
            return True
        self._set_maintenance_busy(False, copy_text(key))
        return False

    def _choose_incomplete(self, result):
        if result is not None:
            self._show_storage(result)
        if not self._preview_ready(result, 'settings.dialog.body.ada.file.job.yang.tidak'):
            return
        candidates = tuple(result['removable'])
        if not candidates:
            self._set_maintenance_busy(False, copy_text('settings.dialog.body.tidak.ada.job.partial.gagal'))
            return
        picker = RowPickerDialog(
            self, title='settings.window.title.pilih.job.partial.gagal',
            headings=tuple(f'settings.table.heading.{field}' for field in (
                'no', 'status', 'terakhir.berubah', 'ukuran.mib')),
            rows=[(str(number), item['status'], _changed(item), _mib(item['bytes']))
                  for number, item in enumerate(candidates, 1)],
            help_key='settings.widget.pilih.job.yang.akan.dihapus', confirm='settings.widget.hapus.terpilih',
            decline='settings.widget.batal', multiple=True)
        self.maintenance_picker = picker
        picker.confirm.clicked.disconnect(picker.accept)
        picker.confirm.clicked.connect(lambda: self._confirm_incomplete(picker, candidates))
        picker.finished.connect(lambda: self._finish_incomplete_picker(picker))
        picker.open()

    def _confirm_incomplete(self, picker, candidates):
        chosen = [candidates[index] for index in picker.selected_rows()]
        if not chosen or self.maintenance_prompt is not None or self.controller.active:
            return
        approvals = tuple((item['id'], item['digest']) for item in chosen)
        message = format_text('settings.dialog.body.value1.job.partial.gagal.dipilih',
                              value1=len(chosen), value2=_mib(sum(item['bytes'] for item in chosen)))

        def confirm(approved):
            if not approved or self.controller.active or self.maintenance_picker is not picker:
                return
            self._submit(lambda outcome: self._cleanup_finished(outcome, sealed=False),
                         delete_incomplete_jobs, self.workspace, approvals, active_id=None, report_reasons=True)
            self.status.setText(copy_text('settings.status.menghapus.job.terpilih.setelah.verifikasi'))
            picker.accept()

        self._confirm_maintenance(picker, 'settings.dialog.title.konfirmasi.penghapusan.permanen', message, confirm)

    def _finish_incomplete_picker(self, picker):
        self.maintenance_picker = None
        picker.deleteLater()
        if self._maintenance_task is None:
            self._set_maintenance_busy(False, copy_text('settings.status.pembersihan.job.dibatalkan'))

    def _confirm_maintenance(self, parent, title, message, confirm):
        buttons = QMessageBox.StandardButton
        prompt = QMessageBox(QMessageBox.Icon.Question, copy_text(title), message, buttons.Yes | buttons.No, parent)
        self.maintenance_prompt = prompt
        prompt.setTextFormat(Qt.TextFormat.PlainText)
        prompt.setDefaultButton(buttons.No)
        prompt.setEscapeButton(buttons.No)

        def finished(result):
            self.maintenance_prompt = None
            prompt.deleteLater()
            confirm(result == buttons.Yes)

        prompt.finished.connect(finished)
        prompt.open()

    def _cleanup_finished(self, outcome, *, sealed):
        if outcome is None:
            message = copy_text('settings.dialog.body.pemeriksaan.atau.penghapusan.tidak.tuntas')
        else:
            removed = outcome['removed']
            if sealed:
                key = ('settings.dialog.body.removed.job.selesai.dipangkas.tetapi' if outcome['incomplete']
                       else 'settings.dialog.body.removed.job.lama.berhasil.dipangkas')
                message = format_text(key, removed=removed)
            else:
                key = ('settings.dialog.body.value1.job.dihapus.sepenuhnya.ada' if outcome['incomplete']
                       else 'settings.dialog.body.value1.job.partial.gagal.berhasil')
                message = format_text(key, value1=removed)
        self._set_maintenance_busy(False, message)
        self._refresh_storage()


class SettingsDialog(_SettingsLayout, _StorageMaintenance, QDialog):
    def _finish_settings(self):
        self.password.clear()
        self._maintenance_timer.stop()
        if self._storage_future is not None:
            self._storage_future.cancel()

    def _set_folder(self, path):
        self.storage = path
        self.storage_path.setText(path or copy_text('settings.storage_folder.default'))

    def _browse(self):
        chooser = QFileDialog(self, copy_text('settings.storage_folder.label'), self.storage)
        chooser.setOption(QFileDialog.Option.ShowDirsOnly)
        chooser.setFileMode(QFileDialog.FileMode.Directory)
        chooser.fileSelected.connect(self._set_folder)
        chooser.finished.connect(chooser.deleteLater)
        chooser.open()

    def _selected(self):
        return dict(
            browser=self.browser.currentData(), headless=self.headless.isChecked(),
            login_origin=LOGIN_ORIGIN, identifier=self.identifier.text(),
            detail_source=self.detail_source.currentData(), keep_jobs=self.keep_jobs.value(),
            storage_folder=self.storage, theme=self.theme.currentData(),
        )

    def _theme_selected(self):
        theme = self.theme.currentData()
        if theme == self._applied_theme:
            return
        application = QApplication.instance()
        try:
            stylesheet = build_theme_stylesheet(application, theme)
        except (OSError, KeyError, ValueError) as error:
            self._restore_theme_selection()
            self._theme_failed(error)
            return
        application.setStyleSheet(stylesheet)
        self._applied_theme = theme
        self.status.setText(copy_text('settings.status.tema.diterapkan.simpan.untuk.menyimpan'))
        self.apply_preferences(dict(self.preferences, theme=theme))

    def _restore_theme_selection(self):
        with QSignalBlocker(self.theme):
            self.theme.setCurrentIndex(self.theme.findData(self._applied_theme))

    def _save(self):
        if self.maintenance_busy:
            return False
        preferences = self._selected()
        account, password = preferences['identifier'], self.password.text()
        appportal = self.appportal.text()
        try:
            if self.storage and self.storage != self.preferences['storage_folder']:
                validate_storage_folder(self.storage, self.workspace)
            if (account and not account.strip()) or (account and account != self.credential_account and not password):
                raise ValueError('Account identifier and password do not match')
            if appportal != self.appportal_account and not appportal.strip():
                raise ValueError('Appportal username is empty')
            if password:
                save_login(LOGIN_ORIGIN, account, password)
                self.credential_account = account
                self.pending_vault_change = 'settings.message.password.sudah.disimpan'
                self.password.clear()
                self.clear_scope()
            if appportal != self.appportal_account:
                save_appportal_username(appportal)
                self.appportal_account = appportal
                self.pending_vault_change = 'settings.appportal.username_saved'
        except StorageFolderError:
            self.status.setText(copy_text('settings.storage_folder.invalid'))
            return False
        except ValueError:
            self.status.setText(copy_text('settings.dialog.body.periksa.akun.password.dan.jumlah'))
            return False
        except OSError as error:
            self._save_failed(error)
            return False
        return self._save_preferences(preferences)

    def _save_failed(self, error):
        diagnostics.record('settings.failed', level='ERROR', error=error)
        if self.pending_vault_change:
            text = format_text('settings.message.value1.tetapi.pengaturan.belum.tersimpan',
                               value1=copy_text(self.pending_vault_change))
        else:
            text = copy_text('settings.message.pengaturan.belum.disimpan.windows.menolak')
        self.status.setText(text)

    def _theme_failed(self, error):
        diagnostics.record('settings.failed', level='ERROR', error=error)
        self.status.setText(copy_text('settings.message.tema.gagal.diterapkan'))

    def _save_preferences(self, preferences, *, active_theme=None):
        try:
            save_preferences(self.workspace, preferences)
        except OSError as error:
            self._save_failed(error)
            return False
        self.preferences = dict(preferences, theme=self._applied_theme if active_theme else preferences['theme'])
        self.pending_vault_change = None
        self.apply_preferences(self.preferences)
        self._refresh_storage()
        self.status.setText(copy_text('settings.status.pengaturan.disimpan.akun.tersimpan.akan'))
        return True

    def _confirm_remove(self):
        if self.maintenance_busy:
            return
        prompt = self._question('settings.dialog.title.hapus.login.yang.disimpan',
                                'settings.dialog.body.hapus.login.satu.yang.disimpan')
        yes = prompt.addButton(QMessageBox.StandardButton.Yes)
        no = prompt.addButton(QMessageBox.StandardButton.No)
        prompt.setDefaultButton(no)
        prompt.setEscapeButton(no)
        prompt.finished.connect(lambda: self._remove_login() if prompt.clickedButton() is yes else None)
        prompt.open()

    def _remove_login(self):
        try:
            delete_appportal_username()
            self.appportal_account = ''
            self.appportal.clear()
            delete_login(LOGIN_ORIGIN)
        except OSError as error:
            diagnostics.record('settings.failed', level='ERROR', error=error)
            self.status.setText(copy_text('settings.dialog.body.windows.menolak.penghapusan.kredensial.aplikasi'))
            return
        self.clear_scope()
        self.credential_account = ''
        self.pending_vault_change = 'settings.message.login.sudah.dihapus'
        self.identifier.clear()
        self.password.clear()
        stored = load_preferences(self.workspace)
        persisted = dict(self.preferences, identifier='', theme=stored['theme'])
        active_theme = self._applied_theme
        if self._save_preferences(persisted, active_theme=True):
            self._applied_theme = active_theme
            self.status.setText(copy_text('settings.status.login.satu.yang.disimpan.sudah'))

    def _question(self, title, body):
        prompt = QMessageBox(QMessageBox.Icon.Question, copy_text(title), copy_text(body), parent=self)
        self.prompt = prompt
        prompt.finished.connect(self._forget_prompt)
        return prompt

    def _forget_prompt(self):
        self.prompt.deleteLater()
        self.prompt = None

    def request_workspace_close(self):
        if self.maintenance_busy:
            return
        self.close_workspace = True
        self.reject()

    def _dirty(self):
        selected = self._selected()
        # Theme applies immediately and is persisted by Simpan; a changed
        # theme is not a pending edit.
        selected['theme'] = self.preferences['theme']
        return (bool(self.password.text()) or selected != self.preferences
                or self.appportal.text() != self.appportal_account or bool(self.pending_vault_change))

    def reject(self):
        if self.prompt is not None or self.maintenance_busy:
            return
        if not self._dirty():
            super().reject()
            return
        prompt = self._question('settings.dirty.title', 'settings.message.simpan.perubahan.sebelum.menutup.pengaturan')
        if self.pending_vault_change:
            prompt.setText(prompt.text() + copy_text('settings.message.login.yang.sudah.disimpan.atau'))
        role = QMessageBox.ButtonRole
        save = prompt.addButton(copy_text('settings.widget.simpan'), role.AcceptRole)
        discard = prompt.addButton(copy_text('settings.widget.abaikan'), role.DestructiveRole)
        back = prompt.addButton(copy_text('settings.widget.kembali'), role.RejectRole)
        prompt.setDefaultButton(back)
        prompt.setEscapeButton(back)

        def decide():
            selected = prompt.clickedButton()
            if selected is discard or (selected is save and self._save()):
                super(SettingsDialog, self).reject()
            else:
                self.close_workspace = False

        prompt.finished.connect(decide)
        prompt.open()
