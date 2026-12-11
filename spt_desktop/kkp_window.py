"""Tk interface for one authorized working-paper batch."""
import tkinter as tk
from tkinter import messagebox, ttk

from .kkp_plan import KkpRefused, parse_input, preview_digest
from .ui_copy import copy_text
from .ui_theme import configure_dialog, dip_to_px


class KkpWindow(tk.Toplevel):
    def __init__(self, root, year, start, respond, close):
        super().__init__(root)
        self.start_batch, self.respond = start, respond
        self.transient(root)
        self.title(copy_text('tools.kkp'))
        scale = configure_dialog(self, root, size_dip=(1000, 650))
        def px(value):
            return dip_to_px(value, scale)
        self.protocol('WM_DELETE_WINDOW', close)
        self.bind('<Escape>', lambda _event: close())

        body = ttk.Frame(self, padding=px(20), style='SPT.Card.TFrame')
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(6, weight=1)
        self.url = tk.StringVar(self)
        ttk.Label(body, text=copy_text('kkp.url'), style='SPT.TLabel').grid(row=0, sticky='w', pady=(0, px(4)))
        url_entry = ttk.Entry(body, textvariable=self.url, style='SPT.TEntry')
        url_entry.grid(row=1, column=0, sticky='ew')

        dates = ttk.Frame(body, style='SPT.Card.TFrame')
        dates.grid(row=2, sticky='w', pady=px(10))
        self.settings = [url_entry]
        self.dates = []
        for index, (label, default_month) in enumerate(
                (('kkp.start', '01'), ('kkp.end', '12'))):
            month = tk.StringVar(self, default_month)
            year_value = tk.StringVar(self, year)
            self.dates.append((month, year_value))
            column = index * 3
            ttk.Label(dates, text=copy_text(label), style='SPT.TLabel').grid(row=0, column=column, padx=(0, px(4)))
            month_box = ttk.Combobox(dates, width=4, state='readonly', textvariable=month,
                                     values=tuple(f'{number:02}' for number in range(1, 13)))
            month_box.grid(row=0, column=column + 1, padx=(0, px(4)))
            year_box = ttk.Entry(dates, width=6, textvariable=year_value, style='SPT.TEntry')
            year_box.grid(row=0, column=column + 2, padx=(0, px(16)))
            self.settings.extend((month_box, year_box))

        checks = ttk.Frame(body, style='SPT.Card.TFrame')
        checks.grid(row=3, sticky='w', pady=(0, px(10)))
        self.taxes = {}
        labels = {'rupiah': copy_text('kkp.tax.rupiah'), 'dolar': copy_text('kkp.tax.dolar'),
                  'pph21': copy_text('kkp.tax.pph21'), 'unifikasi': copy_text('kkp.tax.unifikasi'),
                  'ppn': copy_text('kkp.tax.ppn')}
        for column, (kind, label) in enumerate(labels.items()):
            variable = tk.BooleanVar(self)
            self.taxes[kind] = variable
            check = ttk.Checkbutton(checks, text=label, variable=variable)
            check.grid(row=0, column=column, padx=(0, px(14)))
            self.settings.append(check)

        review = ttk.Frame(body, style='SPT.Card.TFrame')
        review.grid(row=4, sticky='ew')
        review.columnconfigure(0, weight=1)
        self.prompt = tk.StringVar(self)
        self.selection = tk.StringVar(self)
        ttk.Label(review, textvariable=self.prompt, style='SPT.TLabel',
                  wraplength=px(880)).grid(row=0, column=0, columnspan=2, sticky='w')
        self.option = ttk.Combobox(review, state='readonly', textvariable=self.selection)
        self.option.grid(row=1, column=0, sticky='ew', pady=(px(4), px(8)))
        self.option.bind('<<ComboboxSelected>>', self._choice_changed)
        self.advance = ttk.Button(review, command=self._reply, style='SPT.Primary.TButton')
        self.advance.grid(row=1, column=1, padx=(px(8), 0), pady=(px(4), px(8)))
        self._hide_request()

        self.status = tk.StringVar(self)
        ttk.Label(body, textvariable=self.status, style='SPT.TLabel',
                  wraplength=px(880)).grid(row=5, sticky='ew', pady=(px(4), px(8)))
        table = ttk.Frame(body, style='SPT.Card.TFrame')
        table.grid(row=6, sticky='nsew')
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        columns = ('tax', 'period', 'worksheet', 'object', 'status')
        self.preview = ttk.Treeview(table, columns=columns, show='headings', selectmode='browse',
                                    style='SPT.Dialog.Treeview')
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
        self.row_detail = tk.StringVar(self)
        ttk.Label(body, textvariable=self.row_detail, style='SPT.TLabel',
                  wraplength=px(880)).grid(row=7, sticky='ew', pady=(px(4), 0))
        self.preview.bind('<<TreeviewSelect>>', self._show_row)

        actions = ttk.Frame(body, style='SPT.Card.TFrame')
        actions.grid(row=8, sticky='ew', pady=(px(12), 0))
        self.load = ttk.Button(actions, text=copy_text('kkp.load'), style='SPT.Primary.TButton',
                               command=self._start)
        self.load.pack(side='left')
        self.close_button = ttk.Button(actions, text=copy_text('tools.close'), style='SPT.TButton', command=close)
        self.close_button.pack(side='right')
        self.verified = 0
        self.confirmed = False
        self.existing = set()
        url_entry.focus_set()

    def _start(self):
        taxes = [kind for kind, variable in self.taxes.items() if variable.get()]
        if not taxes:
            message = copy_text('kkp.error.taxes')
            self.status.set(message)
            messagebox.showwarning(copy_text('tools.kkp'), message, parent=self)
            return
        start, end = (f'{year.get()}-{month.get()}' for month, year in self.dates)
        config = {'url': self.url.get(), 'start': start, 'end': end, 'taxes': taxes}
        try:
            parse_input(config)
            self.start_batch(config)
        except KkpRefused as error:
            messages = {'route': copy_text('kkp.error.route'), 'period': copy_text('kkp.error.period'),
                        'taxes': copy_text('kkp.error.taxes')}
            self.status.set(messages.get(error.reason, copy_text('kkp.error.start')))
            return
        except (ValueError, RuntimeError):
            self.status.set(copy_text('kkp.error.start'))
            return
        self.preview.delete(*self.preview.get_children())
        self.row_detail.set('')
        self.verified = 0
        self.confirmed = False
        self.existing.clear()
        self._working(True)
        self.status.set(copy_text('kkp.loading'))

    def _working(self, active):
        for widget in (*self.settings, self.load):
            widget.state(['disabled' if active else '!disabled'])
        self.close_button.configure(text=copy_text('action.stop' if active else 'tools.close'))
        self.close_button.state(['!disabled'])

    def _hide_request(self):
        self.pending = None
        self.digest = None
        self.prompt.set('')
        self.option.grid_remove()
        self.advance.grid_remove()

    def _choice_changed(self, _event):
        if self.pending is not None and self.selection.get():
            self.advance.state(['!disabled'])

    def _show_row(self, _event):
        selected = self.preview.selection()
        self.row_detail.set('\n'.join(self.preview.item(selected[0], 'values')) if selected else '')

    def _reply(self):
        if self.pending is None:
            return
        request_id, step = self.pending
        payload = ({'confirm': True, 'digest': self.digest} if step == 'confirm'
                   else {'option': self.selection.get()})
        if step != 'confirm' and not payload['option']:
            return
        self._hide_request()
        try:
            accepted = self.respond(request_id, payload)
        except (KeyError, OSError, RuntimeError, ValueError):
            accepted = False
        if accepted and step == 'confirm':
            self.confirmed = True
        self.status.set(copy_text('kkp.processing' if accepted else 'kkp.error.response'))

    def present(self, request_id, payload):
        step = payload['step']
        self.pending = (request_id, step)
        if step == 'confirm':
            self.digest = preview_digest(payload)
            for index, row in enumerate(payload['rows'], 1):
                exists = row['exists']
                self.preview.insert('', 'end', iid=str(index), values=(
                    row['tax'], row['period'], row['worksheet'], row['tax_object'],
                    copy_text('kkp.row.existing' if exists else 'kkp.row.planned')))
                if exists:
                    self.existing.add(index)
            self.prompt.set(copy_text('kkp.review') + ' • ' + copy_text('kkp.identity')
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
                      'tax_object': copy_text('kkp.column.object')}
            self.prompt.set(labels[step] + ' • ' + payload['tax'])
            self.selection.set('')
            self.option.configure(values=payload['options'])
            self.option.grid()
            self.option.focus_set()
            self.advance.configure(text=copy_text('kkp.choose'))
            self.advance.state(['disabled'])
            self.advance.grid()

    def update_job(self, event):
        self.status.set(event.get('message', ''))
        count = event.get('processed')
        if type(count) is int and self.verified < count <= len(self.preview.get_children()):
            for index in range(self.verified + 1, count + 1):
                if index not in self.existing:
                    self.preview.set(str(index), 'status', copy_text('kkp.row.created'))
            self.verified = count
            self.preview.see(str(count))
        if event['type'] == 'terminal':
            self._hide_request()
            self._working(False)
            if (self.confirmed and event.get('status') in ('PARTIAL', 'CANCELLED', 'ERROR')
                    and self.preview.exists(str(self.verified + 1))):
                self.preview.set(str(self.verified + 1), 'status', copy_text('kkp.row.uncertain'))
                self.preview.see(str(self.verified + 1))
        elif event['type'] == 'stopping':
            self._hide_request()
            self.close_button.state(['disabled'])
