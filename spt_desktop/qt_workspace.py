"""Qt Widgets view for the case-scoped Design B workspace."""

from PySide6.QtCore import QDate, QEvent, QLocale, QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMainWindow, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from .interaction import AUDIT_PROGRAM_CASE_STEP
from .ui_copy import copy_text, format_text
from .ui_style import load_workspace_styles, resolve_theme


DOWNLOADS = (
    ('spt', 'workspace.tool.spt', 'action.start', (0, 0)),
    ('mpn', 'tools.mpn.compact', 'tools.mpn', (0, 2)),
    ('kkp_ews', 'workspace.tool.kkp_ews', 'tools.kkp_ews', (2, 0)),
    ('faktur', 'workspace.tool.faktur', 'tools.faktur', (2, 2)),
    ('consolidation', 'workspace.tool.consolidation', 'tools.consolidation', (4, 0)),
)
PLACEHOLDER_CARDS = (
    ('mapping', 'workspace.tool.mapping_kkp_ews',
     'workspace.tool.mapping_kkp_ews.coming_soon', (4, 2)),
)
FLOW = ('spt', 'mpn', 'faktur', 'kkp_ews', 'consolidation', 'mapping')
EDITORS = (
    ('kkp', 'tools.kkp'), ('audit_program', 'tools.audit_program'),
    ('resume', 'tools.resume'),
)
_STATUSES = frozenset({'missing', 'unverified', 'receipt', 'partial', 'complete'})
_WIDE_WIDTH = 800
_WIDE_HEIGHT = 640
_NORMAL_WIDTH = 960
_LAYOUT_STYLE, _COMPACT_STYLE = load_workspace_styles()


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


class _CompactChoiceDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        metrics = option.fontMetrics
        return QSize(metrics.horizontalAdvance(index.data() or '') + 12, metrics.height() + 8)


def compact_combo(combo):
    # Fusion's menu popup ignores maxVisibleItems. Use the scrolling list
    # and measure its text rows without qt-material's item geometry.
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.setStyleSheet('QComboBox { combobox-popup: 0; }')
    view = combo.view()
    view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    combo.setItemDelegate(_CompactChoiceDelegate(view))
    return combo


def _layout_label(key, role):
    label = plain_label(copy_text(key))
    label.setProperty('role', role)
    return label


def _panel(kind):
    frame = QFrame()
    frame.setProperty('panel', kind)
    return frame


