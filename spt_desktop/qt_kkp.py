"""Qt editor for the controller's existing KKP batch modes."""

from datetime import date
import re

from PySide6.QtCore import QRegularExpression, QSignalBlocker, Qt
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
    QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QSplitter,
    QTabWidget, QVBoxLayout, QWidget,
)

from .kkp_plan import (
    BUSINESS_PROCESS, MAX_CATALOG_OPTIONS, MAX_GRID_ROWS, MULTI_OBJECT_TAXES, TAXES, KkpRefused,
    inventory_display_rows, parse_input, preview_digest, select_tax_objects, valid_catalog_label,
)
from .qt_interactions import _field, _table, _TableModel
from .qt_workspace import action_button, compact_combo, plain_label
from .ui_copy import copy_text, format_text


_CAPTIONS = ('tax', 'period', 'worksheet', 'tax_object')
_HEADINGS = tuple(f'kkp.column.{field}' for field in ('tax', 'period', 'worksheet', 'object', 'status'))
_ACTIONS = {'create': 'kkp.load', 'inventory': 'kkp.inventory.load', 'delete': 'kkp.delete.load',
            'catalog': 'kkp.catalog.refresh'}


def _selected_objects(widget):
    return [widget.item(index.row()).text() for index in sorted(widget.selectedIndexes(), key=lambda item: item.row())]


def _object_list(multiple):
    widget = QListWidget()
    mode = QAbstractItemView.SelectionMode
    widget.setSelectionMode(mode.MultiSelection if multiple else mode.SingleSelection)
    return widget


class _CatalogChoice(QWidget):
    def __init__(self, kind):
        super().__init__()
        self.worksheets = {}
        layout = QVBoxLayout(self)
        self.worksheet = compact_combo(QComboBox())
        self.objects = _object_list(kind in MULTI_OBJECT_TAXES)
        _field(layout, 'kkp.column.worksheet', self.worksheet)
        _field(layout, 'kkp.column.object', self.objects)
        self.hint = plain_label(copy_text('kkp.catalog.missing'))
        layout.addWidget(self.hint)
        self.worksheet.currentTextChanged.connect(self._load_objects)

    def _load_objects(self, worksheet, previous=()):
        values = self.worksheets.get(worksheet, [])
        selected = [value for value in values if value in previous]
        self.objects.clear()
        self.objects.addItems(values)
        for index, value in enumerate(values):
            self.objects.item(index).setSelected(value in selected or len(values) == 1)

    def set_worksheets(self, worksheets):
        previous, objects = self.worksheet.currentText(), _selected_objects(self.objects)
        self.worksheets = worksheets
        with QSignalBlocker(self.worksheet):
            self.worksheet.clear()
            self.worksheet.addItems(list(worksheets))
            index = self.worksheet.findText(previous) if len(worksheets) != 1 else 0
            self.worksheet.setCurrentIndex(index)
        current = self.worksheet.currentText()
        self._load_objects(current, objects if current == previous else ())
        self.worksheet.setEnabled(bool(worksheets))
        self.objects.setEnabled(bool(worksheets))
        self.hint.setVisible(not worksheets)

    def restore_selection(self, choice):
        worksheet = choice['worksheet']
        if worksheet in self.worksheets:
            with QSignalBlocker(self.worksheet):
                self.worksheet.setCurrentText(worksheet)
            self._load_objects(worksheet, choice['tax_objects'])

    def selection(self, kind):
        if not self.worksheets:
            return None
        worksheet, objects = self.worksheet.currentText(), _selected_objects(self.objects)
        tax = copy_text(f'kkp.tax.{kind}')
        if not worksheet:
            self.worksheet.setFocus()
            raise ValueError(format_text('kkp.catalog.choose_worksheet', tax=tax))
        if not objects:
            self.objects.setFocus()
            raise ValueError(format_text('kkp.catalog.choose_objects', tax=tax))
        return {'worksheet': worksheet, 'tax_objects': objects}


