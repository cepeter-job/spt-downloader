"""Native editor for an operator-owned, local Program Pemeriksaan draft."""

from dataclasses import replace
from datetime import date
from pathlib import Path
import re
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk

from .audit_program import (
    AuditDocument, AuditDraft, AuditDraftError, AuditPosition, draft_to_record,
    duplicate_position_key, load_packet_draft, load_template, reconcile_draft_catalog,
    save_draft, save_template, validate_case_url, validate_document, validate_draft,
    validate_position, validate_return_type, validate_template, working_paper_spec,
)
from .audit_program_catalog import AuditCatalogError, load_bundled_catalog
from .ui_copy import copy_text, format_text
from .ui_theme import configure_dialog, dip_to_px


_HEADER = ('case_url', 'document_version', 'purpose', 'period_start', 'period_end')
_PLAN = ('working_paper', 'return_type', 'position')
_ERRORS = {
    'case': 'audit_program.error.case',
    'version': 'audit_program.error.version',
    'purpose': 'audit_program.error.purpose',
    'period': 'audit_program.error.period',
    'papers': 'audit_program.error.papers',
    'position': 'audit_program.error.position',
    'code': 'audit_program.error.code',
    'position_format': 'audit_program.error.position_format',
    'mapping': 'audit_program.error.mapping',
    'duplicate': 'audit_program.error.duplicate',
    'document': 'audit_program.error.document',
    'size': 'audit_program.error.size',
    'text': 'audit_program.error.text',
}


class _AuditProgramCatalog:
    """Own caption choices and stable-code reconciliation for the catalog."""

    def _working_papers(self):
        return tuple(self._catalog['working_papers'].values())

    def _normal_version_caption(self):
        versions = self._catalog['document_versions']
        return versions['Normal'] if 'Normal' in versions else next(iter(versions.values()))

    def _purpose_caption(self):
        return self._catalog['audit_purposes'].get(
            'COMPLIANCE', copy_text('audit_program.purpose.compliance'))

    def _return_types(self):
        return tuple(self._catalog['return_sheet_types'].values())

    def _return_type_caption(self, value):
        """Display one stored return type: a canonical code maps back to its
        catalog caption, an already-stored caption stays unchanged."""
        returns = self._catalog['return_sheet_types']
        return returns.get(value, value)

    def _return_types_for(self, paper):
        """Return the return-type captions the working paper's spec allows.

        An unrestricted spec (``allowed_return_types is None``) keeps every
        catalog return type; a restricted spec keeps only its allowed codes.
        """
        returns = self._catalog['return_sheet_types']
        try:
            spec = working_paper_spec(paper, self._catalog)
        except AuditDraftError:
            return tuple(returns.values())
        allowed = spec.allowed_return_types
        if allowed is None:
            return self._return_types()
        return tuple(caption for code, caption in returns.items() if code in allowed)

    def _methods(self):
        return tuple(self._catalog['methods'].values())

    def _techniques(self):
        return tuple(self._catalog['techniques'].values())

    def _technique_selection(self, value):
        captions = self._catalog['techniques']
        options = set(captions.values())
        selected = set()
        for token in re.split(r'[;\n]+', value):
            token = token.strip()
            if token in captions:
                selected.add(captions[token])
            elif token in options:
                selected.add(token)
        return selected

    def _supported_versions(self):
        # Until amendment profiles exist, only the Normal version is offered;
        # every live path already refuses Perubahan/Perubahan Selanjutnya.
        return (self._normal_version_caption(),)

    def _configure_catalog_choices(self):
        self.version_entry.configure(values=self._supported_versions())
        self.purpose_entry.configure(values=(self._purpose_caption(),))

    def _lock_catalog_recovery_controls(self):
        for widget in (self.template_button, self.load_template_button, self.sync_button,
                       self.post_button, self.add_button, self.edit_button, self.remove_button,
                       self.edit_uraian_button, self.document_add_button,
                       self.document_edit_button, self.document_remove_button):
            widget.state(['disabled'])

    def _release_catalog_recovery_controls(self):
        for widget in (self.template_button, self.load_template_button, self.sync_button,
                       self.post_button, self.add_button, self.document_add_button):
            widget.state(['!disabled'])
        self._update_position_selection()
        self._update_uraian_selection()
        self._update_document_selection()

    def _catalog_is_complete(self, entries, previous):
        try:
            reconcile_draft_catalog(AuditDraft(document_version='', purpose=''), previous, entries)
        except AuditCatalogError:
            return False
        return True

    def set_catalog(self, entries):
        """Reconcile caption choices by stable code after a verified refresh."""
        old_catalog = self._draft_catalog
        if self._catalog_recovery:
            if not self._catalog_is_complete(entries, old_catalog):
                self.status.set(copy_text('audit_program.error.catalog'))
                return False
            self._catalog = entries
            self._configure_catalog_choices()
            self.status.set(copy_text('audit_program.catalog_recovery'))
            return False
        current = self._snapshot()
        try:
            migrated = reconcile_draft_catalog(current, old_catalog, entries)
            baseline = reconcile_draft_catalog(self._baseline, old_catalog, entries)
        except AuditCatalogError:
            self._invalidate_loaded()
            if not self._catalog_is_complete(entries, old_catalog):
                self.status.set(copy_text('audit_program.error.catalog'))
                return False
            self._catalog = entries
            self._configure_catalog_choices()
            self._catalog_recovery = True
            self._lock_catalog_recovery_controls()
            self.status.set(copy_text('audit_program.catalog_recovery'))
            return False
        if not migrated.working_papers and not self._live_loaded:
            migrated = replace(migrated, working_papers=tuple(entries['working_papers'].values()))
        self._catalog = entries
        self._draft_catalog = entries
        self._catalog_recovery = False
        self._configure_catalog_choices()
        self._populate(migrated)
        self._baseline = baseline
        return True

    def _reload_catalog(self):
        if self._catalog_loader is None:
            return True
        try:
            entries = self._catalog_loader()
        except (OSError, ValueError):
            self.status.set(copy_text('audit_program.error.catalog'))
            return False
        return self.set_catalog(entries)

    def _confirm_catalog_recovery(self):
        if not self._catalog_recovery:
            return True
        if messagebox.askyesno(self.title(), copy_text('audit_program.catalog_confirm'),
                               parent=self, default='no'):
            return True
        self.status.set(copy_text('audit_program.catalog_recovery'))
        return False


