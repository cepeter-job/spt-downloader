"""Qt settings using the shared preferences and Windows Credential Manager."""

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QMessageBox, QSpinBox, QVBoxLayout,
)

from . import diagnostics
from .credentials import (
    LOGIN_ORIGIN, delete_appportal_username, delete_login, read_appportal_username,
    save_appportal_username, save_login,
)
from .desktop_preferences import DETAIL_SOURCE_LABELS, save_preferences
from .paths import StorageFolderError, validate_storage_folder
from .qt_workspace import action_button, plain_label
from .ui_copy import copy_text, format_text


class SettingsDialog(QDialog):
    def __init__(self, parent, workspace, preferences, apply_preferences, clear_scope, open_logs):
        super().__init__(parent)
        self.workspace = workspace
        self.preferences = preferences
        self.apply_preferences = apply_preferences
        self.clear_scope = clear_scope
        self.credential_account = preferences['identifier']
        self.pending_vault_change = None
        self.prompt = None
        self.close_workspace = False
        try:
            self.appportal_account = read_appportal_username() or ''
        except OSError as error:
            diagnostics.record('settings.failed', level='ERROR', error=error)
            self.appportal_account = ''

        self.setWindowTitle(copy_text('settings.window.title.pengaturan.spt.downloader'))
        self.resize(640, 440)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.identifier = QLineEdit(self.credential_account)
        self.identifier.setMaxLength(256)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.appportal = QLineEdit(self.appportal_account)
        self.browser = QComboBox()
        self.browser.addItem('Microsoft Edge', 'msedge')
        self.browser.addItem('Google Chrome', 'chrome')
        self.browser.setCurrentIndex(self.browser.findData(preferences['browser']))
        self.detail_source = QComboBox()
        for name, label in DETAIL_SOURCE_LABELS.items():
            self.detail_source.addItem(label, name)
        self.detail_source.setCurrentIndex(self.detail_source.findData(preferences['detail_source']))
        self.keep_jobs = QSpinBox()
        self.keep_jobs.setRange(0, 100)
        self.keep_jobs.setValue(preferences['keep_jobs'])
        for key, widget in (
            ('settings.field.label.akun.username', self.identifier),
            ('settings.field.label.password.baru', self.password),
            ('settings.appportal.username', self.appportal),
            ('settings.field.label.browser', self.browser),
            ('settings.field.label.sumber.detail.spt', self.detail_source),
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
        self.status = plain_label(copy_text('settings.status.akun.tersimpan.dipakai.saat.mulai'))
        layout.addWidget(self.status)

        actions = QHBoxLayout()
        actions.addWidget(action_button('workspace.open_logs', open_logs))
        actions.addStretch()
        actions.addWidget(action_button('settings.delete', self._confirm_remove))
        self.save_button = action_button('settings.widget.simpan', self._save)
        actions.addWidget(self.save_button)
        close = action_button('settings.widget.tutup', self.reject)
        close.setDefault(True)
        actions.addWidget(close)
        layout.addLayout(actions)
        self.finished.connect(lambda: self.password.clear())

    def _set_folder(self, path):
        self.storage = path
        self.storage_path.setText(path or copy_text('settings.storage_folder.default'))

    def _browse(self):
        chooser = QFileDialog(self, copy_text('settings.storage_folder.label'), self.storage)
        chooser.setOption(QFileDialog.Option.DontUseNativeDialog)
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
            storage_folder=self.storage,
        )

    def _save(self):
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

    def _save_preferences(self, preferences):
        try:
            save_preferences(self.workspace, preferences)
        except OSError as error:
            self._save_failed(error)
            return False
        self.preferences = preferences
        self.pending_vault_change = None
        self.apply_preferences(preferences)
        self.status.setText(copy_text('settings.status.pengaturan.disimpan.akun.tersimpan.akan'))
        return True

    def _confirm_remove(self):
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
        if self._save_preferences(dict(self.preferences, identifier='')):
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
        self.close_workspace = True
        self.reject()

    def reject(self):
        if self.prompt is not None:
            return
        if (not self.password.text() and self._selected() == self.preferences
                and self.appportal.text() == self.appportal_account and not self.pending_vault_change):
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
