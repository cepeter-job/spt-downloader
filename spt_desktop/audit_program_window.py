"""Native editor for an operator-owned, local Program Pemeriksaan draft."""

from dataclasses import replace
from datetime import date
from pathlib import Path
import contextlib
import re
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk

from .audit_program import (
    AuditDetail, AuditDocument, AuditDraft, AuditDraftError, AuditPosition, draft_to_record,
    duplicate_position_key, load_packet_draft, load_template, reconcile_draft_catalog,
    save_draft, save_template, validate_case_url, validate_detail, validate_document,
    validate_draft, validate_position, validate_return_type, validate_template,
    working_paper_spec,
)
from .audit_program_catalog import AuditCatalogError, load_bundled_catalog
from .audit_program_bulk import mark_duplicate_csv_rows, parse_positions_csv, suggest_positions
from .audit_program_state import AuditProgramEditorState, Phase
from .audit_program_suggest import suggest_from_resume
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
    'detail': 'audit_program.error.detail',
    'size': 'audit_program.error.size',
    'text': 'audit_program.error.text',
}
_IMPORT_ERRORS = {
    'header': 'audit_program.import.header',
    'columns': 'audit_program.import.columns',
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
            self._state.enter_recovery()
            self._apply_editor_state()
            self.status.set(copy_text('audit_program.catalog_recovery'))
            return False
        if not migrated.working_papers and not self._live_loaded:
            migrated = replace(migrated, working_papers=tuple(entries['working_papers'].values()))
        self._catalog = entries
        self._draft_catalog = entries
        self._state.exit_recovery()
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

    def _shadowed_entry(self, parent, name, value, *, columnspan=1):
        """One case input with a drop-shadow frame behind the entry box.

        Tk entries cannot style their own border with a shadow, so a dark
        frame is placed 2px right/down behind the entry; only the offset
        sliver stays visible.
        """
        ttk.Label(parent, text=copy_text(f'audit_program.field.{name}'),
                  style='SPT.TLabel').grid(
            row=0, column=0, sticky='w', pady=(self._px(6), 0))
        holder = ttk.Frame(parent, style='SPT.Card.TFrame')
        holder.columnconfigure(0, weight=1)
        entry = ttk.Entry(holder, textvariable=value, width=16, style='SPT.TEntry')
        entry.grid(row=0, column=0, sticky='ew',
                   padx=(0, self._px(3)), pady=(0, self._px(3)))
        shadow = tk.Frame(holder, background='#94a3b8', borderwidth=0,
                          highlightthickness=0)
        shadow.place(in_=entry, x=self._px(2), y=self._px(2),
                     relwidth=1.0, relheight=1.0)
        shadow.lower(entry)
        holder.grid(row=1, column=0, columnspan=columnspan, sticky='ew')
        return entry

    def _make_case_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        panel.columnconfigure(2, weight=1)
        panel.columnconfigure(1, minsize=self._px(12))
        url = self._shadowed_entry(panel, 'case_url', self.fields['case_url'],
                                   columnspan=3)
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
            detail_rows=tuple(self.details),
            **{name: box.get('1.0', 'end-1c') for name, box in self.notes.items()},
        )

    def _populate(self, draft):
        for name, value in self.fields.items():
            value.set(getattr(draft, name))
        self._paper_order = draft.working_papers
        with self._mutable_paper_selection() as paper_list:
            paper_list.delete(0, 'end')
            papers = self._working_papers()
            paper_list.insert('end', *papers)
            paper_list.selection_clear(0, 'end')
            for paper in draft.working_papers:
                paper_list.selection_set(papers.index(paper))
        self.positions[:] = draft.positions
        self._show_positions()
        for name, box in self.notes.items():
            box_state = str(box.cget('state'))
            box.configure(state='normal')
            box.delete('1.0', 'end')
            box.insert('1.0', getattr(draft, name))
            box.configure(state=box_state)
        self._populate_documents(draft)
        self._populate_details(draft)
        self._baseline = draft

    def _set_error(self, code):
        self.status.set(copy_text(_ERRORS[code]))

    def _allowed(self, action):
        """Sync the dialog flag, then ask the state machine for permission."""
        self._editor_dialog_open()
        return self._state.action_allowed(action)

    def _apply_editor_state(self):
        """Apply every control state owned by the Tk-free state machine."""
        state = self._state
        position_selected = bool(self.position_table.selection())
        for widget, control, selected in (
                (self.load_button, 'load', False),
                (self.sync_button, 'sync', False),
                (self.suggest_button, 'suggest', False),
                (self.template_button, 'template', False),
                (self.load_template_button, 'load_template', False),
                (self.save_button, 'save', False),
                (self.post_button, 'post', False),
                (self.add_button, 'add_position', False),
                (self.bulk_button, 'bulk_position', position_selected),
                (self.duplicate_button, 'duplicate_position', position_selected),
                (self.import_button, 'import_csv', False),
                (self.document_add_button, 'add_document', False),
                (self.detail_add_button, 'add_detail', False)):
            widget.state(
                ['!disabled'] if state.control_enabled(control, selected=selected)
                else ['disabled'])
        self.stop_button.state(
            ['!disabled'] if state.control_enabled('stop') else ['disabled'])
        if state.busy:
            self.stop_button.pack(side='left', padx=(self._px(8), 0))
        else:
            self.stop_button.pack_forget()
        editor_state = ['disabled'] if state.busy else ['!disabled']
        for widget in self._case_inputs:
            widget.state(editor_state)
        self.notebook.state(editor_state)
        # The paper listbox is display-only for its whole life (disabled at
        # creation); no phase changes that.
        for table in (self.position_table, self.uraian_table, self.document_table,
                      self.detail_table):
            table.state(editor_state)
        for box in self.notes.values():
            box.configure(state='normal' if state.control_enabled('notes') else 'disabled')
        for button in self._section_buttons:
            button.configure(state='disabled' if state.busy else 'normal')
        if hasattr(self, '_section_accents'):
            self._update_section_nav()
        self._update_position_selection()
        self._update_uraian_selection()
        self._update_document_selection()
        self._update_detail_selection()

    def _set_loading(self, active):
        if active:
            # Callers that need a specific busy phase (posting, syncing) set it
            # on the state machine before asking for the loading widgets.
            if self._state.phase is Phase.IDLE:
                self._state.begin_load()
        else:
            self._state.end_phase()
        self._apply_editor_state()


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
            enabled = self._state.control_enabled(
                'edit_document', selected=bool(self.document_table.selection()))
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
        if not self._allowed('remove_document'):
            return
        selected = self.document_table.selection()
        if selected:
            del self.documents[int(selected[0])]
            self._show_documents()

    def _edit_document(self, index):
        if not self._allowed('add_document' if index is None else 'edit_document'):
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