class _AuditProgramSectionNav:
    """Left-side section navigator for the Audit Program notebook."""

    def _make_section_nav(self, parent):
        sidebar = tk.Frame(parent, bg='SystemWindow', bd=1, relief='solid',
                           highlightthickness=0)
        sidebar.pack(side='left', fill='y', padx=(0, self._px(10)))
        inner = tk.Frame(sidebar, bg='SystemWindow', highlightthickness=0, bd=0)
        inner.pack(fill='both', expand=True, padx=self._px(8), pady=self._px(8))
        self._section_sidebar = sidebar
        self._section_buttons = []
        self._section_accents = []
        for index in range(self.notebook.index('end')):
            label = self.notebook.tab(index, 'text')
            row = tk.Frame(inner, bg='SystemWindow', highlightthickness=0, bd=0)
            row.pack(fill='x', pady=(0, self._px(2)))
            accent = tk.Frame(row, bg='SystemWindow', width=self._px(4),
                              highlightthickness=0, bd=0)
            accent.pack(side='left', fill='y')
            accent.pack_propagate(False)
            button = tk.Button(
                row, text=label, anchor='w', justify='left', font='SPTBody',
                relief='flat', borderwidth=0, highlightthickness=0,
                background='SystemWindow', foreground='SystemWindowText',
                activebackground='#eff6ff', activeforeground='#1d4ed8',
                disabledforeground='#6b7280',
                padx=self._px(10), pady=self._px(8), wraplength=self._px(220),
                cursor='hand2', command=lambda index=index: self.notebook.select(index))
            button.pack(side='left', fill='x', expand=True)
            button.bind('<Up>', lambda _e, i=index: self._focus_section_nav(i - 1))
            button.bind('<Down>', lambda _e, i=index: self._focus_section_nav(i + 1))
            self._section_buttons.append(button)
            self._section_accents.append(accent)
        self.notebook.bind('<<NotebookTabChanged>>', self._update_section_nav, add='+')
        self._update_section_nav()

    def _focus_section_nav(self, index):
        buttons = self._section_buttons
        if not buttons:
            return 'break'
        index = max(0, min(index, len(buttons) - 1))
        target = buttons[index]
        if str(target.cget('state')) != 'disabled':
            target.focus_set()
        return 'break'

    def _update_section_nav(self, _event=None):
        selected = self.notebook.select()
        for index, button in enumerate(self._section_buttons):
            chosen = self.notebook.tabs()[index] == selected
            disabled = str(button.cget('state')) == 'disabled'
            button.configure(
                background='#dbeafe' if chosen else 'SystemWindow',
                foreground=('#93c5fd' if disabled else '#1d4ed8') if chosen else (
                    '#9ca3af' if disabled else 'SystemWindowText'),
                activebackground='#dbeafe' if chosen else '#eff6ff',
                activeforeground='#1d4ed8' if chosen else 'SystemWindowText',
                font='SPTLabel' if chosen else 'SPTBody',
                relief='flat', borderwidth=0)
            accent = self._section_accents[index]
            if chosen:
                accent.configure(background='#93c5fd' if disabled else '#1d4ed8')
            else:
                accent.configure(background='SystemWindow')


