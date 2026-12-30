"""Tk interface for one authorized working-paper batch."""
from copy import deepcopy
from datetime import date
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk

from . import diagnostics
from .kkp_plan import (
    MULTI_OBJECT_TAXES, TAXES, KkpRefused, inventory_display_rows, parse_input, preview_digest,
    select_tax_objects, valid_tax_objects,
)
from .ui_copy import copy_text, format_text
from .ui_theme import configure_dialog, dip_to_px


def _object_picker(parent):
    holder = ttk.Frame(parent)
    holder.columnconfigure(0, weight=1)
    objects = tk.Listbox(holder, selectmode='multiple', exportselection=False, height=4, font='SPTToolsBody')
    objects.grid(row=0, column=0, sticky='ew')
    scrollbar = ttk.Scrollbar(holder, orient='vertical', command=objects.yview)
    scrollbar.grid(row=0, column=1, sticky='ns')
    objects.configure(yscrollcommand=scrollbar.set)
    return holder, objects


def _selected_items(listbox):
    return [listbox.get(index) for index in listbox.curselection()]


class _CatalogChoice(ttk.Frame):
    """Worksheet and object selections for one checked SPT."""

    def __init__(self, parent, *, kind, scale):
        super().__init__(parent, padding=dip_to_px(8, scale), style='SPT.Card.TFrame')
        self.columnconfigure(0, weight=1)
        self._kind = kind
        self._multiple = kind in MULTI_OBJECT_TAXES
        self._worksheets = {}
        ttk.Label(self, text=copy_text('kkp.column.worksheet'), style='SPT.TLabel').grid(row=0, sticky='w')
        self.worksheet = ttk.Combobox(self, state='readonly', width=34)
        self.worksheet.grid(row=1, sticky='ew', pady=(0, dip_to_px(4, scale)))
        self.worksheet.bind('<<ComboboxSelected>>', lambda _event: self._load_objects())
        ttk.Label(self, text=copy_text('kkp.column.object'), style='SPT.TLabel').grid(row=2, sticky='w')
        if self._multiple:
            choices, self.objects = _object_picker(self)
            choices.grid(row=3, sticky='ew')
            ttk.Label(self, text=copy_text('kkp.catalog.multi.help'), style='SPT.Caption.TLabel',
                      wraplength=dip_to_px(490, scale)).grid(row=4, sticky='w')
        else:
            self.objects = ttk.Combobox(self, state='readonly', width=34)
            self.objects.grid(row=3, sticky='ew')
        self._hint = ttk.Label(self, text=copy_text('kkp.catalog.missing'), style='SPT.Caption.TLabel',
                               wraplength=dip_to_px(490, scale))
        self._hint.grid(row=5, sticky='w')

    def _selected_objects(self):
        if self._multiple:
            return _selected_items(self.objects)
        return [self.objects.get()] if self.objects.get() else []

    def _load_objects(self, previous=()):
        values = self._worksheets.get(self.worksheet.get(), [])
        selected = [value for value in previous if value in values]
        if not selected and len(values) == 1:
            selected = values
        if self._multiple:
            self.objects.delete(0, 'end')
            self.objects.insert('end', *values)
            for index, value in enumerate(values):
                if value in selected:
                    self.objects.selection_set(index)
        else:
            self.objects.configure(values=values)
            self.objects.set(next(iter(selected), ''))

    def set_worksheets(self, worksheets):
        previous = self.worksheet.get()
        self._worksheets = worksheets
        self.worksheet.configure(values=tuple(worksheets))
        if previous not in worksheets:
            self.worksheet.set(next(iter(worksheets)) if len(worksheets) == 1 else '')
        self._load_objects(self._selected_objects() if self.worksheet.get() == previous else ())
        if worksheets:
            self._hint.grid_remove()
        else:
            self._hint.grid()

    def restore_selection(self, choice):
        if choice['worksheet'] in self._worksheets:
            self.worksheet.set(choice['worksheet'])
            self._load_objects(choice['tax_objects'])

    def selection(self):
        if not self._worksheets:
            return None
        worksheet = self.worksheet.get()
        objects = self._selected_objects()
        if worksheet not in self._worksheets:
            raise KkpRefused('worksheet')
        if not objects:
            raise KkpRefused('objects')
        if not set(objects).issubset(self._worksheets[worksheet]):
            raise KkpRefused('choices')
        if not valid_tax_objects(self._kind, objects):
            raise KkpRefused('object_combination')
        return {'worksheet': worksheet, 'tax_objects': objects}