class _AuditProgramDetails:
    """Manage the Detail Tujuan, Teknik, dan Prosedur Pemeriksaan rows."""

    def _make_details_tab(self, panel):
        self.details = []
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.field.detail_rows'),
                  style='SPT.TLabel').grid(row=0, column=0, sticky='w')
        table_frame = ttk.Frame(panel, style='SPT.Card.TFrame')
        table_frame.grid(row=1, column=0, sticky='nsew', pady=(self._px(6), 0))
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)
        self.detail_table = ttk.Treeview(
            table_frame, columns=('purpose', 'technique', 'procedure'), show='headings',
            selectmode='browse', style='SPT.Dialog.Treeview', height=6)
        for name, width in (('purpose', 300), ('technique', 220), ('procedure', 220)):
            self.detail_table.heading(
                name, text=copy_text(f'audit_program.detail.{name}'))
            self.detail_table.column(name, width=self._px(width),
                                     minwidth=self._px(100))
        vertical = ttk.Scrollbar(table_frame, command=self.detail_table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient='horizontal',
                                   command=self.detail_table.xview)
        self.detail_table.configure(yscrollcommand=vertical.set,
                                    xscrollcommand=horizontal.set)
        self.detail_table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        buttons = ttk.Frame(panel, style='SPT.Card.TFrame')
        buttons.grid(row=2, column=0, sticky='w', pady=(self._px(8), 0))
        self.detail_add_button = self._button(
            buttons, 'audit_program.detail.add', lambda: self._edit_detail(None))
        self.detail_add_button.pack(side='left')
        self.detail_edit_button = self._button(
            buttons, 'audit_program.detail.edit', self._edit_selected_detail)
        self.detail_edit_button.pack(side='left', padx=self._px(8))
        self.detail_remove_button = self._button(
            buttons, 'audit_program.detail.remove', self._remove_selected_detail)
        self.detail_remove_button.pack(side='left')

        def update_selection(_event=None):
            enabled = self._state.control_enabled(
                'edit_detail', selected=bool(self.detail_table.selection()))
            state = ['!disabled'] if enabled else ['disabled']
            self.detail_edit_button.state(state)
            self.detail_remove_button.state(state)

        self._update_detail_selection = update_selection
        self.detail_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()

    def _populate_details(self, draft):
        self.details[:] = list(draft.detail_rows)
        self._show_details()

    def _show_details(self, select=None):
        self.detail_table.delete(*self.detail_table.get_children())
        for index, item in enumerate(self.details):
            self.detail_table.insert('', 'end', iid=str(index),
                                     values=(item.purpose, item.technique,
                                             item.procedure))
        if select is not None:
            self.detail_table.selection_set(str(select))
            self.detail_table.see(str(select))

    def _edit_selected_detail(self):
        selected = self.detail_table.selection()
        if selected:
            self._edit_detail(int(selected[0]))

    def _remove_selected_detail(self):
        if not self._allowed('remove_detail'):
            return
        selected = self.detail_table.selection()
        if selected:
            del self.details[int(selected[0])]
            self._show_details()

    def _edit_detail(self, index):
        if not self._allowed('add_detail' if index is None else 'edit_detail'):
            return
        self.status.set('')
        item = AuditDetail() if index is None else self.details[index]
        dialog = tk.Toplevel(self)
        self._detail_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._detail_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.detail.add' if index is None
                               else 'audit_program.detail.edit'))
        configure_dialog(dialog, self, size_dip=(620, 380))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        values = {name: tk.StringVar(dialog, value=getattr(item, name))
                  for name in ('purpose', 'procedure')}
        purpose_entry = self._entry(body, 'detail_purpose', values['purpose'], 0, 0,
                                    label_key='audit_program.detail.purpose')
        purpose_entry.grid(columnspan=2)
        technique_box = self._multi_select(
            body, 'audit_program.detail.technique', self._techniques(),
            [token.strip() for token in item.technique.split(';') if token.strip()],
            2, 0, height=5)
        technique_box.grid(columnspan=2, sticky='ew')
        procedure_entry = self._entry(body, 'detail_procedure', values['procedure'], 4, 0,
                                      label_key='audit_program.detail.procedure')
        procedure_entry.grid(columnspan=2)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=6, column=0, columnspan=2, sticky='w')

        def apply():
            tokens = [technique_box.get(index)
                      for index in technique_box.curselection()]
            detail = AuditDetail(purpose=values['purpose'].get(),
                                 technique='; '.join(tokens),
                                 procedure=values['procedure'].get())
            try:
                validate_detail(detail)
            except AuditDraftError:
                error.set(copy_text('audit_program.error.detail'))
                return
            if index is None:
                self.details.append(detail)
            else:
                self.details[index] = detail
            self._show_details(len(self.details) - 1 if index is None else index)
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=7, column=0, columnspan=2, sticky='e',
                      pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.detail.apply', apply,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        purpose_entry.focus_set()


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
        # Display-only: the working-paper selection follows the loaded live
        # record (or the catalog default before a live load) and never the
        # operator. The widget stays disabled — Tk refuses every selection
        # mutation, user or programmatic, unless it is temporarily normal —
        # so only :meth:`_mutable_paper_selection` may change it.
        self.paper_list = tk.Listbox(papers, width=1, height=4, selectmode='multiple',
                                     exportselection=False, font='SPTBody',
                                     state='disabled')
        vertical = ttk.Scrollbar(papers, command=self.paper_list.yview)
        horizontal = ttk.Scrollbar(papers, orient='horizontal', command=self.paper_list.xview)
        self.paper_list.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.paper_list.insert('end', *self._working_papers())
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
            table_frame, columns=names, show='headings', selectmode='extended',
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
        self.bulk_button = self._button(row, 'audit_program.bulk_apply',
                                        self._apply_bulk_positions)
        self.bulk_button.pack(side='left', padx=(self._px(16), 0))
        self.duplicate_button = self._button(row, 'audit_program.duplicate_position',
                                             self._duplicate_selected)
        self.duplicate_button.pack(side='left', padx=self._px(8))
        self.import_button = self._button(row, 'audit_program.import_csv',
                                          self._import_positions_csv)
        self.import_button.pack(side='left')

        def update_selection(_event=None):
            selected = bool(self.position_table.selection())
            enabled = self._state.control_enabled('edit_position', selected=selected)
            state = ['!disabled'] if enabled else ['disabled']
            self.edit_button.state(state)
            self.remove_button.state(state)
            for button, control in ((self.bulk_button, 'bulk_position'),
                                    (self.duplicate_button, 'duplicate_position')):
                button.state(
                    ['!disabled'] if self._state.control_enabled(control, selected=selected)
                    else ['disabled'])

        self._update_position_selection = update_selection
        self.position_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()

    @contextlib.contextmanager
    def _mutable_paper_selection(self):
        """Temporarily enable the display-only listbox for one rebuild."""
        self.paper_list.configure(state='normal')
        try:
            yield self.paper_list
        finally:
            self.paper_list.configure(state='disabled')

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
        if not self._allowed('remove_position'):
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

    def _import_editor_open(self):
        dialog = self._import_dialog
        if dialog is None:
            return False
        dialog.lift()
        dialog.focus_lastfor().focus_set()
        return True

    def _editor_dialog_open(self):
        open_dialog = (self._position_editor_open() or self._uraian_editor_open()
                       or self._import_editor_open())
        for tracked in (self._document_dialog, self._detail_dialog,
                        self._suggestion_dialog):
            if not open_dialog and tracked is not None:
                tracked.lift()
                tracked.focus_lastfor().focus_set()
                open_dialog = True
        self._state.set_dialog_open(open_dialog)
        return open_dialog