class _AuditProgramLayout:
    """Build the section navigator, form fields and shared editor widgets."""

    def _px(self, dip):
        return dip_to_px(dip, self.scale)

    def _tab(self, notebook, key):
        panel = ttk.Frame(notebook, padding=self._px(12), style='SPT.Card.TFrame')
        notebook.add(panel, text=copy_text(key))
        return panel

    def _button(self, parent, key, action, *, primary=False):
        style = 'SPT.Tools.Primary.TButton' if primary else 'SPT.Tools.TButton'
        return ttk.Button(parent, text=copy_text(key), style=style, command=action)

    def _entry(self, parent, name, value, row, col, *, choices=(), readonly=False,
               label_key=None):
        ttk.Label(parent, text=copy_text(label_key or f'audit_program.field.{name}'),
                  style='SPT.TLabel').grid(
            row=row, column=col, sticky='w', pady=(self._px(6), 0))
        if choices:
            entry = ttk.Combobox(parent, values=choices, textvariable=value, width=16,
                                 state='readonly' if readonly else 'normal')
        else:
            entry = ttk.Entry(parent, textvariable=value, width=16, style='SPT.TEntry')
            if readonly:
                entry.state(['readonly'])
        entry.grid(row=row + 1, column=col, sticky='ew')
        return entry

    def _multi_select(self, parent, label_key, options, selected, row, col, *, height=4):
        ttk.Label(parent, text=copy_text(label_key), style='SPT.TLabel').grid(
            row=row, column=col, sticky='w', pady=(self._px(6), 0))
        frame = ttk.Frame(parent, style='SPT.Card.TFrame')
        frame.grid(row=row + 1, column=col, sticky='ew')
        frame.columnconfigure(0, weight=1)
        listbox = tk.Listbox(frame, width=1, height=height, selectmode='multiple',
                             exportselection=False, font='SPTBody')
        vertical = ttk.Scrollbar(frame, command=listbox.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=listbox.xview)
        listbox.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        for index, option in enumerate(options):
            listbox.insert('end', option)
            if option in selected:
                listbox.selection_set(index)
        listbox.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        return listbox

    def _make_case_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        panel.columnconfigure(2, weight=1)
        panel.columnconfigure(1, minsize=self._px(12))
        url = self._entry(panel, 'case_url', self.fields['case_url'], 0, 0)
        url.grid(columnspan=3)
        self.version_entry = self._entry(panel, 'document_version', self.fields['document_version'], 2, 0,
                                         choices=self._supported_versions(), readonly=True)
        self.purpose_entry = self._entry(panel, 'purpose', self.fields['purpose'], 2, 2,
                                         choices=(self._purpose_caption(),))
        self.period_start_entry = self._entry(panel, 'period_start', self.fields['period_start'], 4, 0,
                                              readonly=True)
        self.period_end_entry = self._entry(panel, 'period_end', self.fields['period_end'], 4, 2,
                                            readonly=True)
        self._case_inputs = (url, self.version_entry, self.purpose_entry,
                             self.period_start_entry, self.period_end_entry)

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

    def _snapshot(self):
        return AuditDraft(
            **{name: value.get() for name, value in self.fields.items()},
            working_papers=self._selected_papers(), positions=tuple(self.positions),
            documents_to_borrow=tuple(self.documents),
            **{name: box.get('1.0', 'end-1c') for name, box in self.notes.items()},
        )

    def _populate(self, draft):
        for name, value in self.fields.items():
            value.set(getattr(draft, name))
        self._paper_order = draft.working_papers
        paper_state = str(self.paper_list.cget('state'))
        self.paper_list.configure(state='normal')
        self.paper_list.delete(0, 'end')
        papers = self._working_papers()
        self.paper_list.insert('end', *papers)
        self.paper_list.selection_clear(0, 'end')
        for paper in draft.working_papers:
            self.paper_list.selection_set(papers.index(paper))
        self.paper_list.configure(state=paper_state)
        self.positions[:] = draft.positions
        self._show_positions()
        for name, box in self.notes.items():
            box_state = str(box.cget('state'))
            box.configure(state='normal')
            box.delete('1.0', 'end')
            box.insert('1.0', getattr(draft, name))
            box.configure(state=box_state)
        self._populate_documents(draft)
        self._baseline = draft

    def _set_error(self, code):
        self.status.set(copy_text(_ERRORS[code]))

    def _set_loading(self, active):
        self._load_active = active
        state = ['disabled'] if active else ['!disabled']
        for widget in (self.template_button, self.load_template_button,
                       self.load_button, self.sync_button, self.post_button):
            widget.state(state)
        for widget in self._case_inputs:
            widget.state(state)
        self.notebook.state(state)
        for button in self._section_buttons:
            button.configure(state='disabled' if active else 'normal')
        if hasattr(self, '_section_accents'):
            self._update_section_nav()
        self.paper_list.configure(state='disabled')
        self.position_table.state(state)
        self.uraian_table.state(state)
        self.document_table.state(state)
        for box in self.notes.values():
            box.configure(state='disabled' if active else 'normal')
        if active:
            for widget in (self.add_button, self.edit_button, self.remove_button,
                           self.edit_uraian_button, self.document_add_button,
                           self.document_edit_button, self.document_remove_button):
                widget.state(['disabled'])
            self.save_button.state(['disabled'])
            self.post_button.state(['disabled'])
            self.stop_button.state(['!disabled'])
            self.stop_button.pack(side='left', padx=(self._px(8), 0))
        else:
            self.stop_button.pack_forget()
            self.add_button.state(['!disabled'])
            self.document_add_button.state(['!disabled'])
            self.save_button.state(['!disabled'] if self._live_loaded else ['disabled'])
            self.post_button.state(['!disabled'] if self._live_loaded else ['disabled'])
            self._update_position_selection()
            self._update_uraian_selection()
            self._update_document_selection()
        if self._catalog_recovery:
            self._lock_catalog_recovery_controls()


class _AuditProgramSections:
    """Build the notes and informational section tabs."""

    def _make_business_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.section.local_note'),
                  style='SPT.TLabel', wraplength=self._px(640)).grid(
            row=0, column=0, sticky='nw')
        self.notes['business_process'] = self._text_area(panel, 'business_process', 1)

    def _make_general_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.section.general_note'),
                  style='SPT.TLabel', wraplength=self._px(640)).grid(
            row=0, column=0, sticky='nw')

    def _make_attachments_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.section.attachments_note'),
                  style='SPT.TLabel', wraplength=self._px(640)).grid(
            row=0, column=0, sticky='nw', pady=(0, self._px(8)))
        self.notes['attachments'] = self._text_area(panel, 'attachments', 1, colspan=1)


