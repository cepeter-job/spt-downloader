"""A reusable native shell. Actions and job authority remain in App/controller."""
import tkinter as tk
import tkinter.ttk as ttk
from typing import Callable
from .ui_copy import copy_text, format_text
from .ui_state import ExportState, MASA_GRID_LABELS
from .ui_theme import configure_theme, effective_scale, dip_to_px, layout_policy


_TITLES = {
    'preparing': copy_text('view.state.title.menyiapkan.aplikasi'), 'authenticating': copy_text('view.state.title.memeriksa.akses.ke.coretax'),
    'login_required': copy_text('view.state.title.selesaikan.login.di.browser'), 'inventory': copy_text('view.state.title.membaca.daftar.spt'),
    'awaiting_selection': copy_text('view.state.title.pilih.spt.yang.ingin.diunduh'), 'selection_submitted': copy_text('view.state.title.menyiapkan.spt.pilihan'),
    'capturing': copy_text('view.state.title.mengambil.rincian.spt'), 'exported': copy_text('download.exported.title'),
    'capturing_mpn': copy_text('tools.mpn.progress'),
    'capturing_faktur': copy_text('tools.faktur.progress'),
    'capturing_kkp_ews': copy_text('tools.kkp_ews.progress'),
    'capturing_kkp_ews_upload': copy_text('tools.kkp_ews_upload.progress'),
    'awaiting_case': copy_text('view.state.title.pilih.kasus.ews'),
    'publishing': copy_text('download.publish.title'), 'awaiting_overwrite': copy_text('view.state.title.periksa.file.yang.akan.diganti'),
    'cancellation_pending': copy_text('view.state.title.menunggu.proses.berhenti'), 'stopping': copy_text('download.stopping.title'),
    'complete': copy_text('download.complete.title'), 'empty_complete': copy_text('view.state.title.tidak.ada.spt.yang.ditemukan'),
    'partial': copy_text('download.partial.title'), 'cancelled': copy_text('download.cancelled.title'),
    'blocked': copy_text('view.state.title.unduhan.belum.bisa.dilanjutkan'), 'error': copy_text('download.error.title'),
}


def _attachment_metrics(attachment):
    if attachment is None or attachment.label is None:
        return []
    total_text = f"/{attachment.total}" if attachment.total is not None else ""
    mode_text = ''
    if attachment.mode and attachment.mode != 'direct_api':
        mode_text = f" ({copy_text('view.metric.lampiran.mode.' + attachment.mode)})"
    progress_key = ('view.metric.masa_grid.progress' if attachment.label in MASA_GRID_LABELS
                    else 'view.metric.lampiran.progress')
    metrics = [format_text(progress_key, label=attachment.label,
                           done=attachment.done if attachment.done is not None else 0,
                           total=total_text, mode=mode_text)]
    if attachment.verified is not None:
        metrics.append(format_text('view.metric.lengkap.verified', verified=attachment.verified))
    return metrics