def _position_entry_item(index, template, papers, positions):
    """Resolve the dialog's pre-filled position: the duplicate template, a
    new empty row, or the edited table row."""
    if template is not None:
        return template
    if index is None:
        return AuditPosition(papers[0] if len(papers) == 1 else '', '', '')
    return positions[index]


def _resolve_position_entry(position, index, positions, papers, catalog):
    """Validate one dialog entry; return (stored position, error copy).

    The stored position carries the canonical catalog return-type code, or
    ``None`` when the entry must stay in the dialog with the error shown.
    """
    try:
        validate_position(position, papers, catalog=catalog)
    except AuditDraftError as failed:
        return None, copy_text(_ERRORS.get(str(failed), 'audit_program.error.position'))
    # Store the canonical catalog code, never the displayed caption;
    # the tables map the code back to its caption for display.
    position = replace(
        position,
        return_type=validate_return_type(
            position.return_type, position.working_paper, catalog=catalog))
    key = duplicate_position_key(position, catalog)
    if any(other_index != index
           and duplicate_position_key(other, catalog) == key
           for other_index, other in enumerate(positions)):
        return None, copy_text('audit_program.error.duplicate')
    return position, None


class _AuditProgramPositionDialogs:
    """Open the add/edit, duplicate and pick dialogs for Pos-pos SPT rows."""

    def _edit_position(self, index, template=None):
        if not self._allowed('add_position' if index is None else 'edit_position'):
            return
        papers = self._selected_papers()
        if not papers:
            self._set_error('papers')
            return
        self.status.set('')
        item = _position_entry_item(index, template, papers, self.positions)
        dialog = tk.Toplevel(self)
        self._position_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._position_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text(
            'audit_program.duplicate_position' if template is not None
            else 'audit_program.add_position' if index is None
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
        pick_button = self._button(body, 'audit_program.pick_position',
                                   lambda: self._pick_position(values, error))
        pick_button.grid(row=5, column=1, sticky='w', padx=(self._px(8), 0))

        def apply():
            position = replace(
                item,
                working_paper=values['working_paper'].get(),
                return_type=values['return_type'].get(),
                position=values['position'].get(),
            )
            position, failure = _resolve_position_entry(
                position, index, self.positions, self._selected_papers(), self._catalog)
            if failure is not None:
                error.set(failure)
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

    def _duplicate_selected(self):
        if not self._allowed('duplicate_position'):
            return
        selected = self.position_table.selection()
        if not selected:
            return
        self.status.set('')
        # An exact copy would share its source row's canonical duplicate key
        # (working paper, resolved Jenis SPT code, Pos SPT) and the strict
        # validator refuses it at draft save and posting, so duplicating opens
        # the position dialog as a template instead: the source row's values
        # pre-fill the dialog with the NEXT FREE position code from the same
        # Pilih Pos suggestion logic, and Terapkan inserts a genuinely new row
        # only after the shared validators and duplicate rule accept it.
        source = self.positions[int(selected[0])]
        suggestions = suggest_positions(
            source.working_paper, self.positions, catalog=self._catalog)
        if not suggestions:
            self.status.set(copy_text('audit_program.pick.none'))
            return
        self._edit_position(None, template=replace(source, position=suggestions[0]))

    def _pick_position(self, values, error):
        paper = values['working_paper'].get()
        if not paper:
            error.set(copy_text('audit_program.pick.need_paper'))
            return
        suggestions = suggest_positions(paper, self.positions, catalog=self._catalog)
        if not suggestions:
            error.set(copy_text('audit_program.pick.none'))
            return
        dialog = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.pick_position'))
        configure_dialog(dialog, self, size_dip=(420, 320))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        ttk.Label(body, text=copy_text('audit_program.pick.note'), style='SPT.TLabel').grid(
            row=0, column=0, sticky='w')
        listbox = tk.Listbox(body, width=1, height=6, selectmode='browse',
                             exportselection=False, font='SPTBody')
        listbox.insert('end', *suggestions)
        listbox.grid(row=1, column=0, sticky='nsew', pady=(self._px(6), 0))

        def apply_pick():
            selected = listbox.curselection()
            if selected:
                values['position'].set(suggestions[selected[0]])
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=2, column=0, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.apply_position', apply_pick,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        listbox.focus_set()


class _AuditProgramPositionBulkImport:
    """Apply bulk edits and import Pos-pos SPT rows from a CSV report."""

    def _apply_bulk_positions(self):
        if not self._allowed('bulk_position'):
            return
        selected = sorted(int(item) for item in self.position_table.selection())
        if not selected:
            return
        self.status.set('')
        dialog = tk.Toplevel(self)
        self._position_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._position_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.bulk_apply'))
        configure_dialog(dialog, self, size_dip=(620, 380))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, minsize=self._px(12))
        body.columnconfigure(2, weight=1)
        ttk.Label(body, text=copy_text('audit_program.bulk.note'), style='SPT.TLabel',
                  wraplength=self._px(460)).grid(row=0, column=0, columnspan=3, sticky='w')
        values = {name: tk.StringVar(dialog, value='') for name in ('method', 'assignee')}
        self._entry(body, 'method', values['method'], 2, 0, choices=self._methods())
        self._entry(body, 'assignee', values['assignee'], 2, 2)
        technique_choice = self._multi_select(
            body, 'audit_program.field.technique', self._techniques(), (), 4, 0)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=6, column=0, columnspan=3, sticky='w')

        def apply():
            method = values['method'].get()
            assignee = values['assignee'].get()
            technique = '; '.join(
                technique_choice.get(position) for position in technique_choice.curselection())
            updated = []
            for index in selected:
                item = self.positions[index]
                updated.append(replace(
                    item,
                    method=item.method if method == '' else method,
                    technique=item.technique if technique == '' else technique,
                    assignee=item.assignee if assignee == '' else assignee,
                ))
            try:
                for item in updated:
                    validate_position(item, self._selected_papers(),
                                      catalog=self._catalog)
            except AuditDraftError:
                error.set(copy_text('audit_program.error.position'))
                return
            for index, item in zip(selected, updated, strict=True):
                self.positions[index] = item
            self._show_positions(selected[-1])
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=7, column=0, columnspan=3, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.apply_position', apply,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())

    def _import_positions_csv(self):
        if not self._allowed('import_csv'):
            return
        papers = self._selected_papers()
        if not papers:
            self._set_error('papers')
            return
        path = filedialog.askopenfilename(
            parent=self, title=copy_text('audit_program.import_csv'),
            filetypes=((copy_text('audit_program.import.filetype'), '*.csv'),))
        if not path:
            return
        try:
            text = Path(path).read_text(encoding='utf-8-sig')
        except (OSError, ValueError):
            self.status.set(copy_text('audit_program.import.error'))
            return
        try:
            report = parse_positions_csv(text, working_papers=papers,
                                         catalog=self._catalog)
        except AuditDraftError as error:
            code = str(error)
            if code in _ERRORS:
                self._set_error(code)
            else:
                self.status.set(copy_text('audit_program.import.header'))
            return
        # The strict validator refuses canonical duplicates at draft save and
        # posting, so rows repeating an existing table row or a previous CSV
        # row are marked in the dry-run report with the shared canonical key
        # and excluded from the applied set instead of being appended.
        report = mark_duplicate_csv_rows(report, self.positions, catalog=self._catalog)
        self._show_import_report(report)

    def _show_import_report(self, report):
        valid = [entry for entry in report if entry.error is None]
        # The report stays open while the case inputs and the paper list remain
        # live, so Terapkan re-verifies the captured rows against the CURRENT
        # editor scope before appending anything: the same case link, the same
        # selected working papers, the same catalog object the rest of the
        # editor validates against, an idle phase, and a fresh canonical
        # duplicate check against the current table rows and within the batch.
        # Any drift refuses the apply and keeps the report open for re-import,
        # so a captured row can never outlive the scope it was validated in.
        scope_case = self.fields['case_url'].get()
        scope_papers = self._selected_papers()
        scope_catalog = self._catalog
        dialog = tk.Toplevel(self)
        self._import_dialog = dialog

        def release_editor(event):
            if event.widget is dialog:
                self._import_dialog = None

        dialog.bind('<Destroy>', release_editor)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.import.report'))
        configure_dialog(dialog, self, size_dip=(680, 420))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        table = ttk.Treeview(body, columns=('line', 'status', 'reason'), show='headings',
                             selectmode='none', style='SPT.Dialog.Treeview')
        for name, width in (('line', 80), ('status', 120), ('reason', 380)):
            table.heading(name, text=copy_text(f'audit_program.import.{name}'))
            table.column(name, width=self._px(width), minwidth=self._px(60))
        scroll = ttk.Scrollbar(body, command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        table.grid(row=0, column=0, sticky='nsew')
        scroll.grid(row=0, column=1, sticky='ns')
        for entry in report:
            key = _ERRORS.get(entry.error) or _IMPORT_ERRORS.get(entry.error)
            table.insert('', 'end', values=(
                entry.line,
                copy_text('audit_program.import.valid' if entry.error is None
                          else 'audit_program.import.invalid'),
                '' if entry.error is None else copy_text(key),
            ))
        # Like every tracked section dialog, the report sets an initial focus
        # so the state machine's lift-and-focus re-entry keeps working.
        table.focus_set()
        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=1, column=0, columnspan=2, sticky='e', pady=(self._px(8), 0))

        def apply_valid():
            if (self._state.busy
                    or self.fields['case_url'].get() != scope_case
                    or self._selected_papers() != scope_papers
                    or self._catalog is not scope_catalog):
                self.status.set(copy_text('audit_program.import.scope_changed'))
                return
            fresh = mark_duplicate_csv_rows(
                (entry for entry in report if entry.error is None),
                self.positions, catalog=self._catalog)
            if any(entry.error is not None for entry in fresh):
                self.status.set(copy_text('audit_program.import.scope_changed'))
                return
            for entry in fresh:
                self.positions.append(entry.position)
            self._show_positions(len(self.positions) - 1)
            self.status.set(copy_text('audit_program.import.applied'))
            dialog.destroy()

        apply_button = self._button(controls, 'audit_program.import.apply', apply_valid,
                                    primary=True)
        if not valid:
            apply_button.state(['disabled'])
        apply_button.pack(side='left', padx=(0, self._px(8)))
        self._button(controls, 'tools.close', dialog.destroy).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())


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
            enabled = self._state.control_enabled(
                'edit_uraian', selected=bool(self.uraian_table.selection()))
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
        if not self._allowed('edit_uraian'):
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
        if self._state.phase is Phase.RESUME_READING:
            accepted = False
            if self._stop_load is not None:
                try:
                    accepted = self._stop_load() is True
                except (OSError, RuntimeError, ValueError):
                    accepted = False
            if accepted:
                self._set_loading(False)
                self.status.set(copy_text('audit_program.suggest.cancelled'))
                return True
            self.stop_button.state(['!disabled'])
            return False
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
            if self.commit_loaded():
                self._show_load_success_popup()
            else:
                self.discard_staged()
                self.status.set(copy_text('audit_program.error.commit'))
        else:
            self.discard_staged()
            if isinstance(message, str):
                self.status.set(message)

    def _show_load_success_popup(self):
        """Confirm a committed live load with a visible success dialog."""
        messagebox.showinfo(
            parent=self, title=copy_text('audit_program.load_live'),
            message=copy_text('audit_program.load_success_popup'))


