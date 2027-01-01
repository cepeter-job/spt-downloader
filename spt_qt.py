"""Windows launcher for the Qt Layout B desktop."""

import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from spt_desktop import diagnostics
from spt_desktop.build_info import has_upstream_update_channel
from spt_desktop.desktop_preferences import load_preferences
from spt_desktop.paths import workspace_root
from spt_desktop.qt_app import QtWorkspaceApp
from spt_desktop.runtime import WORKER_FILES
from spt_desktop.runtime_ownership import (
    CacheDirectoryOwnerError, CacheSharingError, normalize_cache_ownership, normalize_process_owner,
)
from spt_desktop.ui_copy import copy_text
from spt_desktop.ui_style import apply_theme
from spt_desktop.windows import InstanceLock


def _startup_error(key):
    QMessageBox.critical(None, copy_text('bootstrap.dialog.title.spt.downloader'), copy_text(key))
    return 1


def _run_gui(application, workspace):
    try:
        repaired = normalize_cache_ownership(workspace, WORKER_FILES)
    except OSError as error:
        diagnostics.record('runtime.cache_ownership', level='ERROR', status='ERROR', error=error)
        if isinstance(error, CacheDirectoryOwnerError):
            return _startup_error('bootstrap.dialog.body.runtime.ownership.directory')
        if isinstance(error, CacheSharingError):
            return _startup_error('bootstrap.dialog.body.runtime.ownership.sharing')
        return _startup_error('bootstrap.dialog.body.runtime.ownership')
    diagnostics.record('runtime.cache_ownership', ownership_repaired_count=repaired)
    automatic_updates = not getattr(sys, 'frozen', False) or has_upstream_update_channel()
    preferences = load_preferences(workspace)
    apply_theme(application, preferences['theme'])
    window = QtWorkspaceApp(workspace, automatic_updates=automatic_updates, startup_pruning=True,
                            preferences=preferences)
    window.show_fitted()
    try:
        return application.exec()
    finally:
        window.close()
        if window.controller.active:
            window.controller.close()


def _run_gui_self_test(report):
    try:
        from spt_desktop.qt_self_test import self_test
        return self_test(report)
    except Exception:
        if sys.stderr is not None:
            print('Qt GUI self-test failed.', file=sys.stderr)
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--self-test', action='store_true')
    modes.add_argument('--runtime-self-test', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args(argv)
    if args.runtime_self_test or args.self_test:
        if args.report is None:
            parser.error('self-tests require --report')
        if args.runtime_self_test:
            from scripts.ci_runtime import packaged_self_test
            return packaged_self_test(args.report)
        return _run_gui_self_test(args.report)
    if args.report is not None:
        parser.error('--report requires a self-test mode')
    application = QApplication([])
    try:
        normalize_process_owner()
    except OSError:
        return _startup_error('bootstrap.dialog.body.runtime.ownership')
    with diagnostics.session(diagnostics.default_root(), 'gui'):
        try:
            workspace = workspace_root()
            with InstanceLock(workspace):
                return _run_gui(application, workspace)
        except RuntimeError as error:
            diagnostics.record('gui.failed', error=error, level='ERROR', phase='startup')
            return _startup_error('bootstrap.dialog.body.aplikasi.sudah.berjalan.gunakan.jendela')
        except Exception as error:
            diagnostics.record('gui.failed', error=error, level='ERROR', phase='startup')
            return _startup_error('bootstrap.dialog.body.aplikasi.tidak.dapat.dibuka.periksa')


if __name__ == '__main__':
    raise SystemExit(main())