class _DeleteConfirmation(QDialog):
    def __init__(self, parent, rows):
        super().__init__(parent)
        self.setWindowTitle(copy_text('kkp.delete.action'))
        self.resize(670, 350)
        layout = QVBoxLayout(self)
        layout.addWidget(plain_label(copy_text('kkp.delete.warning')))
        layout.addWidget(plain_label(copy_text('kkp.delete.selected_count', count=len(rows))))
        self.details = QPlainTextEdit('\n'.join(' | '.join(row) for row in rows), readOnly=True)
        self.details.setAccessibleName(copy_text('kkp.delete.action'))
        layout.addWidget(self.details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.yes = buttons.button(QDialogButtonBox.StandardButton.Yes)
        self.no = buttons.button(QDialogButtonBox.StandardButton.No)
        self.yes.setAutoDefault(False)
        self.no.setDefault(True)
        self.no.setFocus()
        layout.addWidget(buttons)


class _KkpLayout:
    def __init__(self, parent, year, catalog, select_case, start, respond, stop):
        super().__init__(parent)
        self.setWindowTitle(copy_text('tools.kkp'))
        self.resize(1040, 665)
        self._start_job, self._respond, self._stop = start, respond, stop
        self._busy = self._inventory_received = self._confirmed = False
        self._mode = self._config = self._pending = self._retry = self.delete_prompt = None
        self._verified = 0
        self._deleted = ()
        self._plan = ()
        self._plan_digest = None

        layout = QVBoxLayout(self)
        self.case_picker_button = action_button('wp_picker.title', select_case)
        layout.addWidget(self.case_picker_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.url = QLineEdit(readOnly=True)
        self.url.setPlaceholderText(copy_text('kkp.url.placeholder'))
        _field(layout, 'kkp.url', self.url)
        panes = QSplitter()
        self.form = QWidget()
        self._build_form(year, catalog)
        panes.addWidget(self.form)
        panes.addWidget(self._build_preview())
        panes.setSizes([330, 680])
        panes.setChildrenCollapsible(False)
        layout.addWidget(panes, 1)
        self.status = plain_label()
        layout.addWidget(self.status)
        actions = QGridLayout()
        self.actions = {}
        for index, (mode, key) in enumerate(_ACTIONS.items()):
            button = action_button(key, lambda _checked=False, mode=mode: self._start(mode))
            button.setAutoDefault(False)
            self.actions[mode] = button
            actions.addWidget(button, index // 2, index % 2)
        self.retry = action_button('kkp.retry', self._retry_batch)
        self.retry.setAutoDefault(False)
        self.retry.hide()
        actions.addWidget(self.retry, 0, 2)
        self.close_button = action_button('tools.close', self.reject)
        actions.addWidget(self.close_button, 1, 2)
        layout.addLayout(actions)
        self.case_picker_button.setFocus()

    def _build_form(self, year, catalog):
        layout = QVBoxLayout(self.form)
        dates = QFormLayout()
        self.dates = {}
        for key, month in (('start', 0), ('end', 11)):
            row = QHBoxLayout()
            label = plain_label(copy_text(f'kkp.{key}'))
            month_field = compact_combo(QComboBox())
            month_field.addItems([f'{number:02}' for number in range(1, 13)])
            month_field.setCurrentIndex(month)
            year_field = QLineEdit(str(year))
            year_field.setMaxLength(4)
            year_field.setValidator(QRegularExpressionValidator(
                QRegularExpression(r'(?:19[0-9]{2}|20[0-9]{2}|2100)')))
            month_field.setAccessibleName(label.text())
            year_field.setAccessibleName(label.text())
            label.setBuddy(month_field)
            row.addWidget(month_field)
            row.addWidget(year_field)
            dates.addRow(label, row)
            self.dates[key] = month_field, year_field
        layout.addLayout(dates)
        self.tabs = QTabWidget()
        self.taxes, self.choices = {}, {}
        for kind in TAXES:
            check = QCheckBox(copy_text(f'kkp.tax.{kind}'))
            self.taxes[kind] = check
            layout.addWidget(check)
            self.choices[kind] = choice = _CatalogChoice(kind)
            label_key = f'kkp.tab.{kind}' if kind in ('rupiah', 'dolar') else f'kkp.tax.{kind}'
            self.tabs.addTab(choice, copy_text(label_key))
            check.toggled.connect(lambda checked, kind=kind: self._toggle_tax(kind, checked))
        layout.addWidget(self.tabs, 1)
        self.set_catalog(catalog)
        for index in range(len(TAXES)):
            self.tabs.setTabVisible(index, False)
        self.tabs.hide()

    def _build_preview(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.model = _TableModel(_HEADINGS, [], panel)
        self.preview = _table(self.model, 'tools.kkp')
        self.preview.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, width in enumerate((115, 110, 165, 165, 120)):
            self.preview.setColumnWidth(index, width)
        self.preview.selectionModel().selectionChanged.connect(self._selection_changed)
        layout.addWidget(self.preview, 3)
        self.detail = QPlainTextEdit(readOnly=True)
        self.detail.setAccessibleName(copy_text('tools.kkp'))
        layout.addWidget(self.detail, 1)
        self.instruction = plain_label()
        layout.addWidget(self.instruction)
        self.option = compact_combo(QComboBox())
        self.option.currentIndexChanged.connect(self._selection_changed)
        self.objects = _object_list(True)
        self.objects.itemSelectionChanged.connect(self._selection_changed)
        for widget in (self.option, self.objects):
            widget.setAccessibleName(copy_text('kkp.choose'))
            layout.addWidget(widget)
        self.select_all = QCheckBox(copy_text('kkp.delete.select_all'))
        self.select_all.clicked.connect(self._select_all)
        layout.addWidget(self.select_all)
        self.advance = action_button('kkp.choose', self._advance)
        self.advance.setAutoDefault(False)
        layout.addWidget(self.advance, alignment=Qt.AlignmentFlag.AlignRight)
        self._clear_request()
        return panel

    def _toggle_tax(self, kind, checked):
        if checked and kind in ('rupiah', 'dolar'):
            other = 'dolar' if kind == 'rupiah' else 'rupiah'
            self.taxes[other].setChecked(False)
        self.tabs.setTabVisible(self.tabs.indexOf(self.choices[kind]), checked)
        self.tabs.setVisible(any(check.isChecked() for check in self.taxes.values()))

    def set_catalog(self, entries):
        for kind, choice in self.choices.items():
            choice.set_worksheets(entries.get(kind, {}))

    def apply_case_selection(self, option):
        if self.url.text() != option['url']:
            self._retry = None
            self.retry.hide()
            self.model.replace([])
            self.detail.clear()
            self.status.clear()
            self.url.setText(option['url'])

    def _configuration(self, mode):
        config = {'url': self.url.text()}
        if mode == 'catalog':
            year = date.today().year
            return dict(config, start=f'{year}-01', end=f'{year}-12', taxes=list(TAXES), catalog_refresh=True)
        if mode == 'inventory':
            return dict(config, list_existing=True)
        if mode == 'delete':
            return dict(config, delete_existing=True)
        taxes = [kind for kind, check in self.taxes.items() if check.isChecked()]
        config.update({key: f'{year.text()}-{month.currentText()}' for key, (month, year) in self.dates.items()},
                      taxes=taxes)
        parse_input(config)
        choices = {}
        for kind in taxes:
            choice = self.choices[kind]
            try:
                selected = choice.selection(kind)
            except ValueError:
                self.tabs.setCurrentWidget(choice)
                raise
            if selected is not None:
                choices[kind] = selected
        if choices:
            config['choices'] = choices
        return config

    def _restore_retry_form(self, config):
        self.url.setText(config['url'])
        for key, (month, year) in self.dates.items():
            selected_year, selected_month = config[key].split('-')
            year.setText(selected_year)
            month.setCurrentText(selected_month)
        for kind, check in self.taxes.items():
            check.setChecked(kind in config['taxes'])
        for kind, choice in config['choices'].items():
            self.choices[kind].restore_selection(choice)


class _KkpRequests:
    def _start(self, mode):
        if self._busy:
            return
        if not self.url.text():
            self.status.setText(copy_text('kkp.error.url_empty'))
            self.case_picker_button.setFocus()
            return
        try:
            self._begin(mode, self._configuration(mode))
        except KkpRefused as error:
            self._show_refusal(error)
        except ValueError as error:
            self.status.setText(str(error))

    def _retry_batch(self):
        if not self._busy and self._retry:
            try:
                self._begin('create', self._retry)
            except KkpRefused as error:
                self._show_refusal(error)

    def _show_refusal(self, error):
        reason = error.reason if error.reason in ('route', 'period', 'taxes') else 'start'
        self.status.setText(copy_text(f'kkp.error.{reason}'))

    def _begin(self, mode, config):
        parse_input(config)
        if not self._start_job(config):
            self.status.setText(copy_text('kkp.error.start'))
            return
        if 'retry' in config:
            self._restore_retry_form(config)
        self._mode, self._config = mode, config
        self._inventory_received = self._confirmed = False
        self._verified = 0
        self._deleted = self._plan = ()
        self._plan_digest = None
        self._retry = None
        self.retry.hide()
        self.model.replace([])
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.detail.clear()
        key = {'catalog': 'kkp.catalog.loading', 'inventory': 'kkp.inventory.loading'}.get(mode, 'kkp.loading')
        self.set_busy(True, copy_text(key))

    def set_busy(self, busy, message):
        self._busy = busy
        self.status.setText(message)
        self.case_picker_button.setEnabled(not busy)
        self.form.setEnabled(not busy)
        for button in self.actions.values():
            button.setEnabled(not busy)
        self.close_button.setText(copy_text('action.stop' if busy else 'tools.close'))
        self.close_button.setEnabled(True)
        if busy:
            self.close_button.setFocus()

    def stopping(self, message):
        self._clear_request()
        self.status.setText(message)
        self.close_button.setEnabled(False)

    def _clear_request(self):
        self._pending = None
        if self.delete_prompt is not None:
            self.delete_prompt.reject()
        for widget in (self.instruction, self.option, self.objects, self.select_all, self.advance):
            widget.hide()

    def _row_indices(self):
        return sorted(index.row() for index in self.preview.selectionModel().selectedRows())

    def _selection_changed(self):
        indices = self._row_indices()
        self.detail.setPlainText('\n'.join(self.model.rows[indices[0]]) if indices else '')
        if self._pending is None:
            return
        step = self._pending[1]['step']
        if step == 'delete':
            self.select_all.setChecked(bool(indices) and len(indices) == len(self.model.rows))
            self.advance.setEnabled(bool(indices))
        elif step == 'tax_objects':
            self.advance.setEnabled(bool(self.objects.selectedItems()))
        elif step in ('worksheet', 'tax_object'):
            self.advance.setEnabled(self.option.currentIndex() >= 0)

    def _select_all(self, checked):
        if checked:
            self.preview.selectAll()
        else:
            self.preview.clearSelection()

    def present(self, request_id, packet):
        if not self._busy or self._pending is not None:
            raise ValueError('Unexpected KKP request')
        step = packet['step']
        if self._mode == 'inventory' and step == 'inventory':
            rows = inventory_display_rows(packet)
            self.model.replace([tuple(row[field] for field in _CAPTIONS) + (copy_text('kkp.row.existing'),)
                                for row in rows])
            if not self._respond(request_id, {'received': True, 'digest': preview_digest(packet)}):
                self.model.replace([])
                raise ValueError('KKP inventory receipt refused')
            self._inventory_received = True
            return
        if ((self._mode == 'create' and step not in ('confirm', 'worksheet', 'tax_object', 'tax_objects'))
                or (self._mode == 'delete' and step != 'delete') or self._mode not in ('create', 'delete')):
            raise ValueError('KKP request does not match job mode')
        if step in ('confirm', 'delete'):
            self._present_review(packet)
        else:
            self._present_choices(packet)
        self._pending = request_id, packet
        self.advance.show()
        self.instruction.show()
        self._selection_changed()

    def _present_review(self, packet):
        deleting = packet['step'] == 'delete'
        rows = packet['rows']
        if (not isinstance(rows, list) or not 1 <= len(rows) <= MAX_GRID_ROWS
                or not re.fullmatch(r'[0-9]{4}', packet['tin_suffix'])
                or any(not all(valid_catalog_label(row[field]) for field in _CAPTIONS)
                       or (not re.fullmatch(r'[a-fA-F0-9]{8}', row['owner_suffix']) if deleting
                           else type(row['exists']) is not bool) for row in rows)):
            raise ValueError('Invalid KKP review')
        shown = [tuple(row[field] for field in _CAPTIONS) for row in rows]
        self.advance.setEnabled(not deleting)
        self.select_all.setVisible(deleting)
        identity = f"{copy_text('kkp.identity')} {packet['tin_suffix']}"
        if deleting:
            self.preview.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            self.model.replace([fields + (f"{copy_text('kkp.delete.owner_suffix')} {row['owner_suffix']}",)
                                for fields, row in zip(shown, rows, strict=True)])
            self.instruction.setText(f"{copy_text('kkp.delete.review')} · {identity}")
            self.advance.setText(copy_text('kkp.delete.action'))
            self.select_all.setChecked(False)
        else:
            if packet['process'] != BUSINESS_PROCESS or not re.fullmatch(r'[0-9a-f]{64}', packet['plan_digest']):
                raise ValueError('Invalid KKP plan')
            key = 'kkp.review.refreshed' if self._confirmed or 'retry' in self._config else 'kkp.review'
            self._confirmed = False
            self._verified = 0
            self._plan, self._plan_digest = rows, packet['plan_digest']
            self.model.replace([
                fields + (copy_text('kkp.row.existing' if row['exists'] else 'kkp.row.planned'),)
                for fields, row in zip(shown, rows, strict=True)
            ])
            self.instruction.setText(f"{copy_text(key)} · {identity} · {copy_text('kkp.process')} "
                                     f"{packet['process']} · {copy_text('kkp.owner')}")
            self.advance.setText(copy_text('kkp.confirm'))
            self.preview.selectRow(0)
        self.preview.setFocus()

    def _present_choices(self, packet):
        options = packet['options']
        if (not isinstance(options, list) or not 1 <= len(options) <= MAX_CATALOG_OPTIONS
                or not all(valid_catalog_label(option) for option in options)
                or len(set(options)) != len(options) or packet['tax'] not in TAXES.values()):
            raise ValueError('Invalid KKP choices')
        step = packet['step']
        key = 'kkp.column.worksheet' if step == 'worksheet' else 'kkp.column.object'
        self.instruction.setText(f"{copy_text(key)} · {packet['tax']}")
        widget = self.objects if step == 'tax_objects' else self.option
        widget.clear()
        widget.addItems(options)
        if widget is self.option:
            self.option.setCurrentIndex(-1)
        widget.show()
        widget.setFocus()
        self.advance.setText(copy_text('kkp.choose'))
        self.advance.setEnabled(False)


class KkpDialog(_KkpLayout, _KkpRequests, QDialog):
    def reject(self):
        if self._busy:
            self._stop()
        else:
            super().reject()

    def _advance(self):
        if self._pending is None or self.delete_prompt is not None:
            return
        _, packet = self._pending
        step = packet['step']
        if step == 'delete':
            indices = self._row_indices()
            if indices:
                self._confirm_delete(indices)
        elif step == 'confirm':
            self._reply({'confirm': True, 'digest': preview_digest(packet)})
        elif step == 'tax_objects':
            reply = {'options': _selected_objects(self.objects)}
            try:
                select_tax_objects(packet, reply)
            except KkpRefused:
                self.status.setText(copy_text('kkp.catalog.multi.invalid'))
                return
            self._reply(reply)
        elif self.option.currentIndex() >= 0:
            self._reply({'option': self.option.currentText()})

    def _confirm_delete(self, indices):
        pending = self._pending
        prompt = _DeleteConfirmation(self, [self.model.rows[index] for index in indices])
        self.delete_prompt = prompt

        def finish(result):
            self.delete_prompt = None
            prompt.deleteLater()
            if self._pending is pending:
                self._reply({'delete_indices': indices, 'digest': preview_digest(pending[1]),
                             'confirm': result == QDialog.DialogCode.Accepted})

        prompt.finished.connect(finish)
        prompt.open()

    def _reply(self, payload):
        request_id, packet = self._pending
        self._clear_request()
        if not self._respond(request_id, payload):
            self.status.setText(copy_text('kkp.error.response'))
            return
        step = packet['step']
        if step == 'confirm':
            self._confirmed = True
        if step == 'delete' and payload['confirm']:
            self._deleted = tuple(payload['delete_indices'])
            self._status_rows(self._deleted, 'kkp.delete.pending')
        declined = step == 'delete' and not payload['confirm']
        self.status.setText(copy_text('worker.kkp.delete_declined' if declined else 'kkp.processing'))

    def _status_rows(self, indices, key):
        for index in indices:
            row = self.model.rows[index]
            self.model.rows[index] = row[:-1] + (copy_text(key),)
            cell = self.model.index(index, len(_HEADINGS) - 1)
            self.model.dataChanged.emit(cell, cell)
        self._selection_changed()

    def update_job(self, event, message):
        self.status.setText(message)
        count = event.get('processed')
        if self._confirmed and type(count) is int and self._verified < count <= len(self._plan):
            self._status_rows([index for index in range(self._verified, count) if not self._plan[index]['exists']],
                              'kkp.row.created')
            self._verified = count
        if self._deleted and type(count) is int and self._verified < count <= len(self._deleted):
            self._status_rows(self._deleted[self._verified:count], 'kkp.delete.done')
            self._verified = count
        if event['type'] == 'terminal':
            self._finish_batch(event, message)

    def _finish_batch(self, event, message):
        status, count, total = event['status'], event.get('processed'), event.get('total')
        complete = status == 'COMPLETE' and type(count) is int and type(total) is int and count == total
        reminder = None
        if self._mode == 'inventory':
            message = self._inventory_terminal_message(status, count, complete, message)
        elif self._mode == 'delete' and self._deleted:
            if complete and count == self._verified == len(self._deleted):
                reminder = 'kkp.delete.complete.reminder'
            elif self._verified < len(self._deleted):
                message = self._incomplete_deletion_message(event, message)
        elif self._mode == 'create' and self._confirmed:
            if complete and count == self._verified == len(self._plan) and any(not row['exists'] for row in self._plan):
                reminder = 'kkp.complete.reminder'
            elif status in ('PARTIAL', 'CANCELLED', 'ERROR'):
                if self._verified < len(self._plan):
                    self._status_rows((self._verified,), 'kkp.row.uncertain')
                self._prepare_retry(event)
        self._clear_request()
        self.set_busy(False, message)
        if reminder:
            info = QMessageBox(QMessageBox.Icon.Information, self.windowTitle(), copy_text(reminder),
                               QMessageBox.StandardButton.Ok, self)
            info.finished.connect(info.deleteLater)
            info.open()

    def _inventory_terminal_message(self, status, count, complete, message):
        if complete and self._inventory_received and count == len(self.model.rows):
            return f"{message} {copy_text('kkp.inventory.count')} {count}"
        self.model.replace([])
        return copy_text('worker.kkp.list_blocked') if status == 'COMPLETE' else message

    def _incomplete_deletion_message(self, event, message):
        index = self._deleted[self._verified]
        if event.get('message_code') == 'kkp.delete_unacknowledged':
            self._status_rows((index,), 'kkp.delete.absent')
        elif event['status'] in ('PARTIAL', 'CANCELLED', 'ERROR'):
            self._status_rows((index,), 'kkp.row.uncertain')
        return message + ' ' + copy_text('kkp.delete.incomplete_hint')

    def _prepare_retry(self, event):
        row = event.get('kkp_create_row')
        if type(row) is not int or not 1 <= row <= len(self._plan):
            return
        kinds = {TAXES[kind]: kind for kind in self._config['taxes']}
        choices = {}
        for planned in self._plan:
            kind = kinds.get(planned['tax'])
            if kind is None:
                return
            choice = choices.setdefault(kind, {'worksheet': planned['worksheet'], 'tax_objects': []})
            if choice['worksheet'] != planned['worksheet']:
                return
            if planned['tax_object'] not in choice['tax_objects']:
                choice['tax_objects'].append(planned['tax_object'])
        required = row - int(event.get('kkp_create_rejected') is True)
        retry = {'plan_digest': self._plan_digest, 'required_existing': max(required, self._verified)}
        config = dict(self._config, choices=choices, retry=retry)
        try:
            parse_input(config)
        except KkpRefused:
            return
        self._retry = config
        self.retry.show()