class _AuditProgramTemplates:
    """Save and load local JSON templates for the Audit Program editor."""

    def _save_template(self):
        if not self._allowed('save_template'):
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
        if not self._allowed('load_template'):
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


class _AuditProgramSuggestions:
    """Suggest Pos-pos SPT rows from the captured resume data.

    The reader runs off the Tk thread: ``_resume_reader(receive)`` starts
    one bounded read and later delivers ``receive(npwp, year, rows,
    year_basis)`` exactly once on the Tk thread — ``(npwp, year, rows,
    year_basis)`` on success or ``(npwp, year, None, None)`` as an explicit
    failure outcome that is reported as the suggest error. The pending read
    and the opened dialog are bound to the editor provenance captured at
    suggest time: the operator NPWP/year actually read (via the scope
    probe), the loaded case link with the actual case_url and period field
    values, the catalog object, and monotonic scope/provenance generations.
    The case URL alone never proves the taxpayer — a changed operator scope,
    an edited case link or period, a different catalog, or an intervening
    reload refuse; restoring an old value does not roll back its generation.
    The received NPWP/year must also match the captured read scope. Stale
    arrivals and stale Apply refuse instead of touching a draft that moved on.
    """

    def _suggest_from_data(self):
        if not self._allowed('suggest'):
            return
        if self._resume_reader is None:
            self.status.set(copy_text('audit_program.suggest_unavailable'))
            return
        self.status.set('')
        self._state.begin_resume_read()
        self._apply_editor_state()
        try:
            scope = self._resume_reader(self._receive_suggestions)
        except (OSError, ValueError):
            self._set_loading(False)
            self.status.set(copy_text('audit_program.suggest.error'))
            return
        # year_basis is added when the verified rows arrive (_receive_suggestions).
        scope_generation = scope[2] if len(scope) > 2 else 0
        self._suggest_scope = (scope[0], scope[1], self._case_provenance(),
                               self._catalog, None, scope_generation,
                               self._provenance_generation)

    def _case_provenance(self):
        """Return the case identity the suggestions were produced for.

        The loaded case link alone does not prove the taxpayer: the actual
        case_url and period field values are bound too. Every write to those
        fields advances the provenance generation, so editing a value and
        restoring it, or reloading the same case, still refuses the old
        suggestion until a fresh read and confirmation are made.
        """
        return (self._loaded_case_url, self.fields['case_url'].get(),
                self.fields['period_start'].get(), self.fields['period_end'].get())

    def _suggest_scope_current(self):
        """Return whether the scope bound at suggest time still matches."""
        scope = self._suggest_scope
        if scope is None:
            return False
        if self._resume_scope is not None:
            current_scope = self._resume_scope()
            if (current_scope[0], current_scope[1]) != scope[:2]:
                return False
            if len(current_scope) >= 3 and len(scope) >= 6 and current_scope[2] != scope[5]:
                return False
        if len(scope) >= 7 and scope[6] != self._provenance_generation:
            return False
        return scope[2] == self._case_provenance() and scope[3] is self._catalog

    def _receive_suggestions(self, npwp, year, rows, year_basis):
        try:
            alive = self.winfo_exists()
        except tk.TclError:
            return
        if not alive:
            return
        if self._state.phase is Phase.RESUME_READING:
            self._set_loading(False)
        scope = self._suggest_scope
        if scope is None or (npwp, year) != scope[:2]:
            return
        if self._state.busy or not self._suggest_scope_current():
            # Stale result: the editor closed, the scope moved, or another
            # phase started.
            return
        if rows is None:
            # Explicit failure outcome from the reader: report the error
            # instead of silently treating it as a stale arrival.
            self.status.set(copy_text('audit_program.suggest.error'))
            return
        if scope is not None:
            self._suggest_scope = (*scope[:4], year_basis, *scope[5:])
        suggestions = suggest_from_resume(rows, catalog=self._catalog,
                                          year_basis=year_basis)
        if not suggestions:
            self.status.set(copy_text('audit_program.suggest.none'))
            return
        self._show_suggestions(suggestions)


