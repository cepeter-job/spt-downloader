"""Tk entry point for the offline KKP merge."""

from hashlib import file_digest
import os
from pathlib import Path
import queue
import stat
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import MergeSedotanStatus
from .paths import configured_storage_folder, downloads_folder
from .runtime import resource_root
from .ui_copy import copy_text
from .ui_theme import configure_dialog


def show_merge_result(root, output, result):
    title = copy_text('tools.merge_sedotan')
    if result == MergeSedotanStatus.INVALID_MPN:
        messagebox.showerror(title, copy_text('merge_sedotan.invalid_mpn'), parent=root)
    elif result == MergeSedotanStatus.FAILED or not output.is_file():
        messagebox.showerror(title, copy_text('merge_sedotan.failed'), parent=root)
    elif _confirm_open(root, title, result):
        try:
            # Open the newly published .xlsx with its Windows association.
            os.startfile(str(output))  # nosec B606
        except OSError:
            messagebox.showerror(title, copy_text('merge_sedotan.open_failed'), parent=root)


def _confirm_open(root, title, result):
    if result == MergeSedotanStatus.WITHOUT_MPN:
        return messagebox.askyesno(title, copy_text('merge_sedotan.no_mpn'), parent=root, default='no',
                                   detail=copy_text('merge_sedotan.open_result'))
    return messagebox.askyesno(title, copy_text('merge_sedotan.success'), parent=root, default='no')


def _existing_output_state(output):
    try:
        info = output.lstat()
        if (not stat.S_ISREG(info.st_mode) or output.is_symlink()
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            return None
        with output.open('rb') as stream:
            digest = file_digest(stream, 'sha256').hexdigest()
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest]
    except (OSError, ValueError):
        return None


class _SedotanMergeMixin:
    def _cancel_merge_sedotan(self):
        if self._merge_cancel is not None:
            self._merge_cancel.set()

    def show_merge_sedotan(self):
        if not self._prepare_tool_scope():
            return
        try:
            directory = configured_storage_folder(self.workspace) or downloads_folder()
        except (OSError, ValueError):
            messagebox.showerror(copy_text('tools.merge_sedotan'), copy_text('settings.storage_folder.invalid'),
                                 parent=self.root)
            return
        scope = filedialog.askdirectory(parent=self.root, title=copy_text('merge_sedotan.scope'),
                                        initialdir=directory, mustexist=True)
        if not scope:
            return
        excel = ((copy_text('merge_sedotan.workbook'), '*.xlsx'),)
        output = filedialog.asksaveasfilename(
            parent=self.root, title=copy_text('merge_sedotan.destination'),
            initialdir=scope, initialfile='Sedotan SPT Gabungan.xlsx',
            filetypes=excel, defaultextension='.xlsx', confirmoverwrite=False)
        if output and self._prepare_tool_scope():
            template = resource_root() / 'resources/sedotan_spt.xlsx'
            destination = Path(output)
            overwrite = False
            expected_digest = None
            expected_state = None
            if destination.exists():
                # Pin identity, metadata and bytes before the modal confirmation.
                expected_state = _existing_output_state(destination)
                if expected_state is None:
                    messagebox.showerror(copy_text('tools.merge_sedotan'),
                                         copy_text('merge_sedotan.failed'), parent=self.root)
                    return
                expected_digest = expected_state[-1]
                message = '\n\n'.join((
                    copy_text('overwrite.help'),
                    f"{copy_text('overwrite.folder.label')}\n{destination.parent}\n{destination.name}",
                    copy_text('overwrite.keep_hint'),
                ))
                if not messagebox.askyesno(copy_text('overwrite.title'), message,
                                          parent=self.root, default='no'):
                    return
                overwrite = True
            self._start_merge_sedotan(Path(scope), template, destination,
                                      overwrite=overwrite, expected_output_digest=expected_digest,
                                      expected_output_state=expected_state)

    def _start_merge_sedotan(self, scope, template, output, *, overwrite=False,
                             expected_output_digest=None, expected_output_state=None):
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
            result = MergeSedotanStatus.FAILED
            try:
                result = self.controller.merge_sedotan(
                    scope, template, output, cancelled=cancelled.is_set,
                    overwrite=overwrite, expected_output_digest=expected_output_digest,
                    expected_output_state=expected_output_state)
            except (OSError, ValueError, RuntimeError):
                result = MergeSedotanStatus.FAILED
            finally:
                outcomes.put(result)

        def poll():
            try:
                result = outcomes.get_nowait()
            except queue.Empty:
                dialog.after(100, poll)
                return
            self._merge_cancel = None
            dialog.destroy()
            self.view.merge_sedotan_button.focus_set()
            published = result in (MergeSedotanStatus.WITH_MPN, MergeSedotanStatus.WITHOUT_MPN)
            if not self._disposed and (published or not cancelled.is_set()):
                show_merge_result(self.root, output, result)

        button = ttk.Button(body, text=copy_text('action.stop'), command=stop, style='SPT.TButton')
        button.pack(anchor='e', pady=(self.view.px(12), 0))
        dialog.protocol('WM_DELETE_WINDOW', stop)
        dialog.bind('<Escape>', lambda _event: (stop(), 'break')[1])
        dialog.grab_set()
        button.focus_set()
        threading.Thread(target=run, name='spt-merge-sedotan').start()
        dialog.after(100, poll)
