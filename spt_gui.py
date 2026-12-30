"""Windows executable entrypoint; runtime preparation starts only from Download SPT."""
import argparse
import gc
import json
from functools import wraps
from pathlib import Path
import platform
import struct
import sys
import sysconfig
import tempfile
import tkinter as tk
import tkinter.messagebox as messagebox
from spt_desktop.app import App
from spt_desktop.ui_copy import copy_text
from spt_desktop.kkp_plan import TAXES
from spt_desktop import diagnostics
from spt_desktop.paths import workspace_root,downloads_folder
from spt_desktop.runtime import resource_root, WORKER_FILES, python_version
from spt_desktop.windows import InstanceLock
from spt_desktop.runtime_ownership import (CacheDirectoryOwnerError, CacheSharingError,
                                           normalize_process_owner, normalize_cache_ownership)



class SelfTestFailure(AssertionError):
    """A fixed-label GUI release-gate failure that survives Python -O."""


def require(condition, description):
    """Keep packaged release-gate checks active even with PYTHONOPTIMIZE."""
    if not condition:
        raise SelfTestFailure('GUI self-test failed: ' + description)


def _finalize_tk_objects_on_gui_thread(function):
    """Collect the self-test's Tk objects on the calling thread, not a sink thread."""
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except BaseException as error:
            # A traceback keeps the failed self-test's frame (and its Tk
            # variables) alive; release those locals before collecting.
            frame = error.__traceback__
            while frame is not None:
                if frame.tb_frame is not sys._getframe():
                    try:
                        frame.tb_frame.clear()
                    except RuntimeError:
                        # Skip a frame that is still running and clear the rest.
                        pass
                frame = frame.tb_next
            raise
        finally:
            gc.collect()
    return call