class _AuditProgramSuggestionDialog:
    """Render suggestion rows, source confirmation and Apply behavior."""

    def _suggestion_note(self, suggestion):
        parts = []
        if not suggestion.present:
            parts.append(copy_text('audit_program.suggest.note.missing'))
        if suggestion.return_type:
            parts.append(format_text('audit_program.suggest.note.return',
                                     return_type=suggestion.return_type))
        if suggestion.amendments:
            parts.append(copy_text('audit_program.suggest.note.amendments'))
        if suggestion.gaps:
            parts.append(copy_text('audit_program.suggest.note.gaps'))
        return '; '.join(parts)

    def _suggestion_scope_values(self):
        """Return the visible source/target scope values for the dialog."""
        scope = self._suggest_scope
        if scope is None:
            return None
        npwp, year, provenance, _catalog, year_basis, _scope_generation, _provenance_generation = scope
        loaded_case_url, case_url, period_start, period_end = provenance
        basis_key = 'audit_program.suggest.year_basis.' + (year_basis or 'period')
        return {
            'npwp': npwp,
            'year': year,
            'year_basis': copy_text(basis_key),
            'period_start': period_start,
            'period_end': period_end,
            'case_url': case_url or loaded_case_url or '',
        }

    def _suggestion_scope_line(self):
        """Return the visible source-scope confirmation for the dialog.

        Built from the scope recorded at suggest time: the operator NPWP/year
        the rows were read for, plus the loaded case link when one was bound.
        """
        values = self._suggestion_scope_values()
        if values is None:
            return ''
        if values['case_url']:
            return format_text('audit_program.suggest.scope_case', **values)
        scope_values = {key: value for key, value in values.items() if key != 'case_url'}
        return format_text('audit_program.suggest.scope', **scope_values)

    def _bind_suggestion_dialog_close(self, dialog):
        def release_editor(event):
            if event.widget is dialog:
                self._suggestion_dialog = None
                try:
                    self._editor_dialog_open()
                except tk.TclError:
                    # Root teardown may already have destroyed the editor.
                    pass

        dialog.bind('<Destroy>', release_editor)

    def _apply_suggestions(self, dialog, confirmed):
        # Like every tracked dialog, Apply re-verifies the captured scope
        # against the CURRENT editor state: the same main-window NPWP/year,
        # the same loaded case link, the same catalog object and an idle
        # phase. Any drift refuses the apply and closes the dialog.
        if self._state.busy or not self._suggest_scope_current():
            self.status.set(copy_text('audit_program.suggest.stale'))
            dialog.destroy()
            return
        # The source is the operator's local resume workbook (NPWP/year
        # basis), not a Coretax-verified taxpayer identity. Applying is a
        # local draft action only, but it still requires an explicit
        # confirmation that the shown source and target period match.
        if not confirmed.get():
            self.status.set(copy_text('audit_program.suggest.confirm_required'))
            return
        # The selection is display-only: the suggestion rows are advisory and
        # never change the working-paper selection, which follows the loaded
        # live record (or the catalog default before a live load).
        self.status.set(copy_text('audit_program.suggest.applied'))
        dialog.destroy()

    def _suggestion_listbox(self, body, suggestions):
        listbox = tk.Listbox(body, width=1, height=6, selectmode='multiple',
                             exportselection=False, font='SPTBody')
        for suggestion in suggestions:
            listbox.insert('end', format_text(
                'audit_program.suggest.row', tax=suggestion.tax,
                paper=suggestion.working_paper,
                note=self._suggestion_note(suggestion)))
        for index in range(len(suggestions)):
            listbox.selection_set(index)
        listbox.grid(row=2, column=0, sticky='nsew', pady=(self._px(6), 0))
        return listbox

    def _show_suggestions(self, suggestions):
        dialog = tk.Toplevel(self)
        self._suggestion_dialog = dialog
        # Like every tracked dialog, creation and destruction synchronize the
        # state machine's dialog flag so action_allowed assertions hold.
        self._editor_dialog_open()
        self._bind_suggestion_dialog_close(dialog)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.suggest.title'))
        configure_dialog(dialog, self, size_dip=(620, 430))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        ttk.Label(body, text=copy_text('audit_program.suggest.note'), style='SPT.TLabel',
                  wraplength=self._px(460)).grid(row=0, column=0, sticky='w')
        # The operator sees the provenance the suggestions were produced for;
        # Apply re-validates it against the current window state below.
        ttk.Label(body, text=self._suggestion_scope_line(), style='SPT.TLabel',
                  wraplength=self._px(460)).grid(row=1, column=0, sticky='w')
        listbox = self._suggestion_listbox(body, suggestions)
        scope_values = self._suggestion_scope_values() or {}
        confirmed = tk.BooleanVar(self, False)
        has_case_url = bool(scope_values.get('case_url'))
        confirm_key = ('audit_program.suggest.confirm_case'
                       if has_case_url
                       else 'audit_program.suggest.confirm')
        confirm_values = {
            'npwp': scope_values.get('npwp', ''),
            'year': scope_values.get('year', ''),
            'year_basis': scope_values.get('year_basis', ''),
            'period_start': scope_values.get('period_start', ''),
            'period_end': scope_values.get('period_end', ''),
            'case_url': scope_values.get('case_url', ''),
        }
        if not has_case_url:
            confirm_values.pop('case_url', None)
        confirm_frame = ttk.Frame(body, style='SPT.Card.TFrame')
        confirm_frame.grid(row=3, column=0, sticky='we', pady=(self._px(8), 0))
        confirm_frame.columnconfigure(1, weight=1)
        confirm_check = ttk.Checkbutton(confirm_frame, variable=confirmed,
                                        style='SPT.TCheckbutton')
        confirm_check.grid(row=0, column=0, sticky='nw')
        confirm_label = ttk.Label(
            confirm_frame,
            text=format_text(confirm_key, **confirm_values),
            style='SPT.TLabel', wraplength=self._px(430))
        confirm_label.grid(row=0, column=1, sticky='w', padx=(self._px(6), 0))
        confirm_label.bind('<Button-1>',
                           lambda _event: confirmed.set(not confirmed.get()))

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=4, column=0, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.suggest.apply',
                     lambda: self._apply_suggestions(dialog, confirmed),
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())


