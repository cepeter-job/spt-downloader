"""Native Design B workspace components. Job authority stays with the caller."""

from datetime import date
import tkinter as tk
from tkinter import ttk

from .ui_copy import copy_text
from .ui_theme import dip_to_px, effective_scale


_DOWNLOADS = (
    ('spt', 'workspace.tool.spt', 'action.start'),
    ('mpn', 'tools.mpn.compact', 'tools.mpn'),
    ('faktur', 'workspace.tool.faktur', 'tools.faktur'),
    ('kkp_ews', 'workspace.tool.kkp_ews', 'tools.kkp_ews'),
)
_EDITORS = (
    ('kkp', 'tools.kkp'), ('audit_program', 'tools.audit_program'),
    ('merge_sedotan', 'tools.merge_sedotan'), ('resume', 'tools.resume'),
)
_CURRENT_YEAR = min(2100, max(1900, date.today().year))
_YEARS = tuple(str(year) for year in (*range(_CURRENT_YEAR, 1899, -1), *range(_CURRENT_YEAR + 1, 2101)))
_STATUSES = frozenset({'missing', 'unverified', 'receipt', 'partial', 'complete'})


class _WorkspaceBodyMixin:
    def _build_body(self, actions):
        viewport = ttk.Frame(self, style='SPT.Shell.TFrame')
        viewport.grid(row=1, column=0, sticky='nsew')
        viewport.columnconfigure(0, weight=1)
        viewport.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewport, borderwidth=0, highlightthickness=0, takefocus=False,
                                background='SystemButtonFace', height=self.px(400))
        self.canvas.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(viewport, orient='vertical', command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self._body = ttk.Frame(self.canvas, style='SPT.Shell.TFrame')
        self._body.columnconfigure(0, weight=1)
        self._body_window = self.canvas.create_window(0, 0, window=self._body, anchor='nw')
        self._build_scope(self._body, actions['cases'])
        main = ttk.Frame(self._body, style='SPT.Shell.TFrame')
        main.grid(row=1, column=0, sticky='new')
        main.columnconfigure(0, weight=1)
        self._build_downloads(main, actions)
        self._build_editors(main, actions)
        self._build_folder(self._body, actions['open'])
        self.canvas.bind('<Configure>', self._reflow_body)
        self._body.bind('<Configure>', self._resize_scrollregion)
        self.canvas.bind('<MouseWheel>', self._scroll_body)
        self._bind_scroll(self._body)
        for control in self._scroll_controls:
            control.bind('<FocusIn>', self._reveal_control, add='+')

    def _bind_scroll(self, widget):
        widget.bind('<MouseWheel>', self._scroll_body, add='+')
        for child in widget.winfo_children():
            self._bind_scroll(child)

    def _reflow_body(self, event):
        self.canvas.itemconfigure(self._body_window, width=event.width)
        compact = event.width < self.px(800)
        if compact == self._compact:
            return
        self._compact = compact
        self._body.columnconfigure(1, minsize=0 if compact else self.px(266))
        if compact:
            self.folder_panel.grid(row=2, column=0, sticky='ew', pady=(self.px(12), 0), padx=0)
        else:
            self.folder_panel.grid(row=1, column=1, sticky='nsew', pady=0, padx=(self.px(16), 0))

    def _resize_scrollregion(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox(self._body_window))

    def _scroll_body(self, event):
        self.canvas.yview_scroll(-int(event.delta / 120), 'units')
        return 'break'

    def _reveal_control(self, event):
        top = event.widget.winfo_rooty() - self.canvas.winfo_rooty()
        if top < 0 or top + event.widget.winfo_height() > self.canvas.winfo_height():
            target = self.canvas.canvasy(0) + top - self.px(8)
            self.canvas.yview_moveto(max(0, target / self._body.winfo_height()))

    def _build_scope(self, parent, refresh):
        panel = ttk.LabelFrame(parent, text=copy_text('workspace.scope'), padding=self.px(8))
        panel.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0, self.px(12)))
        panel.columnconfigure(0, weight=1)
        ttk.Label(panel, text=copy_text('workspace.case')).grid(row=0, column=0, sticky='w')
        ttk.Label(panel, text=copy_text('workspace.year')).grid(row=0, column=1, sticky='w', padx=self.px(8))
        self.case_picker = ttk.Combobox(panel, name='workspace_case', state='readonly', width=28)
        self.case_picker.grid(row=1, column=0, sticky='ew')
        self.case_picker.bind('<<ComboboxSelected>>', self._case_changed)
        self.year = tk.StringVar(self)
        self.year_picker = ttk.Combobox(panel, name='workspace_year', textvariable=self.year, width=6)
        self.year_picker.grid(row=1, column=1, padx=self.px(8))
        self.year_picker.bind('<<ComboboxSelected>>', self._year_changed)
        self.refresh_button = ttk.Button(panel, text=copy_text('my_cases.refresh'), command=refresh)
        self.refresh_button.grid(row=1, column=2)
        self.case_warning = ttk.Label(panel, text=copy_text('workspace.partial_cases'), wraplength=self.px(400))
        self.case_warning.grid(row=2, column=0, columnspan=3, sticky='w', pady=(self.px(6), 0))
        self.case_warning.grid_remove()
        self._scroll_controls.extend((self.case_picker, self.year_picker, self.refresh_button))

    def _build_downloads(self, parent, actions):
        self.download_buttons = {}
        self.badges = {}
        ttk.Label(parent, text=copy_text('workspace.downloads'), style='SPT.Stage.TLabel').grid(
            row=0, column=0, sticky='w', pady=(0, self.px(4)))
        group = ttk.Frame(parent, style='SPT.Shell.TFrame')
        group.grid(row=1, column=0, sticky='ew')
        for column in range(2):
            group.columnconfigure(column, weight=1, uniform='downloads')
        for index, (key, title, action_key) in enumerate(_DOWNLOADS):
            row, column = divmod(index, 2)
            card = ttk.LabelFrame(group, text=copy_text(title), padding=self.px(8))
            card.grid(row=row, column=column, sticky='nsew', padx=self.px(3), pady=self.px(3))
            badge = ttk.Label(card)
            badge.pack(anchor='w', pady=(0, self.px(4)))
            action = ttk.Button(card, text=copy_text(action_key), command=actions[key],
                                style='SPT.Tools.Primary.TButton')
            action.pack(anchor='w')
            self.download_buttons[key] = action
            self.badges[key] = badge
        self._scroll_controls.extend(self.download_buttons.values())

    def _build_folder(self, parent, open_folder):
        self.folder_panel = ttk.LabelFrame(parent, text=copy_text('workspace.outputs'), padding=self.px(10))
        self.folder_panel.grid(row=2, column=0, sticky='ew', pady=(self.px(12), 0))
        self.folder_panel.columnconfigure(0, weight=1)
        self.output_path = tk.StringVar(self)
        path = ttk.Entry(self.folder_panel, textvariable=self.output_path, width=12, state='readonly')
        path.grid(row=0, column=0, sticky='ew')
        self.open_button = ttk.Button(self.folder_panel, text=copy_text('workspace.open'), command=open_folder)
        self.open_button.grid(row=1, column=0, sticky='w', pady=(self.px(8), 0))
        self._scroll_controls.extend((path, self.open_button))

    def _build_editors(self, parent, actions):
        group = ttk.Frame(parent, style='SPT.Shell.TFrame')
        group.grid(row=2, column=0, sticky='ew', pady=(self.px(8), 0))
        for column in range(2):
            group.columnconfigure(column, weight=1, uniform='editors')
        self.editor_buttons = []
        for index, (key, title) in enumerate(_EDITORS):
            row, column = divmod(index, 2)
            button = ttk.Button(group, text=copy_text(title), command=actions[key], style='SPT.Tools.TButton')
            button.grid(row=row, column=column, sticky='ew', padx=self.px(3), pady=self.px(3))
            self.editor_buttons.append(button)
        self.resume_button = self.editor_buttons[-1]
        upload = ttk.LabelFrame(group, text=copy_text('tools.kkp_ews_upload'), padding=self.px(8))
        upload.grid(row=2, column=0, columnspan=2, sticky='ew', padx=self.px(3), pady=(self.px(6), 0))
        upload.columnconfigure(0, weight=1)
        ttk.Label(upload, text=copy_text('workspace.upload_notice'), wraplength=self.px(310)).grid(
            row=0, column=0, sticky='w', padx=(0, self.px(8)))
        prepare = ttk.Button(upload, text=copy_text('workspace.upload_prepare'), command=actions['upload'])
        prepare.grid(row=0, column=1, sticky='e')
        self.editor_buttons.append(prepare)
        self._scroll_controls.extend(self.editor_buttons)