class _SelfTestController:
    # Injection proves that constructing/rendering the GUI never prepares a worker.
    active = False
    operation = 'export'
    job_id = None

    def start(self, npwp, year, browser, headless, *, detail_source='dom', account='', case_bound=False):
        self.detail_source = detail_source
        self.account = account
        self.workspace_start = (npwp, year) if case_bound else None
        self.job_id = 'synthetic-self-test'
        self.active = True
        return self.job_id

    def poll(self):
        return self.active

    def read_request(self, event):
        return {'records': [
            {'record_id': '::synthetic {return}; [literal] / id', 'meta': {
                'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Pembetulan 10'}},
            {'record_id': 'synthetic-badan-one', 'meta': {
                'Jenis Pajak': 'PPh Badan', 'Masa Pajak': '2025', 'Model SPT': 'Pembetulan 2'}},
            {'record_id': 'synthetic-21', 'meta': {
                'Jenis Pajak': 'PPh Pasal 21/26', 'Masa Pajak': '02022025', 'Model SPT': 'Normal'}},
            {'record_id': 'synthetic-badan-two', 'meta': {
                'Jenis Pajak': 'pph badan', 'Masa Pajak': 'Januari - Desember 2025', 'Model SPT': 'Normal'}},
            {'record_id': 'synthetic-ppn-normal', 'meta': {
                'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal'}},
            {'record_id': 'synthetic-ppn-one', 'meta': {
                'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Pembetulan 1'}},
            {'record_id': 'synthetic-ppn-two', 'meta': {
                'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Pembetulan 2'}},
            {'record_id': 'synthetic-ppn-feb', 'meta': {
                'Jenis Pajak': 'PPN', 'Masa Pajak': 'Februari 2025', 'Model SPT': 'Normal'}},
            {'record_id': 'synthetic-unifikasi', 'meta': {
                'Jenis Pajak': 'PPh Unifikasi', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal'}},
        ]}

    def respond(self, kind, request_id, payload):
        self.selection_reply = (kind, request_id, payload)
        return True

    def stop(self):
        self.active = False

    def close(self):
        self.active = False


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


def _self_test_footer(app, root):
    contact = app.view.bugreport_label
    contact_font = root.tk.call('ttk::style', 'lookup', contact.cget('style'), '-font')
    require(int(root.tk.call('font', 'actual', contact_font, '-size')) == 12,
            "footer font size")
    positions = []
    for width, height in ((540, 430), (800, 620)):
        root.geometry(f'{width}x{height}')
        settled = tk.BooleanVar(root)
        root.after(250, lambda s=settled: s.set(True))
        root.wait_variable(settled)
        root.update_idletasks()
        left = contact.winfo_rootx() - root.winfo_rootx()
        top = contact.winfo_rooty() - root.winfo_rooty()
        right = left + contact.winfo_width()
        bottom = top + contact.winfo_height()
        positions.append(bool(
            root.winfo_width() == max(width, root.minsize()[0])
            and root.winfo_height() == max(height, root.minsize()[1])
            and contact.winfo_viewable()
            and 0 <= left < right <= root.winfo_width()
            and 0 <= top < bottom <= root.winfo_height()
            and root.winfo_width() - right <= app.view.px(32)
            and root.winfo_height() - bottom <= app.view.px(32)
            and contact.winfo_rooty() >= app.results_label.winfo_rooty() + app.results_label.winfo_height()))
        del settled
    bugreport_footer = {'text': str(contact.cget('text')), 'bottom_right': all(positions)}
    require(bugreport_footer == {'text': copy_text('app.bugreport'), 'bottom_right': True},
            "footer text and placement")
    return bugreport_footer


def _self_test_tools(app, root):
    require(app.start_button.cget('text') == copy_text('action.start'), "start button caption")
    tool_buttons = {
        copy_text('tools.faktur'): app.view.faktur_button,
        copy_text('tools.mpn'): app.view.mpn_button,
        copy_text('tools.kkp'): app.view.kkp_button,
        copy_text('tools.kkp_ews'): app.view.kkp_ews_button,
        copy_text('tools.kkp_ews_upload'): app.view.kkp_ews_upload_button,
        copy_text('tools.resume'): app.view.resume_button,
        copy_text('tools.audit_program'): app.view.audit_program_button,
        copy_text('tools.merge_sedotan'): app.view.merge_sedotan_button,
    }
    require(tuple(app.view._tool_buttons) == tuple(tool_buttons.values()),
            "desktop tool buttons on main window")
    require(app.view.my_cases_refresh.cget('text') == copy_text('my_cases.refresh'),
            "case list refresh button on main window")
    cases = app.view.my_cases_tree
    require(tuple(cases.heading(column, 'text') for column in cases['columns']) == tuple(
        copy_text(f'my_cases.column.{column}') for column in ('npwp', 'name', 'year', 'number', 'step')),
        "case list column order")
    require(app._tools_dialog is None, "no separate tools launcher")
    require(not any(w.winfo_class() == 'TEntry' for w in _descendants(app.view)),
            "main window has no scope inputs")
    tool_buttons[copy_text('tools.kkp')].invoke()
    root.update_idletasks()
    kkp = app._kkp_dialog
    require(kkp is not None and kkp.winfo_ismapped()
            and kkp.title() == copy_text('tools.kkp') and kkp.url.get() == ''
            and not app.controller.active, "KKP form opens offline")
    require(set(kkp.choice_fields) == set(TAXES)
            and all(fields.worksheet.cget('values') for fields in kkp.choice_fields.values())
            and kkp.choice_fields['unifikasi'].objects.size() >= 3,
            "bundled KKP catalog available offline for every tax")
    app._close_kkp()
    tool_buttons[copy_text('tools.audit_program')].invoke()
    root.update_idletasks()
    audit_program = app._audit_program_window
    require(audit_program is not None and audit_program.winfo_ismapped()
            and not audit_program.transient() and not app.controller.active,
            "Audit Program editor opens offline as an independent window")
    require(audit_program.resizable() == (1, 1), "Audit Program editor is resizable")
    audit_program.state('zoomed')
    root.update_idletasks()
    require(audit_program.state() == 'zoomed', "Audit Program editor can maximize")
    audit_program.state('normal')
    app._close_audit_program()
    tool_buttons[copy_text('tools.resume')].invoke()
    root.update_idletasks()
    resume = app._resume_dialog
    require(resume is not None and resume.winfo_ismapped()
            and resume.title() == copy_text('tools.resume.title')
            and not app.controller.active, "Resume picker opens offline")
    app._close_resume()


def _self_test_settings(app, root, folder):
    require(app.npwp.get() == '', "blank initial NPWP")
    require(app.stop_button.instate(['disabled']), "stop button initially disabled")
    dialog = app.settings()
    root.update_idletasks()
    main_labels = {w.cget('text') for w in _descendants(root) if w.winfo_class() == 'TLabel'}
    personal_use_labels = sorted(text for text in main_labels if text == copy_text('app.subtitle'))
    require(personal_use_labels == [copy_text('app.subtitle')], "personal-use heading")
    require(not any('read-only' in text or 'data perpajakan rahasia' in text
                    for text in main_labels), "private/readonly labels absent")
    widgets = list(_descendants(dialog))
    require(any(w.winfo_class() == 'TLabelframe'
                and w.cget('text') == copy_text('settings.storage_folder.label') for w in widgets),
            "storage folder setting label")
    require(any(w.winfo_name() == 'storage_folder_path' and w.instate(['readonly'])
                and w.get() == copy_text('settings.storage_folder.default') for w in widgets),
            "default Windows Downloads storage folder")
    from spt_desktop.credentials import LOGIN_ORIGIN, ALLOWED_ORIGINS
    origin_selector = any(
        w.winfo_class() == 'TCombobox'
        and any(origin in tuple(w.cget('values')) for origin in ALLOWED_ORIGINS)
        for w in widgets)
    automatic_login = {
        'origin_selector_present': origin_selector,
        'credential_origin': 'satu' if app.preferences['login_origin'] == LOGIN_ORIGIN else 'other',
    }
    require(not origin_selector, "login origin selector absent")
    require('Origin login' not in {w.cget('text') for w in widgets if w.winfo_class() == 'TLabel'},
            "login origin label absent")
    labels = {w.cget('text') for w in widgets if w.winfo_class() == 'TButton'}
    require({copy_text('settings.widget.simpan'), copy_text('settings.delete'),
             copy_text('settings.widget.tutup'), copy_text('settings.widget.buka.folder.log')} <= labels,
            "settings actions present")
    require({copy_text('settings.widget.bersihkan.cache.job'),
             copy_text('settings.widget.hapus.job.partial.gagal'),
             copy_text('settings.widget.perbarui.penggunaan.storage')} <= labels,
            "maintenance controls present")
    require(not {'Cek login', 'Batalkan cek'}.intersection(labels), "legacy login actions absent")
    require('Hapus username Appportal' not in labels, "one saved login removal action")
    require(not dialog.bind('<Alt-c>'), "legacy login shortcut absent")
    passwords = [w for w in widgets
                 if w.winfo_class() == 'TEntry' and w.cget('show') == '●']
    require(len(passwords) == 1, "one shared password entry masked")
    require(any(w.winfo_class() == 'TEntry' and w.winfo_name() == 'appportal_user'
                and not w.cget('show') for w in widgets), "separate Appportal username entry")
    background = [w for w in widgets if w.winfo_class() == 'TCheckbutton']
    require(len(background) == 1, "exactly one background toggle")
    headings = [w for w in _descendants(root)
                if w.winfo_class() == 'TLabel' and str(w.cget('style')) == 'Title.TLabel']
    require(len(headings) == 1, "exactly one heading")
    ui_text = {
        'title': headings[0].cget('text'),
        'background': background[0].cget('text'),
        'results': app.results_label.cget('text'),
    }
    require(root.title() == ui_text['title'], "window title")
    require(ui_text == {'title': copy_text('app.title'),
                        'background': copy_text('settings.background.label'),
                        'results': copy_text('results.location_hint')}, "actual UI captions")
    gui_controls = sorted({w.cget('text') for w in _descendants(root)
                           if w.winfo_class() == 'TButton'})
    modes = [w for w in widgets if w.winfo_class() == 'TCombobox'
             and tuple(w.cget('values')) == (copy_text('main.source.label.dom'),
                                             copy_text('main.source.label.json.hybrid.pilot'))]
    require(len(modes) == 1 and modes[0].get() == 'JSON' and modes[0].instate(['readonly']),
            "single read-only source selector")
    mode_control = {
        'labels': list(modes[0].cget('values')),
        'default': app.preferences['detail_source'],
    }
    modes[0].current(1)
    next(w for w in widgets if w.winfo_class() == 'TButton'
         and w.cget('text') == copy_text('settings.widget.simpan')).invoke()
    from spt_desktop.app import load_preferences
    mode_control['saved'] = load_preferences(Path(folder))['detail_source']
    require(mode_control['saved'] == 'json-first', "saved JSON source preference")
    app._settings_close()
    require(all((resource_root() / name).is_file() for name in WORKER_FILES),
            "worker resources bundled")
    if getattr(sys, 'frozen', False):
        require((resource_root() / 'tools' / 'uv.exe').is_file(), "frozen uv bundled")
    return automatic_login, mode_control, personal_use_labels, ui_text, gui_controls


def _self_test_start(app, automatic_login, mode_control):
    app.npwp.set('0000000000000001')
    app.year.set('2025')
    app.preferences['identifier'] = 'SYNTHETIC_ACCOUNT'
    app.start()
    automatic_login['account_forwarded'] = app.controller.account == 'SYNTHETIC_ACCOUNT'
    require(automatic_login == {'origin_selector_present': False,
                                'credential_origin': 'satu',
                                'account_forwarded': True}, "automatic account forwarded")
    mode_control['started'] = app.controller.detail_source
    require(mode_control['started'] == 'json-first', "started JSON source")


def _self_test_shortcuts(app, root, tree, original, by_id, shortcuts, shortcut_report):
    require(shortcut_report['labels'] == [
        copy_text('selection.shortcuts.all'), copy_text('selection.shortcuts.latest'),
        copy_text('selection.shortcuts.pph21'), copy_text('selection.shortcuts.unifikasi'),
        copy_text('selection.shortcuts.ppn')], "selection shortcut labels")
    shortcuts['select_all'].invoke()
    root.update()
    shortcut_report['all_count'] = len(tree.selection())
    require(shortcut_report['all_count'] == 9, "select-all count")
    shortcuts['select_all'].invoke()
    root.update()
    require(not tree.selection(), "select-all clearing")
    shortcuts['select_latest'].invoke()
    root.update()
    shortcut_report['latest_ids'] = [tree.item(iid, 'values')[3] for iid in original
                                     if iid in tree.selection()]
    require(shortcut_report['latest_ids'] == [
        '::synthetic {return}; [literal] / id', 'synthetic-badan-one', 'synthetic-21',
        'synthetic-ppn-feb', 'synthetic-unifikasi'], "latest-selection shortcut")
    shortcuts['select_pph21'].invoke()
    root.update()
    require(set(tree.selection()) == {by_id['synthetic-21']}, "PPh 21 selection shortcut")
    shortcuts['select_unifikasi'].invoke()
    root.update()
    require(set(tree.selection()) == {by_id['synthetic-21'], by_id['synthetic-unifikasi']},
            "Unifikasi selection shortcut")
    shortcuts['select_ppn'].invoke()
    root.update()
    shortcut_report['combined_ids'] = [tree.item(iid, 'values')[3] for iid in original
                                       if iid in tree.selection()]
    require(shortcut_report['combined_ids'] == [
        '::synthetic {return}; [literal] / id', 'synthetic-21', 'synthetic-ppn-feb',
        'synthetic-unifikasi'], "combined-selection shortcuts")
    require(not hasattr(app.controller, 'selection_reply'), "selection reply not premature")
    shortcuts['select_all'].invoke()
    shortcuts['select_all'].invoke()
    root.update()
    shortcut_report['cleared'] = not tree.selection()
    require(shortcut_report['cleared'], "shortcut clearing retained")


def _self_test_sorting(app, root, tree, selection, original, initial_ids, chosen):
    sorting = {
        'heading': tree.heading('type', 'text'),
        'directions': [],
        'hierarchy': ['type', 'year', 'month', 'model'],
        'ordered_ids': [],
        'default_ordered_ids': initial_ids,
    }
    values = {iid: tuple(tree.item(iid, 'values')) for iid in original}
    sorting['period_labels'] = [values[iid][1] for iid in original]
    require(sorting['period_labels'] == [
        'Januari', 'Tahunan', 'Februari', 'Tahunan', 'Januari',
        'Januari', 'Januari', 'Februari', 'Januari'], "source period labels")
    # Independent literal oracles: never compute expectations with the sort key.
    for expected_order in ((3, 1, 2, 8, 4, 5, 6, 0, 7), (4, 5, 6, 0, 7, 8, 2, 3, 1)):
        root.tk.call(tree.heading('type', 'command'))
        root.update()
        observed = list(tree.get_children())
        require(observed == [original[index] for index in expected_order], "sort order")
        sorting['ordered_ids'].append([tree.item(iid, 'values')[3] for iid in observed])
        require(set(tree.selection()) == set(chosen), "selection preserved while sorting")
        require({iid: tuple(tree.item(iid, 'values')) for iid in observed} == values,
                "sort preserves literal row values")
        sorting['directions'].append(tree.heading('type', 'text'))
    next(w for w in _descendants(selection) if w.winfo_class() == 'TButton'
         and w.cget('text') == copy_text('selection.confirm')).invoke()
    expected_ids = [values[iid][3] for iid in chosen]
    require(app.controller.selection_reply == ('selection', 'a' * 32, {'selected_ids': expected_ids}),
            "selected identifiers forwarded")
    require(app._interaction is None, "interaction released")
    sorting['confirmed_ids'] = app.controller.selection_reply[2]['selected_ids']
    sorting['selection_preserved'] = True
    return sorting


def _self_test_selection(app, root):
    app.on_event({'job_id': app.controller.job_id, 'type': 'selection_required',
                  'request_id': 'a' * 32, 'stage': 'selection', 'percent': 20,
                  'message': 'Synthetic selection self-test'})
    root.update()
    selection = app._interaction['dialog']
    tree = next(w for w in _descendants(selection) if w.winfo_class() == 'Treeview')
    initial = list(tree.get_children())
    initial_ids = [tree.item(iid, 'values')[3] for iid in initial]
    require(initial_ids == [
        'synthetic-badan-two', 'synthetic-badan-one', 'synthetic-21', 'synthetic-unifikasi',
        'synthetic-ppn-normal', 'synthetic-ppn-one', 'synthetic-ppn-two',
        '::synthetic {return}; [literal] / id', 'synthetic-ppn-feb'],
        "synthetic initial inventory order")
    require(not tree.selection(), "initial selection empty")
    # Header and reply oracles refer to inventory order, not the new display order.
    by_id = {tree.item(iid, 'values')[3]: iid for iid in initial}
    original = [by_id[record['record_id']]
                for record in app.controller.read_request(None)['records']]
    shortcuts = {w.winfo_name(): w for w in _descendants(selection)
                 if w.winfo_class() == 'TCheckbutton'}
    shortcut_report = {
        'labels': [shortcuts['select_' + name].cget('text')
                   for name in ('all', 'latest', 'pph21', 'unifikasi', 'ppn')],
    }
    _self_test_shortcuts(app, root, tree, original, by_id, shortcuts, shortcut_report)
    chosen = (original[0], original[3])
    tree.selection_set(chosen)
    tree.event_generate('<<TreeviewSelect>>')
    root.update()
    sorting = _self_test_sorting(app, root, tree, selection, original, initial_ids, chosen)
    return shortcut_report, sorting


def _self_test_progress(app):
    app.on_event({'job_id': app.controller.job_id, 'type': 'progress', 'stage': 'details',
                  'percent': 42, 'message': 'Self-test synthetic progress'})
    require(app.percent.get() == '42%', "progress percentage rendered")


def _self_test_workspace_layout(root, view):
    last_download = view.kkp_ews_button
    folder = view.folder_panel
    stop = view.stop_button
    for width in (900, 540):
        root.geometry(f'{view.px(width)}x{view.px(390)}')
        root.update()
        require(folder.winfo_ismapped(), 'workspace results panel mapped')
        if width == 900:
            require(folder.winfo_rootx() > last_download.winfo_rootx() + last_download.winfo_width(),
                    'workspace results beside download cards')
        else:
            require(folder.winfo_rooty() > last_download.winfo_rooty(),
                    'compact workspace results below download cards')
        require(stop.winfo_ismapped() and stop.instate(['!disabled']) and
                stop.winfo_rooty() + stop.winfo_height() <= view.winfo_rooty() + view.winfo_height(),
                'workspace Stop visible while working')


def _self_test_workspace(root, folder):
    app = App(root, folder, controller=_SelfTestController(), design_b=True)
    view = app.view
    try:
        view.refresh_results = lambda: None
        view.show_my_cases('partial', [
            ['0000000000000001', 'Synthetic WP', '2025', 'CASE-1', 'Review'],
            ['0000000000000001', 'Synthetic WP', '', 'CASE-2', 'Review'],
        ])
        root.deiconify()
        root.update()
        require(view.case_warning.winfo_ismapped(), 'workspace partial cases warning')
        view.case_picker.current(0)
        view.case_picker.event_generate('<<ComboboxSelected>>')
        require(view.year.get() == '' and view.start_button.instate(['disabled']), 'workspace explicit year')
        view.year.set('2025')
        view.year_picker.event_generate('<<ComboboxSelected>>')
        view.start_button.invoke()
        require(getattr(app.controller, 'workspace_start', None) == ('0000000000000001', '2025'),
                'workspace scoped launch')
        require(view.case_picker.instate(['disabled']) and view.stop_button.instate(['!disabled']),
                'workspace scope is locked and Stop is available')
        _self_test_workspace_layout(root, view)
        app.controller.close()
        view.set_busy(False)
        generation = view.results_generation
        view.set_results('Synthetic 2025', {'spt': 'receipt'}, generation=generation)
        require(view.open_button.instate(['!disabled']), 'workspace can show verified results')
        view.case_picker.current(1)
        view.case_picker.event_generate('<<ComboboxSelected>>')
        view.set_results('Synthetic 2025', {'spt': 'receipt'}, generation=generation)
        require(view.open_button.instate(['disabled']) and view.start_button.instate(['disabled']),
                'workspace ignores prior results after scope changes')
        view.show_my_cases('idle', [])
        require(view.scope is None, 'workspace account reset clears scope')
    finally:
        app.controller.close()
        app._dispose()
        view.destroy()
        root.withdraw()
        root.geometry('')
    return True


def _self_test_report(report, folder, root, diagnostic_report, **controls):
    data = {
        'diagnostics': diagnostic_report,
        'ok': True,
        'python': sys.version.split()[0],
        'bits': struct.calcsize('P') * 8,
        'python_implementation': platform.python_implementation(),
        'free_threaded': bool(sysconfig.get_config_var('Py_GIL_DISABLED')),
        'tcl': str(root.tk.call('info', 'patchlevel')),
        'tk': str(root.tk.call('package', 'provide', 'Tk')),
        'worker_python': python_version(),
        'frozen': bool(getattr(sys, 'frozen', False)),
        'worker_resources': list(WORKER_FILES),
        'uv_bundled': (resource_root() / 'tools' / 'uv.exe').is_file(),
        'gui_controls': controls['gui_controls'],
        'detail_source_control': controls['mode_control'],
        'selection_sorting_control': controls['sorting'],
        'workspace_scope_control': controls['workspace_scope'],
        'selection_shortcuts_control': controls['shortcut_report'],
        'automatic_login_controls': controls['automatic_login'],
        'bugreport_footer': controls['bugreport_footer'],
        'credential_check_controls': False,
        'personal_use_labels': controls['personal_use_labels'],
        'ui_text': controls['ui_text'],
        'known_folder_resolution': bool(workspace_root() and downloads_folder()),
        'live_scrape': False,
        'credentials_accessed': False,
    }
    if report:
        report = Path(report)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(data, indent=2), encoding='utf-8')
    elif sys.stdout:
        print(json.dumps(data))
    return 0


@_finalize_tk_objects_on_gui_thread
def self_test(report=None):
    root = tk.Tk()
    root.withdraw()
    app = None
    try:
        with tempfile.TemporaryDirectory(prefix='spt-desktop-selftest-') as folder:
            workspace_scope = _self_test_workspace(root, Path(folder))
            app = App(root, Path(folder), controller=_SelfTestController())
            root.update_idletasks()
            # A mapped window is required: grid options alone do not prove placement.
            root.deiconify()
            bugreport_footer = _self_test_footer(app, root)
            _self_test_tools(app, root)
            root.withdraw()
            automatic_login, mode_control, personal_use_labels, ui_text, gui_controls = (
                _self_test_settings(app, root, folder))
            _self_test_start(app, automatic_login, mode_control)
            shortcut_report, sorting = _self_test_selection(app, root)
            _self_test_progress(app)
            # Finalize unreachable Tk variables from the setup helpers on this
            # GUI thread. The diagnostics sink runs on another thread; if cyclic
            # GC frees a Tk variable there, cross-thread Tcl finalization can wait
            # for a main loop while this thread is blocked in log.flush().
            gc.collect()
            diagnostic_report = diagnostics.self_test(Path(folder) / 'diagnostic-test')
            return _self_test_report(
                report, folder, root, diagnostic_report,
                gui_controls=gui_controls, mode_control=mode_control, sorting=sorting, workspace_scope=workspace_scope,
                shortcut_report=shortcut_report, automatic_login=automatic_login,
                bugreport_footer=bugreport_footer, personal_use_labels=personal_use_labels,
                ui_text=ui_text)
    finally:
        if app is not None:
            app.controller.close()
            app._dispose()
        # Retire the self-test's recurring poll before another Tk root exists.
        for callback in root.tk.splitlist(root.tk.call('after', 'info')):
            root.after_cancel(callback)
        root.destroy()


def main(argv=None):
    parser=argparse.ArgumentParser(description='Simple authorized Coretax to Excel desktop app')
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--self-test',action='store_true')
    modes.add_argument('--runtime-self-test',action='store_true')
    parser.add_argument('--report',type=Path)
    args=parser.parse_args(argv)
    if args.runtime_self_test:
        if args.report is None:parser.error('--runtime-self-test requires --report')
        from scripts.ci_runtime import packaged_self_test
        return packaged_self_test(args.report)
    if args.self_test:
        try:
            return self_test(args.report)
        except SelfTestFailure as error:
            # The description is a fixed label; never print widget contents.
            if sys.stderr is not None:
                print(str(error), file=sys.stderr)
            return 1
    # Set the actual token-user owner before diagnostics or workspace creation.
    try:
        normalize_process_owner()
    except OSError:
        root=tk.Tk()
        root.withdraw()
        try:
            messagebox.showerror(copy_text('bootstrap.dialog.title.spt.downloader'),
                                 copy_text('bootstrap.dialog.body.runtime.ownership'),parent=root)
        finally:
            root.destroy()
        return 1
    with diagnostics.session(diagnostics.default_root(), 'gui'):
        return _run_gui()


def _run_gui():
    root=tk.Tk()
    root.withdraw()
    app=None
    try:
        workspace=workspace_root()
        with InstanceLock(workspace):
            try:
                repaired=normalize_cache_ownership(workspace,WORKER_FILES)
            except OSError as error:
                diagnostics.record('runtime.cache_ownership',level='ERROR',status='ERROR',error=error)
                if isinstance(error, CacheDirectoryOwnerError):
                    message = copy_text('bootstrap.dialog.body.runtime.ownership.directory')
                elif isinstance(error, CacheSharingError):
                    message = copy_text('bootstrap.dialog.body.runtime.ownership.sharing')
                else:
                    message = copy_text('bootstrap.dialog.body.runtime.ownership')
                messagebox.showerror(copy_text('bootstrap.dialog.title.spt.downloader'),message,parent=root)
                return 1
            diagnostics.record('runtime.cache_ownership',ownership_repaired_count=repaired)
            app=App(root,workspace,design_b=True)
            root.deiconify()
            root.mainloop()
        return 0
    except RuntimeError as error:
        diagnostics.record('gui.failed', error=error, level='ERROR', phase='startup')
        messagebox.showerror(copy_text('bootstrap.dialog.title.spt.downloader'),copy_text('bootstrap.dialog.body.aplikasi.sudah.berjalan.gunakan.jendela'),parent=root)
        return 1
    except Exception as error:
        diagnostics.record('gui.failed', error=error, level='ERROR', phase='startup')
        messagebox.showerror(copy_text('bootstrap.dialog.title.spt.downloader'),copy_text('bootstrap.dialog.body.aplikasi.tidak.dapat.dibuka.periksa'),parent=root)
        return 1
    finally:
        if app:app.controller.close()
        try:root.destroy()
        except tk.TclError:pass


if __name__=='__main__':raise SystemExit(main())