class _AuditProgramLoad:
    """Stage, verify and commit one live-loaded draft."""

    def _invalidate_loaded(self):
        self._state.set_live_loaded(False)
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self._apply_editor_state()

    def _provenance_changed(self, *_args):
        self._provenance_generation += 1
        self._case_changed(*_args)

    def _case_changed(self, *_args):
        if self._live_loaded and self.fields['case_url'].get() != self._loaded_case_url:
            self._invalidate_loaded()

    def _release_case_trace(self, event):
        if event.widget is not self:
            return
        for variable, token in getattr(self, '_provenance_traces', ()):
            try:
                variable.trace_remove('write', token)
            except tk.TclError:
                # The variable may already be gone during root teardown.
                pass
        self._provenance_traces = []

    def _save(self):
        if not self._allowed('save_draft'):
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
        if not self._allowed('load_live'):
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
        if not self._allowed('sync_catalog'):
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
        self._state.begin_sync()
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
        self._state.set_live_loaded(False)
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self._state.exit_recovery()
        self._draft_catalog = self._catalog
        # A live reload repopulates the same visible values, but it is still
        # a new provenance generation: an old suggestion dialog/checkbox must
        # not be re-accepted against the freshly loaded draft.
        self._provenance_generation += 1
        if not draft.working_papers:
            # A blank inbound record is a new program: the display-only
            # selection shows the documented catalog default prefill, so the
            # new-program workflow keeps a valid postable draft.
            draft = replace(draft, working_papers=self._working_papers())
        self._populate(draft)
        self._state.set_live_loaded(True)
        self._loaded_case_url = draft.case_url
        self._loaded_digest = self._staged_digest
        self._loaded_overlay = self._staged_overlay
        self.discard_staged()
        if not self._state.busy:
            self._apply_editor_state()
        self.status.set(copy_text('audit_program.loaded_live'))
        return True


