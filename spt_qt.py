"""Opt-in Windows source launcher for the Qt desktop migration."""

from PySide6.QtWidgets import QApplication, QMessageBox

from spt_desktop import diagnostics
from spt_desktop.paths import workspace_root
from spt_desktop.qt_app import QtWorkspaceApp
from spt_desktop.runtime import WORKER_FILES
from spt_desktop.runtime_ownership import (
    CacheDirectoryOwnerError, CacheSharingError, normalize_cache_ownership, normalize_process_owner,
)
from spt_desktop.ui_copy import copy_text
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
    window = QtWorkspaceApp(workspace)
    window.show()
    try:
        return application.exec()
    finally:
        window.close()
        if window.controller.active:
            window.controller.close()


def main():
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
