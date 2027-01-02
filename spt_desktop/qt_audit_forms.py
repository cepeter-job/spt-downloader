"""Qt forms for Audit Program row editing and Lampiran input."""

import re
from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)

from .audit_program_api import (
    UPLOAD_ACTION_DISPLAY, UPLOAD_CLASSIFICATION_DISPLAY, UPLOAD_LANGUAGE_OPTIONS, UPLOAD_MONTH_OPTIONS,
    UPLOAD_ORIGINALITY, UPLOAD_ORIGINALITY_OPTIONS, UPLOAD_TYPE_TITLE, upload_date,
)
from .audit_program_review import upload_fields_from_text
from .qt_workspace import action_button, compact_combo, plain_label
from .ui_copy import copy_text


def add_field(form, key, widget):
    label = plain_label(copy_text(key))
    label.setBuddy(widget)
    widget.setAccessibleName(label.text())
    form.addRow(label, widget)
    return widget


def combo(values, current, *, editable=False):
    field = compact_combo(QComboBox())
    field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    field.setMinimumContentsLength(12)
    field.setEditable(editable)
    set_choices(field, values, current)
    return field


def set_choices(field, values, current):
    field.clear()
    field.addItems(values)
    field.setCurrentIndex(field.findText(current))
    if field.isEditable():
        field.setEditText(current)


class AuditFormDialog(QDialog):
    def __init__(self, parent, title, apply_key):
        super().__init__(parent)
        self.setWindowTitle(copy_text(title))
        self.resize(640, 420)
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self.form = QFormLayout(body)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.error = plain_label()
        layout.addWidget(self.error)
        self.actions = QHBoxLayout()
        self.actions.addStretch()
        close = action_button('tools.close', self.reject)
        close.setDefault(True)
        self.actions.addWidget(close)
        self.apply = action_button(apply_key, self.accept)
        self.apply.setAutoDefault(False)
        self.actions.addWidget(self.apply)
        layout.addLayout(self.actions)
        self.fields = {}
        self.result_value = None
        self.collect = lambda: None

    def add(self, name, key, value='', *, options=None, editable=False, multiline=False):
        if options is not None:
            field = combo(options, value, editable=editable)
        elif multiline:
            field = QPlainTextEdit(value)
            field.setTabChangesFocus(True)
            field.setMinimumHeight(120)
        else:
            field = QLineEdit(value)
        self.fields[name] = add_field(self.form, key, field)
        return field

    def value(self, name):
        field = self.fields[name]
        if isinstance(field, QComboBox):
            return field.currentText()
        if isinstance(field, QPlainTextEdit):
            return field.toPlainText()
        if isinstance(field, QListWidget):
            return '; '.join(field.item(row).text() for row in range(field.count())
                             if field.item(row).isSelected())
        return field.text()

    def add_techniques(self, key, catalog, value):
        options = catalog['techniques']
        chosen = {options.get(token.strip(), token.strip()) for token in re.split(r'[;\n]+', value)}
        field = QListWidget()
        field.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        field.setMinimumHeight(100)
        field.addItems(tuple(options.values()))
        for index in range(field.count()):
            item = field.item(index)
            item.setSelected(item.text() in chosen)
        self.fields['technique'] = add_field(self.form, key, field)
        return field

    def accept(self):
        result = self.collect()
        if result is not None:
            self.result_value = result
            super().accept()


class AuditUploadForm(AuditFormDialog):
    def __init__(self, parent, label, period):
        super().__init__(parent, 'audit_program.upload_attachment', 'audit_program.detail.save')
        self.resize(720, 640)
        self.path = ''
        today = upload_date()
        shown_date = f'{today[8:10]}-{today[5:7]}-{today[:4]}'
        tax_year = period[:4] if re.fullmatch(r'[0-9]{4}-[0-9]{2}', period) else ''
        self.add('label', 'audit_program.field.attachment_number', label).textChanged.connect(self._sync_label)
        self._label = label
        for key, value in (('action', UPLOAD_ACTION_DISPLAY), ('document_type', UPLOAD_TYPE_TITLE)):
            add_field(self.form, f'audit_program.upload.{key}', QLineEdit(value, readOnly=True))
        self.add('document_no', 'audit_program.upload.document_no', label)
        self._fixed_checkbox('taxpayer_document')
        for key, value in (
                ('document_date', shown_date), ('receipt_date', shown_date),
                ('subject', UPLOAD_TYPE_TITLE), ('sender', label)):
            self.add(key, f'audit_program.upload.{key}', value)
        self.add('originality', 'audit_program.upload.originality', UPLOAD_ORIGINALITY,
                 options=UPLOAD_ORIGINALITY_OPTIONS)
        for key in ('description', 'notes', 'tag'):
            self.add(key, f'audit_program.upload.{key}', label)
        add_field(self.form, 'audit_program.upload.classification', QLineEdit(UPLOAD_CLASSIFICATION_DISPLAY,
                                                                            readOnly=True))
        self.add('language', 'audit_program.upload.language', 'Indonesia',
                 options=tuple(name for name, _ in UPLOAD_LANGUAGE_OPTIONS))
        self._fixed_checkbox('physical_document')
        self.add('tax_year', 'audit_program.upload.tax_year', tax_year)
        self.add('tax_month', 'audit_program.upload.tax_month',
                 options=('', *(name for name, _ in UPLOAD_MONTH_OPTIONS)))
        self.file_name = plain_label(copy_text('audit_program.upload.no_file'))
        choose = action_button('audit_program.upload.choose_file', self._choose_file)
        add_field(self.form, 'audit_program.upload.archive', choose)
        self.form.addRow(self.file_name)
        self.form.addRow(plain_label(copy_text('audit_program.upload.max_size')))
        self.collect = self._collect_upload

    def _fixed_checkbox(self, key):
        field = QCheckBox()
        field.setEnabled(False)
        add_field(self.form, f'audit_program.upload.{key}', field)

    def _sync_label(self, text):
        label = text.strip()
        for key in ('document_no', 'sender', 'description', 'notes', 'tag'):
            field = self.fields[key]
            if field.text().strip() in ('', self._label):
                field.setText(label)
        self._label = label

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.windowTitle(), '',
            copy_text('audit_program.filetype.attachment') + ' (*.pdf *.doc *.docx)')
        if path:
            self.path = path
            self.file_name.setText(Path(path).name)

    def _collect_upload(self):
        values = {name: self.value(name) for name in self.fields}
        fields, error = upload_fields_from_text(values, self.path)
        if error is not None:
            self.error.setText(copy_text(error))
            return None
        return self.path, values['label'].strip(), fields