class _MainViewRenderMixin:
    def render(self, state: ExportState, *, active: bool) -> None:
        if self._disposed:
            return
        if (state.view_state != self._state.view_state
                or state.terminal_status != self._state.terminal_status):
            self._pending_reveal = self._priority_area(state)
        self._state = state
        self.scope_npwp.set(state.npwp or copy_text('view.placeholder.unknown'))
        self.scope_year.set(state.year or copy_text('view.placeholder.unknown'))
        self.scope_selected.set(str(state.selected_count) if state.selected_count is not None else copy_text('scope.selected.empty'))
        self.process_title.set(_TITLES.get(state.view_state, ''))
        help_text = copy_text('view.hint.persentase.menunjukkan.progres.seluruh.proses')
        if state.view_state == 'preparing':
            help_text = copy_text('view.hint.saat.pertama.kali.digunakan.aplikasi')
        elif state.view_state == 'login_required':
            help_text = copy_text('view.hint.selesaikan.login.captcha.atau.mfa')
        elif state.view_state in ('stopping', 'cancellation_pending'):
            help_text = copy_text('view.hint.tunggu.sampai.proses.berhenti.data')
        self.process_help.set(help_text)
        counts = state.inventory if state.view_state == 'inventory' else state.details
        metrics = []
        if counts is not None:
            if counts.processed is not None and counts.total is not None:
                caption = (copy_text('view.metric.title.bagian.daftar.dibaca') if state.view_state == 'inventory' else copy_text('view.metric.title.spt.diproses'))
                metrics.append(format_text('view.metric.caption.processed.total', caption=caption, processed=counts.processed, total=counts.total))
            if state.view_state == 'inventory' and counts.scanned is not None:
                metrics.append(format_text('view.metric.baris.terbaca.scanned', scanned=counts.scanned))
            elif state.view_state != 'inventory' and counts.verified is not None:
                metrics.append(format_text('view.metric.lengkap.verified', verified=counts.verified))
                if counts.processed is not None:
                    metrics.append(format_text('view.metric.belum.pasti.lengkap.value1', value1=counts.processed - counts.verified))
        metrics.extend(_attachment_metrics(state.attachment))
        self.metric_text.set('\n'.join(metrics))
        if state.terminal_status:
            self.result_panel.grid(row=2, column=0, sticky='ew', pady=(self.px(12), 0))
        else:
            self.result_panel.grid_remove()
        self.percent.set(copy_text('view.placeholder.unknown') if state.percent is None else f'{state.percent}%')
        if state.percent is None:
            if not self._indeterminate:
                self.bar.configure(mode='indeterminate')
                self.bar.start(20)
                self._indeterminate = True
        else:
            if self._indeterminate:
                self.bar.stop()
                self._indeterminate = False
            self.bar.configure(mode='determinate', value=state.percent)
        self.set_busy(active, stopping=state.view_state in ('stopping', 'cancellation_pending'))
        self.open_button.configure(text=copy_text('action.open_partial' if state.terminal_status == 'PARTIAL' else 'action.open_result'))
        can_open = bool(not active and state.output and state.terminal_status in ('COMPLETE', 'PARTIAL'))
        self.open_button.state(['!disabled' if can_open else 'disabled'])
        self.request_reflow()

    def set_busy(self, active: bool, *, stopping: bool = False) -> None:
        for widget in (self.start_button, self.settings_button, self.my_cases_refresh, *self._tool_buttons):
            widget.state(['disabled' if active else '!disabled'])
        self.stop_button.state(['!disabled' if active and not stopping else 'disabled'])

    @staticmethod
    def _priority_area(state: ExportState) -> str:
        if state.terminal_status is not None:
            return 'result'
        return 'actions' if state.view_state in ('idle', 'form_invalid') else 'progress'


