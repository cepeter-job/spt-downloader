"""Qt Audit Program editor backed by the existing private worker protocol."""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView,
    QLineEdit, QListWidget, QMessageBox, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from .audit_program import (
    AuditDetail, AuditDocument, AuditDraft, AuditDraftError, AuditPosition, borrow_document_label,
    borrow_document_options, catalog_digest, clear_local_draft, draft_to_record,
    clear_local_draft_pending_markers, duplicate_position_key, load_local_draft, load_packet_draft,
    load_packet_lampirans, load_template, local_draft_path, mark_local_draft_posting,
    merge_live_reload, next_free_position, position_choice_options, position_label,
    reconcile_draft_catalog, resolve_borrow_document, resolve_position_value,
    save_local_draft, save_template, validate_case_url, validate_detail, validate_document,
    validate_draft, validate_position, validate_return_type, validate_template,
    working_paper_spec,
)
from .audit_program_api import AuditProgramRefused, valid_upload_fields
from .audit_program_catalog import AuditCatalogError
from .audit_program_review import post_confirmation_text, upload_confirmation_text
from .audit_program_state import AuditProgramEditorState, Phase
from .kkp_plan import preview_digest
from .paths import workspace_root
from .qt_audit_forms import AuditFormDialog, AuditUploadForm, add_field, combo, set_choices
from .qt_interactions import RowPickerDialog, _TableModel, _table
from .qt_workspace import action_button, plain_label
from .ui_copy import copy_text, format_text


_PLAN = ('working_paper', 'return_type', 'position')
_URA = ('objective', 'method', 'technique', 'procedure', 'assignee')
_STOP_TEXT = {
    Phase.LOADING: 'audit_program.stopping', Phase.POSTING: 'audit_program.post_stopping',
    Phase.SYNCING: 'audit_program.sync_stopping', Phase.UPLOADING: 'audit_program.upload_stopping',
}
_ERRORS = frozenset({
    'case', 'version', 'purpose', 'period', 'papers', 'position', 'code', 'position_format',
    'mapping', 'duplicate', 'document', 'detail', 'size', 'text', 'uraian', 'conflict',
    'recovery',
})
_LOAD_HIGHLIGHT_STYLE = (
    'QPushButton { background-color: #166044; color: #ffffff; '
    'border: 1px solid #166044; border-radius: 4px; padding: 5px 9px; font-weight: bold; }'
    'QPushButton:hover { background-color: #114c36; }'
    'QPushButton:pressed { background-color: #0e3b2a; }'
    'QPushButton:disabled { background-color: #477562; color: #ffffff; border-color: #477562; }'
)


def _merge_live_progress(current, baseline, live, catalog):
    if current is None or current.case_url != live.case_url:
        raise AuditDraftError('case')
    if baseline is not None and baseline.case_url != live.case_url:
        raise AuditDraftError('case')
    if baseline is None:
        baseline = replace(
            current, purpose='', positions=(), business_process='',
            documents_to_borrow=(), attachments=(), detail_rows=())
    return merge_live_reload(current, baseline, live, catalog)


def _add_case_identity(layout, scope):
    identity = plain_label(format_text(
        'workspace.case_identity', npwp=scope.npwp, case_number=scope.case_number))
    layout.addWidget(identity)
    return identity


