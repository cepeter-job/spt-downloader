"""Native Qt pickers, validators and standard dialog buttons."""
from concurrent.futures import Future
from types import SimpleNamespace

import pytest


@pytest.fixture
def qt():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class _InlineExecutor:
    def submit(self, work, *args, **kwargs):
        future = Future()
        try:
            future.set_result(work(*args, **kwargs))
        except Exception as error:
            future.set_exception(error)
        return future

    def shutdown(self, **kwargs):
        pass


def _mib_snapshot():
    return {
        'total': 0, 'complete': 0, 'partial': 0, 'failed': 0, 'protected': 0,
        'retained': 0, 'oversized': 0, 'estimated_bytes': 0, 'scan_complete': True,
        'removable': [],
    }


def test_native_folder_pickers_keep_expected_file_modes(qt, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from spt_desktop import qt_settings
    from spt_desktop.desktop_preferences import load_preferences
    from spt_desktop.qt_settings import SettingsDialog

    opened = []
    monkeypatch.setattr(QFileDialog, 'open', lambda chooser: opened.append(chooser))
    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'inspect_job_storage', lambda *args, **kwargs: _mib_snapshot())
    dialog = SettingsDialog(
        None, tmp_path, load_preferences(tmp_path), lambda *args: None, lambda: None,
        lambda: None, controller=SimpleNamespace(active=False, job_id=None), executor=_InlineExecutor(),
    )
    try:
        dialog._browse()
        assert len(opened) == 1
        chooser = opened[0]
        assert isinstance(chooser, QFileDialog)
        assert not chooser.testOption(QFileDialog.Option.DontUseNativeDialog)
        assert chooser.fileMode() == QFileDialog.FileMode.Directory
        assert chooser.testOption(QFileDialog.Option.ShowDirsOnly)
        chooser.fileSelected.emit(str(tmp_path))
        chooser.reject()
        assert dialog.storage == str(tmp_path)
    finally:
        dialog.reject()


def test_merge_save_picker_uses_native_dialog_and_keeps_app_consent(qt, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from spt_desktop.qt_merge_sedotan import MergeSedotanDialog

    opened = []
    monkeypatch.setattr(QFileDialog, 'open', lambda chooser: opened.append(chooser))
    dialog = MergeSedotanDialog(None, tmp_path, SimpleNamespace(), 'a' * 64)
    try:
        dialog._browse()
        assert len(opened) == 1
        chooser = opened[0]
        assert dialog.destination.text() == ''
        assert isinstance(chooser, QFileDialog)
        assert not chooser.testOption(QFileDialog.Option.DontUseNativeDialog)
        assert chooser.acceptMode() == QFileDialog.AcceptMode.AcceptSave
        assert chooser.testOption(QFileDialog.Option.DontConfirmOverwrite)
        chooser.reject()
        assert dialog.destination.text() == ''
        dialog._browse()
        assert len(opened) == 2
        chooser = opened[1]
        chooser.fileSelected.emit(str(tmp_path / 'merged.xlsx'))
        chooser.reject()
        assert dialog.destination.text() == str(tmp_path / 'merged.xlsx')
    finally:
        dialog.reject()


def test_kkp_year_fields_have_four_digit_validators(qt):
    from PySide6.QtGui import QValidator

    from spt_desktop.qt_kkp import KkpDialog

    dialog = KkpDialog(
        None, 2025, {}, lambda: None, lambda *args: True, lambda *args: True, lambda: None,
    )
    try:
        for month, year in dialog.dates.values():
            assert month.count() == 12
            assert year.maxLength() == 4
            validator = year.validator()
            assert validator is not None
            assert validator.validate('2025', 0)[0] == QValidator.State.Acceptable
            assert validator.validate('1900', 0)[0] == QValidator.State.Acceptable
            assert validator.validate('20a5', 0)[0] == QValidator.State.Invalid
            assert validator.validate('2101', 0)[0] != QValidator.State.Acceptable
    finally:
        dialog.close()


def test_selection_and_consent_dialogs_use_standard_button_box(qt):
    from PySide6.QtWidgets import QDialogButtonBox

    from spt_desktop.qt_interactions import (
        OverwriteDialog, RowPickerDialog, SelectionDialog, UploadDialog,
    )

    cases = [
        (RowPickerDialog(
            None, title='tools.resume', headings=('selection.table.type',), rows=[('row',)],
            help_key='tools.resume.choose', confirm='selection.confirm', decline='action.stop',
        ), 'confirm', 'decline', True),
        (SelectionDialog(None, [], '', ''), 'confirm', 'stop', None),
        (OverwriteDialog(None, r'C:\Synthetic', [r'C:\Synthetic\a.xlsx']), 'confirm', 'decline', True),
        (UploadDialog(None, {
            'folder': r'C:\Synthetic', 'scope': 'Synthetic 2025', 'files': [r'a.xlsx'],
            'field': 'firstFile',
        }), 'confirm', 'decline', True),
    ]
    for dialog, accept_name, reject_name, reject_is_default in cases:
        try:
            box = dialog.findChild(QDialogButtonBox)
            assert isinstance(box, QDialogButtonBox)
            accept = getattr(dialog, accept_name)
            reject = getattr(dialog, reject_name)
            assert box.buttonRole(accept) == QDialogButtonBox.ButtonRole.AcceptRole
            assert box.buttonRole(reject) == QDialogButtonBox.ButtonRole.RejectRole
            if reject_is_default is not None:
                assert reject.isDefault() is reject_is_default
            else:
                assert not reject.autoDefault()
        finally:
            dialog.close()


@pytest.mark.parametrize('key_name', ['Key_Return', 'Key_Enter'])
def test_selection_dialog_focused_stop_rejects_on_return(qt, key_name):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from spt_desktop.qt_interactions import SelectionDialog

    records = [
        {'record_id': 'synthetic-1',
         'meta': {'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal'}},
    ]
    dialog = SelectionDialog(None, records, '0000000000000000', '2025')
    sent = []
    try:
        dialog.finished.connect(lambda result: sent.append(
            dialog.selected_ids() if result == QDialog.DialogCode.Accepted else []))
        dialog.open()
        qt.processEvents()
        dialog.table.selectRow(0)
        assert dialog.confirm.isEnabled()
        dialog.stop.setFocus()
        qt.processEvents()
        assert dialog.stop.hasFocus()
        QTest.keyClick(dialog.stop, getattr(Qt.Key, key_name))
        assert sent == [[]]
        assert dialog.result() == QDialog.DialogCode.Rejected
    finally:
        dialog.close()


def test_selection_dialog_focused_confirm_accepts_once_on_return(qt):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from spt_desktop.qt_interactions import SelectionDialog

    records = [
        {'record_id': 'synthetic-1',
         'meta': {'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal'}},
    ]
    dialog = SelectionDialog(None, records, '0000000000000000', '2025')
    sent = []
    try:
        dialog.finished.connect(lambda result: sent.append(
            dialog.selected_ids() if result == QDialog.DialogCode.Accepted else []))
        dialog.open()
        qt.processEvents()
        dialog.table.selectRow(0)
        assert dialog.confirm.isEnabled()
        dialog.confirm.setFocus()
        qt.processEvents()
        assert dialog.confirm.hasFocus()
        QTest.keyClick(dialog.confirm, Qt.Key.Key_Return)
        assert sent == [['synthetic-1']]
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.close()