class _MainViewReflowMixin:
    def request_reflow(self, event=None) -> None:
        if self._disposed or (event is not None and event.widget not in (self, self.canvas)):
            return
        size = (self.winfo_width(), self.winfo_height(),
                self.canvas.winfo_width(), self.canvas.winfo_height())
        if event is not None and size == self._layout_size:
            return
        if (event is None or self._layout_size is None
                or size[:2] == self._layout_size[:2]):
            # Wrapping can change the viewport after a content reflow returns.
            # With unchanged outer dimensions, finish that layout at idle too;
            # only an actual shell resize belongs behind the debounce.
            # Reuse pending idle work; promote only a delayed resize callback.
            if self._reflow_after is not None:
                if self._reflow_idle:
                    return
                self.after_cancel(self._reflow_after)
            self._reflow_idle = True
            self._reflow_after = self.after_idle(self._reflow)
        elif self._reflow_after is None:
            self._reflow_idle = False
            self._reflow_after = self.after(75, self._reflow)

    @staticmethod
    def _wrap(label, width):
        width = max(80, int(width))
        if int(label.cget('wraplength') or 0) != width:
            label.configure(wraplength=width)

    def _reveal_priority(self):
        """Show the primary action, progress, or outcome when a compact viewport is short."""
        self._reveal_after = None
        priority, self._pending_reveal = self._pending_reveal, None
        if self._disposed or priority is None or self.canvas.winfo_height() <= 1:
            return
        if priority == 'result':
            start, end = self.result_title_label, self.result_status_label
        elif priority == 'progress':
            start, end = self.progress_title_label, self.bar
        else:
            start = end = self.start_button
        if not start.winfo_ismapped() or not end.winfo_ismapped():
            return
        # Reflowed children have now settled; use the final scroll region.
        self._update_scrollregion()
        above = self.canvas.winfo_rooty()
        below = above + self.canvas.winfo_height()
        first, last = start.winfo_rooty(), end.winfo_rooty() + end.winfo_height()
        if first >= above and last <= below:
            return
        height = max(0, last - first)
        viewport_height = below - above
        margin = min(self.px(6), max(0, (viewport_height - height) // 2))
        if height <= viewport_height and last > below:
            shift = last - below + margin
        else:
            # If the whole section cannot fit, keep its leading label visible.
            shift = first - above - margin
        extent = max(1, self.workspace.winfo_height())
        limit = max(0, extent - self.canvas.winfo_height())
        self.canvas.yview_moveto(min(limit, max(0, self.canvas.canvasy(0) + shift)) / extent)

    def _reflow(self):
        self._reflow_after = None
        self._reflow_idle = False
        if self._disposed or self.winfo_width() <= 1 or self.canvas.winfo_width() <= 1:
            # Native mapping supplies the next usable size; never spin idle work.
            return
        self._layout_size = (self.winfo_width(), self.winfo_height(),
                             self.canvas.winfo_width(), self.canvas.winfo_height())
        policy = layout_policy(self.window.winfo_width() / self.scale, 0)
        tiny = policy.compact and self.window.winfo_height() / self.scale < 480
        padding = self.px(8 if tiny else (16 if policy.compact else 24))
        vertical_padding = self.px(8 if tiny else (12 if policy.compact else 24))
        self.configure(padding=(padding, vertical_padding))
        available = self.canvas.winfo_width()
        self.canvas.itemconfigure(self._canvas_window, width=available)
        gap = self.px(10 if policy.compact else policy.gap_dip)
        action_width = self.px(264)
        if policy.compact:
            content_width = max(self.px(160), available - self.px(32))
            action_content_width = content_width
            self.workspace.columnconfigure(0, weight=1, minsize=0)
            self.workspace.columnconfigure(1, weight=0, minsize=0)
            self.workspace.columnconfigure(2, weight=0, minsize=0)
            cases_width = available
        else:
            remaining = max(self.px(320), available - action_width - 2 * gap)
            info_width = max(self.px(222), round(remaining * 0.35))
            cases_width = remaining - info_width
            content_width = max(self.px(160), info_width - self.px(32))
            action_content_width = max(self.px(160), action_width - self.px(32))
            self.workspace.columnconfigure(0, weight=0, minsize=action_width + gap)
            self.workspace.columnconfigure(1, weight=1, minsize=info_width + gap)
            self.workspace.columnconfigure(2, weight=1, minsize=cases_width)
        content_policy = layout_policy(self.window.winfo_width() / self.scale, content_width / self.scale)
        geometry = (self.winfo_width(), self.winfo_height())
        if (self._last_geometry is not None
                and (self._last_compact != content_policy.compact
                     or geometry[1] < self._last_geometry[1] - self.px(12))):
            self._pending_reveal = self._priority_area(self._state)
        self._last_compact, self._last_geometry = content_policy.compact, geometry
        panel_padding = self.px(12 if content_policy.compact else 16)
        self.actions_panel.configure(padding=panel_padding)
        self.scope_panel.configure(padding=self.px(8 if content_policy.compact and policy.compact else 16))
        self.progress_panel.configure(padding=panel_padding)
        self.result_panel.configure(padding=panel_padding)
        self.my_cases_panel.configure(padding=panel_padding)
        if policy.compact:
            self.actions_panel.grid(row=0, column=0, sticky='ew', padx=0, pady=(0, gap))
            self.info_panel.grid(row=1, column=0, sticky='ew', padx=0, pady=(0, gap))
            self.my_cases_panel.grid(row=2, column=0, sticky='ew')
        else:
            self.actions_panel.grid(row=0, column=0, sticky='nsew', padx=(0, gap), pady=0)
            self.info_panel.grid(row=0, column=1, sticky='nsew', padx=(0, gap), pady=0)
            self.my_cases_panel.grid(row=0, column=2, sticky='nsew')
        compact_summary = policy.compact and content_policy.compact
        self.scope_title.grid_configure(pady=(0, self.px(4 if compact_summary else 12)))
        for column in range(3):
            self.scope_panel.columnconfigure(column, weight=1 if compact_summary else (1 if column == 0 else 0))
        for ordinal, holder in enumerate(self._scope_holders):
            holder.grid(row=1 if compact_summary else ordinal + 1,
                        column=ordinal if compact_summary else 0, sticky='ew',
                        padx=(0, self.px(8)) if compact_summary and ordinal < 2 else (0, 0),
                        pady=(0, 0) if compact_summary else (0, self.px(8)))
        self._wrap(self.tools_hint, action_content_width)
        for label in (self.my_cases_filters, self.my_cases_status_label):
            self._wrap(label, cases_width - 2 * panel_padding)
        for label in (self.progress_title_label, self.progress_help_label,
                       self.metrics_label, self.status_label, self.setup_hint,
                       self.result_title_label, self.result_status_label):
            self._wrap(label, content_width)
        for label in self._scope_labels:
            width = ((available - self.px(20) - self.px(16)) // 3 if compact_summary
                     else max(80, content_width - self.px(32)))
            self._wrap(label, width)
        outer = self.winfo_width() - 2 * padding
        self._wrap(self.heading, outer - self.settings_button.winfo_reqwidth() - self.px(12))
        self._wrap(self.subtitle, outer)
        self._wrap(self.results_label, outer)
        self._wrap(self.bugreport_label, outer)
        self._update_scrollregion()
        if self._pending_reveal is not None and self._reveal_after is None:
            self._reveal_after = self.after(60, self._reveal_priority)

    def _update_scrollregion(self, event=None):
        if not self._disposed:
            self.canvas.configure(scrollregion=self.canvas.bbox('all'))


class _MainViewLifecycleMixin:
    def _wheel(self, event) -> str | None:
        if event.widget is self.my_cases_tree:
            return None
        if not self._disposed and (event.widget is self.canvas or str(event.widget).startswith(str(self.workspace))):
            self.canvas.yview_scroll(-int(event.delta / 120), 'units')
            return 'break'
        return None

    def _reveal_focus(self, event):
        if self._disposed or not str(event.widget).startswith(str(self.workspace)):
            return
        top = event.widget.winfo_rooty() - self.canvas.winfo_rooty()
        height = self.canvas.winfo_height()
        if top < 0 or top + event.widget.winfo_height() > height:
            total = max(1, self.workspace.winfo_height())
            target = self.canvas.canvasy(0) + top - self.px(8)
            self.canvas.yview_moveto(max(0, target / total))

    def _on_destroy(self, event):
        if event.widget is self:
            self.dispose()

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        for callback in (self._reflow_after, self._reveal_after):
            if callback is not None:
                try:
                    self.after_cancel(callback)
                except tk.TclError:
                    # Widget destruction may already have removed this Tcl timer.
                    pass
        self._reflow_after = None
        self._reveal_after = None
        try:
            self.bar.stop()
            for sequence, identifier in self._root_bindings:
                self.window.unbind(sequence, identifier)
        except (tk.TclError, AttributeError):
            # The root may already be disposing its Tcl commands.
            pass
        self._root_bindings.clear()


class MainView(_MainViewRenderMixin, _MainViewReflowMixin, _MainViewLifecycleMixin, ttk.Frame):
    def __init__(self, master, *, on_start: Callable[[], object],
                 on_stop: Callable[[], object], on_settings: Callable[[], object],
                 on_open_result: Callable[[], object], on_faktur: Callable[[], object],
                 on_mpn: Callable[[], object], on_kkp: Callable[[], object],
                 on_kkp_ews: Callable[[], object], on_kkp_ews_upload: Callable[[], object],
                 on_resume: Callable[[], object], on_audit_program: Callable[[], object],
                 on_my_cases: Callable[[], object],
                 on_merge_sedotan: Callable[[], object]):
        super().__init__(master, style='SPT.Shell.TFrame')
        self.window = master.winfo_toplevel()
        configure_theme(self.window)
        self.scale = effective_scale(self.window)
        self._disposed = False
        self._reflow_after = None
        self._reflow_idle = False
        self._layout_size = None
        self._reveal_after = None
        self._pending_reveal = 'actions'
        self._last_geometry = None
        self._last_compact = None
        self._indeterminate = False
        self._state = ExportState()
        self._root_bindings = []
        self.status = tk.StringVar(self)
        self.percent = tk.StringVar(self, value=copy_text('view.progress.zero'))
        self.scope_npwp, self.scope_year, self.scope_selected = (tk.StringVar(self, value=copy_text('view.placeholder.unknown')) for _ in range(3))
        self.process_title, self.process_help = tk.StringVar(self), tk.StringVar(self)
        self.metric_text = tk.StringVar(self)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.header = ttk.Frame(self, style='SPT.Shell.TFrame')
        self.header.grid(row=0, column=0, sticky='ew', pady=(0, self.px(12)))
        self.header.columnconfigure(0, weight=1)
        self.heading = ttk.Label(self.header, text=copy_text('app.title'), style='Title.TLabel', wraplength=self.px(500))
        self.heading.grid(row=0, column=0, sticky='ew', padx=(0, self.px(12)))
        self.settings_button = ttk.Button(self.header, text=copy_text('settings.title'), command=on_settings, underline=0, style='SPT.TButton')
        self.settings_button.grid(row=0, column=1, sticky='ne')
        self.subtitle = ttk.Label(self.header, text=copy_text('app.subtitle'), style='SPT.Stage.TLabel', wraplength=self.px(500))
        self.subtitle.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(self.px(4), 0))
        self.viewport = ttk.Frame(self, style='SPT.Shell.TFrame')
        self.viewport.grid(row=1, column=0, sticky='nsew')
        self.viewport.columnconfigure(0, weight=1)
        self.viewport.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self.viewport, borderwidth=0, highlightthickness=0,
                                background='SystemButtonFace', takefocus=False)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(self.viewport, orient='vertical', command=self.canvas.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.workspace = ttk.Frame(self.canvas, style='SPT.Shell.TFrame')
        self._canvas_window = self.canvas.create_window(0, 0, window=self.workspace, anchor='nw')
        self.actions_panel = ttk.Frame(self.workspace, style='SPT.Card.TFrame', padding=self.px(16))
        self.actions_panel.columnconfigure(0, weight=1)
        style = ttk.Style(self)
        style.configure('Action.SPT.TButton', padding=self.px(8))
        style.configure('Action.SPT.Primary.TButton', padding=self.px(8))
        self.start_button = ttk.Button(self.actions_panel, text=copy_text('action.start'), command=on_start,
                                       underline=0, width=0, style='Action.SPT.Primary.TButton')
        self.start_button.grid(row=0, column=0, sticky='ew')
        self.tools_title = ttk.Label(self.actions_panel, text=copy_text('tools.title'), style='SPT.Heading.TLabel')
        self.tools_title.grid(row=1, column=0, sticky='w', pady=(self.px(16), 0))
        self.tools_hint = ttk.Label(self.actions_panel, text=copy_text('tools.scope'), style='SPT.Caption.TLabel',
                                    wraplength=self.px(220))
        self.tools_hint.grid(row=2, column=0, sticky='ew', pady=(self.px(4), self.px(8)))
        self.faktur_button = ttk.Button(self.actions_panel, text=copy_text('tools.faktur'), command=on_faktur,
                                        width=0, style='Action.SPT.TButton')
        self.mpn_button = ttk.Button(self.actions_panel, text=copy_text('tools.mpn'), command=on_mpn,
                                     width=0, style='Action.SPT.TButton')
        self.kkp_button = ttk.Button(self.actions_panel, text=copy_text('tools.kkp'), command=on_kkp,
                                     width=0, style='Action.SPT.TButton')
        self.kkp_ews_button = ttk.Button(self.actions_panel, text=copy_text('tools.kkp_ews'), command=on_kkp_ews,
                                         width=0, style='Action.SPT.TButton')
        self.kkp_ews_upload_button = ttk.Button(self.actions_panel, text=copy_text('tools.kkp_ews_upload'),
                                                command=on_kkp_ews_upload, width=0, style='Action.SPT.TButton')
        self.resume_button = ttk.Button(self.actions_panel, text=copy_text('tools.resume'),
                                        command=on_resume, width=0, style='Action.SPT.TButton')
        self.audit_program_button = ttk.Button(self.actions_panel, text=copy_text('tools.audit_program'),
                                               command=on_audit_program, width=0, style='Action.SPT.TButton')
        self.merge_sedotan_button = ttk.Button(self.actions_panel, text=copy_text('tools.merge_sedotan'),
                                               command=on_merge_sedotan, width=0, style='Action.SPT.TButton')
        self._tool_buttons = (self.faktur_button, self.mpn_button, self.kkp_button,
                              self.kkp_ews_button, self.kkp_ews_upload_button,
                              self.resume_button, self.audit_program_button,
                              self.merge_sedotan_button)
        for row, button in enumerate(self._tool_buttons, start=3):
            button.grid(row=row, column=0, sticky='ew', pady=(0 if row == 3 else self.px(6), 0))
        self.info_panel = ttk.Frame(self.workspace, style='SPT.Shell.TFrame')
        self.info_panel.columnconfigure(0, weight=1)
        self.scope_panel = ttk.Frame(self.info_panel, style='SPT.Card.TFrame', padding=self.px(16))
        self.scope_panel.columnconfigure(0, weight=1)
        self.scope_title = ttk.Label(self.scope_panel, text=copy_text('scope.title'), style='SPT.Heading.TLabel')
        self.scope_title.grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, self.px(12)))
        self._scope_labels = []
        self._scope_holders = []
        for row, (caption, value) in enumerate(((copy_text('scope.npwp.label'), self.scope_npwp), (copy_text('scope.year.label'), self.scope_year),
                                                (copy_text('scope.selected.label'), self.scope_selected)), start=1):
            holder = ttk.Frame(self.scope_panel, style='SPT.Card.TFrame')
            holder.grid(row=row, sticky='ew', pady=(0, self.px(8)))
            holder.columnconfigure(0, weight=1)
            ttk.Label(holder, text=caption, style='SPT.Caption.TLabel').grid(row=0, sticky='w')
            label = ttk.Label(holder, textvariable=value, style='SPT.Label.TLabel', wraplength=self.px(200))
            label.grid(row=1, sticky='ew')
            self._scope_labels.append(label)
            self._scope_holders.append(holder)
        self.scope_panel.grid(row=0, column=0, sticky='ew')
        self._build_status()
        self.action_bar = ttk.Frame(self.info_panel, style='SPT.Shell.TFrame')
        self.action_bar.grid(row=3, column=0, sticky='ew', pady=(self.px(12), 0))
        self.action_bar.columnconfigure(0, weight=1)
        self.stop_button = ttk.Button(self.action_bar, text=copy_text('action.stop'), command=on_stop,
                                      state='disabled', width=0, style='SPT.TButton')
        self.stop_button.grid(row=0, column=1, padx=(0, self.px(8)))
        self.open_button = ttk.Button(self.action_bar, text=copy_text('action.open_result'), command=on_open_result,
                                      state='disabled', width=0, style='SPT.TButton')
        self.open_button.grid(row=0, column=2)
        self._build_my_cases(on_my_cases)
        self.footer = ttk.Frame(self, style='SPT.Shell.TFrame')
        self.footer.grid(row=2, column=0, sticky='ew', pady=(self.px(12), 0))
        self.footer.columnconfigure(0, weight=1)
        self.results_label = ttk.Label(self.footer, text=copy_text('results.location_hint'), style='SPT.Stage.TLabel', wraplength=self.px(500))
        self.results_label.grid(row=0, column=0, sticky='ew')
        self.bugreport_label = ttk.Label(self.footer, text=copy_text('app.bugreport'),
            style='SPT.Contact.TLabel', justify='right', wraplength=self.px(500))
        self.bugreport_label.grid(row=1, column=0, sticky='e', pady=(self.px(4), 0))
        self.canvas.bind('<Configure>', self.request_reflow)
        self.workspace.bind('<Configure>', self._update_scrollregion)
        self.bind('<Configure>', self.request_reflow)
        self.bind('<Destroy>', self._on_destroy, add='+')
        for sequence, handler in (('<MouseWheel>', self._wheel), ('<FocusIn>', self._reveal_focus)):
            self._root_bindings.append((sequence, self.window.bind(sequence, handler, add='+')))
        self.render(self._state, active=False)

    def px(self, value: float) -> int:
        return dip_to_px(value, self.scale)

    def _build_my_cases(self, on_my_cases):
        panel = self.my_cases_panel = ttk.Frame(self.workspace, style='SPT.Card.TFrame', padding=self.px(16))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        header = ttk.Frame(panel, style='SPT.Card.TFrame')
        header.grid(row=0, column=0, columnspan=2, sticky='ew')
        ttk.Label(header, text=copy_text('my_cases.title'), style='SPT.Heading.TLabel').pack(side='left')
        self.my_cases_refresh = ttk.Button(header, text=copy_text('my_cases.refresh'),
                                           command=on_my_cases, style='SPT.Tools.TButton')
        self.my_cases_refresh.pack(side='right')
        self.my_cases_filters = ttk.Label(panel, text=copy_text('my_cases.filters'), style='SPT.Caption.TLabel')
        self.my_cases_filters.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(self.px(4), self.px(8)))
        columns = ('npwp', 'name', 'year', 'number', 'step')
        tree = self.my_cases_tree = ttk.Treeview(panel, columns=columns, show='headings', height=7)
        for column, width in zip(columns, (120, 90, 70, 95, 128)):
            tree.heading(column, text=copy_text(f'my_cases.column.{column}'))
            tree.column(column, width=self.px(width), minwidth=self.px(80), stretch=False)
        tree.grid(row=2, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(panel, orient='vertical', command=tree.yview)
        horizontal = ttk.Scrollbar(panel, orient='horizontal', command=tree.xview)
        vertical.grid(row=2, column=1, sticky='nse')
        horizontal.grid(row=3, column=0, sticky='ew')
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.bind('<Shift-Left>', lambda _: tree.xview_scroll(-1, 'units'))
        tree.bind('<Shift-Right>', lambda _: tree.xview_scroll(1, 'units'))
        self.my_cases_status_label = ttk.Label(panel, style='SPT.Caption.TLabel')
        self.my_cases_status_label.grid(row=4, column=0, columnspan=2, sticky='ew', pady=(self.px(8), 0))
        self.show_my_cases('idle')

    def show_my_cases(self, status, rows=None):
        if rows is not None:
            tree = self.my_cases_tree
            tree.delete(*tree.get_children())
            for row in rows:
                tree.insert('', 'end', values=row)
            tree.xview_moveto(0)
            tree.yview_moveto(0)
        key = f'my_cases.{status}'
        text = copy_text(key, count=len(rows)) if status in ('complete', 'partial') else copy_text(key)
        self.my_cases_status_label.configure(text=text)

    def _build_status(self):
        self.progress_panel = ttk.Frame(self.info_panel, style='SPT.Card.TFrame', padding=self.px(16))
        self.progress_panel.grid(row=1, column=0, sticky='ew', pady=(self.px(12), 0))
        self.progress_panel.columnconfigure(0, weight=1)
        self.progress_title_label = ttk.Label(self.progress_panel, textvariable=self.process_title, style='SPT.Heading.TLabel', wraplength=self.px(500))
        self.progress_title_label.grid(row=0, column=0, sticky='ew')
        ttk.Label(self.progress_panel, textvariable=self.percent, style='SPT.Label.TLabel').grid(row=1, column=0, sticky='e', pady=(self.px(16), 0))
        self.bar = ttk.Progressbar(self.progress_panel, mode='determinate', maximum=100)
        self.bar.grid(row=2, column=0, sticky='ew', pady=(self.px(8), self.px(16)))
        self.progress_help_label = ttk.Label(self.progress_panel, textvariable=self.process_help, style='SPT.TLabel', wraplength=self.px(500))
        self.progress_help_label.grid(row=3, column=0, sticky='ew')
        self.metrics_label = ttk.Label(self.progress_panel, textvariable=self.metric_text, style='SPT.Label.TLabel', wraplength=self.px(500))
        self.metrics_label.grid(row=4, column=0, sticky='ew', pady=self.px(12))
        self.status_label = ttk.Label(self.progress_panel, textvariable=self.status, style='SPT.Caption.TLabel', wraplength=self.px(500))
        self.status_label.grid(row=5, column=0, sticky='ew')
        self.setup_hint = ttk.Label(self.progress_panel,
            text=copy_text('setup.hint'),
            style='SPT.Caption.TLabel', wraplength=self.px(500))
        self.setup_hint.grid(row=6, column=0, sticky='ew', pady=(self.px(16), 0))
        self.result_panel = ttk.Frame(self.info_panel, style='SPT.Card.TFrame', padding=self.px(16))
        self.result_panel.columnconfigure(0, weight=1)
        self.result_title_label = ttk.Label(self.result_panel, textvariable=self.process_title, style='SPT.Heading.TLabel', wraplength=self.px(500))
        self.result_title_label.grid(row=0, sticky='ew')
        self.result_status_label = ttk.Label(self.result_panel, textvariable=self.status, style='SPT.TLabel', wraplength=self.px(500))
        self.result_status_label.grid(row=1, sticky='ew', pady=(self.px(8), 0))