class _AuditLayout:
    def __init__(self, parent, scope, catalog_loader, resolve_case, start, stop, *, workspace=None):
        super().__init__(parent)
        self.setWindowTitle(copy_text('tools.audit_program'))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1060, 720)
        self._catalog_loader = catalog_loader
        self._catalog = self._draft_catalog = catalog_loader()
        self.scope = scope
        self._resolve_case, self._start, self._stop = resolve_case, start, stop
        self.workspace = Path(workspace) if workspace is not None else workspace_root()
        self.local_draft_path = local_draft_path(
            self.workspace, npwp=scope.npwp, year=scope.year,
            case_number=scope.case_number)
        self._state = AuditProgramEditorState()
        self._provenance = None
        self._staged = None
        self._load_case_url = None
        self._mapping_case_url = None
        self._pending_sync_reload = None
        self._recovery_progress = None
        self._live_baseline = None
        self._load_period_mismatch = False
        self._post = None
        self._upload = None
        self._write_confirmed = self._stopping = self._selecting_case = False
        self._live_attachments = ()
        self._deletions = []
        self._attachment_label = ''
        self.prompt = self.form_dialog = None
        self.close_workspace = False
        self.buttons, self._tables, self._row_buttons = {}, {}, {}
        self._build()
        restored, recovery_error = self._restore_or_init_draft(scope)
        self._apply_state()
        if restored is not None:
            self.status.setText(copy_text('audit_program.local_recovered'))
        elif recovery_error:
            self.status.setText(copy_text('audit_program.error.recovery'))

    def _restore_or_init_draft(self, scope):
        recovery_error = False
        try:
            restored = load_local_draft(
                self.local_draft_path, **self._local_scope(), catalog=self._catalog)
        except AuditDraftError:
            restored = None
            recovery_error = True
        except OSError:
            restored = None
            recovery_error = True
        if restored is not None:
            draft, baseline = restored
            self._recovery_progress = (draft, baseline)
            self._live_baseline = baseline
            self._populate(draft)
            return restored, False
        self._populate(AuditDraft(
            document_version=self._catalog['document_versions']['Normal'],
            purpose=self._catalog['audit_purposes']['COMPLIANCE'],
            period_start=f'{scope.year}-01', period_end=f'{scope.year}-12',
            working_papers=tuple(self._catalog['working_papers'].values()),
        ))
        return None, recovery_error

    def _local_scope(self):
        return {
            'npwp': self.scope.npwp,
            'year': self.scope.year,
            'case_number': self.scope.case_number,
        }

    def _build(self):
        layout = QVBoxLayout(self)
        actions = QGridLayout()
        for name, key, action, row, column, row_span in (
                ('load', 'load_live', self._load_live, 0, 0, 2),
                ('sync', 'sync_catalog', self._sync, 0, 1, 1),
                ('template', 'save_template', lambda: self._save(template=True), 0, 2, 1),
                ('load_template', 'load_template', self._load_template, 1, 2, 1),
                ('save', 'save', lambda: self._save(template=False), 1, 1, 1)):
            button = self._button(name, f'audit_program.{key}', action)
            if name == 'load':
                button.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                button.setStyleSheet(_LOAD_HIGHLIGHT_STYLE)
            actions.addWidget(button, row, column, row_span, 1)
        layout.addLayout(actions)

        content = QHBoxLayout()
        self.sections = QListWidget()
        self.sections.setAccessibleName(self.windowTitle())
        self.sections.setMinimumWidth(225)
        self.sections.setMaximumWidth(270)
        self.sections.setWordWrap(True)
        self.pages = QStackedWidget()
        self.sections.currentRowChanged.connect(self.pages.setCurrentIndex)
        content.addWidget(self.sections)
        content.addWidget(self.pages, 1)
        layout.addLayout(content, 1)
        self._case_page()

        page = self._page('business_process')
        page.addWidget(plain_label(copy_text('audit_program.field.detail_rows')))
        self._table_page(page, 'detail', 'business_process',
                         tuple(f'audit_program.detail.column.{key}' for key in ('purpose', 'technique', 'procedure')),
                         (('add_detail', 'detail.add', lambda: self._edit_detail(None)),
                          ('edit_detail', 'detail.edit', lambda: self._edit_detail(self._selected('detail'))),
                          ('remove_detail', 'detail.remove', lambda: self._remove('detail', 'detail_rows'))))
        page = self._page('positions')
        self.papers = add_field(self._form(page), 'audit_program.field.working_paper', QListWidget())
        self.papers.setMaximumHeight(96)
        self.papers.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table_page(page, 'position', 'positions', tuple(f'audit_program.field.{key}' for key in _PLAN),
                         (('add_position', 'add_position', lambda: self._edit_position(None)),
                          ('edit_position', 'edit_position', lambda: self._edit_position(self._selected('position'))),
                          ('remove_position', 'remove_position', lambda: self._remove('position', 'positions')),
                          ('duplicate_position', 'duplicate_position', self._duplicate_position)))
        page = self._page('general')
        page.addWidget(plain_label(copy_text('audit_program.section.general_note')))
        page.addStretch()
        self._table_page(self._page('uraian'), 'uraian', 'uraian',
                         tuple(f'audit_program.field.{key}' for key in (*_PLAN, *_URA)),
                         (('edit_uraian', 'edit_uraian', self._edit_uraian),))
        self._table_page(self._page('borrow'), 'document', 'borrow',
                         ('audit_program.borrow.document', 'audit_program.borrow.remark'),
                         (('add_document', 'borrow.add', lambda: self._edit_document(None)),
                          ('edit_document', 'borrow.edit', lambda: self._edit_document(self._selected('document'))),
                          ('remove_document', 'borrow.remove', lambda: self._remove('document', 'documents_to_borrow'))))
        page = self._page('attachments')
        page.addWidget(plain_label(copy_text('audit_program.section.live_lampirans')))
        self._table_page(page, 'attachment', 'attachments',
                         ('audit_program.attachment.document', 'audit_program.attachment.filename'),
                         (('upload_attachment', 'upload_attachment', self._prepare_upload),
                          ('delete_attachment', 'delete_attachment', self._stage_deletion)))
        self.sections.setCurrentRow(0)

        self.status = plain_label()
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        footer.addWidget(self._button('stop', 'action.stop', self._stop))
        footer.addStretch()
        footer.addWidget(self._button('post', 'audit_program.post_coretax', self._post_live))
        layout.addLayout(footer)

    def _page(self, name):
        page = QWidget()
        self.pages.addWidget(page)
        self.sections.addItem(copy_text(f'audit_program.tab.{name}'))
        return QVBoxLayout(page)

    @staticmethod
    def _form(layout):
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addLayout(form)
        return form

    def _case_page(self):
        page = self._page('case')
        scope = self.scope
        self.scope_summary = plain_label(f'{scope.case.name} · {scope.year}')
        page.addWidget(self.scope_summary)
        self.scope_identity = _add_case_identity(page, scope)
        form = self._form(page)
        self.case_fields = {}
        for key in ('document_version', 'purpose', 'period_start', 'period_end'):
            widget = combo((), '', editable=True) if key == 'purpose' else QLineEdit(readOnly=True)
            self.case_fields[key] = add_field(form, f'audit_program.field.{key}', widget)
        page.addStretch()

    def _button(self, name, key, action):
        button = self.buttons[name] = action_button(key, action)
        button.setAutoDefault(False)
        return button

    def _clear_load_highlight(self):
        self.buttons['load'].setStyleSheet('')

    def _table_page(self, layout, name, section, headings, actions):
        model = _TableModel(headings, [], self)
        table = _table(model, f'audit_program.tab.{section}')
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = table.horizontalHeader()
        if name == 'uraian':
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            header.setDefaultSectionSize(170)
        else:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.selectionModel().selectionChanged.connect(self._apply_state)
        self._tables[name] = table
        layout.addWidget(table, 1)
        buttons = QHBoxLayout()
        for action, key, callback in actions:
            buttons.addWidget(self._button(action, f'audit_program.{key}', callback))
            if not action.startswith('add_') and action != 'upload_attachment':
                self._row_buttons[action] = name
        buttons.addStretch()
        layout.addLayout(buttons)