class _AuditProgramPosting:
    """Validate, start, and confirm one operator-reviewed Coretax posting."""

    def _post_coretax(self):
        if not self._allowed('post'):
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
        self._state.begin_post()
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
                           positions=len(draft.positions),
                           details=len(draft.detail_rows))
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
                         _AuditProgramDocuments, _AuditProgramDetails, _AuditProgramPositions,
                         _AuditProgramPositionDialogs,
                         _AuditProgramPositionBulkImport, _AuditProgramUraian,
                         _AuditProgramLoadControl, _AuditProgramPosting, _AuditProgramTemplates,
                         _AuditProgramSuggestions, _AuditProgramSuggestionDialog,
                         _AuditProgramLoad, tk.Toplevel):
    def __init__(self, root, close, *, start_load=None, stop_load=None, start_sync=None,
                 start_save=None, catalog=None, catalog_loader=None, year=None,
                 resume_reader=None, resume_scope=None):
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
        self._resume_reader = resume_reader
        self._resume_scope = resume_scope
        self._suggest_scope = None
        self._provenance_generation = 0
        self._state = AuditProgramEditorState()
        self._post_draft = None
        self._post_confirmed = False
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
        self._detail_dialog = None
        self._import_dialog = None
        self._suggestion_dialog = None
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
        self.suggest_button = self._button(buttons, 'audit_program.suggest',
                                           self._suggest_from_data)
        self.suggest_button.pack(side='left', padx=(self._px(8), 0))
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
        self._make_details_tab(self._tab(self.notebook, 'audit_program.tab.detail'))
        self._make_borrow_tab(self._tab(self.notebook, 'audit_program.tab.borrow'))
        self._make_attachments_tab(self._tab(self.notebook, 'audit_program.tab.attachments'))
        self._make_section_nav(content)
        self.notebook.pack(side='left', fill='both', expand=True)
        self.notebook.enable_traversal()
        self._provenance_traces = []
        for field_name in ('case_url', 'period_start', 'period_end'):
            variable = self.fields[field_name]
            token = variable.trace_add('write', self._provenance_changed)
            self._provenance_traces.append((variable, token))
        self._case_trace = self._provenance_traces[0][1]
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
        self._apply_editor_state()

    # The Tk-free state machine owns these flags; the properties keep the
    # historical attribute names readable for the mixins and tests.
    @property
    def _load_active(self):
        return self._state.busy

    @property
    def _sync_active(self):
        return self._state.phase is Phase.SYNCING

    @property
    def _post_active(self):
        return self._state.phase is Phase.POSTING

    @property
    def _live_loaded(self):
        return self._state.live_loaded

    @property
    def _catalog_recovery(self):
        return self._state.recovery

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
