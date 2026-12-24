"""Native editor for an operator-owned, local Program Pemeriksaan draft."""

from pathlib import Path
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
import webbrowser

from .audit_program import (
    AuditDraft, AuditDraftError, AuditPosition, DOCUMENT_VERSIONS, WORKING_PAPERS, load_draft,
    save_draft, validate_case_url, validate_draft, validate_position,
)
from .ui_copy import copy_text
from .ui_theme import configure_dialog, dip_to_px


_HEADER = ('case_url', 'document_version', 'purpose', 'period_start', 'period_end')
_NOTES = ('business_process', 'documents_to_borrow', 'attachments')
_POSITION = ('working_paper', 'return_type', 'position', 'objective', 'method', 'technique', 'assignee')
_RETURN_TYPES = ('SPT PPh Badan Rupiah', 'SPT Masa PPh Pasal 21/26', 'SPT Masa PPh Unifikasi', 'SPT Masa PPN')
_ERRORS = {
    'case': 'audit_program.error.case',
    'version': 'audit_program.error.version',
    'period': 'audit_program.error.period',
    'papers': 'audit_program.error.papers',
    'position': 'audit_program.error.position',
    'size': 'audit_program.error.size',
    'text': 'audit_program.error.text',
}


class _AuditProgramLayout:
    """Build the notebook, form fields and position table."""

    def _px(self, dip):
        return dip_to_px(dip, self.scale)

    def _tab(self, notebook, key):
        panel = ttk.Frame(notebook, padding=self._px(12), style='SPT.Card.TFrame')
        notebook.add(panel, text=copy_text(key))
        return panel

    def _button(self, parent, key, action, *, primary=False):
        style = 'SPT.Tools.Primary.TButton' if primary else 'SPT.Tools.TButton'
        return ttk.Button(parent, text=copy_text(key), style=style, command=action)

    def _entry(self, parent, name, value, row, col, *, choices=(), readonly=False):
        ttk.Label(parent, text=copy_text(f'audit_program.field.{name}'), style='SPT.TLabel').grid(
            row=row, column=col, sticky='w', pady=(self._px(6), 0))
        if choices:
            entry = ttk.Combobox(parent, values=choices, textvariable=value, width=16,
                                 state='readonly' if readonly else 'normal')
        else:
            entry = ttk.Entry(parent, textvariable=value, width=16, style='SPT.TEntry')
        entry.grid(row=row + 1, column=col, sticky='ew')
        return entry

    def _make_case_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        panel.columnconfigure(2, weight=1)
        panel.columnconfigure(1, minsize=self._px(12))
        url = self._entry(panel, 'case_url', self.fields['case_url'], 0, 0)
        url.grid(columnspan=3)
        self._entry(panel, 'document_version', self.fields['document_version'], 2, 0,
                    choices=DOCUMENT_VERSIONS, readonly=True)
        self._entry(panel, 'purpose', self.fields['purpose'], 2, 2,
                    choices=(copy_text('audit_program.purpose.compliance'),))
        self._entry(panel, 'period_start', self.fields['period_start'], 4, 0)
        self._entry(panel, 'period_end', self.fields['period_end'], 4, 2)

        ttk.Label(panel, text=copy_text('audit_program.field.working_paper'),
                  style='SPT.Label.TLabel').grid(row=6, column=0, sticky='w', pady=(self._px(12), 0))
        panel.rowconfigure(7, weight=1)
        papers = ttk.Frame(panel, style='SPT.Card.TFrame')
        papers.grid(row=7, column=0, columnspan=3, sticky='nsew')
        papers.columnconfigure(0, weight=1)
        papers.rowconfigure(0, weight=1)
        self.paper_list = tk.Listbox(papers, width=1, height=4, selectmode='multiple',
                                     exportselection=False, font='SPTBody')
        vertical = ttk.Scrollbar(papers, command=self.paper_list.yview)
        horizontal = ttk.Scrollbar(papers, orient='horizontal', command=self.paper_list.xview)
        self.paper_list.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.paper_list.insert('end', *WORKING_PAPERS)
        self.paper_list.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')

    def _make_positions_tab(self, panel):
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        names = ('working_paper', 'return_type', 'position')
        self.position_table = ttk.Treeview(panel, columns=names, show='headings', selectmode='browse',
                                           style='SPT.Dialog.Treeview')
        for name, width in zip(names, (340, 180, 300), strict=True):
            self.position_table.heading(name, text=copy_text(f'audit_program.field.{name}'))
            self.position_table.column(name, width=self._px(width), minwidth=self._px(100))
        vertical = ttk.Scrollbar(panel, command=self.position_table.yview)
        self.position_table.configure(yscrollcommand=vertical.set)
        self.position_table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        row = ttk.Frame(panel, style='SPT.Card.TFrame')
        row.grid(row=1, column=0, sticky='w', pady=(self._px(8), 0))
        self._button(row, 'audit_program.add_position', lambda: self._edit_position(None)).pack(side='left')
        edit = self._button(row, 'audit_program.edit_position', self._edit_selected)
        edit.pack(side='left', padx=self._px(8))
        remove = self._button(row, 'audit_program.remove_position', self._remove_selected)
        remove.pack(side='left')

        def update_selection(_event=None):
            state = ['!disabled'] if self.position_table.selection() else ['disabled']
            edit.state(state)
            remove.state(state)

        self.position_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()

    def _make_notes_tab(self, panel):
        self.notes = {}
        panel.columnconfigure(0, weight=1)
        for row, name in enumerate(_NOTES):
            self.notes[name] = self._text_area(panel, name, row * 2)

    def _text_area(self, parent, name, row, *, colspan=1):
        ttk.Label(parent, text=copy_text(f'audit_program.field.{name}'), style='SPT.TLabel').grid(
            row=row, column=0, sticky='w', pady=(self._px(6), 0))
        frame = ttk.Frame(parent, style='SPT.Card.TFrame')
        frame.grid(row=row + 1, column=0, columnspan=colspan, sticky='nsew')
        parent.rowconfigure(row + 1, weight=1)
        box = tk.Text(frame, width=1, height=2, wrap='word', font='SPTBody')
        scroll = ttk.Scrollbar(frame, command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        box.pack(fill='both', expand=True)
        return box


class _AuditProgramPositions:
    """Manage selected working papers and the position editor dialog."""

    def _selected_papers(self):
        selected = tuple(self.paper_list.get(index) for index in self.paper_list.curselection())
        return tuple(paper for paper in self._paper_order if paper in selected) + tuple(
            paper for paper in selected if paper not in self._paper_order)

    def _show_positions(self, select=None):
        self.position_table.delete(*self.position_table.get_children())
        for index, item in enumerate(self.positions):
            self.position_table.insert('', 'end', iid=str(index),
                                       values=(item.working_paper, item.return_type, item.position))
        if select is not None:
            self.position_table.selection_set(str(select))
            self.position_table.see(str(select))

    def _edit_selected(self):
        selected = self.position_table.selection()
        if selected:
            self._edit_position(int(selected[0]))

    def _remove_selected(self):
        if self._position_editor_open():
            return
        selected = self.position_table.selection()
        if selected:
            del self.positions[int(selected[0])]
            self._show_positions()

    def _position_editor_open(self):
        dialog = self._position_dialog
        if dialog is None:
            return False
        dialog.lift()
        dialog.focus_lastfor().focus_set()
        return True

    def _edit_position(self, index):
        if self._position_editor_open():
            return
        papers = self._selected_papers()
        if not papers:
            self._set_error('papers')
            return
        self.status.set('')
        item = AuditPosition(papers[0] if len(papers) == 1 else '', '', '') if index is None else self.positions[index]
        dialog = tk.Toplevel(self)
        self._position_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._position_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.add_position' if index is None else 'audit_program.edit_position'))
        configure_dialog(dialog, self, size_dip=(740, 535))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, minsize=self._px(12))
        body.columnconfigure(2, weight=1)
        values = {name: tk.StringVar(dialog, value=getattr(item, name)) for name in _POSITION}
        paper = self._entry(body, 'working_paper', values['working_paper'], 0, 0, choices=papers, readonly=True)
        paper.grid(columnspan=3)
        for offset, name in enumerate(_POSITION[1:]):
            col = 0 if offset % 2 == 0 else 2
            self._entry(body, name, values[name], 2 + 2 * (offset // 2), col,
                        choices=_RETURN_TYPES if name == 'return_type' else ())
        procedure = self._text_area(body, 'procedure', 8, colspan=3)
        procedure.insert('1.0', item.procedure)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=10, column=0, columnspan=3, sticky='w')

        def apply():
            position = AuditPosition(**{name: value.get() for name, value in values.items()},
                                     procedure=procedure.get('1.0', 'end-1c'))
            try:
                validate_position(position, self._selected_papers())
            except AuditDraftError:
                error.set(copy_text('audit_program.error.position'))
                return
            if index is None:
                self.positions.append(position)
            else:
                self.positions[index] = position
            self._show_positions(len(self.positions) - 1 if index is None else index)
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=11, column=0, columnspan=3, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.apply_position', apply, primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        paper.focus_set()