class _AuditRows:
    def _selected(self, table):
        rows = self._tables[table].selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _apply_state(self):
        state = self._state
        busy = state.busy or self._selecting_case
        for name, button in self.buttons.items():
            table = self._row_buttons.get(name)
            selected = table is not None and self._selected(table) is not None
            enabled = state.control_enabled(name, selected=selected)
            if name == 'stop':
                enabled = busy and not self._stopping
            else:
                enabled = enabled and not busy
            button.setEnabled(enabled)
        if not state.live_loaded:
            self.sections.setCurrentRow(0)
        self.sections.setEnabled(state.live_loaded and not busy)
        self.case_fields['purpose'].setEnabled(state.live_loaded and not (busy or state.recovery))

    def _populate(self, draft):
        self._draft = self._baseline = draft
        for key, widget in self.case_fields.items():
            if key == 'purpose':
                set_choices(widget, (self._catalog['audit_purposes']['COMPLIANCE'],), draft.purpose)
            else:
                widget.setText(getattr(draft, key))
        self.papers.clear()
        self.papers.addItems(draft.working_papers)
        self._show_rows()

    def _snapshot(self):
        return replace(self._draft, purpose=self.case_fields['purpose'].currentText())

    def _show_rows(self, table_name=None, selection=None):
        draft = self._draft
        catalog = self._draft_catalog
        positions = [(item.working_paper, catalog['return_sheet_types'].get(item.return_type, item.return_type),
                      position_label(item.position, item.working_paper, catalog)) for item in draft.positions]
        deleted = {row['aggregate_id'].lower() for row in self._deletions}
        self._visible_attachments = tuple(row for row in self._live_attachments
                                          if row['aggregate_id'].lower() not in deleted)
        rows = {
            'position': positions,
            'uraian': [row + tuple(getattr(item, field) for field in _URA)
                       for row, item in zip(positions, draft.positions, strict=True)],
            'detail': [(item.purpose, item.technique, item.procedure) for item in draft.detail_rows],
            'document': [(borrow_document_label(item.document, catalog), item.remark)
                         for item in draft.documents_to_borrow],
            'attachment': [(row['document_number'], row['filename']) for row in self._visible_attachments],
        }
        for name, table in self._tables.items():
            table.model().replace(rows[name])
            if selection is not None and (name == table_name or
                                          {name, table_name} == {'position', 'uraian'}):
                table.selectRow(selection)
        self._apply_state()

    def _open_form(self, dialog, apply):
        self.form_dialog = dialog
        self._state.set_dialog_open(True)

        def finished(result):
            self.form_dialog = None
            self._state.set_dialog_open(False)
            value = dialog.result_value
            dialog.deleteLater()
            if result == QDialog.DialogCode.Accepted:
                apply(value)

        dialog.finished.connect(finished)
        dialog.open()

    def _update_row(self, attribute, table, index, item):
        rows = list(getattr(self._draft, attribute))
        if index is None:
            index = len(rows)
            rows.append(item)
        elif item is None:
            del rows[index]
            index = None
        else:
            rows[index] = item
        self._draft = replace(self._draft, **{attribute: tuple(rows)})
        self._show_rows(table, index)

    def _remove(self, table, attribute):
        index = self._selected(table)
        if index is not None and self._state.action_allowed(f'remove_{table}'):
            self._update_row(attribute, table, index, None)