def _build_download_grid(actions):
    cards = QGridLayout()
    cards.setHorizontalSpacing(8)
    cards.setVerticalSpacing(3)
    tool_buttons, badges, download_cards, download_content = {}, {}, {}, {}
    for key, caption, label, position in (
            row for row in DOWNLOADS if row[0] in actions):
        card = _panel('download')
        content = QVBoxLayout(card)
        content.setContentsMargins(12, 8, 12, 8)
        content.setSpacing(4)
        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(2)
        title = _layout_label(caption, 'heading')
        font = title.font()
        font.setPointSizeF(font.pointSizeF() + 2)
        title.setFont(font)
        heading.addWidget(title)
        header.addLayout(heading, 1)
        badge = plain_label()
        badge.setProperty('role', 'resultStatus')
        badge.setMaximumWidth(176)
        header.addWidget(badge, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        content.addLayout(header)
        details = QWidget()
        detail_layout = QVBoxLayout(details)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        description = _layout_label(f'workspace.tool.{key}.description', 'caption')
        detail_layout.addWidget(description)
        detail_layout.addSpacing(8)
        content.addWidget(details)
        button = action_button(label, actions[key])
        button.setProperty('role', 'consolidation' if key == 'consolidation' else 'download')
        accessible = (copy_text('workspace.tool.consolidation.hint') if key == 'consolidation'
                      else description.text())
        button.setAccessibleDescription(accessible)
        button.setToolTip(accessible)
        content.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
        badges[key] = badge
        download_cards[key] = card
        tool_buttons[key] = button
        download_content[key] = (heading, details)
        cards.addWidget(card, *position)
    placeholder_cards = {}
    for key, title_key, caption_key, position in PLACEHOLDER_CARDS:
        placeholder = _panel('placeholder')
        placeholder_layout = QVBoxLayout(placeholder)
        placeholder_layout.setContentsMargins(12, 8, 12, 8)
        placeholder_layout.setSpacing(4)
        placeholder_title = _layout_label(title_key, 'heading')
        font = placeholder_title.font()
        font.setPointSizeF(font.pointSizeF() + 2)
        placeholder_title.setFont(font)
        placeholder_layout.addWidget(placeholder_title)
        placeholder_layout.addWidget(_layout_label(caption_key, 'caption'))
        placeholder_layout.addStretch(1)
        placeholder_cards[key] = placeholder
        cards.addWidget(placeholder, *position)
    positions = {key: position for key, _caption, _label, position in DOWNLOADS}
    positions.update({key: position for key, _title, _caption, position in PLACEHOLDER_CARDS})
    available = set(tool_buttons) | set(placeholder_cards)
    flow_arrows = {}
    for source, target in zip(FLOW[:-1], FLOW[1:], strict=True):
        if source not in available or target not in available:
            continue
        source_row, source_column = positions[source]
        target_row, target_column = positions[target]
        if source_row == target_row:
            symbol = '→' if target_column > source_column else '←'
            row, column, vertical = source_row, 1, False
        else:
            symbol = '↓' if target_row > source_row else '↑'
            row, column, vertical = min(source_row, target_row) + 1, source_column, True
        arrow = plain_label(symbol, wrap=False)
        arrow.setProperty('role', 'flowArrow')
        arrow.setProperty('flowState', '')
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if vertical:
            arrow.setFixedHeight(14)
        else:
            arrow.setMinimumWidth(24)
        flow_arrows[(source, target)] = arrow
        cards.addWidget(arrow, row, column)
    return (cards, tool_buttons, badges, download_cards, download_content,
            placeholder_cards, flow_arrows)


def _apply_flow_arrows(arrows, statuses):
    done = {
        'spt': statuses.get('spt') in ('receipt', 'complete'),
        'mpn': statuses.get('mpn') == 'complete',
        'faktur': statuses.get('faktur') == 'complete',
        'kkp_ews': statuses.get('kkp_ews') == 'complete',
        'consolidation': False,
    }
    for (source, _target), arrow in arrows.items():
        state = 'done' if done.get(source, False) else ''
        if arrow.property('flowState') != state:
            arrow.setProperty('flowState', state)
            arrow.style().unpolish(arrow)
            arrow.style().polish(arrow)
            arrow.update()


class _WorkspaceLayout:
    def _build_layout(self):
        shell = QWidget()
        shell.setObjectName('workspaceShell')
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(12)
        self._build_scope(outer)

        self.scroll = QScrollArea()
        self.scroll.setObjectName('workspaceScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName('workspaceBody')
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(12)
        self._body_layout = body_layout
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(12)
        self._build_tools()
        self._build_outputs()
        body_layout.addLayout(self.columns, 1)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)
        self._build_dock(outer)
        self.setCentralWidget(shell)
        self._apply_workspace_styles()

    def _build_scope(self, body):
        panel = _panel('scope')
        self.scope_panel = panel
        scope_layout = QVBoxLayout(panel)
        heading = QHBoxLayout()
        title = plain_label(copy_text('workspace.case_detail'))
        font = title.font()
        font.setPointSizeF(font.pointSizeF() + 3)
        font.setBold(True)
        title.setFont(font)
        identity = QVBoxLayout()
        identity.setSpacing(2)
        identity.addWidget(title)
        self.scope_summary = plain_label()
        self.scope_summary.hide()
        identity.addWidget(self.scope_summary)
        self.scope_identity = plain_label()
        self.scope_identity.setProperty('role', 'caption')
        self.scope_identity.hide()
        identity.addWidget(self.scope_identity)
        self.case_progress = plain_label()
        self.case_progress.hide()
        identity.addWidget(self.case_progress)
        self.case_due = plain_label()
        self.case_due.hide()
        identity.addWidget(self.case_due)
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
        compact_combo(self.case_picker)
        self.case_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.case_picker.setPlaceholderText(copy_text('my_cases.title'))
        self.case_picker.currentIndexChanged.connect(self._case_changed)
        label = plain_label(copy_text('workspace.case_scope'))
        label.setBuddy(self.case_picker)
        self.case_picker.setAccessibleName(label.text())
        layout.addWidget(label, 0, 0)
        layout.addWidget(self.case_picker, 1, 0)
        self.refresh_button = action_button('my_cases.refresh', self.actions.get('cases'))
        layout.addWidget(self.refresh_button, 1, 1)
        layout.setColumnStretch(0, 1)
        scope_layout.addWidget(self.scope_editor)
        body.addWidget(panel)

    def set_workspace_theme(self, theme):
        base, self._theme_overlay = resolve_theme(theme)
        self.centralWidget().setProperty('workspaceTheme', base)
        self._apply_workspace_styles()

    def _apply_workspace_styles(self):
        style = _LAYOUT_STYLE
        if self._theme_overlay:
            style += '\n' + self._theme_overlay + '\n'
        if self._compact_layout:
            style += _COMPACT_STYLE
        self.centralWidget().setStyleSheet(style)
        self._size_editor_columns()

    def _reflow(self, width, height):
        self.columns.setDirection(QBoxLayout.Direction.LeftToRight if width >= _WIDE_WIDTH
                                  else QBoxLayout.Direction.TopToBottom)
        compact = width < _WIDE_WIDTH or height < _WIDE_HEIGHT
        if compact == self._compact_layout:
            return
        self._compact_layout = compact
        shell = self.centralWidget()
        self._apply_workspace_styles()
        self._reflow_workspace_spacing(shell.layout(), compact)
        self._reflow_download_cards(compact)

    def _reflow_workspace_spacing(self, outer, compact):
        shell_margins = (12, 6, 12, 6) if compact else (16, 8, 16, 8)
        outer.setContentsMargins(*shell_margins)
        outer.setSpacing(6 if compact else 8)
        self._body_layout.setSpacing(6 if compact else 12)
        self.columns.setSpacing(6 if compact else 12)
        self._tools_layout.setSpacing(4 if compact else 7)
        for panel in (self.scope_panel, self.dock_panel, self.upload_panel):
            if panel is None:
                continue
            if compact:
                panel.layout().setContentsMargins(8, 4, 8, 4)
            elif panel is self.upload_panel:
                panel.layout().setContentsMargins(12, 6, 12, 6)
            else:
                panel.layout().setContentsMargins(12, 8, 12, 8)
        if self.upload_notice is not None:
            self.upload_notice.setVisible(not compact)

    def show_fitted(self):
        self.winId()
        area = self.screen().availableGeometry()
        frame = self.windowHandle().frameMargins()
        frame_width = frame.left() + frame.right()
        frame_height = frame.top() + frame.bottom()
        width = min(_NORMAL_WIDTH, area.width() - frame_width)
        height_limit = area.height() - frame_height
        if width < _WIDE_WIDTH:
            height_limit = min(height_limit, _WIDE_HEIGHT - 1)
        self._reflow(width, height_limit)
        self.resize(width, height_limit)
        self.move(area.x(), area.y())
        self.show()
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
        if not self._compact_layout and self.scroll.verticalScrollBar().maximum():
            height_limit = _WIDE_HEIGHT - 1
            self.resize(width, height_limit)
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
        self._trim_startup_height(height_limit)
        self.move(area.x() + max(0, (area.width() - self.width() - frame_width) // 2),
                  area.y() + max(0, (area.height() - self.height() - frame_height) // 2))

    def _trim_startup_height(self, height_limit):
        scrollbar = self.scroll.verticalScrollBar()
        if scrollbar.maximum():
            return
        viewport = self.scroll.viewport()
        content = self.scroll.widget()
        needed = max(content.sizeHint().height(), content.heightForWidth(viewport.width()))
        spare = viewport.height() - needed
        if spare > 0:
            minimum = 0 if self._compact_layout else _WIDE_HEIGHT
            target = min(height_limit, max(minimum, self.height() - spare))
            self.resize(self.width(), target)
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
            if scrollbar.maximum():
                self.resize(self.width(), height_limit)


class _WorkspaceTools:
    def _build_tools(self):
        tools = QWidget()
        layout = QVBoxLayout(tools)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self._tools_layout = layout
        layout.addWidget(_layout_label('workspace.downloads', 'sectionHeading'))
        (self._download_cards_layout, self.tool_buttons, self.badges,
         self.download_cards, self._download_content, self.placeholder_cards,
         self.flow_arrows) = _build_download_grid(self.actions)
        cards = self._download_cards_layout
        if self.tool_buttons or self.placeholder_cards:
            cards.setColumnStretch(0, 1)
            cards.setColumnStretch(2, 1)
            layout.addLayout(cards)
        self.editor_buttons = {}
        editors = self._editor_layout = QGridLayout()
        editor_rows = [(key, caption) for key, caption in EDITORS if key in self.actions]
        editors.setSpacing(6)
        for column, (key, caption) in enumerate(editor_rows):
            button = action_button(caption, self.actions[key])
            button.setProperty('role', 'editorAction')
            if key in ('kkp', 'audit_program'):
                button.setAccessibleDescription(copy_text(f'{caption}.help'))
            self.editor_buttons[key] = button
            editors.addWidget(button, 0, column)
            editors.setColumnStretch(column, 1)
        if self.editor_buttons:
            layout.addLayout(editors)
        self.upload_panel = None
        self.upload_notice = None
        layout.addStretch()
        self.columns.addWidget(tools, 2)

    def _size_editor_columns(self):
        editors = self._editor_layout
        columns = range(editors.count())
        width = max((editors.itemAt(column).widget().sizeHint().width() for column in columns), default=0)
        for column in columns:
            editors.setColumnMinimumWidth(column, width)

    def _reflow_download_cards(self, compact):
        self._download_cards_layout.setHorizontalSpacing(4 if compact else 8)
        self._download_cards_layout.setVerticalSpacing(2 if compact else 3)
        card_margins = (8, 3, 8, 3) if compact else (12, 8, 12, 8)
        for key, (heading, details) in self._download_content.items():
            card = self.download_cards[key].layout()
            button = self.tool_buttons[key]
            card.setContentsMargins(*card_margins)
            card.setSpacing(1 if compact else 4)
            details.setVisible(not compact)
            source, target = (card, heading) if compact else (heading, card)
            source.removeWidget(button)
            target.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)

    def _audit_program_eligible(self):
        data = self.case_picker.currentData()
        if not self._scoped or data is None:
            return False
        case = self._case_context.get(data[0])
        return case is not None and case.workflow_step == AUDIT_PROGRAM_CASE_STEP

    def _update_audit_program_action(self):
        button = self.editor_buttons.get('audit_program')
        if button is None:
            return
        eligible = self._audit_program_eligible()
        button.setEnabled(eligible and not self._active)
        state = 'eligible' if eligible else 'blocked'
        if button.property('auditState') != state:
            button.setProperty('auditState', state)
            style = button.style()
            style.unpolish(button)
            style.polish(button)
        hint = copy_text('tools.audit_program.help' if eligible
                         else 'audit_program.error.workspace_scope')
        button.setToolTip(hint)
        button.setAccessibleDescription(hint)

    def _update_resume_action(self):
        button = self.editor_buttons.get('resume')
        if button is None:
            return
        available = self._resume_available
        button.setEnabled(available and not self._active)
        state = 'eligible' if available else 'blocked'
        if button.property('resumeState') != state:
            button.setProperty('resumeState', state)
            style = button.style()
            style.unpolish(button)
            style.polish(button)
        hint = copy_text('tools.resume.choose' if available else 'tools.resume.empty')
        button.setToolTip(hint)
        button.setAccessibleDescription(hint)

    def set_resume_available(self, available):
        self._resume_available = bool(available)
        self._update_resume_action()

    def _build_outputs(self):
        self.folder_panel = _panel('output')
        layout = QVBoxLayout(self.folder_panel)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(_layout_label('workspace.outputs', 'sectionHeading'))
        self.output_path = QLineEdit(readOnly=True)
        self.output_path.setAccessibleName(copy_text('workspace.outputs'))
        layout.addWidget(self.output_path)
        self.result_receipts = QListWidget()
        self.result_receipts.setAccessibleName(copy_text('workspace.receipts'))
        self.result_receipts.setMaximumHeight(156)
        layout.addWidget(self.result_receipts)
        actions = QHBoxLayout()
        self.open_button = action_button('workspace.open', self.actions.get('open'))
        if 'open' in self.actions:
            actions.addWidget(self.open_button)
        self.copy_path = action_button('workspace.copy_path', self.actions.get('copy_path', self._copy_path))
        actions.addWidget(self.copy_path)
        layout.addLayout(actions)
        if 'upload' in self.actions:
            upload = _panel('upload')
            self.upload_panel = upload
            upload_layout = QVBoxLayout(upload)
            upload_layout.setSpacing(6)
            upload_layout.addWidget(_layout_label('tools.kkp_ews_upload', 'heading'))
            self.upload_notice = plain_label(copy_text('workspace.upload_notice'))
            upload_layout.addWidget(self.upload_notice)
            upload_button = action_button('workspace.upload_prepare', self.actions['upload'])
            upload_button.setToolTip(copy_text('workspace.upload_notice'))
            upload_button.setAccessibleDescription(copy_text('workspace.upload_notice'))
            self.editor_buttons['upload'] = upload_button
            upload_layout.addWidget(upload_button, alignment=Qt.AlignmentFlag.AlignRight)
            layout.addWidget(upload)
        layout.addStretch()
        self.columns.addWidget(self.folder_panel, 1)

    def _build_dock(self, outer):
        self.status = plain_label(copy_text('my_cases.idle'))
        self.status.setProperty('role', 'caption')
        panel = _panel('dock')
        self.dock_panel = panel
        dock = QVBoxLayout(panel)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        if 'logs' in self.actions:
            status_row.addWidget(action_button('workspace.open_logs', self.actions['logs']))
        dock.addLayout(status_row)
        self.resume_scope = plain_label('')
        self.resume_scope.hide()
        dock.addWidget(self.resume_scope)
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
        outer.addWidget(panel)
        contact = plain_label(copy_text('app.bugreport'))
        font = contact.font()
        font.setPointSize(12)
        contact.setFont(font)
        contact.setAlignment(Qt.AlignmentFlag.AlignRight)
        outer.addWidget(contact)


class WorkspaceWindow(_WorkspaceLayout, _WorkspaceTools, QMainWindow):
    def __init__(self, actions, on_scope):
        super().__init__()
        self.actions = actions
        self._on_scope = on_scope
        self._active = False
        self._stopping = False
        self._scoped = False
        self._folder = None
        self._consolidation_ready = False
        self._resume_available = False
        self._case_context = {}
        self._compact_layout = False
        self._theme_overlay = ''
        self._case_rows = []
        self.results_generation = 0
        self.setWindowTitle(copy_text('app.title'))
        self._build_layout()
        self.invalidate_results()
        self.set_job_state(active=False, scoped=False, stopping=False)
        self.resize(_NORMAL_WIDTH, _WIDE_HEIGHT)

    def resizeEvent(self, event):
        self._reflow(event.size().width(), event.size().height())
        super().resizeEvent(event)

    def set_cases(self, cases, *, selected_case=None, year='', context=None):
        self.invalidate_results()
        self._case_context = context or {}
        self._case_rows.clear()
        with QSignalBlocker(self.case_picker):
            self.case_picker.clear()
            selected = -1
            for number, label, years in cases:
                for case_year in years or ('',):
                    year_label = case_year or copy_text('workspace.case_year_unavailable')
                    index = self.case_picker.count()
                    entry_label = f'{year_label} · {label}'
                    self._case_rows.append((number, entry_label))
                    self.case_picker.addItem(entry_label, (number, case_year))
                    if not case_year:
                        self.case_picker.model().item(index).setEnabled(False)
                    elif (number, case_year) == (selected_case, year):
                        selected = index
            self.case_picker.setCurrentIndex(selected)
        self.set_job_state(active=self._active, scoped=selected >= 0,
                           stopping=self._stopping)

    def set_case_folders(self, case_numbers):
        found = copy_text('workspace.case_folder_found')
        with QSignalBlocker(self.case_picker):
            for index, (number, label) in enumerate(self._case_rows):
                self.case_picker.setItemText(index, f'{label} · {found}' if number in case_numbers else label)

    def _toggle_scope_editor(self):
        editing = self.scope_editor.isHidden()
        self.scope_editor.setVisible(editing)
        self.change_scope.setText(copy_text('workspace.close_scope' if editing else 'workspace.change_scope'))
        if editing:
            self.case_picker.setFocus()

    def _case_changed(self, index):
        if self._active or index < 0:
            return
        number, year = self.case_picker.currentData()
        if not year:
            return
        self.invalidate_results()
        self._on_scope(number, year)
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
        self._consolidation_ready = (
            folder is not None and bool(statuses.get('consolidation'))
            and statuses.get('spt') == 'receipt' and statuses.get('mpn') == 'complete'
            and statuses.get('faktur') == 'complete')
        if 'consolidation' in self.tool_buttons:
            consolidation_tooltip = self._consolidation_tooltip(statuses)
            button = self.tool_buttons['consolidation']
            button.setToolTip(consolidation_tooltip)
            button.setAccessibleDescription(consolidation_tooltip)
            self.badges['consolidation'].setToolTip(consolidation_tooltip)
        self.output_path.setText(str(folder) if folder is not None else copy_text('workspace.outputs_unverified'))
        self.result_receipts.clear()
        if folder is not None:
            self.result_receipts.addItems(statuses.get('receipts', ()))
        self.result_receipts.setVisible(bool(self.result_receipts.count()))
        for key, label in self.badges.items():
            status = statuses.get(key, 'unverified')
            if key == 'consolidation':
                status = 'complete' if self._consolidation_ready else 'unverified'
            status = status if status in _STATUSES else 'unverified'
            label.setText(self._result_label(key, status))
            for widget in (label, self.download_cards[key]):
                if widget.property('resultStatus') != status:
                    widget.setProperty('resultStatus', status)
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
                    widget.updateGeometry()
        _apply_flow_arrows(self.flow_arrows, statuses)
        self._enable_scope_actions()

    def _result_label(self, key, status):
        if key == 'consolidation':
            return copy_text('workspace.consolidation.ready' if status == 'complete'
                             else 'workspace.consolidation.blocked')
        return copy_text(f'workspace.result.{status}')

    def _consolidation_tooltip(self, statuses):
        if self._consolidation_ready:
            return copy_text('workspace.consolidation.ready')
        blockers = statuses.get('blockers') or ()
        code = next((code for code in blockers if isinstance(code, str)), None)
        if code:
            try:
                return copy_text(f'workspace.consolidation.reason.{code}')
            except KeyError:
                pass
        return copy_text('workspace.consolidation.blocked')

    def _enable_scope_actions(self):
        enabled = self._folder is not None and self._scoped and not self._active
        self.open_button.setEnabled('open' in self.actions and enabled)
        self.copy_path.setEnabled(enabled)
        if 'consolidation' in self.tool_buttons:
            self.tool_buttons['consolidation'].setEnabled(enabled and self._consolidation_ready)

    def _copy_path(self):
        if self.copy_path.isEnabled():
            QApplication.clipboard().setText(str(self._folder))

    def _update_scope_summary(self):
        data = self.case_picker.currentData()
        text, details, progress, due = '', '', '', ''
        if self._scoped and data is not None:
            number, year = data
            text = self.case_picker.currentText()
            case = self._case_context.get(number)
            if case is not None:
                text = f'{case.name} · {year}'
                details = format_text('workspace.case_identity', npwp=case.npwp, case_number=number)
                progress = format_text('workspace.case_progress', step=case.workflow_step)
                due = copy_text('workspace.case_due_unavailable')
                if case.due_date:
                    date = QDate.fromString(case.due_date[:10], Qt.DateFormat.ISODate)
                    display = QLocale(QLocale.Language.Indonesian).toString(date, 'd MMMM yyyy')
                    due = format_text('workspace.case_due', date=display)
        self.scope_summary.setText(text)
        self.scope_summary.setVisible(bool(text))
        self.scope_identity.setText(details)
        self.scope_identity.setVisible(bool(details))
        self.case_progress.setText(progress)
        self.case_progress.setVisible(bool(progress))
        self.case_due.setText(due)
        self.case_due.setVisible(bool(due))
        self._update_audit_program_action()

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
        self.settings_button.setEnabled('settings' in self.actions and not active)
        self.refresh_button.setEnabled('cases' in self.actions and not active)
        for key, button in self.editor_buttons.items():
            if key not in ('audit_program', 'resume'):
                button.setEnabled(not active and (key != 'upload' or scoped))
        self._update_audit_program_action()
        self._update_resume_action()
        for key, button in self.tool_buttons.items():
            if key != 'consolidation':
                button.setEnabled(scoped and not active)
        self.stop_button.setEnabled('stop' in self.actions and active and not stopping)
        self.job_controls.setVisible(active)
        self._enable_scope_actions()