class _AuditProgramDocuments:
    """Manage the borrow-document rows on the Rencana Peminjaman tab."""

    def _make_borrow_tab(self, panel):
        self.documents = []
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.field.documents_to_borrow'),
                  style='SPT.TLabel').grid(row=0, column=0, sticky='w')
        table_frame = ttk.Frame(panel, style='SPT.Card.TFrame')
        table_frame.grid(row=1, column=0, sticky='nsew', pady=(self._px(6), 0))
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        self.document_table = ttk.Treeview(
            table_frame, columns=('document', 'remark'), show='headings',
            selectmode='browse', style='SPT.Dialog.Treeview', height=6)
        for name, width in (('document', 380), ('remark', 220)):
            self.document_table.heading(
                name, text=copy_text(f'audit_program.borrow.{name}'))
            self.document_table.column(name, width=self._px(width),
                                       minwidth=self._px(100))
        vertical = ttk.Scrollbar(table_frame, command=self.document_table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient='horizontal',
                                   command=self.document_table.xview)
        self.document_table.configure(yscrollcommand=vertical.set,
                                      xscrollcommand=horizontal.set)
        self.document_table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        buttons = ttk.Frame(panel, style='SPT.Card.TFrame')
        buttons.grid(row=2, column=0, sticky='w', pady=(self._px(8), 0))
        self.document_add_button = self._button(
            buttons, 'audit_program.borrow.add', lambda: self._edit_document(None))
        self.document_add_button.pack(side='left')
        self.document_edit_button = self._button(
            buttons, 'audit_program.borrow.edit', self._edit_selected_document)
        self.document_edit_button.pack(side='left', padx=self._px(8))
        self.document_remove_button = self._button(
            buttons, 'audit_program.borrow.remove', self._remove_selected_document)
        self.document_remove_button.pack(side='left')

        def update_selection(_event=None):
            enabled = (bool(self.document_table.selection())
                       and not self._catalog_recovery and not self._load_active)
            state = ['!disabled'] if enabled else ['disabled']
            self.document_edit_button.state(state)
            self.document_remove_button.state(state)

        self._update_document_selection = update_selection
        self.document_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()

    def _populate_documents(self, draft):
        self.documents[:] = list(draft.documents_to_borrow)
        self._show_documents()

    def _show_documents(self, select=None):
        self.document_table.delete(*self.document_table.get_children())
        for index, item in enumerate(self.documents):
            self.document_table.insert('', 'end', iid=str(index),
                                       values=(item.document, item.remark))
        if select is not None:
            self.document_table.selection_set(str(select))
            self.document_table.see(str(select))

    def _edit_selected_document(self):
        selected = self.document_table.selection()
        if selected:
            self._edit_document(int(selected[0]))

    def _remove_selected_document(self):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        selected = self.document_table.selection()
        if selected:
            del self.documents[int(selected[0])]
            self._show_documents()

    def _edit_document(self, index):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        self.status.set('')
        item = AuditDocument() if index is None else self.documents[index]
        dialog = tk.Toplevel(self)
        self._document_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._document_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.borrow.add' if index is None
                               else 'audit_program.borrow.edit'))
        configure_dialog(dialog, self, size_dip=(620, 300))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        values = {name: tk.StringVar(dialog, value=getattr(item, name))
                  for name in ('document', 'remark')}
        document_entry = self._entry(body, 'document', values['document'], 0, 0,
                                     label_key='audit_program.borrow.document')
        document_entry.grid(columnspan=2)
        remark_entry = self._entry(body, 'remark', values['remark'], 2, 0,
                                   label_key='audit_program.borrow.remark')
        remark_entry.grid(columnspan=2)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=4, column=0, columnspan=2, sticky='w')

        def apply():
            document = AuditDocument(document=values['document'].get(),
                                     remark=values['remark'].get())
            try:
                validate_document(document)
            except AuditDraftError:
                error.set(copy_text('audit_program.error.document'))
                return
            if index is None:
                self.documents.append(document)
            else:
                self.documents[index] = document
            self._show_documents(len(self.documents) - 1 if index is None else index)
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=5, column=0, columnspan=2, sticky='e',
                      pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.borrow.apply', apply,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        document_entry.focus_set()


class _AuditProgramPositions:
    """Manage selected working papers and the Pos-pos SPT tab."""

    def _make_positions_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.field.working_paper'),
                  style='SPT.Label.TLabel').grid(row=0, column=0, sticky='w')
        papers = ttk.Frame(panel, style='SPT.Card.TFrame')
        papers.grid(row=1, column=0, sticky='nsew', pady=(self._px(6), self._px(10)))
        papers.columnconfigure(0, weight=1)
        papers.rowconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        self.paper_list = tk.Listbox(papers, width=1, height=4, selectmode='multiple',
                                     exportselection=False, font='SPTBody')
        vertical = ttk.Scrollbar(papers, command=self.paper_list.yview)
        horizontal = ttk.Scrollbar(papers, orient='horizontal', command=self.paper_list.xview)
        self.paper_list.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.paper_list.insert('end', *self._working_papers())
        self.paper_list.configure(state='disabled')
        self.paper_list.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        table_frame = ttk.Frame(panel, style='SPT.Card.TFrame')
        table_frame.grid(row=2, column=0, sticky='nsew')
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        panel.rowconfigure(2, weight=2)
        names = _PLAN
        self.position_table = ttk.Treeview(
            table_frame, columns=names, show='headings', selectmode='browse',
            style='SPT.Dialog.Treeview')
        for name, width in zip(names, (340, 180, 300), strict=True):
            self.position_table.heading(name, text=copy_text(f'audit_program.field.{name}'))
            self.position_table.column(name, width=self._px(width), minwidth=self._px(100))
        vertical = ttk.Scrollbar(table_frame, command=self.position_table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient='horizontal',
                                   command=self.position_table.xview)
        self.position_table.configure(yscrollcommand=vertical.set,
                                      xscrollcommand=horizontal.set)
        self.position_table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        row = ttk.Frame(panel, style='SPT.Card.TFrame')
        row.grid(row=3, column=0, sticky='w', pady=(self._px(8), 0))
        self.add_button = self._button(row, 'audit_program.add_position',
                                       lambda: self._edit_position(None))
        self.add_button.pack(side='left')
        self.edit_button = self._button(row, 'audit_program.edit_position', self._edit_selected)
        self.edit_button.pack(side='left', padx=self._px(8))
        self.remove_button = self._button(row, 'audit_program.remove_position',
                                          self._remove_selected)
        self.remove_button.pack(side='left')

        def update_selection(_event=None):
            enabled = (bool(self.position_table.selection()) and not self._catalog_recovery
                       and not self._load_active)
            state = ['!disabled'] if enabled else ['disabled']
            self.edit_button.state(state)
            self.remove_button.state(state)

        self._update_position_selection = update_selection
        self.position_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()

    def _selected_papers(self):
        selected = tuple(self.paper_list.get(index) for index in self.paper_list.curselection())
        return tuple(paper for paper in self._paper_order if paper in selected) + tuple(
            paper for paper in selected if paper not in self._paper_order)

    def _show_positions(self, select=None):
        self.position_table.delete(*self.position_table.get_children())
        for index, item in enumerate(self.positions):
            self.position_table.insert(
                '', 'end', iid=str(index),
                values=(item.working_paper, self._return_type_caption(item.return_type),
                        item.position))
        if select is not None:
            self.position_table.selection_set(str(select))
            self.position_table.see(str(select))
        self._show_uraian(select)

    def _edit_selected(self):
        selected = self.position_table.selection()
        if selected:
            self._edit_position(int(selected[0]))

    def _remove_selected(self):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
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

    def _editor_dialog_open(self):
        if self._position_editor_open() or self._uraian_editor_open():
            return True
        dialog = self._document_dialog
        if dialog is None:
            return False
        dialog.lift()
        dialog.focus_lastfor().focus_set()
        return True

    def _edit_position(self, index):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        papers = self._selected_papers()
        if not papers:
            self._set_error('papers')
            return
        self.status.set('')
        item = (AuditPosition(papers[0] if len(papers) == 1 else '', '', '')
                if index is None else self.positions[index])
        dialog = tk.Toplevel(self)
        self._position_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._position_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.add_position' if index is None
                               else 'audit_program.edit_position'))
        configure_dialog(dialog, self, size_dip=(620, 330))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        values = {name: tk.StringVar(dialog, value=getattr(item, name)) for name in _PLAN}
        # A stored return-type code displays as its catalog caption; Terapkan
        # resolves the choice back to the canonical code before storing it.
        values['return_type'].set(self._return_type_caption(item.return_type))
        paper = self._entry(body, 'working_paper', values['working_paper'], 0, 0,
                            choices=papers, readonly=True)
        return_entry = self._entry(body, 'return_type', values['return_type'], 2, 0,
                                   choices=self._return_types_for(values['working_paper'].get()),
                                   readonly=True)

        def update_return_types(_event=None):
            return_entry.configure(values=self._return_types_for(values['working_paper'].get()))

        paper.bind('<<ComboboxSelected>>', update_return_types)
        self._entry(body, 'position', values['position'], 4, 0)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=6, column=0, sticky='w')

        def apply():
            position = replace(
                item,
                working_paper=values['working_paper'].get(),
                return_type=values['return_type'].get(),
                position=values['position'].get(),
            )
            try:
                validate_position(position, self._selected_papers(), catalog=self._catalog)
            except AuditDraftError as failed:
                error.set(copy_text(_ERRORS.get(str(failed), 'audit_program.error.position')))
                return
            # Store the canonical catalog code, never the displayed caption;
            # the tables map the code back to its caption for display.
            position = replace(
                position,
                return_type=validate_return_type(
                    position.return_type, position.working_paper, catalog=self._catalog))
            key = duplicate_position_key(position, self._catalog)
            if any(other_index != index
                   and duplicate_position_key(other, self._catalog) == key
                   for other_index, other in enumerate(self.positions)):
                error.set(copy_text('audit_program.error.duplicate'))
                return
            if index is None:
                self.positions.append(position)
            else:
                self.positions[index] = position
            self._show_positions(len(self.positions) - 1 if index is None else index)
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=7, column=0, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.apply_position', apply,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        paper.focus_set()