class _KkpBuildMixin:
    def _build_results(self, results, *, px, catalog_refresh):
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1)
        table = ttk.Frame(results, style='SPT.Card.TFrame')
        table.grid(row=0, sticky='nsew')
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        columns = ('tax', 'period', 'worksheet', 'object', 'status')
        self.preview = ttk.Treeview(table, height=5, columns=columns, show='headings', selectmode='browse',
                                    displaycolumns=('status', *columns[:-1]), style='SPT.Dialog.Treeview')
        specs = (
            ('tax', copy_text('kkp.column.tax'), 210), ('period', copy_text('kkp.column.period'), 190),
            ('worksheet', copy_text('kkp.column.worksheet'), 335), ('object', copy_text('kkp.column.object'), 300),
            ('status', copy_text('kkp.column.status'), 108),
        )
        for key, heading, width in specs:
            self.preview.heading(key, text=heading)
            self.preview.column(key, width=px(width), minwidth=px(90), stretch=False)
        self.preview.grid(row=0, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(table, orient='vertical', command=self.preview.yview)
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(table, orient='horizontal', command=self.preview.xview)
        horizontal.grid(row=1, column=0, sticky='ew')
        self.preview.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.row_detail = None
        if not catalog_refresh:
            detail = ttk.Frame(results, style='SPT.Card.TFrame')
            detail.grid(row=1, sticky='ew', pady=(px(4), 0))
            detail.columnconfigure(0, weight=1)
            self.row_detail = tk.Text(detail, width=1, height=2, wrap='word', font='SPTCaption',
                                      background='SystemWindow', foreground='SystemWindowText',
                                      borderwidth=0, state='disabled')
            self.row_detail.grid(row=0, column=0, sticky='ew')
            scroll = ttk.Scrollbar(detail, orient='vertical', command=self.row_detail.yview)
            scroll.grid(row=0, column=1, sticky='ns')
            self.row_detail.configure(yscrollcommand=scroll.set)
        self.preview.bind('<<TreeviewSelect>>', self._show_row)
        self.preview.bind('<Button-1>', self._toggle_delete_row)
        self.preview.bind('<Double-Button-1>', self._toggle_delete_row)

    def _set_row_detail(self, text):
        if self.row_detail is None:
            return
        self.row_detail.configure(state='normal')
        self.row_detail.delete('1.0', 'end')
        self.row_detail.insert('1.0', text)
        self.row_detail.yview_moveto(0)
        self.row_detail.configure(state='disabled')

    def _build_actions(self, footer, *, close, px, catalog_refresh):
        actions = ttk.Frame(footer, style='SPT.Card.TFrame')
        actions.grid(row=2, sticky='ew')
        self._actions = actions
        self._action_gap = px(4)
        self._primary_actions = ttk.Frame(actions, style='SPT.Card.TFrame')
        self._secondary_actions = ttk.Frame(actions, style='SPT.Card.TFrame')
        self.load = ttk.Button(self._primary_actions, text=copy_text('kkp.catalog.load' if catalog_refresh else 'kkp.load'),
                               style='SPT.Primary.TButton',
                               command=self._start)
        self.load.pack(side='left')
        self.retry = ttk.Button(self._primary_actions, text=copy_text('kkp.retry'),
                                style='SPT.Tools.TButton', command=self._retry)
        self._retry_gap = px(8)
        self.delete_button = ttk.Button(self._primary_actions, text=copy_text('kkp.delete.load'), style='SPT.TButton',
                                        command=self._start_delete)
        self.catalog_button = ttk.Button(self._secondary_actions, text=copy_text('kkp.catalog.refresh'),
                                         style='SPT.Tools.TButton', command=self._start_catalog)
        self.list_button = ttk.Button(self._secondary_actions, text=copy_text('kkp.inventory.load'),
                                      style='SPT.Tools.TButton', command=self._start_inventory)
        if not catalog_refresh:
            self.load.configure(style='SPT.Tools.Primary.TButton')
            self.delete_button.configure(style='SPT.Tools.TButton')
            self.delete_button.pack(side='left', padx=(px(4), 0))
            self.catalog_button.pack(side='left')
            self.list_button.pack(side='left', padx=(px(4), 0))
        self.close_button = ttk.Button(actions, text=copy_text('tools.close'),
                                       style='SPT.Tools.TButton', command=close)
        self._primary_actions.grid(row=0, column=0, sticky='w')
        actions.columnconfigure(1, weight=1)
        self.close_button.grid(row=0, column=2, sticky='e')
        actions.bind('<Configure>', self._layout_actions)
        self._primary_actions.bind('<Configure>', self._layout_actions)
        self._secondary_actions.bind('<Configure>', self._layout_actions)
        self.close_button.bind('<Configure>', self._layout_actions)
        self._layout_actions()

    def _layout_actions(self, *_args):
        if self.catalog_refresh:
            return
        gap = self._action_gap
        available = self._actions.winfo_width()
        required = (self._primary_actions.winfo_reqwidth() + self._secondary_actions.winfo_reqwidth()
                    + self.close_button.winfo_reqwidth() + 2 * gap)
        compact = available < required
        if getattr(self, '_compact_actions', None) == compact:
            return
        self._compact_actions = compact
        if compact:
            self._secondary_actions.grid(row=1, column=0, columnspan=3, sticky='w', pady=(gap, 0), padx=0)
            self.close_button.grid(row=0, column=2, sticky='e')
        else:
            self._secondary_actions.grid(row=0, column=1, columnspan=1, sticky='w', pady=0, padx=(gap, 0))
            self.close_button.grid(row=0, column=2, sticky='e')


class _KkpFormMixin:
    def _tax_changed(self, kind):
        if kind in ('rupiah', 'dolar') and self.taxes[kind].get():
            other = 'dolar' if kind == 'rupiah' else 'rupiah'
            if self.taxes[other].get():
                self.taxes[other].set(False)
        self._show_tax_choices()

    def _show_tax_choices(self, *_args):
        checked = []
        for kind, choice in self.choice_fields.items():
            if self.taxes[kind].get():
                self._choice_tabs.add(choice)
                checked.append(choice)
            else:
                self._choice_tabs.hide(choice)
        if not self._active and checked:
            self._choice_tabs.grid()
            if not self._choice_tabs.select():
                self._choice_tabs.select(checked[0])
            self._highlight_tax()
        else:
            self._choice_tabs.grid_remove()
            self._selected_tax.grid_remove()

    def _highlight_tax(self, *_args):
        selected = self._choice_tabs.select()
        for kind, choice in self.choice_fields.items():
            if not self._active and str(choice) == selected and self.taxes[kind].get():
                self._selected_tax.configure(text=self._tax_labels[kind])
                self._selected_tax.grid()
                return
        self._selected_tax.grid_remove()

    def _update_placeholder(self, *_args):
        if self.url.get() or self._active:
            self._url_placeholder.place_forget()
        else:
            self._url_placeholder.place(relx=0, x=self._placeholder_gap, rely=.5, anchor='w',
                                        relwidth=1, width=-2 * self._placeholder_gap)

    def _release_tax_traces(self, event):
        if event.widget is self:
            for variable, token in self._tax_traces:
                variable.trace_remove('write', token)
            self._tax_traces.clear()

    def _clear_url_error(self, *_args):
        if (not self._active and self._batch_config and self._batch_config.get('list_existing')
                and self.url.get() != self._batch_config['url']):
            self.preview.delete(*self.preview.get_children())
            self._set_row_detail('')
            self._inventory_received = False
            self.status.set('')
        if self.url.get().strip():
            self.url_error.grid_remove()
            self.settings[0].state(['!invalid'])

    def _require_url(self):
        if not self.url.get().strip():
            self.status.set('')
            self.url_error.grid()
            self.settings[0].state(['invalid'])
            self.case_picker_button.focus_set()
            return False
        self._clear_url_error()
        return True

    def apply_case_selection(self, option):
        url = option['url']
        if self.url.get() == url:
            return
        self._batch_config = self._retry_config = None
        self._plan_digest = None
        self._delete_selected = ()
        self._inventory_received = False
        self.retry.pack_forget()
        self.preview.delete(*self.preview.get_children())
        self._set_row_detail('')
        self.status.set('')
        self.url.set(url)


class _KkpActionsMixin:
    def _start(self):
        if self._active or (not self.catalog_refresh and not self._require_url()):
            return
        try:
            config = self._catalog_config() if self.catalog_refresh else self._generator_config()
            if config is None:
                return
            parse_input(config)
            self._begin(config)
        except KkpRefused as error:
            messages = {'route': copy_text('kkp.error.route'), 'period': copy_text('kkp.error.period'),
                        'taxes': copy_text('kkp.error.taxes')}
            self.status.set(messages.get(error.reason, copy_text('kkp.error.start')))
        except (ValueError, RuntimeError) as error:
            diagnostics.record('gui.callback_failed', error=error, level='ERROR')
            self.status.set(copy_text('kkp.catalog.start_error' if self.catalog_refresh else 'kkp.error.start'))

    def _catalog_config(self):
        year = date.today().year
        return {'url': self.url.get(), 'start': f'{year}-01', 'end': f'{year}-12',
                'taxes': list(TAXES), 'catalog_refresh': True}

    def _generator_config(self):
        taxes = [kind for kind, variable in self.taxes.items() if variable.get()]
        if not taxes:
            message = copy_text('kkp.error.taxes')
            self.status.set(message)
            messagebox.showwarning(copy_text('tools.kkp'), message, parent=self)
            return None
        start, end = (f'{year.get()}-{month.get()}' for month, year in self.dates)
        config = {'url': self.url.get(), 'start': start, 'end': end, 'taxes': taxes}
        parse_input(config)
        choices = self._resolve_tax_choices(taxes)
        if choices is None:
            return None
        if choices:
            config['choices'] = choices
        return config

    def _resolve_tax_choices(self, taxes):
        choices = {}
        for kind in taxes:
            fields = self.choice_fields[kind]
            try:
                selected = fields.selection()
            except KkpRefused as error:
                self._choice_tabs.select(fields)
                widget = fields.worksheet if error.reason == 'worksheet' else fields.objects
                widget.focus_set()
                if error.reason == 'worksheet':
                    message = format_text('kkp.catalog.choose_worksheet', tax=self._tax_labels[kind])
                elif error.reason == 'objects':
                    message = format_text('kkp.catalog.choose_objects', tax=self._tax_labels[kind])
                elif error.reason == 'object_combination':
                    message = copy_text('kkp.catalog.multi.invalid')
                else:
                    message = format_text('kkp.catalog.choices', tax=self._tax_labels[kind])
                self.status.set(message)
                return None
            if selected is not None:
                choices[kind] = selected
        return choices

    def _begin(self, config):
        self.start_batch(config)
        self._batch_config = deepcopy(config)
        self._plan_digest = None
        self._delete_selected = ()
        self._inventory_received = False
        if 'retry' not in config:
            self._retry_config = None
            self.preview.delete(*self.preview.get_children())
            self._set_row_detail('')
        self.retry.pack_forget()
        self.verified = 0
        self.confirmed = False
        self.existing.clear()
        self._working(True)
        self.status.set(copy_text('kkp.catalog.loading' if config.get('catalog_refresh')
                                  else 'kkp.inventory.loading' if config.get('list_existing') else 'kkp.loading'))

    def _start_catalog(self):
        if self._active or self.catalog_refresh or not self._require_url():
            return
        self._start_read(self._catalog_config())

    def _start_inventory(self):
        if self._active or self.catalog_refresh or not self._require_url():
            return
        self._start_read({'url': self.url.get(), 'list_existing': True})

    def _start_read(self, config):
        try:
            parse_input(config)
            self._begin(config)
        except KkpRefused:
            self.status.set(copy_text('kkp.error.route'))
        except (ValueError, RuntimeError):
            self.status.set(copy_text('kkp.error.start'))

    def _start_delete(self):
        if self._active or self.catalog_refresh or not self._require_url():
            return
        config = {'url': self.url.get(), 'delete_existing': True}
        try:
            parse_input(config)
            self._begin(config)
        except KkpRefused:
            self.status.set(copy_text('kkp.error.route'))
        except (ValueError, RuntimeError):
            self.status.set(copy_text('kkp.error.start'))

    def _retry(self):
        if self._active or self._retry_config is None:
            return
        config = self._retry_config
        try:
            parse_input(config)
            self._begin(config)
        except (ValueError, RuntimeError):
            self.status.set(copy_text('kkp.error.start'))
            return
        self.url.set(config['url'])
        for (month, year), key in zip(self.dates, ('start', 'end'), strict=True):
            selected_year, selected_month = config[key].split('-')
            year.set(selected_year)
            month.set(selected_month)
        for kind, variable in self.taxes.items():
            variable.set(kind in config['taxes'])
        for kind, choice in config['choices'].items():
            self.choice_fields[kind].restore_selection(choice)

    def _working(self, active):
        self._active = active
        if not self.catalog_refresh:
            self._show_tax_choices()
        self._update_placeholder()
        for widget in (*self.settings, self.load, self.delete_button, self.catalog_button, self.list_button):
            widget.state(['disabled' if active else '!disabled'])
        self.close_button.configure(text=copy_text('action.stop' if active else 'tools.close'))
        self.close_button.state(['!disabled'])


class _KkpRequestMixin:
    def _hide_request(self):
        self.pending = None
        self.digest = None
        self.prompt.set('')
        self.option.grid_remove()
        self.live_picker.grid_remove()
        self._live_request = None
        self.advance.grid_remove()
        self.select_all_kkp.grid_remove()
        self.all_kkp_selected.set(False)

    def _toggle_delete_row(self, event):
        if self.pending is None or self.pending[1] != 'delete':
            return None
        if self.preview.identify_region(event.x, event.y) not in ('tree', 'cell'):
            return None
        row = self.preview.identify_row(event.y)
        if not row:
            return None
        self.preview.focus_set()
        self.preview.focus(row)
        self.preview.selection_toggle(row)
        self._show_row(None)
        return 'break'

    def _select_all_delete(self):
        if self.pending is not None and self.pending[1] == 'delete':
            if self.all_kkp_selected.get():
                self.preview.selection_set(*self.preview.get_children())
            else:
                self.preview.selection_remove(*self.preview.selection())
            self._show_row(None)

    def _choice_changed(self, _event):
        if self.pending is not None and self.pending[1] != 'confirm':
            selected = self.live_objects.curselection() if self._live_request else self.selection.get()
            self.advance.state(['!disabled' if selected else 'disabled'])

    def _show_row(self, _event):
        selected = self.preview.selection()
        self._set_row_detail('\n'.join(self.preview.item(selected[0], 'values')) if selected else '')
        if self.pending is not None and self.pending[1] == 'delete':
            rows = self.preview.get_children()
            self.all_kkp_selected.set(bool(rows) and set(selected) == set(rows))
            self.advance.state(['!disabled' if selected else 'disabled'])

    def _reply(self):
        if self.pending is None:
            return
        request_id, step = self.pending
        if step == 'confirm':
            payload = {'confirm': True, 'digest': self.digest}
        elif step == 'delete':
            selected = self.preview.selection()
            if not selected:
                return
            selected = tuple(sorted(selected, key=int))
            details = copy_text('kkp.delete.selected_count') + ' ' + str(len(selected))
            # List every selected draft with its safe display fields so the
            # operator reviews the exact batch, not only its size.
            listed = [' - ' + ' | '.join(str(value) for value in self.preview.item(row, 'values'))
                      for row in selected]
            if listed:
                details += '\n\n' + '\n'.join(listed)
            confirmed = messagebox.askyesno(copy_text('kkp.delete.action'),
                                            copy_text('kkp.delete.warning') + '\n\n' + details,
                                            parent=self, default=messagebox.NO)
            if self.pending != (request_id, step):
                return
            payload = {'delete_indices': [int(row) - 1 for row in selected],
                       'digest': self.digest, 'confirm': confirmed}
        elif step == 'tax_objects':
            payload = {'options': _selected_items(self.live_objects)}
            try:
                select_tax_objects(self._live_request, payload)
            except KkpRefused:
                self.status.set(copy_text('kkp.catalog.multi.invalid'))
                return
        else:
            payload = {'option': self.selection.get()}
            if not payload['option']:
                return
        self._hide_request()
        try:
            accepted = self.respond(request_id, payload)
        except (KeyError, OSError, RuntimeError, ValueError):
            accepted = False
        if accepted and step == 'confirm':
            self.confirmed = True
        elif accepted and step == 'delete' and payload['confirm']:
            self._delete_selected = selected
            for row in selected:
                self.preview.set(row, 'status', copy_text('kkp.delete.pending'))
        if accepted and step == 'delete' and not payload['confirm']:
            self.status.set(copy_text('worker.kkp.delete_declined'))
        else:
            self.status.set(copy_text('kkp.processing' if accepted else 'kkp.error.response'))


class _KkpPresentMixin:
    def present(self, request_id, payload):
        if self.catalog_refresh:
            raise ValueError('Catalog refresh cannot request an action')
        step = payload['step']
        listing = self._batch_config and self._batch_config.get('list_existing') is True
        if listing:
            rows = inventory_display_rows(payload)
            if not self._active:
                raise ValueError('Inventory result has no active job')
            self._hide_request()
            self.preview.configure(selectmode='browse')
            self.preview.delete(*self.preview.get_children())
            self._set_row_detail('')
            for index, row in enumerate(rows, 1):
                self.preview.insert('', 'end', iid=str(index), values=(
                    row['tax'], row['period'], row['worksheet'], row['tax_object'], copy_text('kkp.row.existing')))
            if not self.respond(request_id, {'received': True, 'digest': preview_digest(payload)}):
                self.preview.delete(*self.preview.get_children())
                raise ValueError('Inventory receipt refused')
            self._inventory_received = True
            return
        if step == 'inventory' or (self._batch_config and self._batch_config.get('catalog_refresh')):
            raise ValueError('Unexpected KKP read-only result')
        self.pending = (request_id, step)
        self.preview.configure(selectmode='extended' if step == 'delete' else 'browse')
        if step == 'delete':
            self.preview.delete(*self.preview.get_children())
            self._set_row_detail('')
            self.all_kkp_selected.set(False)
            self.digest = preview_digest(payload)
            for index, row in enumerate(payload['rows'], 1):
                self.preview.insert('', 'end', iid=str(index), values=(
                    row['tax'], row['period'], row['worksheet'], row['tax_object'],
                    copy_text('kkp.delete.owner_suffix') + ' ' + row['owner_suffix']))
            self.prompt.set(copy_text('kkp.delete.review') + ' • ' + copy_text('kkp.identity')
                            + ' ' + payload['tin_suffix'])
            self.advance.configure(text=copy_text('kkp.delete.action'))
            self.advance.state(['disabled'])
            self.advance.grid()
            self.select_all_kkp.grid()
            self.preview.focus_set()
        elif step == 'confirm':
            refreshed = self.confirmed or (self._batch_config and 'retry' in self._batch_config)
            review = copy_text('kkp.review.refreshed' if refreshed else 'kkp.review')
            self.confirmed = False
            self._plan_digest = payload.get('plan_digest')
            self.existing.clear()
            self.preview.delete(*self.preview.get_children())
            self._set_row_detail('')
            self.digest = preview_digest(payload)
            for index, row in enumerate(payload['rows'], 1):
                exists = row['exists']
                self.preview.insert('', 'end', iid=str(index), values=(
                    row['tax'], row['period'], row['worksheet'], row['tax_object'],
                    copy_text('kkp.row.existing' if exists else 'kkp.row.planned')))
                if exists:
                    self.existing.add(index)
            self.prompt.set(review + ' • ' + copy_text('kkp.identity')
                            + ' ' + payload['tin_suffix'] + ' • ' + copy_text('kkp.process')
                            + ' ' + payload['process'] + ' • ' + copy_text('kkp.owner'))
            self.advance.configure(text=copy_text('kkp.confirm'))
            self.advance.state(['!disabled'])
            self.advance.grid()
            self.preview.selection_set('1')
            self.preview.focus('1')
            self.preview.focus_set()
        else:
            labels = {'worksheet': copy_text('kkp.column.worksheet'),
                      'tax_object': copy_text('kkp.column.object'), 'tax_objects': copy_text('kkp.column.object')}
            self.prompt.set(labels[step] + ' • ' + payload['tax'])
            if step == 'tax_objects':
                self._live_request = payload
                self.live_objects.delete(0, 'end')
                self.live_objects.insert('end', *payload['options'])
                self.live_picker.grid()
                self.live_objects.focus_set()
            else:
                self.selection.set('')
                self.option.configure(values=payload['options'])
                self.option.grid()
                self.option.focus_set()
            self.advance.configure(text=copy_text('kkp.choose'))
            self.advance.state(['disabled'])
            self.advance.grid()


class _KkpJobUpdateMixin:
    def update_job(self, event):
        self.status.set(event.get('message', ''))
        count = event.get('processed')
        deleting = self._batch_config and self._batch_config.get('delete_existing') is True
        listing = self._batch_config and self._batch_config.get('list_existing') is True
        refreshing = self._batch_config and self._batch_config.get('catalog_refresh') is True
        if not (deleting or listing or refreshing) and type(count) is int and self.verified < count <= len(self.preview.get_children()):
            for index in range(self.verified + 1, count + 1):
                if index not in self.existing:
                    self.preview.set(str(index), 'status', copy_text('kkp.row.created'))
            self.verified = count
            self.preview.see(str(count))
        if deleting and type(count) is int and self.verified < count <= len(self._delete_selected):
            for row in self._delete_selected[self.verified:count]:
                self.preview.set(row, 'status', copy_text('kkp.delete.done'))
            self.verified = count
            self.preview.see(self._delete_selected[count - 1])
        if event['type'] == 'terminal':
            # Only complete, reconciled batches get success reminders. The
            # generation reminder additionally requires new rows for EWS.
            # Retire active state before the modal to avoid duplicate popups.
            total = event.get('total')
            if deleting and self.verified < len(self._delete_selected):
                row = self._delete_selected[self.verified]
                if event.get('message_code') == 'kkp.delete_unacknowledged':
                    self.preview.set(row, 'status', copy_text('kkp.delete.absent'))
                elif event.get('status') in ('PARTIAL', 'CANCELLED', 'ERROR'):
                    self.preview.set(row, 'status', copy_text('kkp.row.uncertain'))
                if event.get('status') in ('PARTIAL', 'CANCELLED', 'ERROR', 'BLOCKED'):
                    self.status.set(self.status.get() + ' ' + copy_text('kkp.delete.incomplete_hint'))
            if listing:
                if (event.get('status') != 'COMPLETE' or not self._inventory_received
                        or type(count) is not int or type(total) is not int
                        or count != total or count != len(self.preview.get_children())):
                    self.preview.delete(*self.preview.get_children())
                    self._set_row_detail('')
                    self._inventory_received = False
                    if event.get('status') == 'COMPLETE':
                        self.status.set(copy_text('worker.kkp.list_blocked'))
                else:
                    self.status.set(self.status.get() + ' ' + copy_text('kkp.inventory.count') + ' ' + str(count))
            if self._active and not self.catalog_refresh and not (deleting or listing or refreshing):
                self._update_retry(event)
            remind_delete = (self._active and deleting and event.get('status') == 'COMPLETE'
                             and type(count) is int and type(total) is int
                             and count == total == self.verified == len(self._delete_selected)
                             and total > 0)
            remind = (self._active and not self.catalog_refresh and not (deleting or listing or refreshing)
                      and self.confirmed
                      and event.get('status') == 'COMPLETE'
                      and type(count) is int and type(total) is int
                      and count == total == self.verified == len(self.preview.get_children())
                      and total > len(self.existing))
            self._hide_request()
            self._working(False)
            if (self.confirmed and event.get('status') in ('PARTIAL', 'CANCELLED', 'ERROR')
                    and self.preview.exists(str(self.verified + 1))):
                self.preview.set(str(self.verified + 1), 'status', copy_text('kkp.row.uncertain'))
                self.preview.see(str(self.verified + 1))
            if remind_delete:
                messagebox.showinfo(copy_text('tools.kkp'), copy_text('kkp.delete.complete.reminder'), parent=self)
            elif remind:
                messagebox.showinfo(copy_text('tools.kkp'), copy_text('kkp.complete.reminder'), parent=self)
        elif event['type'] == 'stopping':
            self._hide_request()
            self.close_button.state(['disabled'])

    def _update_retry(self, event):
        status = event.get('status')
        if status == 'COMPLETE':
            self._retry_config = None
        row = event.get('kkp_create_row')
        if (status in ('PARTIAL', 'CANCELLED', 'ERROR') and self.confirmed and self._plan_digest
                and self._batch_config and type(row) is int and 1 <= row <= len(self.preview.get_children())):
            config = deepcopy(self._batch_config)
            kinds = {TAXES[kind]: kind for kind in config['taxes']}
            # Use reviewed rows to retain selections made from the live catalog.
            choices = {}
            for row_id in self.preview.get_children():
                tax, _, worksheet, tax_object, _ = self.preview.item(row_id, 'values')
                kind = kinds.get(tax)
                if kind is None:
                    return
                choice = choices.setdefault(kind, {'worksheet': worksheet, 'tax_objects': []})
                if worksheet != choice['worksheet']:
                    return
                if tax_object not in choice['tax_objects']:
                    choice['tax_objects'].append(tax_object)
            required = row - int(event.get('kkp_create_rejected') is True)
            config.update(choices=choices, retry={'plan_digest': self._plan_digest,
                                                'required_existing': max(required, self.verified)})
            try:
                parse_input(config)
            except KkpRefused:
                return
            self._retry_config = config
        if self._retry_config is not None:
            self.retry.pack(side='left', after=self.load, padx=(self._retry_gap, 0))


class KkpWindow(_KkpBuildMixin, _KkpFormMixin, _KkpActionsMixin, _KkpRequestMixin, _KkpPresentMixin, _KkpJobUpdateMixin, tk.Toplevel):
    def __init__(self, root, year, start, respond, close, *, catalog=None, catalog_refresh=False,
                 parent=None, select_case=None):
        super().__init__(parent or root)
        self.start_batch, self.respond = start, respond
        self.catalog_refresh = catalog_refresh
        # The generator needs a normal native maximize/restore button.
        # Keep the small catalog-refresh dialog transient.
        if catalog_refresh:
            self.transient(parent or root)
        self.title(copy_text('settings.kkp.catalog.refresh' if catalog_refresh else 'tools.kkp'))
        scale = configure_dialog(self, root, size_dip=(700, 190) if catalog_refresh else (1000, 650))
        def px(value):
            return dip_to_px(value, scale)
        self.protocol('WM_DELETE_WINDOW', close)
        self.bind('<Escape>', lambda _event: close())

        shell = ttk.Frame(self, padding=px(20), style='SPT.Card.TFrame')
        shell.pack(fill='both', expand=True)
        footer = ttk.Frame(shell, style='SPT.Card.TFrame')
        footer.pack(side='bottom', fill='x')
        footer.columnconfigure(0, weight=1)
        body = ttk.Frame(shell, style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        case_field = ttk.Frame(body, style='SPT.Card.TFrame')
        case_field.grid(row=0, column=0, sticky='ew')
        case_field.columnconfigure(0, weight=1)
        self.url = tk.StringVar(self)
        ttk.Label(case_field, text=copy_text('kkp.url'), style='SPT.TLabel').grid(
            row=0, column=0, sticky='w', pady=(0, px(4)))
        url_entry = ttk.Entry(case_field, textvariable=self.url, style='SPT.TEntry', state='readonly')
        url_entry.grid(row=1, column=0, sticky='ew')
        self.case_picker_button = ttk.Button(
            case_field, text=copy_text('wp_picker.title'), style='SPT.TButton', command=select_case)
        if select_case is not None:
            self.case_picker_button.grid(row=1, column=1, sticky='e', padx=(px(8), 0))

        self._url_placeholder = tk.Label(url_entry, text=copy_text('kkp.url.placeholder'),
                                         background='SystemWindow', foreground='#64748b',
                                         font='SPTToolsBody', anchor='w', padx=0, pady=0)
        self._placeholder_gap = px(8)
        self.settings = [url_entry, self.case_picker_button]
        self.dates = []
        self.taxes = {}
        self.choice_fields = {}
        self._active = False
        self._batch_config = None
        self._retry_config = None
        self._plan_digest = None
        self._delete_selected: tuple[str, ...] = ()
        self._inventory_received = False
        self._tax_traces = [(self.url, self.url.trace_add('write', self._update_placeholder))]
        self._update_placeholder()
        self.bind('<Destroy>', self._release_tax_traces, add='+')
        panes = ttk.Panedwindow(body, orient='horizontal')
        results = ttk.Frame(panes, style='SPT.Card.TFrame')
        if not catalog_refresh:
            self._build_selection(body, panes, results, px=px, scale=scale, year=year,
                                  catalog=catalog or {})

        review = ttk.Frame(footer, style='SPT.Card.TFrame')
        if not catalog_refresh:
            review.grid(row=0, sticky='ew')
        review.columnconfigure(0, weight=1)
        self.prompt = tk.StringVar(self)
        self.selection = tk.StringVar(self)
        ttk.Label(review, textvariable=self.prompt, style='SPT.TLabel',
                  wraplength=px(880)).grid(row=0, column=0, columnspan=2, sticky='w')
        self.option = ttk.Combobox(review, state='readonly', textvariable=self.selection)
        self.option.grid(row=1, column=0, sticky='ew', pady=(px(4), px(8)))
        self.option.bind('<<ComboboxSelected>>', self._choice_changed)
        self.live_picker, self.live_objects = _object_picker(review)
        self.live_picker.grid(row=1, column=0, sticky='ew', pady=(px(4), px(8)))
        self.live_objects.bind('<<ListboxSelect>>', self._choice_changed)
        self.advance = ttk.Button(review, command=self._reply, style='SPT.Primary.TButton')
        self.advance.grid(row=1, column=1, padx=(px(8), 0), pady=(px(4), px(8)))
        self.all_kkp_selected = tk.BooleanVar(self, value=False)
        self.select_all_kkp = ttk.Checkbutton(review, text=copy_text('kkp.delete.select_all'),
                                              variable=self.all_kkp_selected, command=self._select_all_delete)
        self.select_all_kkp.grid(row=2, column=0, sticky='w', pady=(0, px(4)))
        self._hide_request()

        self.status = tk.StringVar(self)
        status_label = ttk.Label(footer, textvariable=self.status, style='SPT.TLabel')
        status_label.grid(row=1, sticky='ew', pady=(px(4), px(8)))
        status_label.bind('<Configure>', lambda event: status_label.configure(wraplength=event.width))
        self._build_results(results, px=px, catalog_refresh=catalog_refresh)

        self._build_actions(footer, close=close, px=px, catalog_refresh=catalog_refresh)
        self.verified = 0
        self.confirmed = False
        self.existing = set()
        # Keep initial focus off the read-only link.
        self.focus_set()

    def _build_selection(self, body, panes, results, *, px, scale, year, catalog):
        self.url_error = ttk.Label(body, text=copy_text('kkp.error.url_empty'),
                                   style='SPT.Error.TLabel', foreground='#b91c1c')
        self.url_error.grid(row=2, sticky='w', pady=(px(4), 0))
        self.url_error.grid_remove()
        self._tax_traces.append((self.url, self.url.trace_add('write', self._clear_url_error)))
        dates = ttk.Frame(body, style='SPT.Card.TFrame')
        dates.grid(row=3, sticky='w', pady=px(10))
        for index, (label, default_month) in enumerate(
                (('kkp.start', '01'), ('kkp.end', '12'))):
            month = tk.StringVar(self, default_month)
            year_value = tk.StringVar(self, year)
            self.dates.append((month, year_value))
            column = index * 3
            ttk.Label(dates, text=copy_text(label), style='SPT.TLabel').grid(
                row=0, column=column, padx=(0, px(4)))
            month_box = ttk.Combobox(dates, width=4, state='readonly', textvariable=month,
                                     values=tuple(f'{number:02}' for number in range(1, 13)))
            month_box.grid(row=0, column=column + 1, padx=(0, px(4)))
            year_box = ttk.Entry(dates, width=6, textvariable=year_value, style='SPT.TEntry')
            year_box.grid(row=0, column=column + 2, padx=(0, px(16)))
            self.settings.extend((month_box, year_box))

        body.rowconfigure(4, weight=1)
        panes.grid(row=4, sticky='nsew')
        selection_pane = ttk.Frame(panes, style='SPT.Card.TFrame', padding=(0, 0, px(8), 0))
        selection_pane.columnconfigure(0, weight=1)
        panes.add(selection_pane, weight=1)
        panes.add(results, weight=2)
        panes.bind('<Map>', lambda _event: panes.sashpos(0, min(px(385), panes.winfo_width() * 44 // 100)))
        checks = ttk.Frame(selection_pane, style='SPT.Card.TFrame')
        checks.grid(row=0, sticky='w', pady=(0, px(5)))
        self._tax_labels = {'rupiah': copy_text('kkp.tax.rupiah'), 'dolar': copy_text('kkp.tax.dolar'),
                            'pph21': copy_text('kkp.tax.pph21'), 'unifikasi': copy_text('kkp.tax.unifikasi'),
                            'ppn': copy_text('kkp.tax.ppn')}
        short_labels = {'rupiah': copy_text('kkp.tab.rupiah'), 'dolar': copy_text('kkp.tab.dolar')}
        style = ttk.Style(self)
        style.configure('SPT.Kkp.TNotebook.Tab', font='SPTToolsBody')
        style.map('SPT.Kkp.TNotebook.Tab',
                  foreground=[('selected', '#1d4ed8')], background=[('selected', '#dbeafe')],
                  font=[('selected', 'SPTToolsLabel')])
        self._choice_tabs = ttk.Notebook(selection_pane, style='SPT.Kkp.TNotebook')
        self._choice_tabs.enable_traversal()
        self._selected_tax = tk.Label(selection_pane, anchor='w', background='#dbeafe',
                                      foreground='#1e3a8a', font='SPTToolsLabel', padx=px(8), pady=px(4))
        self._selected_tax.grid(row=1, sticky='ew', pady=(0, px(3)))
        self._selected_tax.grid_remove()
        self._choice_tabs.bind('<<NotebookTabChanged>>', self._highlight_tax)
        for index, (kind, label) in enumerate(self._tax_labels.items()):
            variable = tk.BooleanVar(self)
            self.taxes[kind] = variable
            check = ttk.Checkbutton(checks, text=label, variable=variable)
            check.grid(row=index // 2, column=index % 2, sticky='w', padx=(0, px(7)))
            self.settings.append(check)
            choice = _CatalogChoice(self._choice_tabs, kind=kind, scale=scale)
            self.choice_fields[kind] = choice
            self._choice_tabs.add(choice, text=short_labels.get(kind, label))
            self._choice_tabs.hide(choice)
            token = variable.trace_add('write', lambda *_args, kind=kind: self._tax_changed(kind))
            self._tax_traces.append((variable, token))
        self._choice_tabs.grid(row=2, sticky='ew')
        self._choice_tabs.grid_remove()
        self.set_catalog(catalog)

    def set_catalog(self, catalog):
        for kind, choice in self.choice_fields.items():
            choice.set_worksheets(catalog.get(kind, {}))