class WorkspaceView(_WorkspaceBodyMixin, ttk.Frame):
    def __init__(self, master, actions, on_scope):
        self.scale = effective_scale(master)
        gap = self.px(12)
        super().__init__(master, style='SPT.Shell.TFrame', padding=gap)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._on_scope = on_scope
        self._cases = ()
        self._folder = False
        self._busy = False
        self._scoped = False
        self.results_generation = 0
        self._compact = None
        self._scroll_controls = []

        header = ttk.Frame(self, style='SPT.Shell.TFrame')
        header.grid(row=0, column=0, sticky='ew', pady=(0, gap))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=copy_text('app.title'), style='Title.TLabel').grid(row=0, column=0, sticky='w')
        self.settings_button = ttk.Button(
            header, text=copy_text('settings.title'), command=actions['settings'], style='SPT.TButton')
        self.settings_button.grid(row=0, column=1)
        self._build_body(actions)
        self._build_dock(actions['stop'])
        self._render_results(None, {})
        self.set_job_state(active=False, scoped=False, stopping=False)

    def px(self, dip):
        return dip_to_px(dip, self.scale)

    def _build_dock(self, stop):
        dock = ttk.Frame(self, style='SPT.Shell.TFrame')
        dock.grid(row=5, column=0, sticky='ew', pady=(self.px(10), 0))
        dock.columnconfigure(0, weight=1)
        self.status = tk.StringVar(self)
        ttk.Label(dock, textvariable=self.status, style='SPT.Stage.TLabel', wraplength=self.px(385)).grid(
            row=0, column=0, columnspan=2, sticky='w')
        self.bar = ttk.Progressbar(dock, maximum=100)
        self.bar.grid(row=1, column=0, sticky='ew', padx=(0, self.px(8)))
        self.progress_caption = ttk.Label(dock, style='SPT.Stage.TLabel', width=5)
        self.progress_caption.grid(row=1, column=1, sticky='w')
        self.stop_button = ttk.Button(dock, text=copy_text('action.stop'), command=stop, style='SPT.TButton')
        self.stop_button.grid(row=0, column=2, rowspan=2, sticky='e')

    def set_cases(self, cases, *, partial, selected_case=None, year=''):
        self._invalidate_scope()
        self._cases = tuple(cases)
        self.case_picker.configure(values=[label for _, label, _ in self._cases])
        self.case_picker.set('')
        self.year.set('')
        for index, (case, _, hints) in enumerate(self._cases):
            if case == selected_case:
                self.case_picker.current(index)
                self.year_picker.configure(values=tuple(dict.fromkeys((*hints, *_YEARS))))
                self.year.set(year)
                break
        if partial:
            self.case_warning.grid()
        else:
            self.case_warning.grid_remove()
        self._set_scope_controls()

    def _case_changed(self, _event):
        index = self.case_picker.current()
        if self._busy or index < 0:
            return
        self._invalidate_scope()
        case, _, hints = self._cases[index]
        self.year.set('')
        self.year_picker.configure(values=tuple(dict.fromkeys((*hints, *_YEARS))))
        self._set_scope_controls()
        self._on_scope(case, '')

    def _year_changed(self, _event):
        index = self.case_picker.current()
        if not self._busy and index >= 0 and self.year.get():
            self._invalidate_scope()
            self._on_scope(self._cases[index][0], self.year.get())

    def _set_scope_controls(self):
        self.case_picker.configure(state='readonly' if self._cases and not self._busy else 'disabled')
        self.year_picker.configure(state='readonly' if self.case_picker.current() >= 0 and not self._busy else 'disabled')

    def invalidate_results(self):
        self.results_generation += 1
        self._render_results(None, {})

    def _invalidate_scope(self):
        self._scoped = False
        self.invalidate_results()
        for button in self.download_buttons.values():
            button.state(['disabled'])

    def set_results(self, folder, statuses, *, generation=None):
        if generation != self.results_generation or not self._scoped:
            return
        self._render_results(folder, statuses)

    def _render_results(self, folder, statuses):
        self._folder = folder is not None
        self.output_path.set(str(folder) if self._folder else copy_text('workspace.outputs_unverified'))
        for key, badge in self.badges.items():
            status = statuses.get(key, 'unverified')
            badge.configure(text=copy_text(f'workspace.result.{status if status in _STATUSES else "unverified"}'))
        self._set_open_state()

    def _set_open_state(self):
        self.open_button.state(['!disabled' if self._folder and self._scoped and not self._busy else 'disabled'])

    def set_job_state(self, *, active, scoped, stopping):
        self._busy = active
        if self._scoped and not scoped:
            self.invalidate_results()
        self._scoped = scoped
        self._set_scope_controls()
        for button in (self.settings_button, self.refresh_button, *self.editor_buttons):
            button.state(['disabled' if active else '!disabled'])
        for button in self.download_buttons.values():
            button.state(['!disabled' if scoped and not active else 'disabled'])
        self._set_open_state()
        self.stop_button.state(['!disabled' if active and not stopping else 'disabled'])