class _AuditRowEditors:
    def _edit_position(self, index, *, duplicate=None):
        action = 'add_position' if index is None else 'edit_position'
        if not self._state.action_allowed(action):
            return
        papers = self._draft.working_papers
        if not papers:
            self.status.setText(copy_text('audit_program.error.papers'))
            return
        if duplicate is not None:
            item = duplicate
            action = 'duplicate_position'
        elif index is None:
            item = AuditPosition(papers[0] if len(papers) == 1 else '', '', '')
        else:
            item = self._draft.positions[index]
        catalog = self._catalog
        dialog = AuditFormDialog(self, f'audit_program.{action}', 'audit_program.apply_position')
        paper = dialog.add('working_paper', 'audit_program.field.working_paper', item.working_paper, options=papers)
        return_type = dialog.add('return_type', 'audit_program.field.return_type', options=())
        position = dialog.add('position', 'audit_program.field.position', options=(), editable=True)

        def setup_choices(paper_value, current_type='', current_position=''):
            available = catalog['return_sheet_types']
            spec = working_paper_spec(paper_value, catalog) if paper_value else None
            allowed = spec.allowed_return_types if spec is not None else None
            set_choices(return_type, tuple(caption for code, caption in available.items()
                                          if allowed is None or code in allowed), current_type)
            options = position_choice_options(paper_value, catalog) if paper_value else ()
            set_choices(position, tuple(label for label, _ in options), current_position)

        setup_choices(item.working_paper,
                      catalog['return_sheet_types'].get(item.return_type, item.return_type),
                      position_label(item.position, item.working_paper, catalog))
        paper.currentTextChanged.connect(setup_choices)
        dialog.form.addRow(action_button('audit_program.pick_position',
                                         lambda: self._pick_position(dialog, paper, position)))

        def collect():
            value = paper.currentText()
            candidate = replace(item, working_paper=value, return_type=return_type.currentText(),
                                position=resolve_position_value(position.currentText(), value, catalog))
            try:
                validate_position(candidate, papers, catalog)
                candidate = replace(candidate, return_type=validate_return_type(candidate.return_type, value, catalog))
                key = duplicate_position_key(candidate, catalog)
                if any(other != index and duplicate_position_key(row, catalog) == key
                       for other, row in enumerate(self._draft.positions)):
                    raise AuditDraftError('duplicate')
            except AuditDraftError as error:
                dialog.error.setText(copy_text(f'audit_program.error.{error}'))
                return None
            return candidate

        dialog.collect = collect
        self._open_form(dialog, lambda item: self._update_row('positions', 'position', index, item))

    def _pick_position(self, form, paper, position):
        value = paper.currentText()
        options = position_choice_options(value, self._catalog) if value else ()
        if not options:
            form.error.setText(copy_text('audit_program.pick.none' if value else 'audit_program.pick.need_paper'))
            return
        picker = RowPickerDialog(
            form, title='audit_program.pick_position', headings=('audit_program.field.position',),
            rows=[(label,) for label, _ in options], help_key='audit_program.pick.note',
            confirm='audit_program.apply_position', decline='tools.close')

        def finished(result):
            index = picker.selected_row()
            if result == QDialog.DialogCode.Accepted and index is not None:
                position.setEditText(options[index][0])
            picker.deleteLater()

        picker.finished.connect(finished)
        picker.open()

    def _duplicate_position(self):
        index = self._selected('position')
        if index is None or not self._state.action_allowed('duplicate_position'):
            return
        item = self._draft.positions[index]
        code = next_free_position(item.working_paper, self._draft.positions, self._catalog)
        if code is None:
            self.status.setText(copy_text('audit_program.pick.none'))
            return
        self._edit_position(None, duplicate=replace(item, position=code))

    def _edit_uraian(self):
        index = self._selected('uraian')
        if index is None or not self._state.action_allowed('edit_uraian'):
            return
        item = self._draft.positions[index]
        dialog = AuditFormDialog(self, 'audit_program.edit_uraian', 'audit_program.apply_position')
        dialog.add('objective', 'audit_program.field.objective', item.objective)
        dialog.add('method', 'audit_program.field.method', item.method,
                   options=tuple(self._catalog['methods'].values()))
        dialog.add_techniques('audit_program.field.technique', self._catalog, item.technique)
        dialog.add('procedure', 'audit_program.field.procedure', item.procedure, multiline=True)
        dialog.add('assignee', 'audit_program.field.assignee', item.assignee)

        def collect():
            updated = replace(item, **{name: dialog.value(name) for name in _URA})
            try:
                validate_position(updated, self._draft.working_papers, self._catalog)
            except AuditDraftError:
                dialog.error.setText(copy_text('audit_program.error.uraian'))
                return None
            return updated

        dialog.collect = collect
        self._open_form(dialog, lambda item: self._update_row('positions', 'uraian', index, item))

    def _edit_document(self, index):
        action = 'add_document' if index is None else 'edit_document'
        if not self._state.action_allowed(action):
            return
        item = AuditDocument() if index is None else self._draft.documents_to_borrow[index]
        catalog = self._catalog
        dialog = AuditFormDialog(self, f'audit_program.borrow.{"add" if index is None else "edit"}',
                                 'audit_program.borrow.apply')
        dialog.add('document', 'audit_program.borrow.document', borrow_document_label(item.document, catalog),
                   options=borrow_document_options(catalog), editable=True)
        dialog.add('remark', 'audit_program.borrow.remark', item.remark)

        def collect():
            document = AuditDocument(resolve_borrow_document(dialog.value('document'), catalog),
                                     dialog.value('remark'))
            try:
                validate_document(document)
            except AuditDraftError:
                dialog.error.setText(copy_text('audit_program.error.document'))
                return None
            return document

        dialog.collect = collect
        self._open_form(dialog, lambda item: self._update_row('documents_to_borrow', 'document', index, item))

    def _edit_detail(self, index):
        action = 'add_detail' if index is None else 'edit_detail'
        if not self._state.action_allowed(action):
            return
        item = AuditDetail() if index is None else self._draft.detail_rows[index]
        dialog = AuditFormDialog(self, 'audit_program.detail.title', 'audit_program.detail.save')
        purpose = dialog.add('purpose', 'audit_program.detail.purpose', item.purpose)
        techniques = dialog.add_techniques('audit_program.detail.technique', self._catalog, item.technique)
        procedure = dialog.add('procedure', 'audit_program.detail.procedure', item.procedure,
                               multiline=True)
        picked = tuple(index for index in range(techniques.count()) if techniques.item(index).isSelected())

        def reset():
            purpose.setText(item.purpose)
            procedure.setPlainText(item.procedure)
            techniques.clearSelection()
            for row in picked:
                techniques.item(row).setSelected(True)
            dialog.error.clear()

        dialog.actions.insertWidget(1, action_button('audit_program.detail.reset', reset))

        def collect():
            detail = AuditDetail(*(dialog.value(name) for name in ('purpose', 'technique', 'procedure')))
            try:
                validate_detail(detail)
            except AuditDraftError:
                dialog.error.setText(copy_text('audit_program.error.detail'))
                return None
            return detail

        dialog.collect = collect
        self._open_form(dialog, lambda item: self._update_row('detail_rows', 'detail', index, item))