class _AuditProgramUraian:
    """Manage the description rows on the Program Uraian tab."""

    _COLUMNS = ('working_paper', 'return_type', 'position', 'objective',
                'method', 'technique', 'procedure', 'assignee')

    def _make_uraian_tab(self, panel):
        panel.rowconfigure(0, weight=1)
        panel.columnconfigure(0, weight=1)
        table_frame = ttk.Frame(panel, style='SPT.Card.TFrame')
        table_frame.grid(row=0, column=0, sticky='nsew')
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        self.uraian_table = ttk.Treeview(
            table_frame, columns=self._COLUMNS, show='headings',
            selectmode='browse', style='SPT.Dialog.Treeview')
        widths = (300, 170, 240, 240, 160, 220, 240, 180)
        for name, width in zip(self._COLUMNS, widths, strict=True):
            self.uraian_table.heading(name, text=copy_text(f'audit_program.field.{name}'))
            self.uraian_table.column(name, width=self._px(width), minwidth=self._px(120))
        vertical = ttk.Scrollbar(table_frame, command=self.uraian_table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient='horizontal',
                                   command=self.uraian_table.xview)
        self.uraian_table.configure(yscrollcommand=vertical.set,
                                    xscrollcommand=horizontal.set)
        self.uraian_table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        row = ttk.Frame(panel, style='SPT.Card.TFrame')
        row.grid(row=1, column=0, sticky='w', pady=(self._px(8), 0))
        self.edit_uraian_button = self._button(
            row, 'audit_program.edit_uraian', self._edit_selected_uraian)
        self.edit_uraian_button.pack(side='left')

        def update_selection(_event=None):
            enabled = (bool(self.uraian_table.selection()) and not self._catalog_recovery
                       and not self._load_active)
            self.edit_uraian_button.state(['!disabled'] if enabled else ['disabled'])

        self._update_uraian_selection = update_selection
        self.uraian_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()

    def _show_uraian(self, select=None):
        self.uraian_table.delete(*self.uraian_table.get_children())
        for index, item in enumerate(self.positions):
            values = (item.working_paper, self._return_type_caption(item.return_type),
                      item.position, item.objective,
                      item.method, item.technique, item.procedure, item.assignee)
            self.uraian_table.insert('', 'end', iid=str(index), values=values)
        if select is not None:
            self.uraian_table.selection_set(str(select))
            self.uraian_table.see(str(select))

    def _edit_selected_uraian(self):
        selected = self.uraian_table.selection()
        if selected:
            self._edit_uraian(int(selected[0]))

    def _uraian_editor_open(self):
        dialog = self._uraian_dialog
        if dialog is None:
            return False
        dialog.lift()
        dialog.focus_lastfor().focus_set()
        return True

    def _edit_uraian(self, index):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        item = self.positions[index]
        dialog = tk.Toplevel(self)
        self._uraian_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._uraian_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.edit_uraian'))
        configure_dialog(dialog, self, size_dip=(740, 520))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, minsize=self._px(12))
        body.columnconfigure(2, weight=1)
        values = {name: tk.StringVar(dialog, value=getattr(item, name))
                  for name in ('objective', 'method', 'assignee')}
        objective = self._entry(body, 'objective', values['objective'], 0, 0)
        self._entry(body, 'method', values['method'], 0, 2, choices=self._methods())
        technique_choice = self._multi_select(
            body, 'audit_program.field.technique', self._techniques(),
            self._technique_selection(item.technique), 2, 0)
        self._entry(body, 'assignee', values['assignee'], 2, 2)
        procedure = self._text_area(body, 'procedure', 4, colspan=3)
        procedure.insert('1.0', item.procedure)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=6, column=0, columnspan=3, sticky='w')

        def apply():
            technique = '; '.join(
                technique_choice.get(position) for position in technique_choice.curselection())
            updated = replace(
                item,
                objective=values['objective'].get(),
                method=values['method'].get(),
                technique=technique,
                procedure=procedure.get('1.0', 'end-1c'),
                assignee=values['assignee'].get(),
            )
            try:
                validate_position(updated, self._selected_papers(), catalog=self._catalog)
            except AuditDraftError:
                error.set(copy_text('audit_program.error.uraian'))
                return
            self.positions[index] = updated
            self._show_positions(index)
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=7, column=0, columnspan=3, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.apply_position', apply,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        objective.focus_set()


