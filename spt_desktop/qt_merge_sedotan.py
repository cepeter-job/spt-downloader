"""Qt entry point for scope-verified KKP consolidation."""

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
    def __init__(self, parent, initial_folder, controller, coverage_proof):
        super().__init__(parent)
        self.initial_folder = initial_folder
        self.controller = controller
        self.coverage_proof = coverage_proof
        self.cancelled = threading.Event()
        self.future = None
        self.prompt = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='spt-merge-sedotan')
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._poll)
        self.setWindowTitle(copy_text('tools.consolidation'))
        self.resize(630, 220)

        layout = QVBoxLayout(self)
        self.source = self._field(layout, 'workspace.consolidation.source')
        self.source.setText(str(initial_folder))
        self.source.setReadOnly(True)
        destination_row = QHBoxLayout()
        self.destination = self._field(layout, 'workspace.consolidation.destination', row=destination_row)
        self.browse_button = action_button('merge_sedotan.choose_destination', self._browse)
        destination_row.addWidget(self.browse_button)
        self.status = plain_label()
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.close_button = action_button('tools.close', self.reject)
        self.close_button.setDefault(True)
        actions.addWidget(self.close_button)
        self.start_button = action_button('tools.consolidation', self._start)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)
        self.finished.connect(self._dispose)

    def _field(self, layout, key, *, row=None):
        label = plain_label(copy_text(key))
        edit = QLineEdit()
        edit.setAccessibleName(label.text())
        label.setBuddy(edit)
        layout.addWidget(label)
        if row is None:
            layout.addWidget(edit)
        else:
            row.addWidget(edit, 1)
            layout.addLayout(row)
        return edit

    def _browse(self):
        if self.future is not None:
            return
        chooser = QFileDialog(self, copy_text('workspace.consolidation.destination'), str(self.initial_folder))
        chooser.setOption(QFileDialog.Option.DontUseNativeDialog)
        chooser.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        chooser.setOption(QFileDialog.Option.DontConfirmOverwrite)
        chooser.setNameFilter(f"{copy_text('merge_sedotan.workbook')} (*.xlsx)")
        chooser.setDefaultSuffix('xlsx')
        chooser.selectFile('KKP Konsolidasi.xlsx')
        chooser.fileSelected.connect(self.destination.setText)
        chooser.finished.connect(chooser.deleteLater)
        chooser.open()

    def _start(self):
        if self.future is not None or self.prompt is not None:
            return
        output = Path(self.destination.text())
        if (not self.initial_folder.is_dir() or not output.is_absolute()
                or not output.parent.is_dir() or output.suffix.lower() != '.xlsx'):
            self.status.setText(copy_text('merge_sedotan.failed'))
            return
        try:
            output.lstat()
        except FileNotFoundError:
            self._run(output)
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
        self._confirm('overwrite.title', text, lambda: self._run(output, expected))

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

    def _run(self, output, expected=None):
        self.output = output
        self.destination.setReadOnly(True)
        self.close_button.setText(copy_text('action.stop'))
        self.start_button.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.status.setText(copy_text('merge_sedotan.running'))
        self.future = self.executor.submit(
            self.controller.merge_sedotan, self.initial_folder, resource_root() / 'resources/sedotan_spt.xlsx', output,
            cancelled=self.cancelled.is_set, overwrite=expected is not None,
            expected_output_digest=expected[-1] if expected is not None else None,
            expected_output_state=expected,
            coverage_proof=self.coverage_proof,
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
        if result == MergeSedotanStatus.WITH_MPN and self.output.is_file():
            self.status.setText(copy_text('merge_sedotan.saved'))
            self._confirm('tools.consolidation', copy_text('merge_sedotan.open_result'),
                          self._open_result, finished=self._finish_result)
        elif self.cancelled.is_set():
            self.reject()
        else:
            key = 'merge_sedotan.invalid_mpn' if result == MergeSedotanStatus.INVALID_MPN else 'merge_sedotan.failed'
            self.status.setText(copy_text(key))
            self._finish_result()
            self.destination.setReadOnly(False)
            self.start_button.setEnabled(True)
            self.browse_button.setEnabled(True)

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
