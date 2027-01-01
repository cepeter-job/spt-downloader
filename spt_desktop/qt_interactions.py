"""Nonblocking Qt dialogs for private worker consent."""

from PySide6.QtCore import (
    QAbstractTableModel, QEvent, QItemSelection, QItemSelectionModel, QModelIndex, QSignalBlocker, Qt,
)
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLineEdit,
    QTableView, QVBoxLayout,
)

from .qt_workspace import action_button, plain_label
from .inventory_ranking import _selection_latest_iids
from .selection_rows import _selection_rows
from .ui_copy import copy_text, format_text


_TYPE_ORDER = {'pph badan': 0, 'pph pasal 21/26': 1, 'pph unifikasi': 2, 'ppn': 3}
_CATEGORIES = {'pph21': 'pph pasal 21/26', 'unifikasi': 'pph unifikasi', 'ppn': 'ppn'}


class _TableModel(QAbstractTableModel):
    def __init__(self, headings, rows, parent):
        super().__init__(parent)
        self.headings = tuple(copy_text(key) for key in headings)
        self.rows = rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headings)

    def headerData(self, section, orientation, role):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headings[section]
        return None

    def data(self, index, role):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.rows[index.row()][index.column()]
        return None

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


def _table(model, title):
    table = QTableView()
    table.setModel(model)
    table.setAccessibleName(copy_text(title))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    return table


def _field(layout, key, field):
    label = plain_label(copy_text(key))
    label.setBuddy(field)
    field.setAccessibleName(label.text())
    layout.addWidget(label)
    layout.addWidget(field)


def _button_box(*buttons):
    box = QDialogButtonBox()
    for button, role in buttons:
        box.addButton(button, role)
    return box


