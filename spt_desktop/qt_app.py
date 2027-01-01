"""Connect the Qt workspace to the existing owned desktop worker."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
import os
from pathlib import Path
import threading

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QMessageBox, QVBoxLayout

from . import diagnostics
from .audit_program_catalog import load_catalog as load_audit_program_catalog
from .controller import JobController, read_workspace_results
from .desktop_preferences import DETAIL_SOURCE_LABELS, load_preferences
from .event_display import event_display_message
from .interaction import AUDIT_PROGRAM_CASE_STEP
from .job_maintenance import resumable_jobs
from .job_pruning import prune_published_jobs
from .kkp_catalog import load_catalog as load_kkp_catalog
from .paths import downloads_folder, held_storage_folder, kkp_ews_scope, snapshot_storage_folder
from .qt_audit_program import AuditProgramDialog
from .qt_interactions import OverwriteDialog, RowPickerDialog, SelectionDialog, UploadDialog
from .qt_kkp import KkpDialog
from .qt_merge_sedotan import MergeSedotanDialog
from .qt_settings import SettingsDialog
from .qt_update_notice import QtUpdateNotice
from .qt_workspace import WorkspaceWindow, action_button, plain_label
from .qt_workspace_storage import TaskProgress, clear_case_cache, load_case_cache, save_case_cache, scan_case_folders
from .ui_copy import copy_text, format_text
from .ui_state import ExportState, begin_export, mark_stopping, record_reply, reduce_export
from .workspace_evidence import hold_workspace_evidence
from .workspace_scope import WorkspaceSelection


class _WorkspaceScope:
    def __init__(self, workspace, *, controller_factory=JobController, automatic_updates=True,
                 startup_pruning=False, preferences=None):
        super().__init__({
            'cases': self.refresh_cases, 'spt': lambda: self._start_download('spt'),
            'mpn': lambda: self._start_download('mpn'), 'faktur': lambda: self._start_download('faktur'),
            'kkp_ews': lambda: self._prepare_ews(upload=False),
            'upload': lambda: self._prepare_ews(upload=True), 'resume': self._show_resume,
            'settings': self._show_settings,
            'kkp': self._show_kkp, 'audit_program': self._show_audit_program,
            'consolidation': self._show_consolidation,
            'stop': self.stop, 'open': lambda: self._use_folder(copy=False),
            'copy_path': lambda: self._use_folder(copy=True), 'logs': self._open_logs,
        }, self._change_scope)
        self.workspace = Path(workspace)
        self.preferences = load_preferences(self.workspace) if preferences is None else preferences
        self.set_workspace_theme(self.preferences['theme'])
        self.selection = WorkspaceSelection()
        self.controller = controller_factory(self.workspace, self.on_event)
        self.controller.keep_jobs = self.preferences['keep_jobs']
        self.state = ExportState()
        self.interaction = None
        self._seen_requests = set()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='workspace-results')
        self._results_future = None
        self._cancel_results = threading.Event()
        self._folder_scan = None
        self._case_refresh_account = ''
        self._task_progress = None
        self._pending_task_monitors = set()
        self._evidence = None
        self._consolidation_proof = None
        self._tool_dialog = None
        self._generator_case = None
        self._resume_scan = None
        self._resume_status_scan = None
        self._resume_origin = None
        self._resuming = False
        self._close_prompt = None
        self._closing = False
        self._poll_failed = False
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._updates = QtUpdateNotice(self, enabled=automatic_updates)
        cached = load_case_cache(self.workspace, self.preferences['identifier'])
        if cached is not None:
            self._finish_cases(cached, 'cached')
        if startup_pruning and controller_factory is JobController:
            QTimer.singleShot(0, self._startup_prune)
        self._refresh_resume_availability()

    def _startup_prune(self):
        keep = self.preferences['keep_jobs']
        if self._closing or not keep:
            return
        workspace = self.workspace
        excluded = self.controller.job_id if self.controller.active else None

        def prune():
            try:
                prune_published_jobs(workspace, downloads_folder(), keep, exclude=excluded)
            except (OSError, ValueError, TypeError, RuntimeError):
                return

        threading.Thread(target=prune, name='spt-startup-prune', daemon=False).start()

    def _render_job(self, message):
        self.status.setText(message)
        self.resume_scope.setText(format_text('resume.scope', npwp=self.state.npwp, year=self.state.year)
                                  if self._resuming else '')
        self.resume_scope.setVisible(self._resuming)
        self.set_job_state(active=self.controller.active, scoped=self.selection.scope is not None,
                           stopping=self._closing or self._poll_failed
                           or self.state.view_state in ('stopping', 'cancellation_pending'))
        self.progress.setRange(0, 0 if self.state.percent is None else 100)
        if self.state.percent is not None:
            self.progress.setValue(self.state.percent)

    def _begin_job(self, job_id, message_key, npwp='', year='', *, resume_origin=None, download=None):
        self._cancel_resume_scan()
        self._resume_origin = resume_origin
        self._poll_failed = False
        self._seen_requests.clear()
        self.state = begin_export(job_id, npwp, year)
        was_resuming, self._resuming = self._resuming, download == 'spt_resume'
        if self._resuming:
            self._invalidate_evidence()
        elif was_resuming:
            self._refresh_results()
        inventory_job = resume_origin[0] if resume_origin is not None else job_id
        self._task_progress = (TaskProgress(self.workspace, job_id, download, scope=(npwp, year),
                                            inventory_job=inventory_job)
                               if download else None)
        self._render_job(copy_text(message_key))
        self.stop_button.setFocus()

    def refresh_cases(self):
        if self.controller.active or self._tool_dialog is not None or self._closing:
            return
        account = self.preferences['identifier']
        try:
            job_id = self.controller.start_my_cases(
                self.preferences['browser'], self.preferences['headless'], account=account)
        except (OSError, RuntimeError, ValueError):
            self._finish_cases(None, 'error')
            return
        self._case_refresh_account = account
        self._invalidate_evidence()
        self._begin_job(job_id, 'my_cases.loading')

    def _finish_cases(self, result, status, *, message=''):
        if result is None:
            text = message or copy_text(f'my_cases.{status}')
        else:
            try:
                self.selection = self.selection.with_cases(result)
            except ValueError:
                self._finish_cases(None, 'error')
                return
            count = len(self.selection.cases)
            if self.selection.partial:
                key = 'my_cases.qt_cached_partial' if status == 'cached' else 'my_cases.qt_partial'
                text = copy_text(key, count=count)
            elif status == 'cached':
                text = copy_text('my_cases.cached' if self.selection.cases else 'my_cases.cached_empty')
            elif count:
                text = copy_text('my_cases.complete', count=count)
            else:
                text = copy_text('my_cases.empty')
        scope = self.selection.scope
        self.set_cases(((case.case_number, f'{case.name} · {case.npwp} · {case.case_number}', case.suggested_years)
                         for case in self.selection.cases),
                       selected_case=scope.case_number if scope else None, year=scope.year if scope else '',
                       context={case.case_number: case for case in self.selection.cases})
        self._refresh_case_folders()
        self._refresh_results()
        self._render_job(text)

    def _refresh_case_folders(self):
        self._cancel_case_folders()
        self.set_case_folders(frozenset())
        if self.selection.cases and not self._closing:
            cancelled = threading.Event()
            npwps = frozenset(case.npwp for case in self.selection.cases)
            future = self._executor.submit(scan_case_folders, self.workspace, npwps,
                                           downloads_folder, cancelled.is_set)
            self._folder_scan = cancelled, future

    def _cancel_case_folders(self):
        scan, self._folder_scan = self._folder_scan, None
        if scan is not None:
            cancelled, future = scan
            cancelled.set()
            future.cancel()

    def _poll_case_folders(self):
        scan = self._folder_scan
        if scan is None or not scan[1].done():
            return
        self._folder_scan = None
        try:
            npwps = scan[1].result()
        except (OSError, ValueError) as error:
            diagnostics.record('gui.poll_failed', operation='offline', level='WARNING', error=error)
            return
        self.set_case_folders({case.case_number for case in self.selection.cases if case.npwp in npwps})

    def _change_scope(self, case_number, year):
        if self.controller.active or self._closing:
            return
        self.selection = self.selection.select(case_number, year)
        if self._resuming and not self._resume_matches_selection():
            self._resuming = False
            self.status.setText(copy_text('my_cases.idle'))
        self._refresh_results()
        self._render_job(self.status.text())

    def _clear_scope(self):
        clear_case_cache(self.workspace)
        self.selection = self.selection.account_changed()
        self._cancel_resume_scan()
        self._resume_origin = None
        self._resuming = False
        self.state = ExportState()
        self._finish_cases(None, 'idle')


class _WorkspaceDialogs:
    def _show_settings(self):
        if self.controller.active or self._tool_dialog is not None or self._closing:
            return
        self._cancel_resume_scan()
        dialog = SettingsDialog(self, self.workspace, self.preferences, self._apply_preferences,
                                self._clear_scope, self._open_logs,
                                controller=self.controller, executor=self._executor)
        self._tool_dialog = dialog

        def finished():
            self._tool_dialog = None
            if dialog.close_workspace:
                QTimer.singleShot(0, self.close)
            else:
                self.settings_button.setFocus()
                self._refresh_resume_availability()
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()

    def _show_consolidation(self):
        if (not self.tool_buttons['consolidation'].isEnabled() or self._tool_dialog is not None
                or self._closing or self._evidence is None or self._consolidation_proof is None):
            return
        folder, _, snapshot = self._evidence
        try:
            if snapshot_storage_folder(self.workspace, downloads_folder) != snapshot:
                raise ValueError('Workspace storage selection changed')
        except (OSError, ValueError):
            self._refresh_results()
            self.status.setText(copy_text('workspace.outputs_unverified'))
            return
        dialog = MergeSedotanDialog(self, Path(folder), self.controller, self._consolidation_proof)
        self._tool_dialog = dialog

        def finished():
            self._tool_dialog = None
            self.tool_buttons['consolidation'].setFocus()
            self._refresh_results()
            dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.open()


class _GeneratorDialogs:
    def _show_kkp(self):
        if self.controller.active or self._tool_dialog is not None or self._closing:
            return
        scope = self.selection.scope
        year = scope.year if scope is not None else date.today().year
        dialog = KkpDialog(
            self, year, load_kkp_catalog(self.workspace), lambda: self._start_generator_case(dialog, 'kkp'),
            self._start_kkp, self._reply_kkp, self.stop)
        self._tool_dialog = dialog

        def finished():
            self._tool_dialog = None
            dialog.deleteLater()
            self.editor_buttons['kkp'].setFocus()

        dialog.finished.connect(finished)
        dialog.open()

    def _show_audit_program(self):
        if self.controller.active or self._tool_dialog is not None or self._closing:
            return
        scope = self.selection.scope
        if scope is None or scope.case.workflow_step != AUDIT_PROGRAM_CASE_STEP:
            self.status.setText(copy_text('audit_program.error.workspace_scope'))
            return
        try:
            dialog = AuditProgramDialog(
                self, scope,
                lambda: load_audit_program_catalog(self.workspace),
                lambda: self._start_generator_case(dialog, 'audit_program'),
                self._start_audit_program, self.stop, workspace=self.workspace)
        except (KeyError, OSError, ValueError):
            self.status.setText(copy_text('audit_program.error.catalog'))
            return
        self._cancel_resume_scan()
        self._tool_dialog = dialog

        def finished():
            self._tool_dialog = None
            dialog.deleteLater()
            if dialog.close_workspace:
                QTimer.singleShot(0, self.close)
            else:
                self.editor_buttons['audit_program'].setFocus()

        dialog.finished.connect(finished)
        dialog.open()

    def _start_audit_program(self, url, message, **options):
        if (self.controller.active or self._closing or self.interaction is not None
                or not isinstance(self._tool_dialog, AuditProgramDialog)):
            return False
        try:
            job_id = self.controller.start_audit_program(
                url, self.preferences['browser'], self.preferences['headless'],
                account=self.preferences['identifier'], **options)
        except (OSError, RuntimeError, TypeError, ValueError):
            return False
        self._begin_job(job_id, message)
        return True

    def _audit_program_event(self, event):
        dialog = self._tool_dialog
        if not isinstance(dialog, AuditProgramDialog):
            if self.controller.active:
                self.stop()
            return
        kind = event['type']
        stopping = self._closing or self._poll_failed or self.state.view_state == 'stopping'
        if kind.endswith('_required') and kind != 'login_required':
            if not stopping and self.controller.active:
                self._present_audit_request(dialog, event)
            return
        if kind == 'terminal':
            if self.controller.active or self.state.terminal_status:
                return
            self.state = replace(self.state, terminal_status=event['status'], percent=event['percent'])
        elif stopping:
            return
        else:
            self.state = reduce_export(self.state, event, controller_active=self.controller.active,
                                       operation='audit_program')
        message = event_display_message(event, 'audit_program')[:500]
        dialog.update_job(event, message, closing=self._closing)
        self._render_job(dialog.status.text())

    def _present_audit_request(self, dialog, event):
        job_id = event['job_id']
        request = event['type'].removesuffix('_required'), event.get('request_id')
        if request in self._seen_requests:
            return
        self._seen_requests.add(request)

        def send(reply):
            if (self._tool_dialog is not dialog or self.controller.job_id != job_id
                    or self.state.view_state == 'stopping' or self._closing or self._poll_failed
                    or not self.controller.active):
                return False
            try:
                if self.controller.respond(*request, reply):
                    return True
            except (OSError, RuntimeError, ValueError):
                pass
            self.stop()
            return False

        try:
            dialog.present(request[0], self.controller.read_request(event), send)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            self.stop()


class _GeneratorJobs:
    def _start_generator_case(self, owner, selection):
        if self.controller.active or self.interaction is not None or self._closing:
            return
        try:
            job_id = self.controller.start_my_cases(
                self.preferences['browser'], self.preferences['headless'],
                account=self.preferences['identifier'], selection=selection)
        except (OSError, RuntimeError, ValueError):
            owner.status.setText(copy_text('wp_picker.error'))
            return
        self._generator_case = job_id, owner, selection
        self._begin_job(job_id, 'wp_picker.loading')
        owner.set_busy(True, copy_text('wp_picker.loading'))

    def _generator_case_event(self, event):
        job_id, owner, selection = self._generator_case
        if event['type'] == 'login_required' and self.state.view_state != 'stopping':
            owner.status.setText(copy_text('wp_picker.login'))
            return
        if event['type'] != 'terminal' or self.controller.active:
            return
        self._generator_case = None
        result = self.controller.take_my_cases_result()
        key = self._generator_case_status(event['status'], result, selection)
        if selection == 'audit_program':
            self._finish_audit_case_lookup(owner, result, key, event)
            return
        owner.set_busy(False, copy_text(key))
        self._render_job(copy_text(key))
        if key == 'wp_picker.help_kkp':
            self._show_generator_case_picker(owner, job_id, result['rows'], key)

    def _finish_audit_case_lookup(self, owner, result, key, event):
        match = None
        if key == 'wp_picker.help_audit':
            scope = owner.scope
            matches = [case for case in result['rows']
                       if case['case_number'] == scope.case_number and case['npwp'] == scope.npwp
                       and case['taxpayer_name'] == scope.case.name and scope.year in case['tax_year'].split(', ')]
            if len(matches) == 1:
                match = matches[0]
            key = 'audit_program.loading' if match else 'audit_program.error.workspace_case'
        elif key == 'wp_picker.empty_audit':
            key = 'audit_program.error.workspace_case'
        message = (event_display_message(event, 'my_cases')
                   if key == 'wp_picker.error' and event.get('message_code') == 'my_cases.auth_http_500'
                   else copy_text(key))
        owner.set_busy(False, message)
        self._render_job(message)
        if match:
            owner.apply_case_selection(match)

    def _generator_case_status(self, status, result, selection):
        if self._closing or self._poll_failed or status == 'CANCELLED' or self.state.view_state == 'stopping':
            return 'my_cases.cancelled'
        if result is None or status not in ('COMPLETE', 'PARTIAL'):
            return 'wp_picker.error'
        if status == 'PARTIAL' or result['partial']:
            return 'wp_picker.partial'
        if not result['rows']:
            return 'wp_picker.empty_audit' if selection == 'audit_program' else 'wp_picker.empty'
        return 'wp_picker.help_audit' if selection == 'audit_program' else 'wp_picker.help_kkp'

    def _show_generator_case_picker(self, owner, job_id, cases, key):
        unknown = copy_text('wp_picker.year_unknown')
        picker = RowPickerDialog(
            owner, title='wp_picker.title',
            headings=tuple(f'tools.kkp_ews.column.{field}' for field in ('taxpayer', 'tax_year', 'case_number')),
            rows=[(case['taxpayer_name'], case['tax_year'] or unknown, case['case_number']) for case in cases],
            help_key=key, confirm='tools.kkp_ews.select_case.confirm', decline='tools.kkp_ews.select_case.cancel')
        self.interaction = picker

        def finished(code):
            if self.interaction is not picker:
                return
            selected = picker.selected_row()
            self._dismiss_interaction()
            if (code == QDialog.DialogCode.Accepted and selected is not None and not self._closing
                    and not self.controller.active and self.controller.job_id == job_id and self._tool_dialog is owner):
                owner.apply_case_selection(cases[selected])
            owner.case_picker_button.setFocus()

        picker.finished.connect(finished)
        picker.open()

    def _start_kkp(self, config):
        if self.controller.active or self._closing:
            return False
        try:
            job_id = self.controller.start_kkp(
                config, self.preferences['browser'], self.preferences['headless'], account=self.preferences['identifier'])
        except (OSError, RuntimeError, ValueError):
            return False
        self._begin_job(job_id, 'kkp.loading')
        return True

    def _reply_kkp(self, request_id, reply):
        if self._closing or self._poll_failed or self.state.view_state == 'stopping':
            return False
        try:
            return self.controller.respond('kkp', request_id, reply)
        except (OSError, RuntimeError, ValueError):
            self.stop()
            return False

    def _kkp_event(self, event):
        dialog = self._tool_dialog
        if not isinstance(dialog, KkpDialog):
            if self.controller.active:
                self.stop()
            return
        if event['type'] == 'kkp_required':
            if self._closing or self._poll_failed or self.state.view_state == 'stopping':
                return
            try:
                dialog.present(event['request_id'], self.controller.read_request(event))
            except (KeyError, OSError, RuntimeError, TypeError, ValueError):
                self.stop()
            return
        if event['type'] == 'terminal' and self.controller.active:
            return
        if event['type'] != 'terminal' and self.state.view_state == 'stopping':
            return
        message = event_display_message(event, 'kkp')[:450]
        dialog.update_job(event, message)
        if event['type'] == 'terminal' and event['status'] == 'COMPLETE':
            dialog.set_catalog(load_kkp_catalog(self.workspace))
        self._render_job(message)


class _WorkspaceDownloads:
    def _apply_preferences(self, preferences):
        previous, self.preferences = self.preferences, preferences
        self.controller.keep_jobs = preferences['keep_jobs']
        if previous['theme'] != preferences['theme']:
            self.set_workspace_theme(preferences['theme'])
        if previous['identifier'] != preferences['identifier']:
            self._clear_scope()
        elif previous['storage_folder'] != preferences['storage_folder']:
            self._refresh_case_folders()
            self._refresh_results()

    def _start_download(self, tool):
        scope = self.selection.scope
        if scope is None or self.controller.active or self._tool_dialog is not None or self._closing:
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
        self._begin_job(job_id, key, scope.npwp, scope.year, download=tool)

    def _prepare_ews(self, *, upload):
        if self.selection.scope is None or self.controller.active or self._tool_dialog is not None or self._closing:
            return
        selected_scope = self.selection.scope
        prefix = 'tools.kkp_ews_upload' if upload else 'tools.kkp_ews'
        dialog = QDialog(self)
        dialog.setWindowTitle(copy_text(prefix))
        dialog.resize(600, 180)
        layout = QVBoxLayout(dialog)
        layout.addWidget(plain_label(copy_text(f'{prefix}.case')))
        if upload:
            label = plain_label(copy_text('tools.kkp_ews_upload.folder'))
            folder = QLineEdit()
            folder.setAccessibleName(label.text())
            label.setBuddy(folder)
            layout.addWidget(label)
            folder_row = QHBoxLayout()
            folder_row.addWidget(folder, 1)

            def browse():
                chooser = QFileDialog(dialog, copy_text('tools.kkp_ews_upload.folder'))
                chooser.setFileMode(QFileDialog.FileMode.Directory)
                chooser.setOption(QFileDialog.Option.ShowDirsOnly)
                chooser.fileSelected.connect(folder.setText)
                chooser.finished.connect(chooser.deleteLater)
                chooser.open()

            folder_row.addWidget(action_button('tools.kkp_ews_upload.browse', browse))
            layout.addLayout(folder_row)
            invalid = plain_label(copy_text('tools.kkp_ews_upload.invalid_folder'))
            invalid.hide()
            layout.addWidget(invalid)
        else:
            unblock = QCheckBox(copy_text('tools.kkp_ews.trust_macro'))
            layout.addWidget(unblock)

        def confirm():
            if upload and (not os.path.isabs(folder.text()) or not Path(folder.text()).is_dir()):
                invalid.show()
                folder.setFocus()
                return
            dialog.accept()

        def finish(result):
            self._tool_dialog = None
            if result == QDialog.DialogCode.Accepted and self.selection.scope == selected_scope:
                if upload:
                    self._start_ews(folder=folder.text())
                else:
                    self._start_ews(unblock=unblock.isChecked())
            dialog.deleteLater()

        actions = QHBoxLayout()
        actions.addStretch()
        cancel = action_button('tools.close', dialog.reject)
        cancel.setDefault(True)
        actions.addWidget(cancel)
        actions.addWidget(action_button(prefix, confirm))
        layout.addLayout(actions)
        self._tool_dialog = dialog
        dialog.finished.connect(finish)
        dialog.open()

    def _start_ews(self, *, folder=None, unblock=False):
        scope = self.selection.scope
        if scope is None or self.controller.active or self._closing:
            return
        args = self.preferences['browser'], self.preferences['headless']
        options = {'account': self.preferences['identifier'], 'workspace_scope': (scope.npwp, scope.year)}
        prefix = 'tools.kkp_ews' if folder is None else 'tools.kkp_ews_upload'
        try:
            if folder is None:
                job_id = self.controller.start_kkp_ews(*args, unblock=unblock, **options)
            else:
                job_id = self.controller.start_kkp_ews_upload(folder, *args, **options)
        except (OSError, RuntimeError, ValueError):
            self.status.setText(copy_text(f'{prefix}.start_failed'))
            return
        self._begin_job(job_id, f'{prefix}.preparing', scope.npwp, scope.year,
                        download='kkp_ews' if folder is None else None)


class _WorkspaceResume:
    def _show_resume(self):
        if self.controller.active or self._tool_dialog is not None or self._closing:
            return
        self._cancel_resume_status_scan()
        dialog = RowPickerDialog(
            self, title='tools.resume.title', headings=tuple(
                f'tools.resume.column_{field}' for field in ('npwp', 'year', 'source', 'count')),
            rows=[], help_key='tools.resume.loading', confirm='tools.resume.start', decline='tools.resume.close')
        self._scan_resume(lambda jobs: self._populate_resume(dialog, jobs))
        self._tool_dialog = dialog
        dialog.finished.connect(lambda result: self._finish_resume(dialog, result))
        dialog.open()

    def _scan_resume(self, deliver):
        self._cancel_resume_scan()
        cancelled = threading.Event()

        def check_cancel():
            if cancelled.is_set():
                raise InterruptedError

        future = self._executor.submit(resumable_jobs, self.workspace, check_cancel=check_cancel)
        self._resume_scan = deliver, cancelled, future

    def _refresh_resume_availability(self, after=None):
        if self._closing or self._tool_dialog is not None:
            return
        self._cancel_resume_status_scan()
        cancelled = threading.Event()

        def check_cancel():
            if cancelled.is_set():
                raise InterruptedError

        future = self._executor.submit(resumable_jobs, self.workspace, check_cancel=check_cancel)
        self._resume_status_scan = cancelled, future, after

    def _cancel_resume_scan(self):
        scan, self._resume_scan = self._resume_scan, None
        if scan is not None:
            _, cancelled, future = scan
            cancelled.set()
            future.cancel()

    def _cancel_resume_status_scan(self):
        scan, self._resume_status_scan = self._resume_status_scan, None
        if scan is not None:
            cancelled, future, _after = scan
            cancelled.set()
            future.cancel()

    def _poll_resume(self):
        if self._resume_scan is None or not self._resume_scan[2].done():
            return
        deliver, _, future = self._resume_scan
        self._resume_scan = None
        try:
            jobs = future.result()
        except (OSError, RuntimeError, ValueError) as error:
            diagnostics.record('gui.poll_failed', error=error, level='WARNING')
            jobs = None
        deliver(jobs)

    def _poll_resume_status(self):
        scan = self._resume_status_scan
        if scan is None or not scan[1].done():
            return
        _, future, after = scan
        self._resume_status_scan = None
        try:
            jobs = future.result()
        except (OSError, RuntimeError, ValueError) as error:
            diagnostics.record('gui.poll_failed', error=error, level='WARNING')
            jobs = []
        self.set_resume_available(bool(jobs))
        if after is not None:
            after(jobs)

    def _populate_resume(self, dialog, jobs):
        if jobs is None:
            self.set_resume_available(False)
            dialog.help_label.setText(copy_text('resume.error'))
            return
        self.set_resume_available(bool(jobs))
        dialog.jobs = jobs
        dialog.model.replace([(job['npwp'], job['year'],
                               DETAIL_SOURCE_LABELS.get(job['detail_source'], job['detail_source']),
                               str(job['selected_count'])) for job in jobs])
        dialog.help_label.setText(copy_text('tools.resume.choose' if jobs else 'tools.resume.empty'))

    def _finish_resume(self, dialog, result):
        self._cancel_resume_scan()
        self._tool_dialog = None
        index = dialog.selected_row()
        dialog.deleteLater()
        if result != QDialog.DialogCode.Accepted or index is None:
            self._refresh_resume_availability()
            return
        self._start_resume(dialog.jobs[index])

    def _start_resume(self, job):
        if self.controller.active or self._closing:
            return
        source_job, identity = job['job_id'], job['source_identity']
        try:
            job_id = self.controller.start_resume(
                source_job, self.preferences['browser'], self.preferences['headless'],
                account=self.preferences['identifier'], source_identity=identity)
        except (OSError, RuntimeError, ValueError):
            self.status.setText(copy_text('resume.error'))
            return
        self._begin_job(job_id, 'main.status.menyiapkan.aplikasi.untuk.mengunduh.spt',
                        job['npwp'], job['year'], resume_origin=(source_job, identity), download='spt_resume')

    def _offer_resume(self, terminal_job, origin, jobs):
        self.set_resume_available(bool(jobs))
        if (self._closing or self._poll_failed or self._close_prompt is not None
                or self._tool_dialog is not None or self.controller.active
                or self.controller.job_id != terminal_job):
            return
        source_job, identity = origin
        entry = next((job for job in jobs or () if job['job_id'] == source_job
                      and job['source_identity'] == identity), None)
        if entry is None:
            return
        body = format_text('resume.prompt_body', job=source_job, npwp=str(identity['npwp']),
                           year=str(identity['year']), count=str(entry['selected_count']))
        prompt = QMessageBox(QMessageBox.Icon.Question, copy_text('resume.prompt_title'), body,
                             QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        prompt.setTextFormat(Qt.TextFormat.PlainText)
        prompt.setDefaultButton(QMessageBox.StandardButton.No)
        prompt.setEscapeButton(QMessageBox.StandardButton.No)
        self._tool_dialog = prompt

        def finish(result):
            self._tool_dialog = None
            prompt.deleteLater()
            if result == QMessageBox.StandardButton.Yes and self.controller.job_id == terminal_job:
                self._start_resume(entry)

        prompt.finished.connect(finish)
        if self.isMinimized():
            self.showNormal()
        prompt.open()


class _WorkspaceJobs:
    def stop(self):
        if not self.controller.active or not self.stop_button.isEnabled():
            return False
        if self.controller.stop() is False:
            return False
        self._dismiss_interaction()
        self.state = mark_stopping(self.state)
        if self._task_progress is not None:
            self._task_progress.update('STOPPING', self.state.percent)
        key = {
            'my_cases': 'wp_picker.stopping' if self._generator_case else 'my_cases.stopping',
            'kkp': 'kkp.stopping',
        }.get(self.controller.operation, 'main.status.menghentikan.unduhan.data.sementara.tetap')
        message = copy_text(key)
        if self._generator_case is not None:
            self._tool_dialog.stopping(message)
        elif isinstance(self._tool_dialog, AuditProgramDialog):
            self._tool_dialog.stopping()
            message = self._tool_dialog.status.text()
        elif isinstance(self._tool_dialog, KkpDialog):
            self._tool_dialog.stopping(message)
        self._render_job(message)
        return True

    def on_event(self, event):
        if event.get('job_id') != self.controller.job_id or not self.controller.job_id:
            return
        kind, operation = event['type'], self.controller.operation
        if operation == 'kkp':
            self._kkp_event(event)
            return
        if operation == 'audit_program':
            self._audit_program_event(event)
            return
        if operation == 'my_cases':
            self._on_case_event(event)
            return
        if kind == 'resume_attest':
            identity = event.get('resume_identity')
            if (operation == 'export' and self.controller.active and self.state.job_id == event['job_id']
                    and self._resume_origin is None and isinstance(identity, dict)):
                self._resume_origin = event['job_id'], identity
            return
        self._on_export_event(event, operation)

    def _on_case_event(self, event):
        kind = event['type']
        if self._generator_case is not None:
            self._generator_case_event(event)
        elif kind == 'login_required' and self.state.view_state != 'stopping':
            self._case_refresh_account = ''
            self._render_job(copy_text('my_cases.login'))
        elif kind == 'terminal' and not self.controller.active:
            result = self.controller.take_my_cases_result()
            account, self._case_refresh_account = self._case_refresh_account, ''
            if result is not None:
                if (event.get('case_account_bound') is True and account
                        and account == self.preferences['identifier']):
                    save_case_cache(self.workspace, account, result)
                else:
                    clear_case_cache(self.workspace)
            message = ''
            if event.get('message_code') == 'my_cases.auth_http_500':
                message = event_display_message(event, 'my_cases')
            self._finish_cases(result,
                               'cancelled' if event['status'] == 'CANCELLED' else 'error',
                               message=message)

    def _on_export_event(self, event, operation):
        kind = event['type']
        request = (kind.removesuffix('_required'), event.get('request_id'))
        if request in self._seen_requests:
            return
        state = reduce_export(self.state, event, controller_active=self.controller.active, operation=operation)
        if state is self.state:
            return
        was_stopping = self.state.view_state in ('stopping', 'cancellation_pending')
        self.state = state
        if self._task_progress is not None:
            if state.terminal_status is None:
                self._task_progress.update('RUNNING', state.percent)
            else:
                monitor, self._task_progress = self._task_progress, None
                if monitor.finish(state.terminal_status, state.percent):
                    self._pending_task_monitors.add(monitor)
        message = event_display_message(event, operation)[:450]
        if kind == 'terminal':
            message = self._handle_export_terminal(event, operation, state, was_stopping, message)
        self._render_job(message)
        if state.consent:
            self._show_interaction(event, *state.consent)

    def _handle_export_terminal(self, event, operation, state, was_stopping, message):
        self._refresh_case_folders()
        self._dismiss_interaction()
        self._refresh_results()
        message = format_text('main.status.value1.value2', value1=state.terminal_status, value2=message)
        if operation == 'kkp_ews' and state.terminal_status == 'COMPLETE':
            message += '\n' + copy_text('tools.kkp_ews.folder_structure_note')
        if (operation == 'export' and state.terminal_status == 'PARTIAL' and self._resume_origin
                and not (was_stopping or self._closing or self._poll_failed)):
            terminal_job, origin = event['job_id'], self._resume_origin
            self._refresh_resume_availability(
                lambda jobs: self._offer_resume(terminal_job, origin, jobs))
        elif operation == 'export':
            self._refresh_resume_availability()
        return message

    def _show_interaction(self, event, kind, request_id):
        if self._closing or self._poll_failed or self.interaction is not None:
            return
        self._seen_requests.add((kind, request_id))
        operation = self.controller.operation
        case_urls = ()
        try:
            payload = self.controller.read_request(event)
            if kind == 'selection' and operation == 'export':
                dialog = SelectionDialog(self, payload['records'], self.state.npwp, self.state.year)
            elif kind == 'overwrite' and operation in ('export', 'faktur', 'kkp_ews', 'kkp_ews_upload'):
                dialog = OverwriteDialog(self, payload['folder'], payload['files'])
            elif kind == 'case' and operation in ('kkp_ews', 'kkp_ews_upload'):
                cases = payload['cases']
                case_urls = tuple(case['url'] for case in cases)
                dialog = RowPickerDialog(
                    self, title='tools.kkp_ews.select_case',
                    headings=tuple(f'tools.kkp_ews.column.{field}' for field in ('taxpayer', 'tax_year', 'case_number')),
                    rows=[(case['taxpayer_name'], case['tax_year'], case['case_number']) for case in cases],
                    help_key='tools.kkp_ews.select_case.help', confirm='tools.kkp_ews.select_case.confirm',
                    decline='tools.kkp_ews.select_case.cancel')
            elif kind == 'upload' and operation == 'kkp_ews_upload':
                dialog = UploadDialog(self, payload)
            else:
                raise ValueError('Unsupported consent request')
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            self.stop()
            return
        self.interaction = dialog
        if self.isMinimized():
            self.showNormal()
        dialog.finished.connect(lambda result: self._finish_interaction(
            dialog, event['job_id'], kind, request_id, result == QDialog.DialogCode.Accepted, case_urls))
        dialog.open()

    def _finish_interaction(self, dialog, job_id, kind, request_id, accepted, case_urls):
        if dialog is not self.interaction:
            return
        chosen = dialog.selected_ids() if kind == 'selection' and accepted else []
        index = dialog.selected_row() if kind == 'case' and accepted else None
        self._dismiss_interaction()
        if (not self.controller.active or self.controller.job_id != job_id or self._closing
                or self.state.consent != (kind, request_id)):
            return
        if kind == 'selection' and not chosen:
            self.stop()
            return
        if kind == 'selection':
            payload = {'selected_ids': chosen}
        elif kind == 'case':
            payload = {'case': case_urls[index] if index is not None else ''}
        else:
            payload = {kind: accepted}
        try:
            if not self.controller.respond(kind, request_id, payload):
                return
        except (OSError, RuntimeError, ValueError):
            self.stop()
            return
        self.state = record_reply(self.state, job_id=job_id, kind=kind, request_id=request_id,
                                  selected_count=len(chosen) or None, overwrite=payload.get('overwrite'),
                                  upload=payload.get('upload'), case=payload.get('case'),
                                  operation=self.controller.operation)
        message = (format_text('main.status.spt.diproses.0.total.terverifikasi', total=len(chosen))
                   if chosen else self.status.text())
        self._render_job(message)

    def _dismiss_interaction(self):
        dialog, self.interaction = self.interaction, None
        if dialog is not None:
            dialog.hide()
            dialog.deleteLater()


class QtWorkspaceApp(_WorkspaceScope, _WorkspaceDialogs, _GeneratorDialogs, _GeneratorJobs, _WorkspaceDownloads,
                      _WorkspaceResume, _WorkspaceJobs, WorkspaceWindow):
    def _resume_matches_selection(self):
        scope = self.selection.scope
        return scope is not None and (scope.npwp, scope.year) == (self.state.npwp, self.state.year)

    def _invalidate_evidence(self):
        self._cancel_results.set()
        if self._results_future is not None:
            self._results_future[1].cancel()
        self._results_future = None
        self._evidence = None
        self._consolidation_proof = None
        self.invalidate_results()

    def _refresh_results(self):
        self._invalidate_evidence()
        scope = self.selection.scope
        if (scope is not None and not self._closing
                and (not self._resuming or self._resume_matches_selection())):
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
                self._consolidation_proof = evidence.get('consolidation')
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
        pending = bool(self._pending_task_monitors)
        self._pending_task_monitors = {
            monitor for monitor in self._pending_task_monitors if monitor.retry_terminal()
        }
        try:
            if pending and not self._pending_task_monitors and not self.controller.active:
                self._refresh_results()
            self.controller.poll()
            self._poll_case_folders()
            self._poll_results()
            self._poll_resume()
            self._poll_resume_status()
        except Exception as error:
            diagnostics.record('gui.poll_failed', error=error, level='ERROR')
            if not self._poll_failed:
                self._poll_failed = True
                self._dismiss_interaction()
                self.state = mark_stopping(self.state)
                if isinstance(self._tool_dialog, (AuditProgramDialog, KkpDialog)):
                    self._tool_dialog.stopping(copy_text('main.status.proses.belum.bisa.dipantau.menunggu'))
                self.controller.close()
            self._render_job(copy_text('main.status.proses.belum.bisa.dipantau.menunggu'))
        if self._closing and not self.controller.active and not self._pending_task_monitors:
            self.close()

    def closeEvent(self, event):
        if not self.controller.active:
            if self._pending_task_monitors:
                self._closing = True
                self._render_job(self.status.text())
                event.ignore()
                return
            if isinstance(self._tool_dialog, AuditProgramDialog) and not self._closing:
                event.ignore()
                self._tool_dialog.request_workspace_close()
                return
            if isinstance(self._tool_dialog, SettingsDialog):
                event.ignore()
                self._tool_dialog.request_workspace_close()
                return
            if isinstance(self._tool_dialog, MergeSedotanDialog) and (
                    self._tool_dialog.future is not None or self._tool_dialog.prompt is not None):
                event.ignore()
                self._tool_dialog.reject()
                return
            self._closing = True
            self._updates.stop()
            self._dismiss_interaction()
            if self._tool_dialog is not None:
                self._tool_dialog.reject()
            self._timer.stop()
            self._cancel_case_folders()
            self._cancel_resume_scan()
            self._cancel_resume_status_scan()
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
                             self.interaction or self._tool_dialog or self)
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
