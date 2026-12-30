"""Schedule the public update check and present it only in an idle workspace."""

from queue import Empty, SimpleQueue
from threading import Thread
import webbrowser

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox, QVBoxLayout

from . import update_notice
from .build_info import read_build_info
from .qt_workspace import action_button, plain_label
from .ui_copy import copy_text


def _open_folder(dialog):
    try:
        opened = webbrowser.open(update_notice.UPDATE_FOLDER_URL, new=2)
    except (OSError, webbrowser.Error):
        opened = False
    if opened:
        dialog.accept()
    else:
        QMessageBox.critical(dialog, copy_text('update.dialog.title.browser.tidak.tersedia'),
                             copy_text('update.dialog.body.folder.pembaruan.tidak.dapat.dibuka'))


class QtUpdateNotice(QObject):
    def __init__(self, window, *, enabled):
        super().__init__(window)
        self._window = window
        self._results = SimpleQueue()
        self._seen_runs = set()
        self._check_deferred = self._notice_deferred = False
        self._dialog = None
        self._schedule = QTimer(self, singleShot=True)
        self._schedule.timeout.connect(self._check)
        self._delivery = QTimer(self, singleShot=True)
        self._delivery.timeout.connect(self._receive)
        if enabled:
            self._schedule.start(0)

    def stop(self):
        self._schedule.stop()
        self._delivery.stop()
        if self._dialog is not None:
            self._dialog.reject()

    def _check(self):
        if self._window._closing:
            return
        if self._window.controller.active:
            if not self._check_deferred:
                update_notice.record_check('deferred_active')
            self._check_deferred = True
            self._schedule.start(15_000)
            return
        self._check_deferred = False
        installed = read_build_info()
        if installed is None:
            update_notice.record_check('invalid_build')
            return
        update_notice.record_check('started')
        results = self._results

        def fetch():
            results.put(update_notice.fetch_with_logging(installed))

        Thread(target=fetch, daemon=True, name='spt-update-check').start()
        self._delivery.start(200)

    def _can_present(self):
        window = self._window
        return (window.isVisible() and not window.isMinimized() and not window.controller.active
                and window.interaction is None and window._tool_dialog is None
                and window._close_prompt is None and QApplication.activeModalWidget() is None)

    def _receive(self):
        if self._window._closing:
            return
        try:
            state, notice = self._results.get_nowait()
        except Empty:
            self._delivery.start(200)
            return
        if state == 'ok' and notice is not None and notice.run_id not in self._seen_runs:
            if not self._can_present():
                if not self._notice_deferred:
                    update_notice.record_check('notice_deferred')
                self._notice_deferred = True
                self._results.put((state, notice))
                self._delivery.start(2_000)
                return
            self._seen_runs.add(notice.run_id)
            self._show()
        self._notice_deferred = False
        self._schedule.start(24 * 60 * 60 * 1000)

    def _show(self):
        dialog = QDialog(self._window)
        dialog.setWindowTitle(copy_text('update.window.title.pembaruan'))
        layout = QVBoxLayout(dialog)
        layout.addWidget(plain_label(copy_text('update.widget.update.tersedia')))
        buttons = QDialogButtonBox()
        update = action_button('update.widget.update', lambda: _open_folder(dialog))
        close = action_button('update.widget.close', dialog.reject)
        buttons.addButton(update, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(close, QDialogButtonBox.ButtonRole.RejectRole)
        close.setDefault(True)
        layout.addWidget(buttons)
        self._dialog = dialog

        def finished():
            self._dialog = None
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()
        close.setFocus()
