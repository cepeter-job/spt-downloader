"""Connect the native workspace to the existing owned desktop jobs."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .controller import read_workspace_results
from .paths import downloads_folder, held_storage_folder, kkp_ews_scope, snapshot_storage_folder
from .ui_copy import copy_text, format_text
from .ui_theme import configure_theme
from .workspace_scope import WorkspaceSelection
from .workspace_view import WorkspaceView


class WorkspaceMainView(WorkspaceView):
    def __init__(self, app):
        self.app = app
        self.selection = WorkspaceSelection()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='workspace-results')
        self._cancel = threading.Event()
        self._future = None
        self._verified_folder = None
        self._storage = None
        self._verified_jobs = {}
        self._mpn_only = False
        configure_theme(app.root)
        actions = {
            'settings': app.settings, 'cases': app.refresh_my_cases,
            'spt': app.download_spt, 'mpn': app.start_mpn,
            'faktur': app.download_faktur, 'kkp_ews': lambda: self.start('kkp_ews'),
            'kkp': app.show_kkp, 'audit_program': app.show_audit_program,
            'merge_sedotan': app.show_merge_sedotan, 'upload': app.upload_kkp_ews,
            'open': self.open_verified_folder, 'stop': app.stop,
        }
        super().__init__(app.root, actions, self._select_scope)
        self.start_button = self.download_buttons['spt']
        self.mpn_button = self.download_buttons['mpn']
        self.faktur_button = self.download_buttons['faktur']
        self.kkp_ews_button = self.download_buttons['kkp_ews']
        self.merge_sedotan_button, self.kkp_ews_upload_button = self.editor_buttons[2:]
        self.percent = tk.StringVar(self, value='—')
        self.progress_caption.configure(textvariable=self.percent)
        self.results_label = ttk.Label(self, text=copy_text('app.bugreport'), style='SPT.Contact.TLabel')
        self.results_label.grid(row=6, column=0, sticky='e')
        self.status.set(copy_text('my_cases.idle'))
        self.set_busy(False)

    @property
    def scope(self):
        return self.selection.scope

    def _select_scope(self, case_number, year):
        if self.app.controller.active:
            return
        self.selection = (self.selection.select(case_number, year) if year
                          else replace(self.selection, scope=None))
        self._verified_jobs.clear()
        self.refresh_results()
        self.set_busy(False)

    def start(self, tool):
        if self.scope is None or self.app.controller.active:
            return
        if tool == 'kkp_ews':
            return self.app.download_kkp_ews()
        self._mpn_only = tool == 'mpn'
        return self.app._start_scope(self.scope.npwp, self.scope.year, mpn_only=tool == 'mpn',
                                     faktur=tool == 'faktur', case_bound=True)

    def set_busy(self, active, *, stopping=False):
        self.set_job_state(active=active, scoped=self.scope is not None, stopping=stopping)
        self.kkp_ews_upload_button.state(['disabled' if active or self.scope is None else '!disabled'])

    def render(self, state, *, active):
        self.bar.configure(value=state.percent or 0)
        self.percent.set('—' if state.percent is None else f'{state.percent}%')
        self.set_busy(active, stopping=state.view_state in ('stopping', 'cancellation_pending'))

    def show_my_cases(self, status, rows=None):
        if status == 'loading':
            self._cancel_results()
        if status in ('idle', 'cancelled', 'error') and not self.app.controller.active:
            self.selection = self.selection.account_changed()
            self._verified_jobs.clear()
            self.set_cases([], partial=False)
            self.refresh_results()
        if status in ('complete', 'partial', 'empty'):
            try:
                self.selection = self.selection.with_cases(
                    {'rows': rows, 'partial': status == 'partial'}, active=self.app.controller.active)
            except ValueError:
                return self.show_my_cases('error')
            self.set_cases(
                ((case.case_number, f'{case.name} · {case.npwp} · {case.case_number}', case.suggested_years)
                 for case in self.selection.cases), partial=self.selection.partial,
                selected_case=self.scope.case_number if self.scope else None,
                year=self.scope.year if self.scope else '')
            if self.scope is None:
                self._verified_jobs.clear()
            self.refresh_results()
        if status in ('complete', 'partial'):
            self.status.set(format_text(f'my_cases.{status}', count=len(self.selection.cases)))
        else:
            self.status.set(copy_text(f'my_cases.{status}'))

    def record_result(self, operation, state):
        key = {'export': 'mpn' if self._mpn_only else 'spt', 'faktur': 'faktur', 'kkp_ews': 'kkp_ews'}.get(operation)
        if key is None or self.scope is None:
            return
        self._verified_jobs.pop(key, None)
        folder = self._scoped_job_folder(key, state.output)
        if folder is not None and state.terminal_status in ('COMPLETE', 'PARTIAL'):
            status = 'partial' if state.terminal_status == 'PARTIAL' else 'complete'
            self._verified_jobs[key] = (folder, 'receipt' if key == 'spt' and status == 'complete' else status)
        self.refresh_results()

    def _scoped_job_folder(self, key, output):
        if not output:
            return None
        path = Path(output)
        if key in ('faktur', 'kkp_ews'):
            path = path.parent
        if path.name == self.scope.year and path.parent.name.startswith(self.scope.npwp + ' - '):
            return path
        return None

    def storage_changed(self):
        self._verified_jobs.clear()
        self.refresh_results()

    def _cancel_results(self):
        self._cancel.set()
        if self._future is not None:
            self._future[1].cancel()
        self._verified_folder = None
        self._storage = None
        self._future = None
        self.invalidate_results()

    def refresh_results(self):
        self._cancel_results()
        if self.scope is not None:
            self._cancel = threading.Event()
            future = self._executor.submit(
                read_workspace_results, self.app.workspace, self.scope.npwp, self.scope.year, self._cancel.is_set)
            self._future = (self.results_generation, future)

    def poll_results(self):
        if self._future is None or not self._future[1].done():
            return
        generation, future = self._future
        self._future = None
        if generation != self.results_generation:
            return
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError):
            return
        if result is None:
            return
        evidence, self._storage = result
        folder = evidence['folder']
        candidate = evidence['candidate']
        statuses = {key: value for key, value in evidence.items() if key not in ('folder', 'candidate')}
        for key, (job_folder, status) in self._verified_jobs.items():
            if candidate and Path(candidate) == job_folder and statuses.get(key) != 'missing':
                statuses[key] = status
                folder = candidate
        self._verified_folder = folder
        self.set_results(folder, statuses, generation=generation)

    def open_verified_folder(self):
        if self.scope is None or not self._verified_folder or self.app.controller.active:
            return
        try:
            if snapshot_storage_folder(self.app.workspace, downloads_folder) != self._storage:
                raise ValueError('Workspace storage selection changed')
            with held_storage_folder(self.app.workspace, self._storage, downloads_folder) as storage:
                folder = kkp_ews_scope(storage, Path(self._verified_folder))
                if not folder.parent.name.startswith(self.scope.npwp + ' - ') or folder.name != self.scope.year:
                    raise ValueError('Workspace output differs from selected scope')
                os.startfile(str(folder))  # nosec B606 - Opens the verified results directory.
        except (OSError, ValueError):
            self.refresh_results()
            messagebox.showerror(copy_text('workspace.open'), copy_text('workspace.outputs_unverified'), parent=self)

    def dispose(self):
        self._cancel.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
