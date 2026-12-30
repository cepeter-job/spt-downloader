import os

import pytest


def test_inventory_filter_clears_consent_and_keeps_source_order(qt):
    from PySide6.QtCore import QItemSelectionModel

    from spt_desktop.qt_interactions import SelectionDialog

    records = [
        {'record_id': '2', 'meta': {'Jenis Pajak': 'PPN', 'Masa Pajak': '02'}},
        {'record_id': '1', 'meta': {'Jenis Pajak': 'PPh Badan', 'Masa Pajak': '2025'}},
    ]
    dialog = SelectionDialog(None, records, '0000000000000000', '2025')
    try:
        selection = dialog.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        selection.select(dialog.table.model().index(0, 0), flags)
        selection.select(dialog.table.model().index(1, 0), flags)
        assert dialog.selected_ids() == ['2', '1']
        assert dialog.confirm.isEnabled()
        dialog.search.setText('02')
        assert dialog.table.model().rowCount() == 1
        assert dialog.selected_ids() == []
        assert not dialog.confirm.isEnabled()
    finally:
        dialog.close()


def test_overwrite_escape_keeps_files_and_timer_running(qt):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from spt_desktop.qt_interactions import OverwriteDialog

    dialog = OverwriteDialog(None, r'C:\Synthetic', [r'C:\Synthetic\SPT_PPN.xlsx'])
    try:
        ticks = []
        dialog.open()
        QTimer.singleShot(0, lambda: ticks.append(dialog.isVisible()))
        qt.processEvents()
        assert ticks == [True]
        assert dialog.decline.isDefault()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        assert dialog.result() == QDialog.DialogCode.Rejected
        assert not dialog.isVisible()
    finally:
        dialog.close()


def test_case_and_year_gate_downloads(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow

    selected = []
    window = WorkspaceWindow({'cases': lambda: None, 'spt': lambda: None},
                             lambda *scope: selected.append(scope))
    try:
        download = window.tool_buttons['spt']
        window.set_cases([('SYN-A', 'Synthetic case', ('2025',))], partial=True)
        assert not download.isEnabled()
        window.case_picker.setCurrentIndex(0)
        assert selected == [('SYN-A', '')]
        assert not download.isEnabled()
        window.year_picker.setCurrentIndex(0)
        assert selected[-1] == ('SYN-A', '2025')
        window.set_job_state(active=False, scoped=True, stopping=False)
        assert download.isEnabled()
        window.set_job_state(active=True, scoped=True, stopping=False)
        assert not download.isEnabled()
        assert not window.case_picker.isEnabled()
        assert window.stop_button.isEnabled() is False  # No Stop action supplied.
        window.set_cases([], partial=False)
        window.set_job_state(active=False, scoped=False, stopping=False)
        assert not download.isEnabled()
    finally:
        window.close()


def test_workspace_scope_summary_and_change_controls(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow

    window = WorkspaceWindow({'cases': lambda: None, 'spt': lambda: None}, lambda *_: None)
    try:
        window.show()
        qt.processEvents()
        assert window.case_picker.isVisible()
        window.set_cases([('SYN-A', 'PT Contoh Fiktif', ('2025',))],
                         partial=False, selected_case='SYN-A', year='2025')
        qt.processEvents()
        assert window.scope_summary.text() == 'PT Contoh Fiktif · 2025'
        assert not window.case_picker.isVisible()
        window.change_scope.click()
        assert window.case_picker.isVisible()
        assert window.year_picker.isVisible()
        window.set_job_state(active=True, scoped=True, stopping=False)
        assert not window.change_scope.isEnabled()
        assert not window.case_picker.isEnabled()
    finally:
        window.close()


def test_workspace_invalidates_folder_actions_on_scope_change(qt, tmp_path):
    from spt_desktop.qt_workspace import WorkspaceWindow

    window = WorkspaceWindow({'open': lambda: None, 'spt': lambda: None}, lambda *_: None)
    try:
        window.set_cases([('SYN-A', 'PT Contoh Fiktif', ('2025', '2024'))],
                         partial=False, selected_case='SYN-A', year='2025')
        generation = window.results_generation
        window.set_results(tmp_path, {'spt': 'complete'}, generation=generation)
        assert window.open_button.isEnabled()
        assert window.copy_path.isEnabled()
        window.copy_path.click()
        assert qt.clipboard().text() == str(tmp_path)
        window.change_scope.click()
        window.year_picker.setCurrentText('2024')
        window.set_results(tmp_path, {'spt': 'complete'}, generation=generation)
        assert not window.open_button.isEnabled()
        assert not window.copy_path.isEnabled()
        assert window.output_path.text() == 'Folder hasil belum terverifikasi'
    finally:
        qt.clipboard().clear()
        window.close()


@pytest.fixture
def qt():
    if os.environ.get('SPT_QT_TEST_REQUIRED') != '1':
        pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
