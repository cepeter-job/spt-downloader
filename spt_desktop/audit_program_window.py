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
    AuditDetail, AuditDocument, AuditDraft, AuditDraftError, AuditPosition,
    borrow_document_label, borrow_document_options, catalog_digest, draft_to_record,
    duplicate_position_key, load_packet_draft, load_packet_lampirans, load_template,
    next_free_position,
    position_choice_options, position_label, reconcile_draft_catalog,
    resolve_borrow_document, resolve_position_value, save_draft, save_template,
    validate_case_url, validate_detail, validate_document, validate_draft,
    validate_position, validate_return_type, validate_template, working_paper_spec,
)
from .audit_program_api import (
    AuditProgramRefused, UPLOAD_ACTION_DISPLAY, UPLOAD_CLASSIFICATION_DISPLAY,
    UPLOAD_LANGUAGE_OPTIONS, UPLOAD_MONTH_OPTIONS, UPLOAD_ORIGINALITY,
    UPLOAD_ORIGINALITY_OPTIONS, UPLOAD_TYPE_TITLE, upload_date, valid_upload_fields,
)
from .audit_program_catalog import AuditCatalogError, load_bundled_catalog
from .audit_program_payload import (
    _DETAIL_COLLECTION, _detail_records, detail_row_diff,
)
from .audit_program_state import AuditProgramEditorState, Phase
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

    def _position_choices(self, paper):
        """Return readable Pos SPT labels for the selected working paper."""
        try:
            return tuple(label for label, _code in position_choice_options(
                paper, self._catalog))
        except AuditDraftError:
            return ()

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
            self._state.exit_mapping_recovery()
            self._apply_editor_state()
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
        self._state.exit_mapping_recovery()
        self._configure_catalog_choices()
        self._populate(migrated)
        self._baseline = baseline
        self._apply_editor_state()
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
               label_key=None, combobox=False):
        ttk.Label(parent, text=copy_text(label_key or f'audit_program.field.{name}'),
                  style='SPT.TLabel').grid(
            row=row, column=col, sticky='w', pady=(self._px(6), 0))
        if choices or combobox:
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
        entry = ttk.Entry(holder, textvariable=value, width=16, style='SPT.TEntry', state='readonly')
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
        self.case_picker_button = self._button(panel, 'wp_picker.title', self._select_case)
        if self._select_case is not None:
            self.case_picker_button.grid(row=0, column=2, sticky='e')
        self.version_entry = self._entry(panel, 'document_version', self.fields['document_version'], 2, 0,
                                         choices=self._supported_versions(), readonly=True)
        self.purpose_entry = self._entry(panel, 'purpose', self.fields['purpose'], 2, 2,
                                         choices=(self._purpose_caption(),))
        self.period_start_entry = self._entry(panel, 'period_start', self.fields['period_start'], 4, 0,
                                              readonly=True)
        self.period_end_entry = self._entry(panel, 'period_end', self.fields['period_end'], 4, 2,
                                            readonly=True)
        self._case_inputs = (url, self.case_picker_button, self.version_entry, self.purpose_entry,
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
            business_process=self._business_process,
            attachments=self._attachments_note,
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
        self._business_process = draft.business_process
        self._attachments_note = draft.attachments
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
                (self.template_button, 'template', False),
                (self.load_template_button, 'load_template', False),
                (self.save_button, 'save', False),
                (self.post_button, 'post', False),
                (self.upload_attachment_button, 'upload_attachment', False),
                (self.add_button, 'add_position', False),
                (self.duplicate_button, 'duplicate_position', position_selected),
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
                      self.detail_table, self.attachment_table):
            table.state(editor_state)
        for button in self._section_buttons:
            button.configure(
                state='disabled' if state.busy or not state.live_loaded else 'normal')
        if hasattr(self, '_section_accents'):
            self._update_section_nav()
        self._update_position_selection()
        self._update_uraian_selection()
        self._update_document_selection()
        self._update_detail_selection()
        self._update_attachment_selection()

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
        self._make_detail_section(panel, row=0)

    def _make_general_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.section.general_note'),
                  style='SPT.TLabel', wraplength=self._px(640)).grid(
            row=0, column=0, sticky='nw')

    def _make_attachments_tab(self, panel):
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('audit_program.section.live_lampirans'),
                  style='SPT.TLabel').grid(row=0, column=0, sticky='w', pady=(0, self._px(6)))
        table_frame = ttk.Frame(panel, style='SPT.Card.TFrame')
        table_frame.grid(row=1, column=0, sticky='nsew', pady=(self._px(6), self._px(8)))
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        panel.rowconfigure(1, weight=2)
        self.attachment_table = ttk.Treeview(
            table_frame, columns=('document', 'filename'), show='headings',
            selectmode='browse', style='SPT.Dialog.Treeview', height=4)
        for name, width in (('document', 200), ('filename', 400)):
            self.attachment_table.heading(
                name, text=copy_text(f'audit_program.attachment.{name}'))
            self.attachment_table.column(
                name, width=self._px(width), minwidth=self._px(100))
        vertical = ttk.Scrollbar(table_frame, command=self.attachment_table.yview)
        horizontal = ttk.Scrollbar(table_frame, orient='horizontal',
                                   command=self.attachment_table.xview)
        self.attachment_table.configure(yscrollcommand=vertical.set,
                                        xscrollcommand=horizontal.set)
        self.attachment_table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        actions = ttk.Frame(panel, style='SPT.Card.TFrame')
        actions.grid(row=2, column=0, sticky='w', pady=(self._px(8), self._px(8)))
        self.upload_attachment_button = self._button(
            actions, 'audit_program.upload_attachment', self._upload_attachment)
        self.upload_attachment_button.pack(side='left')
        self.delete_attachment_button = self._button(
            actions, 'audit_program.delete_attachment', self._delete_selected_attachment)
        self.delete_attachment_button.pack(side='left', padx=(self._px(8), 0))

        def update_selection(_event=None):
            enabled = self._state.control_enabled(
                'delete_attachment',
                selected=bool(self.attachment_table.selection()))
            self.delete_attachment_button.state(
                ['!disabled'] if enabled else ['disabled'])

        self._update_attachment_selection = update_selection
        self.attachment_table.bind('<<TreeviewSelect>>', update_selection)
        update_selection()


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
            self.document_table.insert(
                '', 'end', iid=str(index),
                values=(borrow_document_label(item.document, self._catalog),
                        item.remark))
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
        values = {
            'document': tk.StringVar(
                dialog, value=borrow_document_label(item.document, self._catalog)),
            'remark': tk.StringVar(dialog, value=item.remark),
        }
        document_entry = self._entry(
            body, 'document', values['document'], 0, 0,
            choices=borrow_document_options(self._catalog),
            label_key='audit_program.borrow.document')
        document_entry.grid(columnspan=2)
        remark_entry = self._entry(body, 'remark', values['remark'], 2, 0,
                                   label_key='audit_program.borrow.remark')
        remark_entry.grid(columnspan=2)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=4, column=0, columnspan=2, sticky='w')

        def apply():
            document = AuditDocument(
                document=resolve_borrow_document(
                    values['document'].get(), self._catalog),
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
    """Manage Detail Tujuan rows inside the business-process tab."""

    def _make_detail_section(self, panel, *, row=0):
        ttk.Label(panel, text=copy_text('audit_program.field.detail_rows'),
                  style='SPT.TLabel').grid(
            row=row, column=0, sticky='w', pady=(self._px(10), 0))
        table_frame = ttk.Frame(panel, style='SPT.Card.TFrame')
        table_frame.grid(row=row + 1, column=0, sticky='nsew', pady=(self._px(6), 0))
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        panel.rowconfigure(row + 1, weight=2)
        columns = ('purpose', 'technique', 'procedure')
        self.detail_table = ttk.Treeview(
            table_frame, columns=columns, show='headings',
            selectmode='browse', style='SPT.Dialog.Treeview', height=5)
        for name, width in (('purpose', 280), ('technique', 220), ('procedure', 280)):
            self.detail_table.heading(
                name, text=copy_text(f'audit_program.detail.column.{name}'))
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
        buttons.grid(row=row + 2, column=0, sticky='w', pady=(self._px(8), 0))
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
            self.detail_table.insert(
                '', 'end', iid=str(index),
                values=(item.purpose, item.technique, item.procedure))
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
        dialog.title(copy_text('audit_program.detail.title'))
        configure_dialog(dialog, self, size_dip=(620, 430))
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
            self._technique_selection(item.technique), 2, 0, height=5)
        technique_box.grid(columnspan=2, sticky='ew')
        initial_techniques = technique_box.curselection()
        procedure_entry = self._entry(body, 'detail_procedure', values['procedure'], 4, 0,
                                      label_key='audit_program.detail.procedure')
        procedure_entry.grid(columnspan=2)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=6, column=0, columnspan=2, sticky='w')

        def apply():
            tokens = [technique_box.get(selected)
                      for selected in technique_box.curselection()]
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

        def reset():
            values['purpose'].set(item.purpose)
            values['procedure'].set(item.procedure)
            technique_box.selection_clear(0, 'end')
            for position in initial_techniques:
                technique_box.selection_set(position)
            error.set('')

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=7, column=0, columnspan=2, sticky='e',
                      pady=(self._px(8), 0))
        self._button(controls, 'audit_program.detail.reset', reset).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.detail.save', apply,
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
        self.duplicate_button = self._button(row, 'audit_program.duplicate_position',
                                             self._duplicate_selected)
        self.duplicate_button.pack(side='left', padx=self._px(8))

        def update_selection(_event=None):
            selected = bool(self.position_table.selection())
            enabled = self._state.control_enabled('edit_position', selected=selected)
            state = ['!disabled'] if enabled else ['disabled']
            self.edit_button.state(state)
            self.remove_button.state(state)
            self.duplicate_button.state(
                ['!disabled'] if self._state.control_enabled(
                    'duplicate_position', selected=selected) else ['disabled'])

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
                        position_label(item.position, item.working_paper, self._catalog)))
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

    def _editor_dialog_open(self):
        open_dialog = (self._position_editor_open() or self._uraian_editor_open())
        for tracked in (self._document_dialog, self._detail_dialog,
                        self._upload_dialog):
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
        # Stored return-type and position codes display as their readable
        # catalog choices; Terapkan resolves the choice back to the canonical
        # codes before storing them. The live page options stay unchanged.
        values['return_type'].set(self._return_type_caption(item.return_type))
        values['position'].set(position_label(
            item.position, item.working_paper, self._catalog) if item.position else '')
        paper = self._entry(body, 'working_paper', values['working_paper'], 0, 0,
                            choices=papers, readonly=True)
        return_entry = self._entry(body, 'return_type', values['return_type'], 2, 0,
                                   choices=self._return_types_for(values['working_paper'].get()),
                                   readonly=True)
        position_entry = self._entry(
            body, 'position', values['position'], 4, 0,
            choices=self._position_choices(values['working_paper'].get()),
            combobox=True)

        def update_paper_choices(_event=None):
            selected_paper = values['working_paper'].get()
            return_entry.configure(values=self._return_types_for(selected_paper))
            position_entry.configure(values=self._position_choices(selected_paper))

        paper.bind('<<ComboboxSelected>>', update_paper_choices)
        error = tk.StringVar(dialog)
        ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
                  wraplength=self._px(460)).grid(row=6, column=0, sticky='w')
        pick_button = self._button(body, 'audit_program.pick_position',
                                   lambda: self._pick_position(values, error))
        pick_button.grid(row=5, column=1, sticky='w', padx=(self._px(8), 0))

        def apply():
            paper_value = values['working_paper'].get()
            position = replace(
                item,
                working_paper=paper_value,
                return_type=values['return_type'].get(),
                position=resolve_position_value(
                    values['position'].get(), paper_value, self._catalog),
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
        free_code = next_free_position(
            source.working_paper, self.positions, catalog=self._catalog)
        if free_code is None:
            self.status.set(copy_text('audit_program.pick.none'))
            return
        self._edit_position(None, template=replace(source, position=free_code))

    def _pick_position(self, values, error):
        paper = values['working_paper'].get()
        if not paper:
            error.set(copy_text('audit_program.pick.need_paper'))
            return
        options = position_choice_options(paper, self._catalog)
        if not options:
            error.set(copy_text('audit_program.pick.none'))
            return
        dialog = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title(copy_text('audit_program.pick_position'))
        configure_dialog(dialog, self, size_dip=(520, 360))
        body = ttk.Frame(dialog, padding=self._px(12), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        ttk.Label(body, text=copy_text('audit_program.pick.note'), style='SPT.TLabel').grid(
            row=0, column=0, sticky='w')
        listbox = tk.Listbox(body, width=1, height=6, selectmode='browse',
                             exportselection=False, font='SPTBody')
        labels = tuple(label for label, _code in options)
        listbox.insert('end', *labels)
        listbox.grid(row=1, column=0, sticky='nsew', pady=(self._px(6), 0))

        def apply_pick():
            selected = listbox.curselection()
            if selected:
                values['position'].set(labels[selected[0]])
            dialog.destroy()

        controls = ttk.Frame(body, style='SPT.Card.TFrame')
        controls.grid(row=2, column=0, sticky='e', pady=(self._px(8), 0))
        self._button(controls, 'tools.close', dialog.destroy).pack(
            side='left', padx=(0, self._px(8)))
        self._button(controls, 'audit_program.apply_position', apply_pick,
                     primary=True).pack(side='left')
        dialog.bind('<Escape>', lambda _event: dialog.destroy())
        listbox.focus_set()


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
                      position_label(item.position, item.working_paper, self._catalog),
                      item.objective, item.method, item.technique, item.procedure,
                      item.assignee)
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
                                  else 'audit_program.upload_stopping' if self._upload_active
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
        was_sync, was_post, was_upload = (
            self._sync_active, self._post_active, self._upload_active)
        self._set_loading(False)
        if was_post:
            self._finish_post(event, message)
        elif was_upload:
            self._finish_upload(event, message)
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
            self._drop_staged_lampirans()
        elif status in ('PARTIAL', 'ERROR') or (
                status == 'CANCELLED' and self._post_confirmed):
            self._invalidate_loaded()
        elif status == 'BLOCKED' and (
                event.get('message_code') == 'audit_program.post_stale'
                or self._pending_lampiran_deletions):
            # A refused staged deletion or stale refusal requires a fresh live
            # load before another post instead of retrying the same baseline.
            self._invalidate_loaded()
        self._post_draft = None
        self._post_confirmed = False
        if isinstance(message, str):
            self.status.set(message)

    def _finish_upload(self, event, message):
        status = event.get('status')
        if status == 'COMPLETE' or status in ('PARTIAL', 'ERROR') or (
                status == 'CANCELLED' and self._upload_confirmed) or (
                status == 'BLOCKED'
                and event.get('message_code') == 'audit_program.upload_stale'):
            # A completed upload adds a live Lampirans row; reload to refresh
            # displayed identities and the stale-write baseline. A stale
            # refusal also invalidates the known-stale loaded provenance.
            self._invalidate_loaded()
        self._active_upload_fields = None
        self._upload_confirmed = False
        if isinstance(message, str):
            self.status.set(message)

    def _finish_sync(self, event, message):
        if event.get('status') == 'COMPLETE':
            if self._reload_catalog():
                self.status.set(copy_text('audit_program.sync_complete'))
            self._apply_editor_state()
        elif isinstance(message, str):
            self.status.set(message)
            self._apply_editor_state()

    def _finish_load(self, event, message):
        if event.get('status') == 'COMPLETE':
            if self.commit_loaded():
                self._show_load_success_popup()
            else:
                self.discard_staged()
                self.status.set(copy_text('audit_program.error.commit'))
        else:
            self.discard_staged()
            if (event.get('message_code') == 'audit_program.mapping_blocked'
                    or event.get('message') == copy_text('worker.audit_program.mapping_blocked')):
                self._enter_mapping_recovery()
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
        self._populate(replace(draft, case_url=self.fields['case_url'].get()))
        self.discard_staged()
        self.status.set(copy_text('audit_program.template_loaded'))


class _AuditProgramLoad:
    """Stage, verify and commit one live-loaded draft."""

    def _invalidate_loaded(self):
        self._state.set_live_loaded(False)
        self._state.exit_mapping_recovery()
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self._live_lampirans = []
        self._pending_lampiran_deletions = []
        self._show_attachments()
        self._apply_editor_state()

    def _enter_mapping_recovery(self):
        self._invalidate_loaded()
        self._state.enter_mapping_recovery()
        self._apply_editor_state()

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

    def apply_case_selection(self, option):
        self._load_live(case_url=option['url'])

    def _load_live(self, *, case_url=None):
        if not self._allowed('load_live'):
            return
        link = self.fields['case_url'].get() if case_url is None else case_url
        if not link and self._select_case is not None:
            self._select_case()
            return
        self._load_case(link)

    def _load_case(self, link):
        try:
            url = validate_case_url(link)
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
        if url != self.fields['case_url'].get():
            self.fields['case_url'].set(url)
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
        self._staged_lampirans = ()
        self._load_start_snapshot = None

    def stage_loaded(self, packet):
        try:
            draft = load_packet_draft(packet, catalog=self._catalog)
            lampirans = load_packet_lampirans(packet)
        except AuditDraftError:
            self.status.set(copy_text('audit_program.error.load'))
            return False
        if (isinstance(packet, dict) and packet.get('digest') is not None
                and packet.get('catalog_digest') != catalog_digest(self._catalog)):
            self.status.set(copy_text('audit_program.error.catalog'))
            return False
        self._staged_draft = draft
        self._staged_digest = packet.get('digest')
        self._staged_overlay = packet.get('overlay')
        self._staged_lampirans = lampirans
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
        self._state.exit_mapping_recovery()
        self._draft_catalog = self._catalog
        if not draft.working_papers:
            # A blank inbound record is a new program: the display-only
            # selection shows the documented catalog default prefill, so the
            # new-program workflow keeps a valid postable draft.
            draft = replace(draft, working_papers=self._working_papers())
        self._populate(draft)
        self._live_lampirans = [dict(row) for row in self._staged_lampirans]
        self._pending_lampiran_deletions = []
        self._show_attachments()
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
        try:
            detail_diff = self._detail_plan_diff(draft)
        except AuditProgramRefused:
            self.status.set(copy_text('audit_program.error.mapping'))
            return {'confirm': False}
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
        body += '\n\n' + copy_text(
            'audit_program.post_confirm_detail',
            count=len(draft.detail_rows),
            added=detail_diff['added'], removed=detail_diff['removed'],
            changed=detail_diff['changed'])
        if not draft.detail_rows and detail_diff['removed']:
            body += '\n\n' + copy_text('audit_program.post_confirm_detail_clear')
        if self._pending_lampiran_deletions:
            body += '\n\n' + copy_text(
                'audit_program.post_confirm_lampiran',
                count=len(self._pending_lampiran_deletions))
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
        reply = {'confirm': True, 'draft': record,
                 'catalog_digest': catalog_digest(self._catalog)}
        if self._pending_lampiran_deletions:
            reply['lampiran_deletions'] = [
                dict(row) for row in self._pending_lampiran_deletions]
        return reply

    def _detail_plan_diff(self, draft):
        overlay = self._loaded_overlay
        if isinstance(overlay, dict) and isinstance(
                overlay.get(_DETAIL_COLLECTION), list):
            baseline_rows = overlay[_DETAIL_COLLECTION]
        else:
            baseline_rows = _detail_records(
                self._baseline.detail_rows, self._catalog)
        return detail_row_diff(baseline_rows, draft.detail_rows, self._catalog)


def _upload_wire_date(text):
    match = re.fullmatch(r'([0-9]{2})-([0-9]{2})-([0-9]{4})', text)
    if match is None:
        raise ValueError('invalid upload date')
    day, month, year = (int(part) for part in match.groups())
    return date(year, month, day).isoformat()


def _upload_fields_from_variables(variables, path):
    label = variables['label'].get().strip()
    if not label:
        return None, 'audit_program.error.upload_label'
    if not path:
        return None, 'audit_program.error.upload_file'
    try:
        document_date = _upload_wire_date(variables['document_date'].get().strip())
        receipt_date = _upload_wire_date(variables['receipt_date'].get().strip())
    except ValueError:
        return None, 'audit_program.error.upload_date'
    subject = variables['subject'].get().strip()
    sender = variables['sender'].get().strip()
    if not subject or not sender:
        return None, 'audit_program.error.upload_required'
    tax_year = variables['tax_year'].get().strip()
    if tax_year and (re.fullmatch(r'[0-9]{4}', tax_year) is None
                     or not 1980 <= int(tax_year) <= date.today().year):
        return None, 'audit_program.error.upload_tax_year'
    month = variables['tax_month'].get().strip()
    fields = {
        'document_no': variables['document_no'].get().strip() or label,
        'document_date': document_date,
        'receipt_date': receipt_date,
        'subject': subject,
        'sender': sender,
        'originality': variables['originality'].get().strip(),
        'description': variables['description'].get().strip(),
        'notes': variables['notes'].get().strip(),
        'tag': variables['tag'].get().strip(),
        'language': dict(UPLOAD_LANGUAGE_OPTIONS).get(
            variables['language'].get().strip(), ''),
        'tax_year': tax_year,
        'tax_month': dict(UPLOAD_MONTH_OPTIONS).get(month, ''),
    }
    if not valid_upload_fields(fields):
        return None, 'audit_program.error.upload_required'
    return fields, None


def _upload_field(parent, editor, row, col, key, variable, *, choices=None,
                  readonly=False, colspan=1):
    ttk.Label(parent, text=copy_text(key), style='SPT.TLabel').grid(
        row=row, column=col, columnspan=colspan, sticky='w',
        pady=(editor._px(6), 0))
    if choices is not None:
        widget = ttk.Combobox(parent, values=choices, textvariable=variable,
                              width=24, state='readonly' if readonly else 'normal')
    else:
        widget = ttk.Entry(parent, textvariable=variable, width=24, style='SPT.TEntry')
        if readonly:
            widget.state(['readonly'])
    widget.grid(row=row + 1, column=col, columnspan=colspan, sticky='ew',
                padx=(0, editor._px(6)))
    return widget


def _upload_checkbox(parent, editor, row, col, key, variable):
    ttk.Label(parent, text=copy_text(key), style='SPT.TLabel').grid(
        row=row, column=col, sticky='w', pady=(editor._px(6), 0))
    box = ttk.Checkbutton(parent, variable=variable, state='disabled')
    box.grid(row=row + 1, column=col, sticky='w')
    return box


def _upload_dialog_variables(editor, dialog):
    label_value = editor.attachment_label.get().strip()
    today = upload_date()
    display_today = f'{today[8:10]}-{today[5:7]}-{today[:4]}'
    period_start = editor.fields['period_start'].get()
    tax_year = (period_start[:4]
                if re.fullmatch(r'[0-9]{4}-[0-9]{2}', period_start) else '')
    return {
        'label': tk.StringVar(dialog, value=label_value),
        'document_no': tk.StringVar(dialog, value=label_value),
        'document_date': tk.StringVar(dialog, value=display_today),
        'receipt_date': tk.StringVar(dialog, value=display_today),
        'subject': tk.StringVar(dialog, value=UPLOAD_TYPE_TITLE),
        'sender': tk.StringVar(dialog, value=label_value),
        'originality': tk.StringVar(dialog, value=UPLOAD_ORIGINALITY),
        'description': tk.StringVar(dialog, value=label_value),
        'notes': tk.StringVar(dialog, value=label_value),
        'tag': tk.StringVar(dialog, value=label_value),
        'language': tk.StringVar(dialog, value='Indonesia'),
        'tax_year': tk.StringVar(dialog, value=tax_year),
        'tax_month': tk.StringVar(dialog, value=''),
    }


def _sync_upload_label(variables, last_label, new):
    old = last_label['value']
    for key in ('document_no', 'sender', 'description', 'notes', 'tag'):
        current = variables[key].get().strip()
        if not current or current == old:
            variables[key].set(new)
    last_label['value'] = new


def _release_upload_dialog(editor, dialog, event):
    if event.widget is dialog:
        editor._upload_dialog = None
        editor._upload_dialog_binding = None
        editor._state.set_dialog_open(False)


def _upload_binding_current(editor, binding):
    if (not isinstance(binding, tuple) or len(binding) != 3
            or not editor._live_loaded or editor._state.phase is not Phase.IDLE):
        return False
    case_url, digest, overlay = binding
    return (editor._loaded_case_url == case_url
            and editor._loaded_digest == digest
            and editor._loaded_overlay == overlay
            and editor.fields['case_url'].get() == case_url)


def _choose_upload_file(editor, dialog, file_path, file_name):
    path = filedialog.askopenfilename(
        parent=dialog, title=copy_text('audit_program.upload_attachment'),
        filetypes=((copy_text('audit_program.filetype.attachment'),
                    '*.pdf *.doc *.docx'),))
    if path:
        file_path.set(path)
        file_name.set(Path(path).name)


def _submit_upload_dialog(editor, dialog, variables, file_path, error):
    binding = getattr(editor, '_upload_dialog_binding', None)
    if not _upload_binding_current(editor, binding):
        error.set(copy_text('audit_program.error.upload_start'))
        return
    fields, error_key = _upload_fields_from_variables(variables, file_path.get())
    if error_key is not None:
        error.set(copy_text(error_key))
        return
    label = variables['label'].get().strip()
    path = file_path.get()
    editor.attachment_label.set(label)
    dialog.destroy()
    editor._start_upload_flow(path, label, fields, binding)


def _build_upload_inputs(editor, dialog, body, variables):
    _upload_field(body, editor, 0, 0, 'audit_program.field.attachment_number',
                  variables['label'], colspan=3)
    _upload_field(
        body, editor, 2, 0, 'audit_program.upload.action',
        tk.StringVar(dialog, value=UPLOAD_ACTION_DISPLAY),
        choices=(UPLOAD_ACTION_DISPLAY,), readonly=True)
    _upload_field(
        body, editor, 2, 1, 'audit_program.upload.document_type',
        tk.StringVar(dialog, value=UPLOAD_TYPE_TITLE), readonly=True)
    _upload_field(body, editor, 2, 2, 'audit_program.upload.document_no',
                  variables['document_no'])
    _upload_checkbox(body, editor, 4, 0, 'audit_program.upload.taxpayer_document',
                     tk.BooleanVar(dialog, value=False))
    _upload_field(body, editor, 4, 1, 'audit_program.upload.document_date',
                  variables['document_date'])
    _upload_field(body, editor, 4, 2, 'audit_program.upload.receipt_date',
                  variables['receipt_date'])
    _upload_field(body, editor, 6, 0, 'audit_program.upload.subject',
                  variables['subject'])
    _upload_field(body, editor, 6, 1, 'audit_program.upload.sender',
                  variables['sender'])
    _upload_field(body, editor, 6, 2, 'audit_program.upload.originality',
                  variables['originality'], choices=UPLOAD_ORIGINALITY_OPTIONS,
                  readonly=True)
    _upload_field(body, editor, 8, 0, 'audit_program.upload.description',
                  variables['description'])
    _upload_field(body, editor, 8, 1, 'audit_program.upload.notes',
                  variables['notes'])
    _upload_field(body, editor, 8, 2, 'audit_program.upload.tag',
                  variables['tag'])
    _upload_field(
        body, editor, 10, 0, 'audit_program.upload.classification',
        tk.StringVar(dialog, value=UPLOAD_CLASSIFICATION_DISPLAY), readonly=True)
    _upload_field(body, editor, 10, 1, 'audit_program.upload.language',
                  variables['language'],
                  choices=tuple(name for name, _ in UPLOAD_LANGUAGE_OPTIONS),
                  readonly=True)
    _upload_checkbox(body, editor, 10, 2, 'audit_program.upload.physical_document',
                     tk.BooleanVar(dialog, value=False))
    _upload_field(body, editor, 12, 0, 'audit_program.upload.tax_year',
                  variables['tax_year'])
    _upload_field(body, editor, 12, 1, 'audit_program.upload.tax_month',
                  variables['tax_month'],
                  choices=('', *(name for name, _ in UPLOAD_MONTH_OPTIONS)),
                  readonly=True)


def _build_upload_footer(editor, dialog, body, variables):
    ttk.Label(body, text=copy_text('audit_program.upload.archive'),
              style='SPT.TLabel').grid(row=14, column=0, columnspan=3,
                                       sticky='w', pady=(editor._px(6), 0))
    file_frame = ttk.Frame(body, style='SPT.Card.TFrame')
    file_frame.grid(row=15, column=0, columnspan=3, sticky='ew')
    file_path = tk.StringVar(dialog, value='')
    file_name = tk.StringVar(dialog, value=copy_text('audit_program.upload.no_file'))
    editor._upload_dialog_file = file_path
    choose_button = editor._button(
        file_frame, 'audit_program.upload.choose_file',
        lambda: _choose_upload_file(editor, dialog, file_path, file_name))
    choose_button.pack(side='left')
    editor._upload_dialog_choose_button = choose_button
    ttk.Label(file_frame, textvariable=file_name, style='SPT.TLabel').pack(
        side='left', padx=(editor._px(8), 0))
    ttk.Label(body, text=copy_text('audit_program.upload.max_size'),
              style='SPT.TLabel').grid(row=16, column=0, columnspan=3,
                                       sticky='w', pady=(editor._px(4), 0))
    error = tk.StringVar(dialog)
    editor._upload_dialog_error = error
    ttk.Label(body, textvariable=error, style='SPT.Error.TLabel',
              wraplength=editor._px(850)).grid(
        row=17, column=0, columnspan=3, sticky='w', pady=(editor._px(4), 0))
    buttons = ttk.Frame(body, style='SPT.Card.TFrame')
    buttons.grid(row=18, column=0, columnspan=3, sticky='e',
                 pady=(editor._px(10), 0))
    editor._button(buttons, 'tools.close', dialog.destroy).pack(
        side='left', padx=(0, editor._px(8)))
    save_button = editor._button(
        buttons, 'audit_program.detail.save',
        lambda: _submit_upload_dialog(editor, dialog, variables, file_path, error),
        primary=True)
    save_button.pack(side='left')
    editor._upload_dialog_save_button = save_button


def _upload_confirmation_text(fields):
    months = {code: name for name, code in UPLOAD_MONTH_OPTIONS}
    languages = {code: name for name, code in UPLOAD_LANGUAGE_OPTIONS}
    def shown_date(value):
        return f'{value[8:10]}-{value[5:7]}-{value[:4]}'
    lines = (
        ('audit_program.upload.document_no', fields['document_no']),
        ('audit_program.upload.document_date', shown_date(fields['document_date'])),
        ('audit_program.upload.receipt_date', shown_date(fields['receipt_date'])),
        ('audit_program.upload.subject', fields['subject']),
        ('audit_program.upload.sender', fields['sender']),
        ('audit_program.upload.originality', fields['originality']),
        ('audit_program.upload.description', fields['description']),
        ('audit_program.upload.notes', fields['notes']),
        ('audit_program.upload.tag', fields['tag']),
        ('audit_program.upload.language', languages.get(fields['language'], '')),
        ('audit_program.upload.tax_year', fields['tax_year']),
        ('audit_program.upload.tax_month', months.get(fields['tax_month'], '')),
    )
    return '\n'.join(f'{copy_text(key)}: {value}' for key, value in lines)


def _open_upload_dialog(editor):
    dialog = tk.Toplevel(editor)
    editor._upload_dialog = dialog
    editor._upload_dialog_binding = (
        editor._loaded_case_url, editor._loaded_digest, editor._loaded_overlay)
    editor._state.set_dialog_open(True)
    dialog.bind('<Destroy>', lambda event: _release_upload_dialog(editor, dialog, event))
    dialog.transient(editor)
    dialog.title(copy_text('audit_program.upload_attachment'))
    configure_dialog(dialog, editor, size_dip=(920, 620))
    body = ttk.Frame(dialog, padding=editor._px(12), style='SPT.Card.TFrame')
    body.pack(fill='both', expand=True)
    for column in range(3):
        body.columnconfigure(column, weight=1)
    variables = _upload_dialog_variables(editor, dialog)
    editor._upload_dialog_fields = variables
    last_label = {'value': variables['label'].get().strip()}
    variables['label'].trace_add(
        'write', lambda *_: _sync_upload_label(
            variables, last_label, variables['label'].get().strip()))
    _build_upload_inputs(editor, dialog, body, variables)
    _build_upload_footer(editor, dialog, body, variables)
    dialog.bind('<Escape>', lambda _event: dialog.destroy())
    body.focus_set()

class _AuditProgramUploads:
    """Operator-selected Lampiran upload and staged live-row deletion."""
    def _show_attachments(self):
        self.attachment_table.delete(*self.attachment_table.get_children())
        pending = {
            row['aggregate_id'].lower()
            for row in self._pending_lampiran_deletions}
        for index, row in enumerate(self._live_lampirans):
            if row['aggregate_id'].lower() in pending:
                continue
            self.attachment_table.insert(
                '', 'end', iid=str(index),
                values=(row['document_number'], row['filename']))
        self._update_attachment_selection()

    def _delete_selected_attachment(self):
        if not self._allowed('delete_attachment'):
            return
        selected = self.attachment_table.selection()
        if not selected:
            return
        try:
            index = int(selected[0])
        except (TypeError, ValueError):
            return
        if not 0 <= index < len(self._live_lampirans):
            return
        row = self._live_lampirans[index]
        key = row['aggregate_id'].lower()
        if any(item['aggregate_id'].lower() == key
               for item in self._pending_lampiran_deletions):
            return
        self._pending_lampiran_deletions.append(dict(row))
        self._show_attachments()
        self.status.set(copy_text(
            'audit_program.delete_staged',
            count=len(self._pending_lampiran_deletions)))

    def _drop_staged_lampirans(self):
        if self._pending_lampiran_deletions:
            dropped = {
                row['aggregate_id'].lower()
                for row in self._pending_lampiran_deletions}
            self._live_lampirans[:] = [
                row for row in self._live_lampirans
                if row['aggregate_id'].lower() not in dropped]
            self._pending_lampiran_deletions = []
        self._show_attachments()

    def _upload_attachment(self):
        if not self._allowed('upload_attachment'):
            return
        if (self.fields['case_url'].get() != self._loaded_case_url
                or self._loaded_digest is None or self._loaded_overlay is None):
            self._invalidate_loaded()
            return
        if self._start_upload is None:
            self.status.set(copy_text('audit_program.error.upload_start'))
            return
        if getattr(self, '_upload_dialog', None) is not None:
            self._upload_dialog.lift()
            return
        _open_upload_dialog(self)

    def _start_upload_flow(self, path, label, upload_fields, binding):
        if not _upload_binding_current(self, binding):
            self.status.set(copy_text('audit_program.error.upload_start'))
            return
        self.status.set(copy_text('audit_program.upload_loading'))
        try:
            case_url, digest, overlay = binding
            started = self._start_upload(
                case_url, path, label, digest, overlay,
                upload_fields=upload_fields)
        except (OSError, RuntimeError, TypeError, ValueError):
            started = False
        if not started:
            self.status.set(copy_text('audit_program.error.upload_start'))
            return
        self._active_upload_fields = dict(upload_fields)
        self._upload_confirmed = False
        self._state.begin_upload()
        self.discard_staged()
        self._set_loading(True)

    def _confirm_upload(self, packet):
        if not self._upload_active or not self._live_loaded:
            return {'confirm': False}
        if packet.get('case_url') != self._loaded_case_url:
            return {'confirm': False}
        fields = packet.get('upload_fields')
        if (not valid_upload_fields(fields)
                or fields != getattr(self, '_active_upload_fields', None)):
            return {'confirm': False}
        body = format_text(
            'audit_program.upload_confirm_body',
            case_url=packet['case_url'], taxpayer=packet['taxpayer'], tin=packet['tin'],
            filename=packet['filename'], size=packet['size'], sha256=packet['sha256'],
            document_number=packet['document_number'])
        body += '\n\n' + _upload_confirmation_text(fields)
        if not messagebox.askyesno(
                copy_text('audit_program.upload_attachment'), body,
                parent=self, default='no'):
            return {'confirm': False}
        self._upload_confirmed = True
        return {'confirm': True, 'upload_fields': dict(fields)}


class AuditProgramWindow(_AuditProgramCatalog, _AuditProgramLayout, _AuditProgramSectionNav, _AuditProgramSections,
                         _AuditProgramDocuments, _AuditProgramDetails, _AuditProgramPositions,
                         _AuditProgramPositionDialogs, _AuditProgramUraian,
                         _AuditProgramLoadControl, _AuditProgramPosting,
                         _AuditProgramUploads, _AuditProgramTemplates,
                         _AuditProgramLoad, tk.Toplevel):
    def __init__(self, root, close, *, start_load=None, stop_load=None, start_sync=None,
                 start_save=None, start_upload=None, catalog=None, catalog_loader=None, year=None,
                 select_case=None):
        super().__init__(root)
        self.title(copy_text('tools.audit_program'))
        self.scale = configure_dialog(self, root, size_dip=(990, 650))
        self._close = close
        self._start_load = start_load
        self._stop_load = stop_load
        self._start_sync = start_sync
        self._start_save = start_save
        self._start_upload = start_upload
        self._select_case = select_case
        self._catalog = catalog or load_bundled_catalog()
        self._draft_catalog = self._catalog
        self._catalog_loader = catalog_loader
        self._state = AuditProgramEditorState()
        self._post_draft = None
        self._post_confirmed = False
        self._upload_confirmed = False
        self._loaded_case_url = None
        self._loaded_digest = None
        self._loaded_overlay = None
        self._staged_draft = None
        self._staged_accepted = False
        self._staged_digest = None
        self._staged_overlay = None
        self._staged_lampirans = ()
        self._live_lampirans = []
        self._pending_lampiran_deletions = []
        self._load_start_snapshot = None
        self.protocol('WM_DELETE_WINDOW', self._close_requested)
        self.status = tk.StringVar(self)
        self.fields = {name: tk.StringVar(self) for name in _HEADER}
        self.attachment_label = tk.StringVar(self)
        self._business_process = ''
        self._attachments_note = ''
        self.positions = []
        self.documents = []
        self.details = []
        self._position_dialog = None
        self._uraian_dialog = None
        self._document_dialog = None
        self._detail_dialog = None
        self._upload_dialog = None
        self._upload_dialog_binding = None
        self._active_upload_fields = None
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
        self._provenance_traces = []
        variable = self.fields['case_url']
        token = variable.trace_add('write', self._case_changed)
        self._provenance_traces.append((variable, token))
        self._case_trace = token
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
    def _upload_active(self):
        return self._state.phase is Phase.UPLOADING

    @property
    def _live_loaded(self):
        return self._state.live_loaded

    @property
    def _catalog_recovery(self):
        return self._state.recovery

    @property
    def _mapping_recovery(self):
        return self._state.mapping_recovery

    def allow_discard(self):
        if self._editor_dialog_open():
            return False
        current = self._snapshot()
        unchanged = (
            not self._catalog_recovery
            and replace(current, case_url=self._baseline.case_url) == self._baseline)
        return unchanged or (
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
