"""Connect the Qt workspace to the existing owned desktop worker."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import threading

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from . import diagnostics
from .controller import JobController, read_workspace_results
from .desktop_preferences import load_preferences
from .qt_interactions import OverwriteDialog, SelectionDialog
from .qt_workspace import WorkspaceWindow
from .paths import downloads_folder, held_storage_folder, kkp_ews_scope, snapshot_storage_folder
from .ui_copy import copy_text, event_display_message, format_text
from .ui_state import ExportState, begin_export, mark_stopping, record_reply, reduce_export
from .workspace_evidence import hold_workspace_evidence
from .workspace_scope import WorkspaceSelection


class QtWorkspaceApp(WorkspaceWindow):
    def __init__(self, workspace, *, controller_factory=JobController):
        super().__init__({
            'cases': self.refresh_cases, 'spt': lambda: self._start_download('spt'),
            'mpn': lambda: self._start_download('mpn'), 'faktur': lambda: self._start_download('faktur'),
            'stop': self.stop, 'open': lambda: self._use_folder(copy=False),
            'copy_path': lambda: self._use_folder(copy=True), 'logs': self._open_logs,
        }, self._change_scope)
        self.workspace = Path(workspace)
        self.preferences = load_preferences(self.workspace)
        self.selection = WorkspaceSelection()
        self.controller = controller_factory(self.workspace, self.on_event)
        self.controller.keep_jobs = self.preferences['keep_jobs']
        self.state = ExportState()
        self.interaction = None
        self._seen_requests = set()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='workspace-results')
        self._results_future = None
        self._cancel_results = threading.Event()
        self._evidence = None
        self._close_prompt = None
        self._closing = False
        self._poll_failed = False
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    def _render_job(self, message):
        self.status.setText(message)
        self.set_job_state(active=self.controller.active, scoped=self.selection.scope is not None,
                           stopping=self._closing or self._poll_failed
                           or self.state.view_state in ('stopping', 'cancellation_pending'))
        self.progress.setRange(0, 0 if self.state.percent is None else 100)
        if self.state.percent is not None:
            self.progress.setValue(self.state.percent)

    def _begin_job(self, job_id, message_key, npwp='', year=''):
        self._poll_failed = False
        self._seen_requests.clear()
        self.state = begin_export(job_id, npwp, year)
        self._render_job(copy_text(message_key))
        self.stop_button.setFocus()

    def refresh_cases(self):
        if self.controller.active or self._closing:
            return
        try:
            job_id = self.controller.start_my_cases(
                self.preferences['browser'], self.preferences['headless'], account=self.preferences['identifier'])
        except (OSError, RuntimeError, ValueError):
            self._finish_cases(None, 'error')
            return
        self._invalidate_evidence()
        self._begin_job(job_id, 'my_cases.loading')

    def _finish_cases(self, result, status):
        if result is None:
            self.selection = self.selection.account_changed()
            text = copy_text(f'my_cases.{status}')
        else:
            try:
                self.selection = self.selection.with_cases(result)
            except ValueError:
                self._finish_cases(None, 'error')
                return
            count = len(self.selection.cases)
            status = 'partial' if self.selection.partial else 'complete' if count else 'empty'
            text = copy_text(f'my_cases.{status}', count=count) if status != 'empty' else copy_text('my_cases.empty')
        scope = self.selection.scope
        self.set_cases(((case.case_number, f'{case.name} · {case.npwp} · {case.case_number}', case.suggested_years)
                        for case in self.selection.cases), partial=self.selection.partial,
                       selected_case=scope.case_number if scope else None, year=scope.year if scope else '')
        self._refresh_results()
        self._render_job(text)

    def _change_scope(self, case_number, year):
        if self.controller.active or self._closing:
            return
        self.selection = (self.selection.select(case_number, year) if year
                          else replace(self.selection, scope=None))
        self._refresh_results()
        self._render_job(self.status.text())

    def _start_download(self, tool):
        scope = self.selection.scope
        if scope is None or self.controller.active or self._closing:
            return
        browser, headless = self.preferences['browser'], self.preferences['headless']
        try:
            if tool == 'faktur':
                job_id = self.controller.start_faktur(scope.npwp, scope.year, browser, headless, case_bound=True)
                key = 'tools.faktur.preparing'
            else:
                options = {'detail_source': self.preferences['detail_source'], 'account': self.preferences['identifier']}
                if tool == 'mpn':
                    options.update(mpn_only=True, mpn_scoped_only=True)
                job_id = self.controller.start(scope.npwp, scope.year, browser, headless, case_bound=True, **options)
                key = 'tools.mpn.preparing' if tool == 'mpn' else 'main.status.menyiapkan.aplikasi.untuk.mengunduh.spt'
        except (OSError, RuntimeError, ValueError):
            self.status.setText(copy_text('main.dialog.title.tidak.dapat.mulai'))
            return
        self._begin_job(job_id, key, scope.npwp, scope.year)

    def stop(self):
        if not self.controller.active or not self.stop_button.isEnabled():
            return
        self._dismiss_interaction()
        self.controller.stop()
        self.state = mark_stopping(self.state)
        key = ('my_cases.stopping' if self.controller.operation == 'my_cases'
               else 'main.status.menghentikan.unduhan.data.sementara.tetap')
        self._render_job(copy_text(key))

    def on_event(self, event):
        if event.get('job_id') != self.controller.job_id or not self.controller.job_id:
            return
        kind, operation = event['type'], self.controller.operation
        if operation == 'my_cases':
            if kind == 'login_required' and self.state.view_state != 'stopping':
                self._render_job(copy_text('my_cases.login'))
            elif kind == 'terminal' and not self.controller.active:
                self._finish_cases(self.controller.take_my_cases_result(),
                                   'cancelled' if event['status'] == 'CANCELLED' else 'error')
            return
        request = (kind.removesuffix('_required'), event.get('request_id'))
        if request in self._seen_requests:
            return
        state = reduce_export(self.state, event, controller_active=self.controller.active, operation=operation)
        if state is self.state:
            return
        self.state = state
        message = event_display_message(event, operation)[:450]
        if kind == 'terminal':
            self._dismiss_interaction()
            self._refresh_results()
            message = format_text('main.status.value1.value2', value1=state.terminal_status, value2=message)
        self._render_job(message)
        if state.consent:
            self._show_interaction(event, *state.consent)

    def _show_interaction(self, event, kind, request_id):
        if self._closing or self._poll_failed or self.interaction is not None:
            return
        self._seen_requests.add((kind, request_id))
        try:
            payload = self.controller.read_request(event)
            if kind == 'selection' and self.controller.operation == 'export':
                dialog = SelectionDialog(self, payload['records'], self.state.npwp, self.state.year)
            elif kind == 'overwrite' and self.controller.operation in ('export', 'faktur'):
                dialog = OverwriteDialog(self, payload['folder'], payload['files'])
            else:
                raise ValueError('Unsupported consent request')
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            self.stop()
            return
        self.interaction = dialog
        if self.isMinimized():
            self.showNormal()
        dialog.finished.connect(lambda result: self._finish_interaction(
            dialog, event['job_id'], kind, request_id, result == QDialog.DialogCode.Accepted))
        dialog.open()

    def _finish_interaction(self, dialog, job_id, kind, request_id, accepted):
        if dialog is not self.interaction:
            return
        chosen = dialog.selected_ids() if kind == 'selection' and accepted else []
        self._dismiss_interaction()
        if (not self.controller.active or self.controller.job_id != job_id or self._closing
                or self.state.consent != (kind, request_id)):
            return
        if kind == 'selection' and not chosen:
            self.stop()
            return
        payload = {'selected_ids': chosen} if kind == 'selection' else {'overwrite': accepted}
        try:
            if not self.controller.respond(kind, request_id, payload):
                return
        except (OSError, RuntimeError, ValueError):
            self.stop()
            return
        self.state = record_reply(self.state, job_id=job_id, kind=kind, request_id=request_id,
                                  selected_count=len(chosen) or None, overwrite=payload.get('overwrite'),
                                  operation=self.controller.operation)
        message = (format_text('main.status.spt.diproses.0.total.terverifikasi', total=len(chosen))
                   if chosen else copy_text('overwrite.confirm' if accepted else 'overwrite.decline'))
        self._render_job(message)

    def _dismiss_interaction(self):
        dialog, self.interaction = self.interaction, None
        if dialog is not None:
            dialog.hide()
            dialog.deleteLater()

    def _invalidate_evidence(self):
        self._cancel_results.set()
        if self._results_future is not None:
            self._results_future[1].cancel()
        self._results_future = None
        self._evidence = None
        self.invalidate_results()

    def _refresh_results(self):
        self._invalidate_evidence()
        scope = self.selection.scope
        if scope is not None and not self._closing:
            self._cancel_results = threading.Event()
            future = self._executor.submit(
                read_workspace_results, self.workspace, scope.npwp, scope.year, self._cancel_results.is_set)
            self._results_future = self.results_generation, future

    def _poll_results(self):
        if self._results_future is None or not self._results_future[1].done():
            return
        generation, future = self._results_future
        self._results_future = None
        if generation != self.results_generation:
            return
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError) as error:
            diagnostics.record('gui.poll_failed', operation='offline', level='WARNING', error=error)
            return
        if result is not None:
            evidence, storage = result
            if evidence['folder'] and evidence['proof']:
                self._evidence = evidence['folder'], evidence['proof'], storage
            self.set_results(evidence['folder'], evidence, generation=generation)

    def _use_folder(self, *, copy):
        scope = self.selection.scope
        if self.controller.active or self._closing or self._evidence is None or scope is None:
            return
        path, proof, snapshot = self._evidence
        try:
            if snapshot_storage_folder(self.workspace, downloads_folder) != snapshot:
                raise ValueError('Workspace storage selection changed')
            with held_storage_folder(self.workspace, snapshot, downloads_folder) as storage:
                folder = kkp_ews_scope(storage, Path(path))
                if not folder.parent.name.startswith(scope.npwp + ' - ') or folder.name != scope.year:
                    raise ValueError('Workspace output differs from selected scope')
                with hold_workspace_evidence(folder, expected=proof):
                    if copy:
                        QApplication.clipboard().setText(str(folder))
                    else:
                        os.startfile(str(folder))  # nosec B606 - Opens the verified workspace directory.
        except (OSError, ValueError):
            self._refresh_results()
            self.status.setText(copy_text('workspace.outputs_unverified'))

    def _open_logs(self):
        try:
            folder = diagnostics.log_folder(self.workspace)
            os.startfile(str(folder))  # nosec B606 - Opens the application's verified log directory.
        except (OSError, ValueError):
            self.status.setText(copy_text('main.dialog.body.folder.log.belum.tersedia.atau'))

    def _poll(self):
        try:
            self.controller.poll()
            self._poll_results()
        except Exception as error:
            diagnostics.record('gui.poll_failed', error=error, level='ERROR')
            if not self._poll_failed:
                self._poll_failed = True
                self._dismiss_interaction()
                self.state = mark_stopping(self.state)
                self.controller.close()
            self._render_job(copy_text('main.status.proses.belum.bisa.dipantau.menunggu'))
        if self._closing and not self.controller.active:
            self.close()

    def closeEvent(self, event):
        if not self.controller.active:
            self._closing = True
            self._dismiss_interaction()
            self._timer.stop()
            self._invalidate_evidence()
            self._executor.shutdown(wait=False, cancel_futures=True)
            self.controller.close()
            event.accept()
            return
        event.ignore()
        if self._closing or self._close_prompt is not None:
            return
        prompt = QMessageBox(QMessageBox.Icon.Question, copy_text('main.dialog.title.hentikan.pekerjaan'),
                             copy_text('main.dialog.body.hentikan.worker.milik.aplikasi.dan'),
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                             self.interaction or self)
        prompt.setDefaultButton(QMessageBox.StandardButton.No)
        prompt.setEscapeButton(QMessageBox.StandardButton.No)
        prompt.setTextFormat(Qt.TextFormat.PlainText)
        self._close_prompt = prompt
        prompt.finished.connect(self._confirm_close)
        prompt.open()

    def _confirm_close(self, result):
        prompt, self._close_prompt = self._close_prompt, None
        prompt.deleteLater()
        if result == QMessageBox.StandardButton.Yes:
            self.stop()
            self._closing = True
            self._invalidate_evidence()
            if not self.controller.active:
                self.close()
