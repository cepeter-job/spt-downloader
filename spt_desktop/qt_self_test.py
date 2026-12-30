"""Offline evidence from the actual Qt workspace used by the launcher."""

import json
import platform
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import PySide6
import shiboken6
from PySide6.QtCore import qVersion
from PySide6.QtWidgets import QApplication

from .build_info import read_build_info
from .qt_app import QtWorkspaceApp
from .runtime import WORKER_FILES, resource_root


def _check_layout(application, window):
    window.resize(960, 640)
    window.show()
    application.processEvents()
    cards = window.columns.itemAt(0).widget()
    wide = (window.isVisible() and window.folder_panel.x() > cards.x()
            and set(window.download_cards) == {'spt', 'mpn', 'faktur', 'kkp_ews'}
            and not window.stop_button.isVisible())
    window.resize(690, 580)
    window.set_job_state(active=True, scoped=False, stopping=False)
    application.processEvents()
    position = window.stop_button.mapTo(window, window.stop_button.rect().topLeft())
    return {
        'layout_b_wide': wide,
        'layout_b_compact': window.folder_panel.y() > cards.y(),
        'stop_visible': (window.stop_button.isVisible() and window.stop_button.isEnabled()
                         and window.rect().contains(window.stop_button.rect().translated(position))),
    }


def self_test(report):
    application = QApplication.instance() or QApplication([])
    with TemporaryDirectory(prefix='spt-qt-selftest-') as workspace:
        window = QtWorkspaceApp(Path(workspace), automatic_updates=False)
        try:
            checks = _check_layout(application, window)
        finally:
            window.close()
    frozen = bool(getattr(sys, 'frozen', False))
    root = resource_root()
    identity = read_build_info(root)
    uv_bundled = (root / 'tools' / 'uv.exe').is_file()
    resources = [name for name in WORKER_FILES if (root / name).is_file()]
    data = {
        'ok': all(checks.values()) and resources == list(WORKER_FILES)
        and (not frozen or (uv_bundled and identity is not None)),
        'frontend': 'qt-widgets',
        'frozen': frozen,
        'python': platform.python_version(),
        'bits': struct.calcsize('P') * 8,
        'qt': qVersion(),
        'pyside6': PySide6.__version__,
        'shiboken6': shiboken6.__version__,
        'platform': application.platformName(),
        'build_info': identity,
        'uv_bundled': uv_bundled,
        'worker_resources': resources,
        'credentials_accessed': False,
        'live_scrape': False,
        'checks': checks,
    }
    report.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return 0 if data['ok'] else 1
