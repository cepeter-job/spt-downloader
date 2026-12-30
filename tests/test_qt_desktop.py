import os

import pytest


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


@pytest.fixture
def qt():
    if os.environ.get('SPT_QT_TEST_REQUIRED') != '1':
        pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
