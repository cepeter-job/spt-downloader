"""Tk entry point for the offline KKP merge."""

import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .paths import downloads_folder
from .ui_copy import copy_text
from .ui_theme import configure_dialog


def show_merge_result(root, output, success):
    title = copy_text('tools.merge_sedotan')
    if not success or not output.is_file():
        messagebox.showerror(title, copy_text('merge_sedotan.failed'), parent=root)
    elif messagebox.askyesno(title, copy_text('merge_sedotan.success'), parent=root, default='no'):
        try:
            # Open the newly published .xlsx with its Windows association.
            os.startfile(str(output))  # nosec B606
        except OSError:
            messagebox.showerror(title, copy_text('merge_sedotan.open_failed'), parent=root)


class _SedotanMergeMixin:
    def _cancel_merge_sedotan(self):
        if self._merge_cancel is not None:
            self._merge_cancel.set()

    def show_merge_sedotan(self):
        if not self._prepare_tool_scope():
            return
        scope = filedialog.askdirectory(parent=self.root, title=copy_text('merge_sedotan.scope'),
                                        initialdir=downloads_folder(), mustexist=True)
        if not scope:
            return
        excel = ((copy_text('merge_sedotan.workbook'), '*.xlsx'),)
        template = filedialog.askopenfilename(parent=self.root, title=copy_text('merge_sedotan.template'),
                                              initialdir=downloads_folder(), filetypes=excel)
        if not template:
            return
        output = filedialog.asksaveasfilename(
            parent=self.root, title=copy_text('merge_sedotan.destination'),
            initialdir=scope, initialfile='KKP Gabungan.xlsx',
            filetypes=excel, defaultextension='.xlsx', confirmoverwrite=False)
        if output and self._prepare_tool_scope():
            self._start_merge_sedotan(Path(scope), Path(template), Path(output))

    def _start_merge_sedotan(self, scope, template, output):
        dialog = tk.Toplevel(self.root)
        dialog.title(copy_text('tools.merge_sedotan'))
        dialog.transient(self.root)
        configure_dialog(dialog, self.root, size_dip=(390, 150))
        body = ttk.Frame(dialog, padding=self.view.px(16), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        status = ttk.Label(body, text=copy_text('merge_sedotan.running'), style='SPT.Label.TLabel',
                           wraplength=self.view.px(340))
        status.pack(anchor='w')
        cancelled = threading.Event()
        self._merge_cancel = cancelled
        outcomes = queue.Queue(maxsize=1)

        def stop():
            cancelled.set()
            button.state(['disabled'])
            status.configure(text=copy_text('merge_sedotan.stopping'))

        def run():
            success = False
            try:
                success = self.controller.merge_sedotan(scope, template, output, cancelled=cancelled.is_set)
            except (OSError, ValueError, RuntimeError):
                success = False
            finally:
                outcomes.put(success)

        def poll():
            try:
                success = outcomes.get_nowait()
            except queue.Empty:
                dialog.after(100, poll)
                return
            self._merge_cancel = None
            dialog.destroy()
            self.view.merge_sedotan_button.focus_set()
            if not self._disposed and (success or not cancelled.is_set()):
                show_merge_result(self.root, output, success)

        button = ttk.Button(body, text=copy_text('action.stop'), command=stop, style='SPT.TButton')
        button.pack(anchor='e', pady=(self.view.px(12), 0))
        dialog.protocol('WM_DELETE_WINDOW', stop)
        dialog.bind('<Escape>', lambda _event: (stop(), 'break')[1])
        dialog.grab_set()
        button.focus_set()
        threading.Thread(target=run, name='spt-merge-sedotan').start()
        dialog.after(100, poll)