class RowPickerDialog(QDialog):
    """Pick an existing private row without rendering its transport identity."""

    def __init__(self, parent, *, title, headings, rows, help_key, confirm, decline, multiple=False):
        super().__init__(parent)
        self.setWindowTitle(copy_text(title))
        self.resize(760, 480)
        layout = QVBoxLayout(self)
        self.help_label = plain_label(copy_text(help_key))
        layout.addWidget(self.help_label)
        self.model = _TableModel(headings, rows, self)
        self.table = _table(self.model, title)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        mode = QAbstractItemView.SelectionMode
        self.table.setSelectionMode(mode.ExtendedSelection if multiple else mode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        if multiple:
            select_all = QCheckBox(copy_text('settings.widget.select.all'))
            select_all.clicked.connect(lambda selected: self.table.selectAll() if selected
                                       else self.table.clearSelection())
            self.table.selectionModel().selectionChanged.connect(
                lambda: select_all.setChecked(bool(rows) and len(self.selected_rows()) == len(rows)))
            layout.addWidget(select_all)
            layout.addWidget(plain_label(copy_text('settings.widget.gunakan.ctrl.shift.untuk.memilih')))
        self.decline = action_button(decline, self.reject)
        self.confirm = action_button(confirm, self.accept)
        self.confirm.setEnabled(False)
        layout.addWidget(_button_box(
            (self.decline, QDialogButtonBox.ButtonRole.RejectRole),
            (self.confirm, QDialogButtonBox.ButtonRole.AcceptRole),
        ))
        self.decline.setDefault(True)
        self.table.selectionModel().selectionChanged.connect(
            lambda: self.confirm.setEnabled(self.selected_row() is not None))
        self.table.setFocus()

    def selected_row(self):
        rows = self.selected_rows()
        return rows[0] if rows else None

    def selected_rows(self):
        return sorted(index.row() for index in self.table.selectionModel().selectedRows())

    def accept(self):
        if self.selected_row() is not None:
            super().accept()


class SelectionDialog(QDialog):
    def __init__(self, parent, records, npwp, year):
        super().__init__(parent)
        self.rows = _selection_rows(records)
        self._latest, self._unresolved = _selection_latest_iids(records, year)
        self._types = {iid: row[1][0].casefold() for iid, row in self.rows.items()}
        self._ordered = sorted(self.rows, key=lambda iid: (
            _TYPE_ORDER.get(self._types[iid], len(_TYPE_ORDER)), self._types[iid], self.rows[iid][3]))
        self._visible = []
        self._descending = None
        self._filter_reset = False
        self._preset = None
        self.setWindowTitle(copy_text('selection.title'))
        self.resize(920, 600)

        layout = QVBoxLayout(self)
        scope = (format_text('selection.message.npwp.permintaan.npwp.tahun.pajak', npwp=npwp, year=year)
                 if npwp and year else copy_text('selection.message.konteks.permintaan.tidak.tersedia'))
        layout.addWidget(plain_label(scope))
        self.search = QLineEdit()
        _field(layout, 'selection.search.label', self.search)
        self.search.textChanged.connect(self._filter)

        shortcuts = QHBoxLayout()
        self.shortcuts = {}
        for name in ('all', 'latest', *_CATEGORIES):
            control = QCheckBox(copy_text(f'selection.shortcuts.{name}'))
            control.clicked.connect(lambda _, name=name: self._apply_shortcut(name))
            self.shortcuts[name] = control
            shortcuts.addWidget(control)
        layout.addLayout(shortcuts)
        layout.addWidget(plain_label(copy_text('selection.shortcuts.help')))

        self.model = _TableModel(
            ('selection.table.type', 'selection.table.period', 'selection.table.model', 'selection.table.id'),
            [], self)
        self.table = _table(self.model, 'selection.title')
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionsClickable(True)
        self.table.horizontalHeader().sectionClicked.connect(self._sort_type)
        self._sort_shortcut = QShortcut(QKeySequence('Alt+J'), self)
        self._sort_shortcut.activated.connect(self._sort_type)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.selectionModel().currentChanged.connect(self._focused_changed)
        layout.addWidget(self.table, 1)

        self.focused = QLineEdit(readOnly=True)
        _field(layout, 'selection.focused_id', self.focused)
        self.summary = plain_label()
        self.notice = plain_label()
        layout.addWidget(self.summary)
        layout.addWidget(self.notice)
        layout.addWidget(plain_label(copy_text('selection.keyboard_hint')))
        stop = action_button('action.stop', self.reject)
        self.stop = stop
        self.confirm = action_button('selection.confirm', self.accept)
        layout.addWidget(_button_box(
            (stop, QDialogButtonBox.ButtonRole.RejectRole),
            (self.confirm, QDialogButtonBox.ButtonRole.AcceptRole),
        ))
        stop.setAutoDefault(False)
        stop.installEventFilter(self)
        self._render_rows(set())
        self.search.setFocus()

    def eventFilter(self, watched, event):
        if (watched is self.stop and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self.reject()
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def accept(self):
        if self.selected_ids():
            super().accept()

    def _selected(self):
        return {self._visible[index.row()] for index in self.table.selectionModel().selectedRows()}

    def selected_ids(self):
        chosen = self._selected()
        return [row[0] for iid, row in self.rows.items() if iid in chosen]

    def _focused_changed(self, current, previous):
        self.focused.setText(self.rows[self._visible[current.row()]][0] if current.isValid() else '')

    def _set_selection(self, chosen):
        selection = QItemSelection()
        last_column = self.model.columnCount(self.table.rootIndex()) - 1
        start = None
        for index, iid in enumerate((*self._visible, None)):
            if iid in chosen:
                if start is None:
                    start = index
            elif start is not None:
                selection.select(self.model.index(start, 0), self.model.index(index - 1, last_column))
                start = None
        self.table.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _clear_shortcuts(self):
        self._preset = None
        for control in self.shortcuts.values():
            control.setChecked(False)

    def _apply_shortcut(self, name):
        if name == 'all':
            for other in ('latest', *_CATEGORIES):
                self.shortcuts[other].setChecked(False)
        else:
            self.shortcuts['all'].setChecked(False)
        types = {tax for category, tax in _CATEGORIES.items() if self.shortcuts[category].isChecked()}
        latest = self.shortcuts['latest'].isChecked()
        all_visible = self.shortcuts['all'].isChecked() or (name == 'latest' and latest and not types)
        chosen = {iid for iid in self._visible if all_visible or self._types[iid] in types}
        if latest:
            chosen.intersection_update(self._latest)
        self._preset = chosen
        self._set_selection(chosen)
        self._selection_changed()

    def _selection_changed(self):
        chosen = self._selected()
        if self._preset is not None and chosen != self._preset:
            self._clear_shortcuts()
        if chosen:
            self._filter_reset = False
        self.confirm.setEnabled(bool(chosen))
        self.summary.setText(copy_text('selection.summary', selected=len(chosen),
                                       visible=len(self._visible), inventory=len(self.rows)))
        messages = []
        if not self.rows:
            messages.append(copy_text('selection.empty'))
        elif not self._visible:
            messages.append(copy_text('selection.no_match'))
        if self._filter_reset:
            messages.append(copy_text('selection.filter_reset'))
        if self.shortcuts['latest'].isChecked() and self._unresolved.intersection(self._visible):
            messages.append(copy_text('selection.shortcuts.manual'))
        self.notice.setText('\n'.join(messages))
        self.notice.setVisible(bool(messages))

    def _render_rows(self, chosen, focused=None):
        query = self.search.text().strip().casefold()
        visible = [iid for iid in self._ordered if query in self.rows[iid][2]]
        selected = self.table.selectionModel()
        with QSignalBlocker(selected):
            self._visible = visible
            self.model.replace([self.rows[iid][1] for iid in visible])
            self._set_selection(chosen)
            if focused in visible:
                index = self.model.index(visible.index(focused), 0)
                selected.setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
                self.table.scrollTo(index)
        self._focused_changed(selected.currentIndex(), None)
        available_types = {self._types[iid] for iid in visible}
        for name, control in self.shortcuts.items():
            control.setEnabled(_CATEGORIES[name] in available_types if name in _CATEGORIES else bool(visible))
        self._selection_changed()

    def _filter(self):
        self._filter_reset |= bool(self._selected())
        self._clear_shortcuts()
        self._render_rows(set())

    def _sort_type(self, column=0):
        if column != 0:
            return
        current = self.table.currentIndex()
        focused = self._visible[current.row()] if current.isValid() else None
        self._descending = False if self._descending is None else not self._descending
        self._ordered = sorted(self.rows, key=lambda iid: self.rows[iid][3])
        self._ordered.sort(key=self._types.__getitem__, reverse=self._descending)
        header = self.table.horizontalHeader()
        header.setSortIndicator(0, Qt.SortOrder.DescendingOrder if self._descending else Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorShown(True)
        self._render_rows(self._selected(), focused)


class OverwriteDialog(QDialog):
    def __init__(self, parent, folder, files):
        super().__init__(parent)
        if not isinstance(files, list) or not files or any(not isinstance(path, str) or not path for path in files):
            raise ValueError('Invalid overwrite file list')
        if not isinstance(folder, str) or not folder.strip():
            raise ValueError('Invalid overwrite folder')
        self.setWindowTitle(copy_text('overwrite.title'))
        self.resize(800, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(plain_label(copy_text('overwrite.help')))
        _field(layout, 'overwrite.folder.label', QLineEdit(folder, readOnly=True))
        model = _TableModel(('overwrite.table.heading.file.yang.akan.diganti',),
                            [(path,) for path in files], self)
        table = _table(model, 'overwrite.table.heading.file.yang.akan.diganti')
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        table.setColumnWidth(0, max(300, max(table.fontMetrics().horizontalAdvance(path) for path in files) + 24))
        layout.addWidget(table, 1)
        layout.addWidget(plain_label(copy_text('overwrite.files_count', count=len(files))))
        layout.addWidget(plain_label(copy_text('overwrite.keep_hint')))
        self.decline = action_button('overwrite.decline', self.reject)
        self.confirm = action_button('overwrite.confirm', self.accept)
        layout.addWidget(_button_box(
            (self.decline, QDialogButtonBox.ButtonRole.RejectRole),
            (self.confirm, QDialogButtonBox.ButtonRole.AcceptRole),
        ))
        self.decline.setDefault(True)
        self.decline.setFocus()


class UploadDialog(QDialog):
    def __init__(self, parent, payload):
        super().__init__(parent)
        folder, scope, files, field = (payload.get(key) for key in ('folder', 'scope', 'files', 'field'))
        if (not all(isinstance(value, str) and value for value in (folder, scope))
                or not isinstance(files, list) or not files
                or any(not isinstance(path, str) or not path for path in files)
                or field not in ('firstFile', 'finalFile')):
            raise ValueError('Invalid upload confirmation data')
        self.setWindowTitle(copy_text('upload.title'))
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(plain_label(copy_text('upload.summary')))
        _field(layout, 'upload.scope_label', QLineEdit(scope, readOnly=True))
        _field(layout, 'upload.folder_label', QLineEdit(folder, readOnly=True))
        field_text = copy_text('upload.field.first' if field == 'firstFile' else 'upload.field.final')
        _field(layout, 'upload.field_label', QLineEdit(field_text, readOnly=True))
        model = _TableModel(('upload.files_label',), [(path,) for path in files], self)
        table = _table(model, 'upload.files_label')
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setColumnWidth(0, max(300, max(table.fontMetrics().horizontalAdvance(path) for path in files) + 24))
        layout.addWidget(table, 1)
        self.decline = action_button('upload.cancel', self.reject)
        self.confirm = action_button('upload.confirm', self.accept)
        layout.addWidget(_button_box(
            (self.decline, QDialogButtonBox.ButtonRole.RejectRole),
            (self.confirm, QDialogButtonBox.ButtonRole.AcceptRole),
        ))
        self.decline.setDefault(True)
        self.decline.setFocus()
