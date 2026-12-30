"""Qt Widgets view for the case-scoped Design B workspace."""

from datetime import date

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from .ui_copy import copy_text


DOWNLOADS = (
    ('spt', 'workspace.tool.spt', 'action.start'),
    ('mpn', 'tools.mpn.compact', 'tools.mpn'),
    ('faktur', 'workspace.tool.faktur', 'tools.faktur'),
    ('kkp_ews', 'workspace.tool.kkp_ews', 'tools.kkp_ews'),
)
EDITORS = (
    ('kkp', 'tools.kkp'), ('audit_program', 'tools.audit_program'),
    ('merge_sedotan', 'tools.merge_sedotan'), ('resume', 'tools.resume'),
)
_STATUSES = frozenset({'missing', 'unverified', 'receipt', 'partial', 'complete'})


def plain_label(text='', *, wrap=True):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    return label


def action_button(text_key, action):
    button = QPushButton(copy_text(text_key))
    if action is not None:
        button.clicked.connect(action)
    button.setEnabled(action is not None)
    return button


def _tax_years(hints):
    year = min(2100, max(1900, date.today().year))
    years = (str(value) for value in (*range(year, 1899, -1), *range(year + 1, 2101)))
    return tuple(dict.fromkeys((*hints, *years)))


class _WorkspaceLayout:
    def _build_layout(self):
        shell = QWidget()
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(12)
        heading = QHBoxLayout()
        title = plain_label(copy_text('workspace.scope'))
        font = title.font()
        font.setPointSize(font.pointSize() + 6)
        font.setBold(True)
        title.setFont(font)
        heading.addWidget(title, 1)
        self.settings_button = action_button('settings.title', self.actions.get('settings'))
        if 'settings' in self.actions:
            heading.addWidget(self.settings_button)
        outer.addLayout(heading)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(12)
        self._build_scope(body_layout)
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(12)
        self._build_tools()
        self._build_outputs()
        body_layout.addLayout(self.columns, 1)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)
        self._build_dock(outer)
        self.setCentralWidget(shell)

    def _build_scope(self, body):
        layout = QGridLayout()
        self.case_picker = QComboBox()
        self.case_picker.setObjectName('workspace_case')
        self.case_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.case_picker.setPlaceholderText(copy_text('my_cases.title'))
        self.case_picker.currentIndexChanged.connect(self._case_changed)
        self.year_picker = QComboBox()
        self.year_picker.setObjectName('workspace_year')
        self.year_picker.currentIndexChanged.connect(self._year_changed)
        labels = (
            (plain_label(copy_text('workspace.case')), self.case_picker),
            (plain_label(copy_text('workspace.year')), self.year_picker),
        )
        for column, (label, picker) in enumerate(labels):
            label.setBuddy(picker)
            picker.setAccessibleName(label.text())
            layout.addWidget(label, 0, column)
            layout.addWidget(picker, 1, column)
        self.refresh_button = action_button('my_cases.refresh', self.actions.get('cases'))
        layout.addWidget(self.refresh_button, 1, 2)
        layout.setColumnStretch(0, 1)
        self.case_warning = plain_label(copy_text('workspace.partial_cases'))
        self.case_warning.hide()
        layout.addWidget(self.case_warning, 2, 0, 1, 3)
        body.addLayout(layout)

    def _build_tools(self):
        tools = QWidget()
        layout = QVBoxLayout(tools)
        layout.setContentsMargins(0, 0, 0, 0)
        section = QGroupBox(copy_text('workspace.downloads'))
        cards = QGridLayout(section)
        self.tool_buttons, self.badges = {}, {}
        for index, (key, caption, label) in enumerate(row for row in DOWNLOADS if row[0] in self.actions):
            card = QGroupBox(copy_text(caption))
            content = QVBoxLayout(card)
            badge = plain_label()
            content.addWidget(badge, 1)
            button = action_button(label, self.actions[key])
            content.addWidget(button)
            self.badges[key] = badge
            self.tool_buttons[key] = button
            row, column = divmod(index, 2)
            cards.addWidget(card, row, column)
        if self.tool_buttons:
            layout.addWidget(section)
        self.editor_buttons = {}
        for key, caption in EDITORS:
            if key in self.actions:
                button = action_button(caption, self.actions[key])
                self.editor_buttons[key] = button
                layout.addWidget(button)
        if 'upload' in self.actions:
            upload = QGroupBox(copy_text('tools.kkp_ews_upload'))
            upload_layout = QVBoxLayout(upload)
            upload_layout.addWidget(plain_label(copy_text('workspace.upload_notice')))
            button = action_button('workspace.upload_prepare', self.actions['upload'])
            self.editor_buttons['upload'] = button
            upload_layout.addWidget(button)
            layout.addWidget(upload)
        layout.addStretch()
        self.columns.addWidget(tools, 2)

    def _build_outputs(self):
        self.folder_panel = QGroupBox(copy_text('workspace.outputs'))
        layout = QVBoxLayout(self.folder_panel)
        self.output_path = QLineEdit(readOnly=True)
        self.output_path.setAccessibleName(copy_text('workspace.outputs'))
        layout.addWidget(self.output_path)
        self.open_button = action_button('workspace.open', self.actions.get('open'))
        if 'open' in self.actions:
            layout.addWidget(self.open_button)
        layout.addStretch()
        self.columns.addWidget(self.folder_panel, 1)

    def _build_dock(self, outer):
        self.status = plain_label(copy_text('my_cases.idle'))
        outer.addWidget(self.status)
        dock = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setAccessibleName(copy_text('workspace.downloads'))
        self.progress.setValue(0)
        dock.addWidget(self.progress, 1)
        self.stop_button = action_button('action.stop', self.actions.get('stop'))
        if 'stop' in self.actions:
            dock.addWidget(self.stop_button)
        outer.addLayout(dock)
        outer.addWidget(plain_label(copy_text('app.bugreport')))