class _AuditLocalDraft:
    def _set_error(self, error, fallback):
        code = str(error)
        self.status.setText(copy_text(f'audit_program.error.{code}' if code in _ERRORS else fallback))

    def _save(self, *, template):
        action = 'save_template' if template else 'save_draft'
        if not self._state.action_allowed(action):
            return
        draft = self._snapshot()
        catalog = self._draft_catalog
        try:
            if template:
                validate_template(draft, catalog=catalog)
                path, _ = QFileDialog.getSaveFileName(
                    self, copy_text('audit_program.save_template'),
                    'audit-program-template.json', copy_text('audit_program.filetype') + ' (*.json)')
                if not path:
                    return
                if not Path(path).suffix:
                    path += '.json'
                save_template(Path(path), draft, catalog=catalog)
            else:
                validate_draft(draft, catalog=catalog)
                baseline = (self._live_baseline if self._live_baseline is not None
                            else self._baseline)
                save_local_draft(
                    self.local_draft_path, draft, baseline=baseline,
                    catalog=catalog, **self._local_scope())
        except AuditDraftError as error:
            self._set_error(error, 'audit_program.error.save')
            return
        except OSError:
            self.status.setText(copy_text('audit_program.error.save'))
            return
        if not template and (self._recovery_progress is not None
                             or not self._state.live_loaded):
            self._recovery_progress = (draft, baseline)
        self._baseline = draft
        self.status.setText(copy_text('audit_program.template_saved' if template else 'audit_program.saved'))
        if not template:
            prompt = self.prompt = QMessageBox(
                QMessageBox.Icon.Information, copy_text('audit_program.save_local'),
                copy_text('audit_program.save_success_popup'), QMessageBox.StandardButton.Ok, self)
            prompt.finished.connect(self._dismiss_prompt)
            prompt.open()

    def _show_post_success_popup(self):
        self._dismiss_prompt()
        prompt = self.prompt = QMessageBox(
            QMessageBox.Icon.Information, copy_text('audit_program.post_coretax'),
            copy_text('audit_program.post_success_popup'), QMessageBox.StandardButton.Ok, self)
        prompt.finished.connect(self._dismiss_prompt)
        prompt.open()

    def _load_template(self):
        if not self._state.action_allowed('load_template'):
            return
        path, _ = QFileDialog.getOpenFileName(
            self, copy_text('audit_program.load_template'), '', copy_text('audit_program.filetype') + ' (*.json)')
        if not path:
            return
        try:
            draft = load_template(Path(path), catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(error, 'audit_program.error.template_load')
            return
        except OSError:
            self.status.setText(copy_text('audit_program.error.template_load'))
            return

        def apply():
            self._invalidate_loaded()
            self._recovery_progress = None
            self._live_baseline = None
            self._populate(replace(draft, case_url=self._draft.case_url))
            self.status.setText(copy_text('audit_program.template_loaded'))

        self._before_discard(apply)

    def _question(self, title, message, confirmed):
        if self.prompt is not None:
            return
        buttons = QMessageBox.StandardButton
        prompt = self.prompt = QMessageBox(QMessageBox.Icon.Question, copy_text(title), message,
                                           buttons.Yes | buttons.No, self)
        prompt.setDefaultButton(buttons.No)
        prompt.setEscapeButton(buttons.No)
        prompt.setTextFormat(Qt.TextFormat.PlainText)

        def finished(result):
            if self.prompt is prompt:
                self.prompt = None
                prompt.deleteLater()
                confirmed(result == buttons.Yes)

        prompt.finished.connect(finished)
        prompt.open()

    def _dismiss_prompt(self):
        prompt, self.prompt = self.prompt, None
        if prompt is not None:
            prompt.hide()
            prompt.deleteLater()

    def _before_discard(self, action, *, for_load=False):
        if self.prompt is not None or self.form_dialog is not None:
            return
        if self._state.recovery and for_load:
            key = 'audit_program.catalog_confirm'
        elif (self._deletions or self._state.recovery
              or replace(self._snapshot(), case_url=self._baseline.case_url) != self._baseline):
            key = 'audit_program.discard'
        else:
            action()
            return
        self._question('tools.audit_program', copy_text(key), lambda yes: action() if yes else None)


class _AuditLiveLoad:
    def set_busy(self, busy, message):
        self._selecting_case = busy
        self._stopping = False
        self.status.setText(message)
        self._apply_state()

    def _load_live(self):
        if not self._state.action_allowed('load_live') or self._selecting_case:
            return
        self._clear_load_highlight()
        if self._provenance is not None:
            self.apply_case_selection({'url': self._provenance[0]})
        else:
            self._resolve_case()

    def apply_case_selection(self, option):
        if not self._state.action_allowed('load_live') or self._selecting_case:
            return
        try:
            url = validate_case_url(option['url'])
        except (AuditDraftError, KeyError):
            self.status.setText(copy_text('audit_program.error.case'))
            return
        self._before_discard(lambda: self._start_load(url), for_load=True)

    def _start_load(self, url, message='audit_program.loading'):
        if self._start(url, message):
            if url != self._draft.case_url:
                self._attachment_label = ''
                self._invalidate_loaded()
            self._load_case_url = url
            self._staged = None
            self._begin(Phase.LOADING, message)
        else:
            self.status.setText(copy_text('audit_program.error.start'))

    def _sync(self):
        if not self._state.action_allowed('sync_catalog'):
            return
        url = self._mapping_case_url or self._draft.case_url
        if self._start(url, 'audit_program.sync_loading', sync_catalog=True):
            self._begin(Phase.SYNCING, 'audit_program.sync_loading')
        else:
            self.status.setText(copy_text('audit_program.error.sync_start'))

    def _finish_sync(self, *, closing=False):
        prior = self._draft_catalog
        had_live = self._state.live_loaded and self._provenance is not None
        url = self._mapping_case_url or self._draft.case_url
        try:
            entries = self._catalog_loader()
            reconcile_draft_catalog(AuditDraft(document_version='', purpose=''), prior, entries)
        except (OSError, ValueError):
            self.status.setText(copy_text('audit_program.error.catalog'))
            return
        recovery = self._recovery_progress
        rec_draft = rec_baseline = None
        try:
            current = reconcile_draft_catalog(self._snapshot(), prior, entries)
            baseline = reconcile_draft_catalog(self._baseline, prior, entries)
            live_baseline = (reconcile_draft_catalog(self._live_baseline, prior, entries)
                             if self._live_baseline is not None else None)
            if recovery is not None:
                rec_draft, rec_baseline = recovery
                rec_draft = reconcile_draft_catalog(rec_draft, prior, entries)
                rec_baseline = (reconcile_draft_catalog(rec_baseline, prior, entries)
                                if rec_baseline is not None else None)
        except AuditCatalogError:
            self._invalidate_loaded()
            self._catalog = entries
            self._state.enter_recovery()
            self.status.setText(copy_text('audit_program.catalog_recovery'))
            return
        self._catalog = self._draft_catalog = entries
        self._state.exit_recovery()
        self._state.exit_mapping_recovery()
        self._mapping_case_url = None
        self._populate(current)
        self._baseline = baseline
        self._live_baseline = live_baseline
        if recovery is not None:
            self._recovery_progress = (rec_draft, rec_baseline)
        if closing or not url:
            self.status.setText(copy_text('audit_program.sync_complete'))
            return
        has_progress = had_live or recovery is not None
        merge_baseline = (rec_baseline if recovery is not None
                          else live_baseline if live_baseline is not None else baseline)
        self._pending_sync_reload = (
            url, current if has_progress else None,
            merge_baseline if has_progress else None)
        self._start_load(url, 'audit_program.sync_reload_loading')
        if self._state.phase is not Phase.LOADING:
            self._pending_sync_reload = None
        else:
            self.status.setText(copy_text('audit_program.sync_reload_loading'))
            self._apply_state()

    def _begin(self, phase, key):
        start = {
            Phase.LOADING: self._state.begin_load, Phase.POSTING: self._state.begin_post,
            Phase.SYNCING: self._state.begin_sync, Phase.UPLOADING: self._state.begin_upload,
        }[phase]
        start()
        self._stopping = self._write_confirmed = False
        self.status.setText(copy_text(key))
        self._apply_state()
        self.buttons['stop'].setFocus()

    def stopping(self, message=None):
        self._dismiss_prompt()
        self._stopping = True
        self._staged = None
        self.status.setText(message if message is not None else copy_text(_STOP_TEXT[self._state.phase]))
        self._apply_state()

    def _invalidate_loaded(self):
        self._state.set_live_loaded(False)
        self._state.exit_mapping_recovery()
        self._mapping_case_url = None
        self._provenance = None
        self._live_attachments = ()
        self._deletions.clear()
        self._show_rows()


class _AuditLiveWrite:
    def _post_live(self):
        if not self._state.action_allowed('post') or self._provenance is None:
            return
        draft = self._snapshot()
        case_url, digest, overlay = self._provenance
        try:
            validate_draft(draft, catalog=self._catalog)
        except AuditDraftError as error:
            self._set_error(error, 'audit_program.error.save')
            return
        if draft.case_url != case_url:
            self._invalidate_loaded()
            return
        if not mark_local_draft_posting(self.local_draft_path):
            self.status.setText(copy_text('audit_program.error.post_start'))
            return
        if not self._start(case_url, 'audit_program.post_loading', save=True, digest=digest, overlay=overlay):
            clear_local_draft_pending_markers(self.local_draft_path)
            self.status.setText(copy_text('audit_program.error.post_start'))
            return
        self._post = draft
        self._begin(Phase.POSTING, 'audit_program.post_loading')

    def _prepare_upload(self):
        if not self._state.action_allowed('upload_attachment') or self._provenance is None:
            return
        binding = self._provenance
        dialog = AuditUploadForm(self, self._attachment_label, self._draft.period_start)
        self._open_form(dialog, lambda result: self._start_upload(binding, result))

    def _start_upload(self, binding, result):
        if binding is not self._provenance or not self._state.action_allowed('upload_attachment'):
            return
        case_url, digest, overlay = binding
        path, label, fields = result
        if self._draft.case_url != case_url or not self._start(
                case_url, 'audit_program.upload_loading', upload=True, file=path, document_number=label,
                digest=digest, overlay=overlay, upload_fields=fields):
            self.status.setText(copy_text('audit_program.error.upload_start'))
            return
        self._attachment_label = label
        self._upload = fields
        self._begin(Phase.UPLOADING, 'audit_program.upload_loading')

    def _stage_deletion(self):
        index = self._selected('attachment')
        if index is not None and self._state.action_allowed('delete_attachment'):
            self._deletions.append(dict(self._visible_attachments[index]))
            self._show_rows()
            self.status.setText(copy_text('audit_program.delete_staged', count=len(self._deletions)))

    def present(self, kind, packet, send):
        if kind == 'audit_program' and self._state.phase is Phase.LOADING:
            self._stage_load(packet, send)
        elif kind == 'audit_program_save' and self._state.phase is Phase.POSTING:
            self._review_post(packet, send)
        elif kind == 'audit_program_upload' and self._state.phase is Phase.UPLOADING:
            self._review_upload(packet, send)
        else:
            self._stop()

    def _stage_load(self, packet, send):
        try:
            draft = load_packet_draft(packet, catalog=self._catalog)
            attachments = load_packet_lampirans(packet)
        except AuditDraftError:
            send({'received': False})
            self.status.setText(copy_text('audit_program.error.load'))
            return
        if (draft.case_url != self._load_case_url or packet.get('catalog_digest') != catalog_digest(self._catalog)
                or packet.get('digest') is None or packet.get('overlay') is None):
            send({'received': False})
            self.status.setText(copy_text('audit_program.error.load'))
            return
        if not draft.period_start[:4] <= self.scope.year <= draft.period_end[:4]:
            self._staged = None
            self._invalidate_loaded()
            self._load_period_mismatch = True
            self.status.setText(copy_text('audit_program.error.workspace_period'))
            send({'received': False})
            return
        if send({'received': True, 'digest': preview_digest(packet)}):
            self._staged = draft, packet['digest'], packet['overlay'], attachments

    def _review_post(self, packet, send):
        draft = self._post
        if packet.get('case_url') != draft.case_url or self._provenance is None:
            send({'confirm': False})
            return
        try:
            body = post_confirmation_text(packet, draft, self._provenance[2], self._baseline,
                                          self._catalog, len(self._deletions))
            reply = {'confirm': True, 'draft': draft_to_record(draft, catalog=self._catalog),
                     'catalog_digest': catalog_digest(self._catalog)}
        except (AuditDraftError, AuditProgramRefused):
            send({'confirm': False})
            self.status.setText(copy_text('audit_program.error.mapping'))
            return
        if self._deletions:
            reply['lampiran_deletions'] = [dict(row) for row in self._deletions]
        self._review_write('audit_program.post_coretax', body, reply, send)

    def _review_upload(self, packet, send):
        fields = packet.get('upload_fields')
        if (self._provenance is None or packet.get('case_url') != self._provenance[0]
                or not valid_upload_fields(fields) or fields != self._upload):
            send({'confirm': False})
            return
        self._review_write('audit_program.upload_attachment', upload_confirmation_text(packet),
                           {'confirm': True, 'upload_fields': dict(fields)}, send)

    def _review_write(self, title, body, reply, send):
        def respond(approved):
            self._write_confirmed = approved
            send(reply if approved else {'confirm': False})

        self._question(title, body, respond)


class AuditProgramDialog(_AuditLayout, _AuditRows, _AuditRowEditors, _AuditLocalDraft,
                         _AuditLiveLoad, _AuditLiveWrite, QDialog):
    @property
    def _live_loaded(self):
        return self._state.live_loaded

    def update_job(self, event, message, *, closing=False):
        if event['type'] != 'terminal':
            if not (self._stopping or self._load_period_mismatch):
                self.status.setText(message)
            return
        self._dismiss_prompt()
        phase = self._state.phase
        self._state.end_phase()
        self.status.setText(message)
        status, code = event['status'], event.get('message_code')
        if phase is Phase.LOADING:
            self._finish_load(status, code, closing=closing)
        elif phase is Phase.SYNCING and status == 'COMPLETE':
            self._finish_sync(closing=closing)
        elif phase in (Phase.POSTING, Phase.UPLOADING):
            self._finish_write(phase, status, code, closing=closing)
        self._stopping = self._write_confirmed = False
        self._apply_state()

    def _finish_load(self, status, code, *, closing):
        staged, self._staged = self._staged, None
        url, self._load_case_url = self._load_case_url, None
        pending, self._pending_sync_reload = self._pending_sync_reload, None
        mismatch, self._load_period_mismatch = self._load_period_mismatch, False
        if mismatch:
            if not self._stopping:
                self.status.setText(copy_text('audit_program.error.workspace_period'))
            return
        if status != 'COMPLETE':
            if code == 'audit_program.mapping_blocked':
                self._invalidate_loaded()
                self._mapping_case_url = url
                self._state.enter_mapping_recovery()
            return
        if staged is None or self._stopping:
            self.status.setText(copy_text('audit_program.error.commit'))
            return
        draft, digest, overlay, live_attachments = staged
        if not draft.working_papers:
            draft = replace(draft, working_papers=tuple(self._catalog['working_papers'].values()))
        self._commit_loaded_draft(
            draft, digest, overlay, live_attachments, url, pending, closing)

    def _load_progress(self, live_draft, url, pending):
        auto_reload = (
            pending is not None and url is not None and pending[0] == live_draft.case_url)
        if auto_reload:
            if pending[1] is None:
                return live_draft, True, False
            merged = _merge_live_progress(pending[1], pending[2], live_draft, self._catalog)
            return merged, True, False
        recovery = self._recovery_progress
        if recovery is None:
            return live_draft, False, False
        merged = _merge_live_progress(recovery[0], recovery[1], live_draft, self._catalog)
        return merged, False, True

    def _set_loaded_status(self, auto_reload, recovered):
        if auto_reload:
            key = 'audit_program.sync_reloaded'
        elif recovered:
            key = 'audit_program.recovered_loaded'
        else:
            key = 'audit_program.loaded_live'
        self.status.setText(copy_text(key))

    def _commit_loaded_draft(self, draft, digest, overlay, live_attachments, url, pending, closing):
        live_draft = draft
        try:
            draft, auto_reload, recovered = self._load_progress(live_draft, url, pending)
        except AuditDraftError as error:
            self._state.set_live_loaded(False)
            self._provenance = None
            self._set_error(error, 'audit_program.error.load')
            return
        self._live_attachments = live_attachments
        prior_deletions = list(self._deletions)
        self._draft_catalog = self._catalog
        if auto_reload:
            self._deletions[:] = [row for row in prior_deletions
                                  if row in self._live_attachments]
        else:
            self._deletions.clear()
        self._state.exit_recovery()
        self._state.exit_mapping_recovery()
        self._mapping_case_url = None
        self._state.set_live_loaded(True)
        self._provenance = draft.case_url, digest, overlay
        self._populate(draft)
        self._baseline = live_draft
        self._live_baseline = live_draft
        self._recovery_progress = None
        self._set_loaded_status(auto_reload, recovered)
        if not closing and not auto_reload and not recovered:
            prompt = self.prompt = QMessageBox(
                QMessageBox.Icon.Information, copy_text('audit_program.load_live'),
                copy_text('audit_program.load_success_popup'), QMessageBox.StandardButton.Ok, self)
            prompt.finished.connect(self._dismiss_prompt)
            prompt.open()

    def _finish_write(self, phase, status, code, *, closing=False):
        if phase is Phase.POSTING and (
                status == 'BLOCKED'
                or (status == 'CANCELLED' and not self._write_confirmed)):
            clear_local_draft_pending_markers(self.local_draft_path)
        if status == 'COMPLETE' and phase is Phase.POSTING:
            self._baseline = self._post
            self._live_baseline = self._post
            self._recovery_progress = None
            self._live_attachments = self._visible_attachments
            self._deletions.clear()
            self._show_rows()
            clear_local_draft(self.local_draft_path)
            if not closing:
                self._show_post_success_popup()
        elif (status in ('COMPLETE', 'PARTIAL', 'ERROR')
              or (status == 'CANCELLED' and self._write_confirmed)
              or (status == 'BLOCKED' and (code in ('audit_program.post_stale', 'audit_program.upload_stale')
                                           or (phase is Phase.POSTING and self._deletions)))):
            self._invalidate_loaded()
        self._post = self._upload = None

    def request_workspace_close(self):
        if self._state.busy or self._selecting_case:
            return
        self._before_discard(self._accept_workspace_close)

    def _accept_workspace_close(self):
        self.close_workspace = True
        super().reject()

    def reject(self):
        if self._state.busy or self._selecting_case:
            self._stop()
            return
        self._before_discard(super().reject)