class _AuditProgramLoadControl:
    """Own accepted/refused Stop and terminal receipt reconciliation."""

    def _stop_loading(self):
        if not self._load_active:
            return False
        accepted = False
        if self._stop_load is not None:
            try:
                accepted = self._stop_load() is True
            except (OSError, RuntimeError, ValueError):
                accepted = False
        self.stop_button.state(['disabled'])
        if not accepted:
            return False
        self.status.set(copy_text('audit_program.sync_stopping' if self._sync_active
                                  else 'audit_program.post_stopping' if self._post_active
                                  else 'audit_program.stopping'))
        self.discard_staged()
        return True

    def update_load(self, event):
        message = event.get('message')
        if event.get('type') != 'terminal':
            if isinstance(message, str):
                self.status.set(message)
            return None
        was_sync, was_post = self._sync_active, self._post_active
        self._sync_active = self._post_active = False
        self._set_loading(False)
        if was_post:
            self._finish_post(event, message)
        elif was_sync:
            self._finish_sync(event, message)
        else:
            self._finish_load(event, message)
        return self.status.get()

    def _finish_post(self, event, message):
        status = event.get('status')
        if status == 'COMPLETE':
            if self._post_draft is not None:
                self._paper_order = self._post_draft.working_papers
                self._baseline = self._post_draft
        elif status in ('PARTIAL', 'ERROR') or (
                status == 'CANCELLED' and self._post_confirmed):
            self._invalidate_loaded()
        self._post_draft = None
        self._post_confirmed = False
        if isinstance(message, str):
            self.status.set(message)

    def _finish_sync(self, event, message):
        if event.get('status') == 'COMPLETE':
            if self._reload_catalog():
                self.status.set(copy_text('audit_program.sync_complete'))
        elif isinstance(message, str):
            self.status.set(message)

    def _finish_load(self, event, message):
        if event.get('status') == 'COMPLETE':
            if not self.commit_loaded():
                self.discard_staged()
                self.status.set(copy_text('audit_program.error.commit'))
        else:
            self.discard_staged()
            if isinstance(message, str):
                self.status.set(message)


