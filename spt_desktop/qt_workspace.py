"""Qt Widgets view for the case-scoped Design B workspace."""

from datetime import date

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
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
        self._build_scope(outer)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(12)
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
        panel = QGroupBox(copy_text('workspace.scope'))
        scope_layout = QVBoxLayout(panel)
        heading = QHBoxLayout()
        self.scope_summary = plain_label(copy_text('workspace.scope_unselected'))
        font = self.scope_summary.font()
        font.setPointSizeF(font.pointSizeF() + 3)
        font.setBold(True)
        self.scope_summary.setFont(font)
        identity = QVBoxLayout()
        identity.setSpacing(2)
        identity.addWidget(self.scope_summary)
        self.scope_identity = plain_label()
        self.scope_identity.hide()
        identity.addWidget(self.scope_identity)
        heading.addLayout(identity, 1)
        self.change_scope = action_button('workspace.change_scope', self._toggle_scope_editor)
        heading.addWidget(self.change_scope)
        self.settings_button = action_button('settings.title', self.actions.get('settings'))
        if 'settings' in self.actions:
            heading.addWidget(self.settings_button)
        scope_layout.addLayout(heading)

        self.scope_editor = QWidget()
        layout = QGridLayout(self.scope_editor)
        layout.setContentsMargins(0, 0, 0, 0)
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
        scope_layout.addWidget(self.scope_editor)
        scope_layout.addWidget(self.case_warning)
        body.addWidget(panel)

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
            content.addWidget(plain_label(copy_text(f'workspace.tool.{key}.description')))
            badge = plain_label()
            font = badge.font()
            font.setBold(True)
            badge.setFont(font)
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
        editors = QGridLayout()
        for index, (key, caption) in enumerate(row for row in EDITORS if row[0] in self.actions):
            button = action_button(caption, self.actions[key])
            self.editor_buttons[key] = button
            editors.addWidget(button, *divmod(index, 2))
        if self.editor_buttons:
            layout.addLayout(editors)
        if 'upload' in self.actions:
            upload = QGroupBox(copy_text('tools.kkp_ews_upload'))
            upload_layout = QHBoxLayout(upload)
            upload_layout.addWidget(plain_label(copy_text('workspace.upload_notice')), 1)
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
        actions = QHBoxLayout()
        self.open_button = action_button('workspace.open', self.actions.get('open'))
        if 'open' in self.actions:
            actions.addWidget(self.open_button)
        self.copy_path = action_button('workspace.copy_path', self.actions.get('copy_path', self._copy_path))
        actions.addWidget(self.copy_path)
        layout.addLayout(actions)
        layout.addStretch()
        self.columns.addWidget(self.folder_panel, 1)

    def _build_dock(self, outer):
        self.status = plain_label(copy_text('my_cases.idle'))
        dock = QVBoxLayout()
        dock.addWidget(self.status)
        self.job_controls = QWidget()
        controls = QHBoxLayout(self.job_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        self.progress = QProgressBar()
        self.progress.setAccessibleName(copy_text('workspace.downloads'))
        self.progress.setValue(0)
        controls.addWidget(self.progress, 1)
        self.stop_button = action_button('action.stop', self.actions.get('stop'))
        if 'stop' in self.actions:
            controls.addWidget(self.stop_button)
        dock.addWidget(self.job_controls)
        if 'logs' in self.actions:
            dock.addWidget(action_button('workspace.open_logs', self.actions['logs']),
                           alignment=Qt.AlignmentFlag.AlignRight)
        outer.addLayout(dock)
        contact = plain_label(copy_text('app.bugreport'))
        font = contact.font()
        font.setPointSize(12)
        contact.setFont(font)
        contact.setAlignment(Qt.AlignmentFlag.AlignRight)
        outer.addWidget(contact)


class WorkspaceWindow(_WorkspaceLayout, QMainWindow):
    def __init__(self, actions, on_scope):
        super().__init__()
        self.actions = actions
        self._on_scope = on_scope
        self._active = False
        self._stopping = False
        self._scoped = False
        self._folder = None
        self._case_context = {}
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

    def set_cases(self, cases, *, partial, selected_case=None, year='', context=None):
        self.invalidate_results()
        self._case_context = context or {}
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
        self.set_job_state(active=self._active, scoped=selected >= 0 and self.year_picker.currentIndex() >= 0,
                           stopping=self._stopping)

    def _toggle_scope_editor(self):
        editing = self.scope_editor.isHidden()
        self.scope_editor.setVisible(editing)
        self.change_scope.setText(copy_text('workspace.close_scope' if editing else 'workspace.change_scope'))
        if editing:
            self.case_picker.setFocus()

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
            if self._scoped:
                self._update_scope_summary()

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
        enabled = self._folder is not None and self._scoped and not self._active
        self.open_button.setEnabled('open' in self.actions and enabled)
        self.copy_path.setEnabled(enabled)

    def _copy_path(self):
        if self.copy_path.isEnabled():
            QApplication.clipboard().setText(str(self._folder))

    def _update_scope_summary(self):
        data = self.case_picker.currentData()
        text, details = copy_text('workspace.scope_unselected'), ''
        if self._scoped and data is not None:
            name, details = self._case_context.get(data[0], (self.case_picker.currentText(), ''))
            text = f'{name} · {self.year_picker.currentText()}'
        self.scope_summary.setText(text)
        self.scope_identity.setText(details)
        self.scope_identity.setVisible(bool(details))

    def set_job_state(self, *, active, scoped, stopping):
        self._active = active
        self._stopping = stopping
        was_scoped = self._scoped
        if self._scoped and not scoped:
            self.invalidate_results()
        self._scoped = scoped
        self._update_scope_summary()
        if scoped and not was_scoped:
            self.scope_editor.hide()
            self.change_scope.setText(copy_text('workspace.change_scope'))
        elif not scoped:
            self.scope_editor.show()
        self.change_scope.setVisible(scoped)
        self.change_scope.setEnabled(scoped and not active)
        self.case_picker.setEnabled(bool(self.case_picker.count()) and not active)
        self.year_picker.setEnabled(self.case_picker.currentIndex() >= 0 and not active)
        self.settings_button.setEnabled('settings' in self.actions and not active)
        self.refresh_button.setEnabled('cases' in self.actions and not active)
        for key, button in self.editor_buttons.items():
            button.setEnabled(not active and (key != 'upload' or scoped))
        for button in self.tool_buttons.values():
            button.setEnabled(scoped and not active)
        self.stop_button.setEnabled('stop' in self.actions and active and not stopping)
        self.job_controls.setVisible(active)
        self._enable_open()