class WorkspaceWindow(_WorkspaceLayout, QMainWindow):
    def __init__(self, actions, on_scope):
        super().__init__()
        self.actions = actions
        self._on_scope = on_scope
        self._active = False
        self._scoped = False
        self._folder = None
        self.results_generation = 0
        self.setWindowTitle(copy_text('app.title'))
        self._build_layout()
        self.invalidate_results()
        self.set_job_state(active=False, scoped=False, stopping=False)
        self.resize(960, 640)

    def resizeEvent(self, event):
        direction = (QBoxLayout.Direction.LeftToRight if event.size().width() >= 800
                     else QBoxLayout.Direction.TopToBottom)
        self.columns.setDirection(direction)
        super().resizeEvent(event)

    def set_cases(self, cases, *, partial, selected_case=None, year=''):
        self.invalidate_results()
        with QSignalBlocker(self.case_picker):
            self.case_picker.clear()
            selected = -1
            for index, (number, label, hints) in enumerate(cases):
                self.case_picker.addItem(label, (number, hints))
                if number == selected_case:
                    selected = index
            self.case_picker.setCurrentIndex(selected)
        self._fill_years(year)
        self.case_warning.setVisible(partial)
        self.set_job_state(active=self._active, scoped=selected >= 0 and bool(year),
                           stopping=self._active and not self.stop_button.isEnabled())

    def _fill_years(self, year=''):
        data = self.case_picker.currentData()
        with QSignalBlocker(self.year_picker):
            self.year_picker.clear()
            if data is not None:
                self.year_picker.addItems(_tax_years(data[1]))
            self.year_picker.setCurrentIndex(self.year_picker.findText(year))

    def _case_changed(self, index):
        if self._active or index < 0:
            return
        self._fill_years()
        self.set_job_state(active=False, scoped=False, stopping=False)
        self._on_scope(self.case_picker.currentData()[0], '')

    def _year_changed(self, index):
        data = self.case_picker.currentData()
        if not self._active and data is not None and index >= 0:
            self.invalidate_results()
            self._on_scope(data[0], self.year_picker.currentText())

    def invalidate_results(self):
        self.results_generation += 1
        self._render_results(None, {})

    def set_results(self, folder, statuses, *, generation):
        if self._scoped and generation == self.results_generation:
            self._render_results(folder, statuses)

    def _render_results(self, folder, statuses):
        self._folder = folder
        self.output_path.setText(str(folder) if folder is not None else copy_text('workspace.outputs_unverified'))
        for key, label in self.badges.items():
            status = statuses.get(key, 'unverified')
            label.setText(copy_text(f'workspace.result.{status if status in _STATUSES else "unverified"}'))
        self._enable_open()

    def _enable_open(self):
        self.open_button.setEnabled(
            'open' in self.actions and self._folder is not None and self._scoped and not self._active)

    def set_job_state(self, *, active, scoped, stopping):
        self._active = active
        if self._scoped and not scoped:
            self.invalidate_results()
        self._scoped = scoped
        self.case_picker.setEnabled(bool(self.case_picker.count()) and not active)
        self.year_picker.setEnabled(self.case_picker.currentIndex() >= 0 and not active)
        self.settings_button.setEnabled('settings' in self.actions and not active)
        self.refresh_button.setEnabled('cases' in self.actions and not active)
        for key, button in self.editor_buttons.items():
            button.setEnabled(not active and (key != 'upload' or scoped))
        for button in self.tool_buttons.values():
            button.setEnabled(scoped and not active)
        self.stop_button.setEnabled('stop' in self.actions and active and not stopping)
        self._enable_open()
