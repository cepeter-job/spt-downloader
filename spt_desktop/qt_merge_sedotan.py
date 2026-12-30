"""Qt entry point for the owned offline Merge Sedotan worker."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import threading

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLineEdit, QMessageBox, QVBoxLayout

from . import MergeSedotanStatus, diagnostics
from .qt_workspace import action_button, plain_label
from .runtime import resource_root
from .sedotan_destination import existing_output_state
from .ui_copy import copy_text


class MergeSedotanDialog(QDialog):
    def __init__(self, parent, initial_folder, controller):
        super().__init__(parent)
        self.initial_folder = initial_folder
        self.controller = controller
        self.cancelled = threading.Event()
        self.future = None
        self.prompt = None
        self.browse_buttons = []
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='spt-merge-sedotan')
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._poll)
        self.setWindowTitle(copy_text('tools.merge_sedotan'))
        self.resize(630, 220)

        layout = QVBoxLayout(self)
        self.source = self._field(layout, 'merge_sedotan.scope', directory=True)
        self.destination = self._field(layout, 'merge_sedotan.destination', directory=False)
        self.status = plain_label()
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.close_button = action_button('tools.close', self.reject)
        self.close_button.setDefault(True)
        actions.addWidget(self.close_button)
        self.start_button = action_button('tools.merge_sedotan', self._start)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)
        self.finished.connect(self._dispose)

    def _field(self, layout, key, *, directory):
        label = plain_label(copy_text(key))
        edit = QLineEdit()
        edit.setAccessibleName(label.text())
        label.setBuddy(edit)
        layout.addWidget(label)
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        button = action_button('settings.storage_folder.choose' if directory else 'merge_sedotan.choose_destination',
                               lambda: self._browse(edit, key, directory=directory))
        self.browse_buttons.append(button)
        row.addWidget(button)
        layout.addLayout(row)
        return edit

    def _browse(self, edit, key, *, directory):
        if self.future is not None:
            return
        initial = Path(self.source.text())
        if not initial.is_absolute() or not initial.is_dir():
            initial = self.initial_folder
        chooser = QFileDialog(self, copy_text(key), str(initial))
        chooser.setOption(QFileDialog.Option.DontUseNativeDialog)
        if directory:
            chooser.setFileMode(QFileDialog.FileMode.Directory)
            chooser.setOption(QFileDialog.Option.ShowDirsOnly)
        else:
            chooser.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            chooser.setOption(QFileDialog.Option.DontConfirmOverwrite)
            chooser.setNameFilter(f"{copy_text('merge_sedotan.workbook')} (*.xlsx)")
            chooser.setDefaultSuffix('xlsx')
            chooser.selectFile('Sedotan SPT Gabungan.xlsx')
        chooser.fileSelected.connect(edit.setText)
        chooser.finished.connect(chooser.deleteLater)
        chooser.open()

    def _start(self):
        if self.future is not None or self.prompt is not None:
            return
        scope, output = Path(self.source.text()), Path(self.destination.text())
        if (not scope.is_absolute() or not scope.is_dir() or not output.is_absolute()
                or not output.parent.is_dir() or output.suffix.lower() != '.xlsx'):
            self.status.setText(copy_text('merge_sedotan.failed'))
            return
        try:
            output.lstat()
        except FileNotFoundError:
            self._run(scope, output)
            return
        except OSError:
            self.status.setText(copy_text('merge_sedotan.failed'))
            return
        expected = existing_output_state(output)
        if expected is None:
            self.status.setText(copy_text('merge_sedotan.failed'))
            return
        text = '\n\n'.join((
            copy_text('overwrite.help'),
            f"{copy_text('overwrite.folder.label')}\n{output.parent}\n{output.name}",
            copy_text('overwrite.keep_hint'),
        ))
        self._confirm('overwrite.title', text, lambda: self._run(scope, output, expected))

    def _confirm(self, key, text, answer, *, finished=None):
        prompt = QMessageBox(QMessageBox.Icon.Question, copy_text(key), text,
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        prompt.setTextFormat(Qt.TextFormat.PlainText)
        prompt.setDefaultButton(QMessageBox.StandardButton.No)
        prompt.setEscapeButton(QMessageBox.StandardButton.No)
        self.prompt = prompt

        def decide(result):
            self.prompt = None
            prompt.deleteLater()
            if result == QMessageBox.StandardButton.Yes:
                answer()
            if finished is not None:
                finished()

        prompt.finished.connect(decide)
        prompt.open()

    def _run(self, scope, output, expected=None):
        self.output = output
        self.source.setReadOnly(True)
        self.destination.setReadOnly(True)
        self.close_button.setText(copy_text('action.stop'))
        self.start_button.setEnabled(False)
        for button in self.browse_buttons:
            button.setEnabled(False)
        self.status.setText(copy_text('merge_sedotan.running'))
        self.future = self.executor.submit(
            self.controller.merge_sedotan, scope, resource_root() / 'resources/sedotan_spt.xlsx', output,
            cancelled=self.cancelled.is_set, overwrite=expected is not None,
            expected_output_digest=expected[-1] if expected is not None else None,
            expected_output_state=expected,
        )
        self.timer.start()

    def _poll(self):
        if not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError) as error:
            diagnostics.record('gui.poll_failed', error=error, level='WARNING')
            result = MergeSedotanStatus.FAILED
        if result in (MergeSedotanStatus.WITH_MPN, MergeSedotanStatus.WITHOUT_MPN) and self.output.is_file():
            self.status.setText(copy_text('merge_sedotan.saved'))
            body = (copy_text('merge_sedotan.success') if result == MergeSedotanStatus.WITH_MPN else
                    f"{copy_text('merge_sedotan.no_mpn')}\n\n{copy_text('merge_sedotan.open_result')}")
            self._confirm('tools.merge_sedotan', body, self._open_result, finished=self._finish_result)
        elif self.cancelled.is_set():
            self.reject()
        else:
            key = 'merge_sedotan.invalid_mpn' if result == MergeSedotanStatus.INVALID_MPN else 'merge_sedotan.failed'
            self.status.setText(copy_text(key))
            self._finish_result()
            self.source.setReadOnly(False)
            self.destination.setReadOnly(False)
            self.start_button.setEnabled(True)
            for button in self.browse_buttons:
                button.setEnabled(True)

    def _open_result(self):
        try:
            os.startfile(str(self.output))  # nosec B606 - Opens the just-published .xlsx through its Windows association.
        except OSError:
            self.status.setText(copy_text('merge_sedotan.open_failed'))

    def _finish_result(self):
        self.close_button.setText(copy_text('tools.close'))
        self.close_button.setEnabled(True)

    def reject(self):
        if self.future is not None:
            self.cancelled.set()
            self.close_button.setEnabled(False)
            self.status.setText(copy_text('merge_sedotan.stopping'))
        elif self.prompt is None:
            super().reject()

    def _dispose(self):
        self.timer.stop()
        self.executor.shutdown(wait=False, cancel_futures=True)
