"""Offline evidence from the actual Qt workspace used by the launcher."""

import json
import os
import platform
import struct
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

import PySide6
import shiboken6
from PySide6.QtCore import QFile, qVersion
from PySide6.QtWidgets import QApplication

from . import diagnostics
from .build_info import has_upstream_update_channel, read_build_info
from .qt_app import QtWorkspaceApp
from .qt_interactions import SelectionDialog
from .runtime import WORKER_FILES, python_version, resource_root
from .ui_style import apply_theme, resolve_theme


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


def _check_material_themes(application):
    apply_theme(application, 'dark')
    require('#83b9ff' in application.styleSheet(), 'Dark Material theme loaded')
    require(application.styleSheet().endswith(resolve_theme('dark')[1]), 'Bundled dark QSS applied')
    require(QFile.exists('sptmaterialdark:/primary/downarrow.svg'), 'Dark Material icons loaded')
    apply_theme(application)
    require('#0b66b4' in application.styleSheet(), 'Light Material theme loaded')
    require(QFile.exists('sptmateriallight:/primary/downarrow.svg'), 'Light Material icons loaded')


def _check_layout(application, window):
    window.resize(960, 640)
    window.show()
    application.processEvents()
    require('QPushButton' in application.styleSheet(), 'Material theme stylesheet applied')
    wide_style = window.centralWidget().styleSheet()
    require(wide_style.strip(), 'Wide workspace stylesheet loaded')
    cards = window.columns.itemAt(0).widget()
    wide = (window.isVisible() and window.folder_panel.x() > cards.x()
            and set(window.download_cards) == {'spt', 'mpn', 'consolidation', 'faktur', 'kkp_ews'}
            and set(window.placeholder_cards) == {'mapping'}
            and [arrow.text() for arrow in window.flow_arrows.values()] == ['→', '↓', '←', '↓', '→']
            and not window.tool_buttons['consolidation'].isEnabled()
            and not window.stop_button.isVisible())
    window.resize(690, 580)
    window.set_job_state(active=True, scoped=False, stopping=False)
    application.processEvents()
    compact_style = window.centralWidget().styleSheet()
    require(compact_style.startswith(wide_style) and compact_style[len(wide_style):].strip(),
            'Compact workspace stylesheet extends wide styles')
    position = window.stop_button.mapTo(window, window.stop_button.rect().topLeft())
    return {
        'layout_b_wide': wide,
        'layout_b_compact': window.folder_panel.y() > cards.y(),
        'material_theme': True,
        'stop_visible': (window.stop_button.isVisible() and window.stop_button.isEnabled()
                         and window.rect().contains(window.stop_button.rect().translated(position))),
    }


def _check_selection(window):
    records = [
        {'record_id': identifier, 'meta': {'Jenis Pajak': tax, 'Masa Pajak': period, 'Model SPT': 'Normal'}}
        for identifier, tax, period in (
            ('badan', 'PPh Badan', 'Januari - Desember 2025'),
            ('ppn-feb', 'PPN', 'Februari 2025'),
            ('ppn-jan', 'PPN', 'Januari 2025'),
        )
    ]
    dialog = SelectionDialog(window, records, '0000000000000001', '2025')
    try:
        def ids():
            return [row[3] for row in dialog.model.rows]

        ascending = ['badan', 'ppn-jan', 'ppn-feb']
        require(ids() == ascending and not dialog.confirm.isEnabled(), 'Initial selection order')
        dialog.table.selectRow(2)
        header = dialog.table.horizontalHeader()
        header.sectionClicked.emit(0)
        require(ids() == ascending, 'Ascending selection order')
        header.sectionClicked.emit(0)
        require(ids() == ['ppn-jan', 'ppn-feb', 'badan'], 'Descending selection order')
        dialog.confirm.click()
        require(dialog.result() == dialog.DialogCode.Accepted
                and dialog.selected_ids() == ['ppn-feb'], 'Selection preserved and confirmed')
    finally:
        dialog.close()


def _check_audit_editor(window):
    window.selection = window.selection.with_cases({'partial': False, 'rows': [
        ['0000000000000000', 'Synthetic WP', '2025', 'SYN-A', 'Create Audit Program'],
    ]}).select('SYN-A', '2025')
    scope = window.selection.scope
    window.set_cases(
        [(scope.case_number, scope.case.name, (scope.year,))],
        selected_case=scope.case_number,
        year=scope.year,
        context={scope.case_number: scope.case},
    )
    window.set_job_state(active=False, scoped=True, stopping=False)
    audit_button = window.editor_buttons['audit_program']
    require(audit_button.isEnabled(), 'Audit Program button is enabled for its exact workflow step')
    require(audit_button.property('auditState') == 'eligible',
            'Audit Program button uses the eligible green state')
    audit_button.click()
    dialog = window._tool_dialog
    require(dialog is not None and dialog.isVisible(), 'Audit Program opens with the bundled catalog')
    require(dialog.scope_summary.text() == 'Synthetic WP · 2025', 'Audit Program shows the selected case and year')
    require(not window.controller.active, 'Opening Audit Program does not start a worker')
    dialog.reject()


def self_test(report):
    application = QApplication.instance() or QApplication([])
    with TemporaryDirectory(prefix='spt-qt-selftest-') as workspace:
        # A malformed same-name theme file in the launch directory must not
        # replace the bundled theme.
        for theme in ('light_blue.xml', 'dark_blue.xml'):
            (Path(workspace) / theme).write_text(
                '<resources><color name="primaryColor">broken', encoding='utf-8')
        previous_directory = os.getcwd()
        os.chdir(workspace)
        try:
            _check_material_themes(application)
            window = QtWorkspaceApp(Path(workspace), automatic_updates=False)
            try:
                checks = _check_layout(application, window)
                for name, passed in checks.items():
                    require(passed, name)
                _check_selection(window)
                _check_audit_editor(window)
            finally:
                window.close()
        finally:
            os.chdir(previous_directory)
        diagnostic_report = diagnostics.self_test(Path(workspace) / 'diagnostic-test')
    frozen = bool(getattr(sys, 'frozen', False))
    root = resource_root()
    identity = read_build_info(root)
    uv_bundled = (root / 'tools' / 'uv.exe').is_file()
    resources = [name for name in WORKER_FILES if (root / name).is_file()]
    require(resources == list(WORKER_FILES), 'Worker resources')
    require(not frozen or (uv_bundled and identity is not None), 'Frozen uv and build identity')
    data = {
        'ok': True,
        'frontend': 'qt-widgets',
        'frozen': frozen,
        'python': platform.python_version(),
        'python_implementation': platform.python_implementation(),
        'free_threaded': bool(sysconfig.get_config_var('Py_GIL_DISABLED')),
        'bits': struct.calcsize('P') * 8,
        'qt': qVersion(),
        'pyside6': PySide6.__version__,
        'shiboken6': shiboken6.__version__,
        'platform': application.platformName(),
        'build_info': identity,
        'upstream_update_channel': frozen and has_upstream_update_channel(),
        'uv_bundled': uv_bundled,
        'worker_resources': resources,
        'worker_python': python_version(),
        'diagnostics': diagnostic_report,
        'selection_sorting': True,
        'credentials_accessed': False,
        'live_scrape': False,
        'checks': checks,
    }
    report.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return 0