class AuditProgramWindow(_AuditProgramLayout, _AuditProgramPositions, tk.Toplevel):
    def __init__(self, root, close):
        super().__init__(root)
        self.title(copy_text('tools.audit_program'))
        self.scale = configure_dialog(self, root, size_dip=(990, 650))
        self._close = close
        self.protocol('WM_DELETE_WINDOW', self._close_requested)
        self.status = tk.StringVar(self)
        self.fields = {name: tk.StringVar(self) for name in _HEADER}
        self.positions = []
        self._position_dialog = None
        self._paper_order = ()

        shell = ttk.Frame(self, padding=self._px(16), style='SPT.Card.TFrame')
        shell.pack(fill='both', expand=True)
        ttk.Label(shell, text=copy_text('audit_program.scope'),
                  style='SPT.Caption.TLabel', wraplength=self._px(490)).pack(anchor='w')
        footer = ttk.Frame(shell, style='SPT.Card.TFrame')
        footer.pack(side='bottom', fill='x', pady=(self._px(10), 0))
        ttk.Label(footer, textvariable=self.status, style='SPT.TLabel',
                  wraplength=self._px(490)).pack(anchor='w')
        buttons = ttk.Frame(footer, style='SPT.Card.TFrame')
        buttons.pack(fill='x', pady=(self._px(6), 0))
        self._button(buttons, 'audit_program.open_draft', self._open_draft).pack(side='left', padx=(0, self._px(8)))
        self._button(buttons, 'audit_program.open_case', self._open_case).pack(side='left')
        self._button(buttons, 'audit_program.save', self._save, primary=True).pack(side='right')

        notebook = ttk.Notebook(shell)
        notebook.pack(fill='both', expand=True, pady=(self._px(10), 0))
        self._make_case_tab(self._tab(notebook, 'audit_program.tab.case'))
        self._make_positions_tab(self._tab(notebook, 'audit_program.tab.positions'))
        self._make_notes_tab(self._tab(notebook, 'audit_program.tab.notes'))
        notebook.enable_traversal()
        self._populate(AuditDraft())

    def _snapshot(self):
        return AuditDraft(
            **{name: value.get() for name, value in self.fields.items()},
            working_papers=self._selected_papers(), positions=tuple(self.positions),
            **{name: box.get('1.0', 'end-1c') for name, box in self.notes.items()},
        )

    def _populate(self, draft):
        for name, value in self.fields.items():
            value.set(getattr(draft, name))
        self._paper_order = draft.working_papers
        self.paper_list.selection_clear(0, 'end')
        for paper in draft.working_papers:
            self.paper_list.selection_set(WORKING_PAPERS.index(paper))
        self.positions[:] = draft.positions
        self._show_positions()
        for name, box in self.notes.items():
            box.delete('1.0', 'end')
            box.insert('1.0', getattr(draft, name))
        self._baseline = draft

    def _set_error(self, code):
        self.status.set(copy_text(_ERRORS[code]))

    def allow_discard(self):
        if self._position_editor_open():
            return False
        return self._snapshot() == self._baseline or messagebox.askyesno(
            self.title(), copy_text('audit_program.discard'), parent=self, default='no')

    def _close_requested(self):
        if self.allow_discard():
            self._close()

    def _filetypes(self):
        return ((copy_text('audit_program.filetype'), '*.json'),)

    def _open_draft(self):
        if self._position_editor_open():
            return
        path = filedialog.askopenfilename(parent=self, title=copy_text('audit_program.open_draft'),
                                          filetypes=self._filetypes())
        if not path:
            return
        try:
            draft = load_draft(Path(path))
        except (OSError, AuditDraftError):
            self.status.set(copy_text('audit_program.error.file'))
            return
        if self.allow_discard():
            self._populate(draft)
            self.status.set(copy_text('audit_program.loaded'))

    def _save(self):
        if self._position_editor_open():
            return
        draft = self._snapshot()
        try:
            validate_draft(draft)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        path = filedialog.asksaveasfilename(parent=self, title=copy_text('audit_program.save_local'),
                                            filetypes=self._filetypes(), defaultextension='.json',
                                            initialfile='audit-program.json')
        if not path:
            return
        try:
            save_draft(Path(path), draft)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        except (OSError, ValueError):
            self.status.set(copy_text('audit_program.error.save'))
            return
        self._paper_order = draft.working_papers
        self._baseline = draft
        self.status.set(copy_text('audit_program.saved'))

    def _open_case(self):
        try:
            url = validate_case_url(self.fields['case_url'].get())
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        try:
            opened = webbrowser.open(url)
        except (OSError, webbrowser.Error):
            opened = False
        self.status.set('' if opened else copy_text('audit_program.error.browser'))