class _AuditProgramTemplates:
    """Save and load local JSON templates for the Audit Program editor."""

    def _save_template(self):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        draft = self._snapshot()
        try:
            validate_template(draft, catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        path = filedialog.asksaveasfilename(parent=self, title=copy_text('audit_program.save_template'),
                                            filetypes=self._filetypes(), defaultextension='.json',
                                            initialfile='audit-program-template.json')
        if not path:
            return
        try:
            save_template(Path(path), draft, catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        except (OSError, ValueError):
            self.status.set(copy_text('audit_program.error.save'))
            return
        self._paper_order = draft.working_papers
        self._baseline = draft
        self.status.set(copy_text('audit_program.template_saved'))

    def _load_template(self):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        path = filedialog.askopenfilename(parent=self, title=copy_text('audit_program.load_template'),
                                          filetypes=self._filetypes())
        if not path:
            return
        try:
            draft = load_template(Path(path), catalog=self._catalog)
        except AuditDraftError as error:
            code = str(error)
            if code in _ERRORS:
                self._set_error(code)
            else:
                self.status.set(copy_text('audit_program.error.template_load'))
            return
        except (OSError, ValueError):
            self.status.set(copy_text('audit_program.error.template_load'))
            return
        if not self.allow_discard():
            return
        self._invalidate_loaded()
        self._populate(draft)
        self.discard_staged()
        self.status.set(copy_text('audit_program.template_loaded'))


class _AuditProgramLoad:
    """Stage, verify and commit one live-loaded draft."""

    def _invalidate_loaded(self):
        self._live_loaded = False
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self.save_button.state(['disabled'])
        self.post_button.state(['disabled'])

    def _case_changed(self, *_args):
        if self._live_loaded and self.fields['case_url'].get() != self._loaded_case_url:
            self._invalidate_loaded()

    def _release_case_trace(self, event):
        if event.widget is not self:
            return
        try:
            self.fields['case_url'].trace_remove('write', self._case_trace)
        except tk.TclError:
            # The variable may already be gone during root teardown.
            pass

    def _save(self):
        if not self._live_loaded or self._load_active or self._editor_dialog_open():
            return
        draft = self._snapshot()
        if draft.case_url != self._loaded_case_url:
            self._invalidate_loaded()
            return
        try:
            validate_draft(draft, catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        path = filedialog.asksaveasfilename(parent=self, title=copy_text('audit_program.save_local'),
                                            filetypes=self._filetypes(), defaultextension='.json',
                                            initialfile='audit-program.json')
        if not path:
            return
        try:
            save_draft(Path(path), draft, catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        except (OSError, ValueError):
            self.status.set(copy_text('audit_program.error.save'))
            return
        self._paper_order = draft.working_papers
        self._baseline = draft
        self.status.set(copy_text('audit_program.saved'))

    def _load_live(self):
        if self._load_active or self._editor_dialog_open():
            return
        try:
            url = validate_case_url(self.fields['case_url'].get())
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        if self._catalog_recovery:
            if not self._confirm_catalog_recovery():
                return
        elif not self.allow_discard():
            return
        if self._start_load is None:
            self.status.set(copy_text('audit_program.error.start'))
            return
        self.status.set(copy_text('audit_program.loading'))
        try:
            started = self._start_load(url)
        except (OSError, RuntimeError, ValueError):
            started = False
        if not started:
            self.status.set(copy_text('audit_program.error.start'))
            return
        self.discard_staged()
        self._load_start_snapshot = self._snapshot()
        self._set_loading(True)

    def _sync_catalog(self):
        if self._load_active or self._catalog_recovery or self._editor_dialog_open():
            return
        try:
            url = validate_case_url(self.fields['case_url'].get())
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        if self._start_sync is None:
            self.status.set(copy_text('audit_program.error.sync_start'))
            return
        self.status.set(copy_text('audit_program.sync_loading'))
        try:
            started = self._start_sync(url)
        except (OSError, RuntimeError, ValueError):
            started = False
        if not started:
            self.status.set(copy_text('audit_program.error.sync_start'))
            return
        self._sync_active = True
        self._set_loading(True)

    def discard_staged(self):
        self._staged_draft = None
        self._staged_accepted = False
        self._staged_digest = None
        self._staged_overlay = None
        self._load_start_snapshot = None

    def stage_loaded(self, packet):
        try:
            draft = load_packet_draft(packet, catalog=self._catalog)
        except AuditDraftError:
            self.status.set(copy_text('audit_program.error.load'))
            return False
        self._staged_draft = draft
        self._staged_digest = packet.get('digest')
        self._staged_overlay = packet.get('overlay')
        self._staged_accepted = False
        return True

    def mark_staged_accepted(self):
        if self._staged_draft is not None:
            self._staged_accepted = True

    def commit_loaded(self):
        draft = self._staged_draft
        if draft is None or not self._staged_accepted:
            return False
        if (self._load_start_snapshot is not None
                and self._snapshot() != self._load_start_snapshot
                and not self.allow_discard()):
            self.discard_staged()
            return False
        self._live_loaded = False
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self._catalog_recovery = False
        self._draft_catalog = self._catalog
        self._populate(draft)
        self._live_loaded = True
        self._loaded_case_url = draft.case_url
        self._loaded_digest = self._staged_digest
        self._loaded_overlay = self._staged_overlay
        self.discard_staged()
        if not self._load_active:
            self.save_button.state(['!disabled'])
            self._release_catalog_recovery_controls()
        self.status.set(copy_text('audit_program.loaded_live'))
        return True


class _AuditProgramPosting:
    """Validate, start, and confirm one operator-reviewed Coretax posting."""

    def _post_coretax(self):
        if (self._load_active or self._catalog_recovery or self._editor_dialog_open()
                or not self._live_loaded):
            return
        draft = self._snapshot()
        if draft.case_url != self._loaded_case_url:
            self._invalidate_loaded()
            return
        if self._loaded_digest is None or self._loaded_overlay is None:
            # Without the live-load stale-write baseline the post cannot prove
            # it would not delete newer Coretax rows; fail closed.
            self._invalidate_loaded()
            return
        try:
            validate_draft(draft, catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(str(error))
            return
        if self._start_save is None:
            self.status.set(copy_text('audit_program.error.post_start'))
            return
        self.status.set(copy_text('audit_program.post_loading'))
        try:
            started = self._start_save(draft.case_url, self._loaded_digest,
                                       self._loaded_overlay)
        except (OSError, RuntimeError, ValueError):
            started = False
        if not started:
            self.status.set(copy_text('audit_program.error.post_start'))
            return
        self._post_draft = draft
        self._post_active = True
        self._post_confirmed = False
        self.discard_staged()
        self._set_loading(True)

    def _confirm_save(self, packet):
        if not self._post_active or self._post_draft is None:
            return {'confirm': False}
        draft = self._post_draft
        diff = packet['diff']
        body = format_text('audit_program.post_confirm_body',
                           case_url=draft.case_url, tin=packet['tin'],
                           taxpayer=packet['taxpayer'],
                           period_start=draft.period_start,
                           period_end=draft.period_end,
                           papers='; '.join(draft.working_papers),
                           positions=len(draft.positions))
        body += '\n\n' + copy_text('audit_program.post_confirm_drift',
                                   added=diff['added'], removed=diff['removed'],
                                   changed=diff['changed'])
        # Non-blocking pre-post checklist: counts only, never raw values, and
        # the confirm/cancel contract stays unchanged.
        body += '\n\n' + copy_text(
            'audit_program.post_confirm_checklist',
            incomplete_positions=sum(
                1 for position in draft.positions
                if not (position.method.strip() and position.procedure.strip()
                        and position.assignee.strip())),
            empty_papers=sum(
                1 for paper in draft.working_papers
                if not any(position.working_paper == paper
                           for position in draft.positions)),
            empty_borrow=0 if draft.documents_to_borrow else 1)
        body += '\n\n' + copy_text('audit_program.post_confirm_local')
        if not messagebox.askyesno(copy_text('audit_program.post_coretax'), body,
                                   parent=self, default='no'):
            return {'confirm': False}
        try:
            record = draft_to_record(draft, catalog=self._catalog)
        except AuditDraftError as error:
            code = str(error)
            if code in _ERRORS:
                self._set_error(code)
            else:
                self.status.set(copy_text('audit_program.error.save'))
            return {'confirm': False}
        self._post_confirmed = True
        return {'confirm': True, 'draft': record}


class AuditProgramWindow(_AuditProgramCatalog, _AuditProgramLayout, _AuditProgramSectionNav, _AuditProgramSections,
                         _AuditProgramDocuments, _AuditProgramPositions, _AuditProgramUraian,
                         _AuditProgramLoadControl, _AuditProgramPosting, _AuditProgramTemplates,
                         _AuditProgramLoad,
                         tk.Toplevel):
    def __init__(self, root, close, *, start_load=None, stop_load=None, start_sync=None,
                 start_save=None, catalog=None, catalog_loader=None, year=None):
        super().__init__(root)
        self.title(copy_text('tools.audit_program'))
        self.scale = configure_dialog(self, root, size_dip=(990, 650))
        self._close = close
        self._start_load = start_load
        self._stop_load = stop_load
        self._start_sync = start_sync
        self._start_save = start_save
        self._catalog = catalog or load_bundled_catalog()
        self._draft_catalog = self._catalog
        self._catalog_loader = catalog_loader
        self._load_active = False
        self._sync_active = False
        self._post_active = False
        self._post_draft = None
        self._post_confirmed = False
        self._live_loaded = False
        self._catalog_recovery = False
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self._staged_draft = None
        self._staged_accepted = False
        self._staged_digest = None
        self._staged_overlay = None
        self._load_start_snapshot = None
        self.protocol('WM_DELETE_WINDOW', self._close_requested)
        self.status = tk.StringVar(self)
        self.fields = {name: tk.StringVar(self) for name in _HEADER}
        self.notes = {}
        self.positions = []
        self.documents = []
        self._position_dialog = None
        self._uraian_dialog = None
        self._document_dialog = None
        self._paper_order = ()

        shell = ttk.Frame(self, padding=self._px(16), style='SPT.Card.TFrame')
        shell.pack(fill='both', expand=True)
        footer = ttk.Frame(shell, style='SPT.Card.TFrame')
        footer.pack(side='bottom', fill='x', pady=(self._px(10), 0))
        ttk.Label(footer, textvariable=self.status, style='SPT.TLabel',
                  wraplength=self._px(490)).pack(anchor='w')
        buttons = ttk.Frame(footer, style='SPT.Card.TFrame')
        buttons.pack(fill='x', pady=(self._px(6), 0))
        self.load_button = self._button(buttons, 'audit_program.load_live', self._load_live)
        self.load_button.pack(side='left', padx=(0, self._px(8)))
        self.template_button = self._button(buttons, 'audit_program.save_template', self._save_template)
        self.template_button.pack(side='left', padx=(0, self._px(8)))
        self.load_template_button = self._button(buttons, 'audit_program.load_template', self._load_template)
        self.load_template_button.pack(side='left', padx=(0, self._px(8)))
        self.sync_button = self._button(buttons, 'audit_program.sync_catalog', self._sync_catalog)
        self.sync_button.pack(side='left')
        self.stop_button = self._button(buttons, 'action.stop', self._stop_loading)
        self.save_button = self._button(buttons, 'audit_program.save', self._save, primary=True)
        self.save_button.state(['disabled'])
        self.save_button.pack(side='right')
        self.post_button = self._button(buttons, 'audit_program.post_coretax', self._post_coretax)
        self.post_button.state(['disabled'])
        self.post_button.pack(side='right', padx=(0, self._px(8)))

        style = ttk.Style(self)
        # The seven sections live in a left-side navigator. Keep the notebook
        # as the page container/API but remove its native top tab row.
        style.layout('SPT.Audit.TNotebook.Tab', [])
        style.layout('SPT.Audit.TNotebook', [('Notebook.client', {'sticky': 'nswe'})])
        style.configure('SPT.Audit.TNotebook', tabmargins=0)
        content = ttk.Frame(shell, style='SPT.Card.TFrame')
        content.pack(fill='both', expand=True, pady=(self._px(10), 0))
        self.notebook = ttk.Notebook(content, style='SPT.Audit.TNotebook')
        self._make_case_tab(self._tab(self.notebook, 'audit_program.tab.case'))
        self._make_business_tab(self._tab(self.notebook, 'audit_program.tab.business_process'))
        self._make_positions_tab(self._tab(self.notebook, 'audit_program.tab.positions'))
        self._make_general_tab(self._tab(self.notebook, 'audit_program.tab.general'))
        self._make_uraian_tab(self._tab(self.notebook, 'audit_program.tab.uraian'))
        self._make_borrow_tab(self._tab(self.notebook, 'audit_program.tab.borrow'))
        self._make_attachments_tab(self._tab(self.notebook, 'audit_program.tab.attachments'))
        self._make_section_nav(content)
        self.notebook.pack(side='left', fill='both', expand=True)
        self.notebook.enable_traversal()
        self._case_trace = self.fields['case_url'].trace_add('write', self._case_changed)
        self.bind('<Destroy>', self._release_case_trace, add='+')
        default_year = (str(year) if isinstance(year, (str, int))
                        and re.fullmatch(r'[0-9]{4}', str(year)) else str(date.today().year))
        self._populate(AuditDraft(
            document_version=self._normal_version_caption(),
            purpose=self._purpose_caption(),
            period_start=f'{default_year}-01',
            period_end=f'{default_year}-12',
            working_papers=self._working_papers(),
        ))

    def allow_discard(self):
        if self._editor_dialog_open():
            return False
        return (not self._catalog_recovery and self._snapshot() == self._baseline) or (
            messagebox.askyesno(self.title(), copy_text('audit_program.discard'),
                                parent=self, default='no'))

    def _close_requested(self):
        if self._load_active:
            self._stop_loading()
            return
        if self.allow_discard():
            self._close()

    def _filetypes(self):
        return ((copy_text('audit_program.filetype'), '*.json'),)
