"""Windows runner contracts for the approved UI shell; synthetic jobs only."""
import copy
import gc
import json

import pytest

from spt_desktop.ui_copy import COPY, copy_text, format_text


NPWP = '0000000000000001'
AUDIT_URL = (
    'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
    '00000000-0000-4000-8000-000000000001'
)


def _catalog_digest(catalog):
    from spt_desktop.audit_program import catalog_digest
    return catalog_digest(catalog)


class Controller:
    def __init__(self):
        self.active = False
        self.operation = 'export'
        self.job_id = None
        self.starts = []
        self.faktur_starts = []
        self.audit_starts = []
        self.stops = 0
        self.closes = 0

    def start(self, npwp, year, browser, headless, *, detail_source='dom', account='',
              mpn_only=False, mpn_scoped_only=False):
        assert not self.active
        self.starts.append((npwp, year, browser, headless, detail_source, account,
                            mpn_only, mpn_scoped_only))
        self.job_id = f'synthetic-{len(self.starts)}'
        self.active = True
        self.operation = 'export'
        return self.job_id

    def start_faktur(self, npwp, year, browser, headless):
        assert not self.active
        self.faktur_starts.append((npwp, year, browser, headless))
        self.job_id = f'synthetic-faktur-{len(self.faktur_starts)}'
        self.active = True
        self.operation = 'faktur'
        return self.job_id

    def start_audit_program(self, url, browser, headless, *, account='', sync_catalog=False):
        assert not self.active
        self.audit_starts.append((url, browser, headless, account, sync_catalog))
        self.job_id = f'synthetic-audit-{len(self.audit_starts)}'
        self.active = True
        self.operation = 'audit_program'
        return self.job_id

    def poll(self):
        return self.active

    def stop(self):
        self.stops += 1

    def close(self):
        self.closes += 1
        self.active = False


def settle(root):
    import tkinter as tk
    done = tk.BooleanVar(root)
    root.after(250, lambda: done.set(True))
    root.wait_variable(done)
    root.update_idletasks()


@pytest.fixture
def window(tmp_path, monkeypatch):
    import tkinter as tk
    from spt_desktop import app as gui
    root = tk.Tk()
    messages, errors = [], []
    root.report_callback_exception = lambda *args: errors.append(args)
    monkeypatch.setattr(gui.messagebox, 'showerror', lambda *args, **kwargs: messages.append(args))
    # The live-load success popup must never block a test on a real dialog;
    # the dedicated popup test overrides this with its own recorder.
    monkeypatch.setattr(gui.messagebox, 'showinfo', lambda *args, **kwargs: None)
    controller = Controller()
    app = gui.App(root, tmp_path, controller=controller)
    root.geometry('900x700')
    settle(root)
    root.focus_force()
    try:
        yield root, app, controller, messages
    finally:
        controller.active = False
        try:
            if root.winfo_exists():
                app._close_interaction()
                if app._settings_close:
                    app._settings_close()
                app._dispose()
                for token in root.tk.splitlist(root.tk.call('after', 'info')):
                    root.after_cancel(token)
                root.destroy()
        except tk.TclError:
            # Close-path tests may have already destroyed the root interpreter.
            pass
        del app
        gc.collect()
        assert not errors, errors


def begin(app):
    app.npwp.set(NPWP)
    app.year.set('2025')
    app.start()


def progress(controller, **values):
    return {'job_id': controller.job_id, 'type': 'progress', 'stage': 'details',
            'percent': 42, 'message': 'Synthetic progress', **values}


@pytest.mark.parametrize('stop_before_exit', [False, True], ids=['complete', 'stop'])
def test_case_refresh_publishes_only_after_worker_exit_without_stop(
        window, tmp_path, monkeypatch, stop_before_exit):
    from io import StringIO
    from types import SimpleNamespace

    from spt_desktop.controller import JobController
    from spt_desktop.interaction import write_my_cases_result

    _, app, _, _ = window
    controller = JobController(tmp_path / 'synthetic-worker', app.on_event)
    app.controller = controller
    app.preferences['identifier'] = 'synthetic-account'
    job_id = 'a' * 32
    process = SimpleNamespace(returncode=None, stdin=StringIO(), stdout=None, stderr=None)
    process.poll = lambda: process.returncode

    def launch(arguments, browser, headless, operation, *, start_payload):
        assert arguments == ['--my-cases']
        assert (browser, headless) == (app.preferences['browser'], app.preferences['headless'])
        assert operation == 'my_cases' and start_payload == {'account': 'synthetic-account'}
        controller.operation = operation
        controller.job_id = job_id
        controller.process = process
        controller.active = True
        return job_id

    monkeypatch.setattr(controller, '_start_worker', launch)
    view = app.view
    view.my_cases_refresh.invoke()
    assert view.my_cases_refresh.instate(['disabled'])
    assert view.my_cases_status_label['text'] == copy_text('my_cases.loading')
    controller._enqueue({'job_id': job_id, 'type': 'login_required',
                         'stage': 'authentication', 'percent': 0})
    assert controller.poll()
    assert view.my_cases_status_label['text'] == copy_text('my_cases.login')

    row = ['0000000000001234', 'Synthetic Taxpayer', '2025', 'TEST-001', 'Synthetic step']
    folder = controller.root / 'jobs' / job_id
    write_my_cases_result(folder, job_id, {'partial': False, 'rows': [row]})
    controller._enqueue({'job_id': job_id, 'type': 'terminal', 'stage': 'finished',
                         'status': 'COMPLETE', 'percent': 100})
    assert controller.poll()
    tree = view.my_cases_tree
    assert folder.exists() and not tree.get_children()

    if stop_before_exit:
        app.stop_button.invoke()
        assert json.loads(process.stdin.getvalue()) == {'command': 'stop', 'job_id': job_id}
        assert view.my_cases_status_label['text'] == copy_text('my_cases.stopping')
        assert app.stop_button.instate(['disabled'])

    process.returncode = 0
    assert not controller.poll()
    assert not folder.exists()
    assert view.my_cases_refresh.instate(['!disabled'])
    shown = [[tree.set(item, column) for column in tree['columns']] for item in tree.get_children()]
    if stop_before_exit:
        assert shown == []
        assert view.my_cases_status_label['text'] == copy_text('my_cases.cancelled')
    else:
        assert shown == [row]
        assert view.my_cases_status_label['text'] == copy_text('my_cases.complete', count=1)


@pytest.mark.parametrize('npwp,year,first', [
    ('０００００００００００００００１', '2025', 'npwp'),
    (' ' + NPWP, '2025', 'npwp'), ('00.000.000.0-001.000', '2025', 'npwp'),
    (NPWP, '2025 ', 'year'), (NPWP, '2101', 'year'), ('', '', 'npwp'),
])
def test_invalid_fields_do_not_start_and_focus_first_error(window, npwp, year, first):
    from spt_desktop.ui_state import scope_errors

    root, app, controller, messages = window
    app.start_button.invoke()
    settle(root)
    dialog = app._tool_scope_dialog
    npwp_entry, year_entry = tool_scope_entries(dialog)
    assert (npwp_entry.get(), year_entry.get()) == ('', '')
    if npwp:
        npwp_entry.insert(0, npwp)
    if year:
        year_entry.insert(0, year)
    tool_buttons(dialog)[copy_text('action.start')].invoke()
    root.update()
    errors = scope_errors(npwp, year)
    assert not controller.starts and not messages
    assert (npwp_entry.get(), year_entry.get()) == (npwp, year)
    assert npwp_entry.instate(['invalid']) == ('npwp' in errors)
    assert year_entry.instate(['invalid']) == ('year' in errors)
    assert root.focus_get() is (npwp_entry if first == 'npwp' else year_entry)
    assert app._tool_scope_dialog is dialog


@pytest.mark.parametrize('first', ['click', 'alt', 'enter'])
def test_click_enter_and_alt_m_share_one_start_guard(window, first):
    root, app, controller, _ = window
    if first == 'click':
        app.start_button.invoke()
    elif first == 'alt':
        root.event_generate('<Alt-m>')
    else:
        app.download_spt()
    root.update()
    dialog = app._tool_scope_dialog
    assert dialog is not None and dialog.title() == copy_text('action.start')
    app.start_button.invoke()
    root.update()
    assert app._tool_scope_dialog is dialog
    npwp, year = tool_scope_entries(dialog)
    npwp.insert(0, NPWP)
    year.insert(0, '2025')
    capture = []
    original = controller.start

    def start(*args, **kwargs):
        capture.append(args)
        return original(*args, **kwargs)

    controller.start = start
    tool_buttons(dialog)[copy_text('action.start')].invoke()
    root.update()
    assert len(capture) == 1 and len(controller.starts) == 1
    assert (app.npwp.get(), app.year.get()) == (NPWP, '2025')
    assert app._ui_state.job_id == controller.job_id
    assert app.start_button.instate(['disabled']) and app.settings_button.instate(['disabled'])
    assert app.view.mpn_button.instate(['disabled']) and app.stop_button.instate(['!disabled'])
    app.start()
    root.update()
    assert len(controller.starts) == 1


def test_settings_refocuses_existing_dialog_without_creating_another(window, monkeypatch):
    root, app, controller, _ = window
    dialog = app.settings()
    assert dialog is app._settings_dialog
    focused = []
    monkeypatch.setattr(dialog, 'focus_set', lambda: focused.append(dialog))
    result = app.settings()
    assert result is None
    assert focused == [dialog]
    assert app._settings_dialog is dialog
    assert not controller.starts


def test_settings_refuses_new_dialog_while_job_is_active(window):
    root, app, controller, _ = window
    begin(app)
    assert controller.active
    children = tuple(root.winfo_children())
    result = app.settings()
    assert result is None
    assert app._settings_dialog is None
    assert tuple(root.winfo_children()) == children
    assert len(controller.starts) == 1


def tool_buttons(dialog):
    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    return {widget.cget('text'): widget for widget in descendants(dialog) if widget.winfo_class() == 'TButton'}


def test_main_window_tools_are_direct_buttons(window):
    root, app, controller, _ = window
    root.geometry('1120x800+110+100')
    settle(root)
    expected = {
        copy_text('tools.faktur'): app.view.faktur_button,
        copy_text('tools.mpn'): app.view.mpn_button,
        copy_text('tools.kkp'): app.view.kkp_button,
        copy_text('tools.kkp_ews'): app.view.kkp_ews_button,
        copy_text('tools.kkp_ews_upload'): app.view.kkp_ews_upload_button,
        copy_text('tools.resume'): app.view.resume_button,
        copy_text('tools.audit_program'): app.view.audit_program_button,
        copy_text('tools.merge_sedotan'): app.view.merge_sedotan_button,
    }
    assert tuple(app.view._tool_buttons) == tuple(expected.values())
    assert all(button.cget('text') in expected for button in app.view._tool_buttons)
    assert all(button.winfo_ismapped() for button in app.view._tool_buttons)
    assert app._tools_dialog is None
    assert not hasattr(app.view, 'tools_button')
    app.view.mpn_button.invoke()
    settle(root)
    dialog = app._tool_scope_dialog
    assert dialog.winfo_viewable() and dialog.title() == copy_text('tools.mpn')
    app._close_tool_scope_dialog()
    root.update()
    assert root.focus_get() is app.view.mpn_button
    app.view.faktur_button.invoke()
    settle(root)
    dialog = app._tool_scope_dialog
    assert dialog.winfo_viewable() and dialog.title() == copy_text('tools.faktur')
    app._close_tool_scope_dialog()
    root.update()
    assert root.focus_get() is app.view.faktur_button
    app.view.kkp_ews_upload_button.invoke()
    settle(root)
    dialog = app._tool_scope_dialog
    assert dialog.winfo_viewable() and dialog.title() == copy_text('tools.kkp_ews_upload')
    app._close_tool_scope_dialog()
    root.update()
    assert root.focus_get() is app.view.kkp_ews_upload_button
    assert not controller.starts and not controller.faktur_starts


def test_audit_program_tools_opens_one_maximizable_window(window):
    from spt_desktop.audit_program import WORKING_PAPERS
    from spt_desktop.audit_program_window import AuditProgramWindow

    root, app, controller, _ = window
    app.view.audit_program_button.invoke()
    root.update()
    editor = app._audit_program_window
    assert isinstance(editor, AuditProgramWindow) and editor.winfo_viewable()
    assert not editor.transient() and editor.resizable() == (1, 1)
    shell = editor.winfo_children()[0]
    assert not [w for w in shell.winfo_children() if w.winfo_class() == 'TLabel']
    assert editor.load_button.cget('text') == copy_text('audit_program.load_live')
    assert editor.save_button.cget('text') == copy_text('audit_program.save') == 'Simpan Draft Lokal'
    assert editor.post_button.cget('text') == copy_text('audit_program.post_coretax') == 'Posting KKP ke Coretax'
    assert editor.post_button.instate(['disabled'])
    expected_tabs = (
        'Detail Kasus Pemeriksaan',
        'Pemahaman Proses Bisnis Wajib Pajak',
        'Pos-pos SPT yang Akan Diperiksa',
        'General and amendment items',
        'Program Uraian Pemeriksaan',
        'Rencana Peminjaman',
        'Lampiran',
    )
    assert [editor.notebook.tab(index, 'text') for index in range(editor.notebook.index('end'))] == list(expected_tabs)
    assert editor.notebook.tab(0, 'text') == copy_text('audit_program.tab.case') == expected_tabs[0]
    assert editor.notebook.cget('style') == 'SPT.Audit.TNotebook'
    assert [button.cget('text') for button in editor._section_buttons] == list(expected_tabs)
    root.update()
    assert editor._section_sidebar.winfo_x() < editor.notebook.winfo_x()
    assert editor._section_buttons[0].cget('background') == '#dbeafe'
    assert all(str(button.cget('state')) == 'disabled'
               for button in editor._section_buttons)
    editor, _draft = _open_loaded_audit_program(root, app)
    root.update()
    assert editor._section_buttons[0].cget('foreground') == '#1d4ed8'
    editor.notebook.select(5)
    root.update()
    assert editor._section_buttons[5].cget('background') == '#dbeafe'
    assert editor._section_buttons[5].cget('foreground') == '#1d4ed8'
    assert editor._section_buttons[0].cget('background') != '#dbeafe'
    editor.notebook.select(0)
    root.update()
    attachments_tab = editor.nametowidget(editor.notebook.tabs()[6])
    assert copy_text('audit_program.section.live_lampirans') in [
        widget.cget('text') for widget in attachments_tab.winfo_children()
        if widget.winfo_class() == 'TLabel']
    xs = [button.winfo_x() for button in (
        editor.load_button, editor.template_button, editor.load_template_button, editor.sync_button)]
    assert len(set(xs)) == 4 and xs == sorted(xs)
    assert editor.fields['document_version'].get() == 'Normal'
    assert editor.fields['purpose'].get() == copy_text('audit_program.purpose.compliance')
    assert editor.fields['period_start'].get().endswith('-01')
    assert editor.fields['period_end'].get().endswith('-12')
    assert editor._snapshot().working_papers == WORKING_PAPERS
    # The working-paper selection is display-only: the disabled listbox keeps
    # the catalog default prefill identical across mouse, keyboard, virtual
    # selection and scrolling events; the loaded-subset coverage lives in
    # test_audit_program_display_only_selection_survives_gestures_on_a_loaded_subset.
    assert str(editor.paper_list.cget('state')) == 'disabled'
    editor.notebook.select(2)
    editor.paper_list.focus_set()
    root.update()
    expected = editor.paper_list.curselection()
    assert expected
    for sequence, kwargs in (
            ('<Button-1>', {}),
            ('<B1-Motion>', {}),
            ('<space>', {}),
            ('<Control-Home>', {}),
            ('<Control-End>', {}),
            ('<End>', {}),
            ('<Select>', {}),
            ('<MouseWheel>', {'delta': 120})):
        editor.paper_list.event_generate(sequence, **kwargs)
    for virtual in ('<<SelectAll>>', '<<SelectNone>>', '<<Invoke>>'):
        editor.paper_list.event_generate(virtual)
    root.update()
    assert editor.paper_list.curselection() == expected
    editor._state.begin_load()
    editor._apply_editor_state()
    for sequence, kwargs in (('<Button-1>', {}), ('<space>', {}),
                             ('<Control-Home>', {}), ('<<SelectAll>>', {})):
        editor.paper_list.event_generate(sequence, **kwargs)
    root.update()
    assert editor.paper_list.curselection() == expected
    editor._state.end_phase()
    editor._apply_editor_state()
    assert editor.period_start_entry.instate(['readonly'])
    assert editor.period_end_entry.instate(['readonly'])
    assert not root.grab_current() and not controller.active
    app.view.audit_program_button.invoke()
    assert app._audit_program_window is editor
    editor.tk.call(editor.protocol('WM_DELETE_WINDOW'))
    assert not editor.winfo_exists() and app._audit_program_window is None


def test_audit_program_disables_all_buttons_until_live_load(window):
    root, app, _controller, _ = window
    app.show_audit_program()
    root.update()
    editor = app._audit_program_window
    action_buttons = (
        editor.template_button, editor.load_template_button, editor.sync_button,
        editor.save_button, editor.post_button,
        editor.upload_attachment_button, editor.delete_attachment_button,
        editor.add_button, editor.edit_button,
        editor.remove_button, editor.duplicate_button, editor.edit_uraian_button,
        editor.document_add_button, editor.document_edit_button,
        editor.document_remove_button,
    )
    assert not editor.load_button.instate(['disabled'])
    assert all(button.instate(['disabled']) for button in action_buttons)
    assert all(str(button.cget('state')) == 'disabled'
               for button in editor._section_buttons)
    assert editor.stop_button.instate(['disabled'])

    editor, _draft = _commit_loaded_audit_draft(app, AUDIT_URL)
    root.update()
    for button in (
            editor.template_button, editor.load_template_button, editor.sync_button,
            editor.save_button, editor.post_button,
            editor.upload_attachment_button, editor.add_button,
            editor.document_add_button):
        assert button.instate(['!disabled'])
    assert all(str(button.cget('state')) == 'normal'
               for button in editor._section_buttons)
    editor._invalidate_loaded()
    root.update()
    assert all(button.instate(['disabled']) for button in action_buttons)
    assert all(str(button.cget('state')) == 'disabled'
               for button in editor._section_buttons)
    assert not editor.load_button.instate(['disabled'])


def test_audit_program_offers_only_the_supported_normal_profile(window):
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    assert tuple(editor.version_entry.cget('values')) == ('Normal',)
    assert editor.fields['document_version'].get() == 'Normal'
    assert editor.fields['purpose'].get() == (
        load_bundled_catalog()['audit_purposes']['COMPLIANCE'])


def test_audit_program_saves_template_and_enables_draft_save_after_live_load(
        window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record, load_draft,
    )

    root, app, controller, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    draft = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                       (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                'EWS_SDT_SD_TOT01_ACC01'),))
    destination = tmp_path / 'audit-program.json'
    template = tmp_path / 'audit-program-template.json'
    app.show_audit_program()
    root.update_idletasks()
    editor = app._audit_program_window
    buttons = tool_buttons(editor)
    assert buttons[copy_text('audit_program.save')].instate(['disabled'])
    assert buttons[copy_text('audit_program.save_template')].instate(['disabled'])
    assert buttons[copy_text('audit_program.load_template')].instate(['disabled'])
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft),
                                'digest': 'a' * 64, 'overlay': {},
                                'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    editor._populate(draft)
    assert buttons[copy_text('audit_program.save_template')].instate(['!disabled'])
    monkeypatch.setattr(audit_program_window.filedialog, 'asksaveasfilename', lambda **_: str(template))
    buttons[copy_text('audit_program.save_template')].invoke()
    written = json.loads(template.read_text(encoding='utf-8'))
    assert written['schema_version'] == 2
    assert written['document_version'] == {'code': 'Normal', 'caption': 'Normal'}
    assert written['working_papers'] == [
        {'code': 'WP_SDT_SD', 'caption': 'Kertas Kerja Bea Meterai'}]
    assert editor.status.get() == copy_text('audit_program.template_saved')
    assert buttons[copy_text('audit_program.save')].instate(['!disabled'])
    assert editor.post_button.instate(['!disabled'])

    written['case_url'] = url[:-1] + '2'
    template.write_text(json.dumps(written), encoding='utf-8')
    replacement = AuditDraft(case_url=url, document_version='Normal',
                             purpose='Menguji Kepatuhan',
                             period_start='2025-01', period_end='2025-12')
    editor._populate(replacement)
    monkeypatch.setattr(audit_program_window.filedialog, 'askopenfilename', lambda **_: str(template))
    buttons[copy_text('audit_program.load_template')].invoke()
    assert editor._snapshot() == draft
    assert editor.status.get() == copy_text('audit_program.template_loaded')
    assert buttons[copy_text('audit_program.save')].instate(['disabled'])
    assert buttons[copy_text('audit_program.load_template')].instate(['disabled'])

    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft),
                                'digest': 'b' * 64, 'overlay': {},
                                'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    invalid = tmp_path / 'invalid-template.json'
    invalid.write_text('{"schema_version": 1}', encoding='utf-8')
    monkeypatch.setattr(audit_program_window.filedialog, 'askopenfilename', lambda **_: str(invalid))
    buttons[copy_text('audit_program.load_template')].invoke()
    assert editor._snapshot() == draft
    assert editor.status.get() == copy_text('audit_program.error.template_load')

    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    assert buttons[copy_text('audit_program.save')].instate(['!disabled'])
    assert editor.post_button.instate(['!disabled'])
    monkeypatch.setattr(audit_program_window.filedialog, 'asksaveasfilename', lambda **_: str(destination))
    buttons[copy_text('audit_program.save')].invoke()
    assert load_draft(destination) == draft and not controller.active
    tool_buttons(editor)[copy_text('audit_program.load_live')].invoke()
    assert controller.audit_starts == [(url, 'msedge', True, '', False)]
    assert editor._load_active


def test_audit_program_stage_loaded_refuses_catalog_digest_mismatch(window):
    from spt_desktop.audit_program import draft_to_record

    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    draft = _audit_draft_from_catalog(AUDIT_URL)
    editor.fields['case_url'].set(AUDIT_URL)
    assert not editor.stage_loaded({
        'step': 'loaded', 'draft': draft_to_record(draft),
        'digest': 'a' * 64, 'overlay': {},
        'catalog_digest': '0' * 64})
    assert editor._staged_draft is None
    assert editor.status.get() == copy_text('audit_program.error.catalog')


def test_audit_program_posts_core_tax_with_confirmation(window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )
    from spt_desktop.interaction import _write_message, read_message

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    draft = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                       (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                'EWS_SDT_SD_TOT01_ACC01'),))
    controller = _audit_controller(tmp_path, url)
    controller.active = False
    controller._audit_program_save = True
    starts = []

    def start(target, browser, headless, *, account='', sync_catalog=False, save=False,
              digest=None, overlay=None):
        starts.append((target, browser, headless, account, sync_catalog, save, digest, overlay))
        controller.active = True
        controller.operation = 'audit_program'
        controller.job_id = 'synthetic-post'
        return controller.job_id

    monkeypatch.setattr(controller, 'start_audit_program', start, raising=False)
    try:
        app.show_audit_program()
        editor = app._audit_program_window
        app.controller = controller
        editor.fields['case_url'].set(url)
        assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft),
                                    'digest': 'a' * 64, 'overlay': {},
                                    'catalog_digest': _catalog_digest(editor._catalog)})
        editor.mark_staged_accepted()
        assert editor.commit_loaded()
        assert editor.post_button.instate(['!disabled'])
        assert editor.post_button.cget('text') == 'Posting KKP ke Coretax'
        editor.post_button.invoke()
        assert starts == [(url, 'msedge', True, '', False, True, 'a' * 64, {})]
        assert editor._load_active and editor._post_active
        assert editor.post_button.instate(['disabled'])
        assert app.status.get() == copy_text('audit_program.post_loading')

        prompts = []

        def confirm(title, body, **kwargs):
            prompts.append((title, body, kwargs))
            return True

        monkeypatch.setattr(audit_program_window.messagebox, 'askyesno', confirm)
        request_id = 'f' * 32
        packet = {'step': 'confirm_save', 'case_url': url,
                  'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
                  'diff': {'added': 0, 'removed': 0, 'changed': 0}}
        _write_message(tmp_path / 'jobs' / controller.job_id, controller.job_id,
                       request_id, packet)
        controller._pending_request = (controller.job_id, 'audit_program_save', request_id)
        app._on_audit_program_event({
            'job_id': controller.job_id, 'type': 'audit_program_save_required',
            'request_id': request_id, 'stage': 'audit_program_save', 'percent': 60,
            'message': copy_text('worker.audit_program.post_review')})
        assert len(prompts) == 1
        assert prompts[0][0] == 'Posting KKP ke Coretax'
        assert prompts[0][1].count(url) == 1
        assert 'Synthetic taxpayer' in prompts[0][1]
        assert '0000000000000000' in prompts[0][1]
        assert '2025-01' in prompts[0][1] and '2025-12' in prompts[0][1]
        assert prompts[0][2] == {'parent': editor, 'default': 'no'}
        reply = read_message(tmp_path / 'jobs' / controller.job_id, controller.job_id,
                             request_id, reply=True)
        assert reply == {
            'confirm': True, 'draft': draft_to_record(draft),
            'catalog_digest': _catalog_digest(editor._catalog),
        }
        assert 'audit_program_save' in controller.process.stdin.getvalue()

        app._on_audit_program_event({
            'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
            'status': 'COMPLETE', 'percent': 100, 'output': None,
            'message': copy_text('worker.audit_program.post_complete'),
            'message_code': 'audit_program.post_complete'})
        assert not editor._post_active and not editor._load_active
        assert editor.status.get() == copy_text('worker.audit_program.post_complete')
        assert editor.post_button.instate(['!disabled'])
    finally:
        controller.active = False


def test_audit_program_post_confirmation_shows_checklist_and_local_note(
        window, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS,
    )

    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    paper, other = WORKING_PAPERS[0], WORKING_PAPERS[12]
    draft = AuditDraft(
        document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12',
        working_papers=(paper, other),
        positions=(AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                 'EWS_SDT_SD_TOT01_ACC01'),),
    )
    editor._post_draft = draft
    editor._state.begin_post()
    captured = {}
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda title, body, **kwargs:
                        captured.update(title=title, body=body) or False)
    assert editor._confirm_save(
        {'diff': {'added': 0, 'removed': 0, 'changed': 0},
         'tin': '01.234.567.8-999.000', 'taxpayer': 'PT Uji'}) == {'confirm': False}
    assert editor._post_confirmed is False
    assert format_text('audit_program.post_confirm_body',
                       case_url=draft.case_url, tin='01.234.567.8-999.000',
                       taxpayer='PT Uji', period_start='2025-01',
                       period_end='2025-12', papers='; '.join(draft.working_papers),
                       positions=1) in captured['body']
    assert copy_text('audit_program.post_confirm_detail',
                     count=0, added=0, removed=0, changed=0) in captured['body']
    assert 'Detail Tujuan' in captured['body']
    assert copy_text('audit_program.post_confirm_detail_clear') not in captured['body']
    assert copy_text('audit_program.post_confirm_checklist',
                     incomplete_positions=1, empty_papers=1, empty_borrow=1) in captured['body']
    assert copy_text('audit_program.post_confirm_local') in captured['body']


def test_audit_program_post_confirmation_counts_loaded_detail_row_changes(
        window, monkeypatch):
    from dataclasses import replace

    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import AuditDetail, draft_to_record

    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    rows = (
        AuditDetail('Tujuan satu', 'Wawancara', 'Prosedur satu'),
        AuditDetail('Tujuan dua', 'Wawancara', 'Prosedur dua'),
    )
    loaded = replace(_audit_draft_from_catalog(AUDIT_URL), detail_rows=rows)
    editor.fields['case_url'].set(AUDIT_URL)
    assert editor.stage_loaded({
        'step': 'loaded', 'draft': draft_to_record(loaded),
        'digest': 'a' * 64, 'overlay': {},
        'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    root.update()
    captured = {}
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda title, body, **kwargs:
                        captured.update(title=title, body=body) or False)

    editor.details[:] = [rows[0], AuditDetail('Tujuan tiga', 'Wawancara', 'Prosedur tiga')]
    editor._post_draft = editor._snapshot()
    editor._state.begin_post()
    assert editor._confirm_save({
        'diff': {'added': 0, 'removed': 0, 'changed': 0},
        'tin': '0000000000000000', 'taxpayer': 'Synthetic taxpayer'}) == {'confirm': False}
    body = captured['body']
    assert copy_text('audit_program.post_confirm_detail',
                     count=2, added=1, removed=1, changed=0) in body
    assert copy_text('audit_program.post_confirm_detail_clear') not in body

    editor._state.end_phase()
    editor.details[:] = []
    editor._post_draft = editor._snapshot()
    editor._state.begin_post()
    assert editor._confirm_save({
        'diff': {'added': 0, 'removed': 0, 'changed': 0},
        'tin': '0000000000000000', 'taxpayer': 'Synthetic taxpayer'}) == {'confirm': False}
    body = captured['body']
    assert copy_text('audit_program.post_confirm_detail',
                     count=0, added=0, removed=2, changed=0) in body
    assert copy_text('audit_program.post_confirm_detail_clear') in body
    editor._state.end_phase()


def test_audit_program_stages_live_lampiran_delete_until_confirmed_post(
        window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import draft_to_record
    from spt_desktop.interaction import _write_message, read_message

    root, app, _, _ = window
    url = AUDIT_URL
    identity = {
        'document_number': 'SYNTHETIC-1',
        'filename': 'remove.pdf',
        'aggregate_id': '00000000-0000-4000-8000-0000000000a1',
        'fingerprint': 'b' * 64,
    }
    app.show_audit_program()
    editor = app._audit_program_window
    draft = _audit_draft_from_catalog(url)
    editor.fields['case_url'].set(url)
    assert editor.stage_loaded({
        'step': 'loaded', 'draft': draft_to_record(draft),
        'digest': 'a' * 64, 'overlay': {}, 'lampirans': [identity],
        'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    root.update()
    assert len(editor.attachment_table.get_children()) == 1
    assert editor.attachment_table.item('0', 'values') == (
        'SYNTHETIC-1', 'remove.pdf')
    assert editor.delete_attachment_button.instate(['disabled'])
    editor.attachment_table.selection_set('0')
    editor.attachment_table.event_generate('<<TreeviewSelect>>')
    root.update()
    assert editor.delete_attachment_button.instate(['!disabled'])
    editor.delete_attachment_button.invoke()
    assert editor.attachment_table.get_children() == ()
    assert editor._pending_lampiran_deletions == [identity]
    assert editor._live_lampirans == [identity]
    assert editor.status.get() == copy_text(
        'audit_program.delete_staged', count=1)

    captured = {}

    def confirm(title, body, **kwargs):
        captured['body'] = body
        return True

    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno', confirm)
    controller, process, stdin = _begin_audit_post(
        app, editor, tmp_path, url, 'synthetic-post-lampiran-delete')
    try:
        request_id = 'c' * 32
        packet = {'step': 'confirm_save', 'case_url': url,
                  'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
                  'diff': {'added': 0, 'removed': 0, 'changed': 0}}
        _write_message(tmp_path / 'jobs' / controller.job_id, controller.job_id,
                       request_id, packet)
        controller._pending_request = (
            controller.job_id, 'audit_program_save', request_id)
        app._on_audit_program_event({
            'job_id': controller.job_id, 'type': 'audit_program_save_required',
            'request_id': request_id, 'stage': 'audit_program_save', 'percent': 60,
            'message': copy_text('worker.audit_program.post_review')})
        assert copy_text('audit_program.post_confirm_lampiran', count=1) in captured['body']
        assert controller._audit_program_save_consent is True
        reply = read_message(
            tmp_path / 'jobs' / controller.job_id, controller.job_id,
            request_id, reply=True)
        assert reply['confirm'] is True
        assert reply['lampiran_deletions'] == [identity]
        assert 'audit_program_save' in stdin.getvalue()
        _finish_audit_post(controller, process, 0, terminal={
            'status': 'COMPLETE', 'percent': 100,
            'message': copy_text('worker.audit_program.post_complete'),
        })
        assert editor.status.get() == copy_text('worker.audit_program.post_complete')
        assert editor._pending_lampiran_deletions == []
        assert editor._live_lampirans == []
        assert editor.attachment_table.get_children() == ()
        assert not editor._post_active and editor._live_loaded
    finally:
        controller.active = False


def test_audit_program_blocked_staged_lampiran_post_requires_reload(window):
    from spt_desktop.audit_program import draft_to_record

    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    identity = {
        'document_number': 'SYNTHETIC-1',
        'filename': 'remove.pdf',
        'aggregate_id': '00000000-0000-4000-8000-0000000000a1',
        'fingerprint': 'b' * 64,
    }
    draft = _audit_draft_from_catalog(AUDIT_URL)
    editor.fields['case_url'].set(AUDIT_URL)
    assert editor.stage_loaded({
        'step': 'loaded', 'draft': draft_to_record(draft),
        'digest': 'a' * 64, 'overlay': {}, 'lampirans': [identity],
        'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    root.update()
    editor.attachment_table.selection_set('0')
    editor.attachment_table.event_generate('<<TreeviewSelect>>')
    root.update()
    editor.delete_attachment_button.invoke()
    assert editor._pending_lampiran_deletions == [identity]

    editor._state.begin_post()
    editor._apply_editor_state()
    editor.update_load({
        'type': 'terminal', 'status': 'BLOCKED', 'percent': 10,
        'message': copy_text('worker.audit_program.post_blocked')})
    assert not editor._live_loaded and not editor._post_active
    assert editor._pending_lampiran_deletions == []
    assert editor._live_lampirans == []
    assert editor.attachment_table.get_children() == ()
    assert editor.post_button.instate(['disabled'])
    assert editor.delete_attachment_button.instate(['disabled'])
    assert editor.save_button.instate(['disabled'])
    assert editor.load_button.instate(['!disabled'])


def test_audit_program_first_live_load_after_case_url_needs_no_discard_prompt(
        window, monkeypatch):
    from spt_desktop import audit_program_window

    root, app, controller, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(AUDIT_URL)
    monkeypatch.setattr(
        audit_program_window.messagebox, 'askyesno',
        lambda *_args, **_kwargs: pytest.fail('unexpected discard prompt'))
    editor.load_button.invoke()
    assert controller.audit_starts == [(AUDIT_URL, 'msedge', True, '', False)]


def test_audit_program_declined_post_confirmation_keeps_staged_lampiran_delete(
        window, monkeypatch):
    from spt_desktop import audit_program_window

    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    identity = {
        'document_number': 'SYNTHETIC-1',
        'filename': 'remove.pdf',
        'aggregate_id': '00000000-0000-4000-8000-0000000000a1',
        'fingerprint': 'b' * 64,
    }
    editor._pending_lampiran_deletions = [identity]
    editor._post_draft = _audit_draft_from_catalog(AUDIT_URL)
    editor._state.begin_post()
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda *_args, **_kwargs: False)
    reply = editor._confirm_save({
        'diff': {'added': 0, 'removed': 0, 'changed': 0},
        'tin': '0000000000000000', 'taxpayer': 'Synthetic taxpayer'})
    assert reply == {'confirm': False}
    assert editor._pending_lampiran_deletions == [identity]
    assert editor._post_confirmed is False
    editor._state.end_phase()
    editor._apply_editor_state()


def test_audit_program_business_tab_has_only_detail_editor_without_local_note(window):
    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    business_tab = editor.nametowidget(editor.notebook.tabs()[1])
    widgets = tuple(descendants(business_tab))
    assert editor.detail_table in widgets
    assert all(widget.winfo_class() != 'Text' for widget in widgets)
    assert not hasattr(editor, 'notes')
    assert 'audit_program.section.local_note' not in COPY
    assert 'audit_program.field.business_process' not in COPY
    assert 'audit_program.field.attachments' not in COPY
    attachments_tab = editor.nametowidget(editor.notebook.tabs()[6])
    assert all(widget.winfo_class() != 'Text'
               for widget in descendants(attachments_tab))
    assert 'audit_program.section.attachments_note' not in COPY
    labels = [str(widget.cget('text')) for widget in descendants(editor.notebook)
              if widget.winfo_class() == 'TLabel']
    assert not any(text.startswith('Unggah satu berkas') for text in labels)
    assert 'Catatan Lampiran' not in labels
    from dataclasses import replace
    legacy = replace(_audit_draft_from_catalog(AUDIT_URL),
                     business_process='Catatan lokal lama',
                     attachments='Catatan lampiran lama')
    editor._populate(legacy)
    assert editor._snapshot() == legacy


def test_audit_program_section_buttons_follow_the_busy_phase(window):
    root, app, _, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    root.update()
    buttons = editor._section_buttons
    assert buttons
    assert all(str(button.cget('state')) == 'disabled' for button in buttons)
    editor, _draft = _commit_loaded_audit_draft(app, AUDIT_URL)
    root.update()
    assert all(str(button.cget('state')) == 'normal' for button in buttons)
    for begin in (editor._state.begin_load, editor._state.begin_sync,
                  editor._state.begin_post):
        begin()
        editor._apply_editor_state()
        root.update()
        assert all(str(button.cget('state')) == 'disabled' for button in buttons)
        editor._state.end_phase()
        editor._apply_editor_state()
        root.update()
        assert all(str(button.cget('state')) == 'normal' for button in buttons)


def test_audit_program_post_partial_requires_fresh_live_load(window, tmp_path):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, draft = _commit_loaded_audit_draft(app, url)
    assert editor.post_button.instate(['!disabled'])
    editor._post_draft = draft
    editor._state.begin_post()
    editor._set_loading(True)
    editor.update_load({
        'type': 'terminal', 'stage': 'audit_program', 'status': 'PARTIAL', 'percent': 99,
        'output': None, 'message': copy_text('worker.audit_program.post_partial')})
    assert not editor._post_active and not editor._live_loaded
    assert editor.post_button.instate(['disabled'])
    assert editor.save_button.instate(['disabled'])
    assert editor.status.get() == copy_text('worker.audit_program.post_partial')


def test_audit_program_load_live_follows_background_setting(window, monkeypatch):
    from spt_desktop import audit_program_window

    root, app, controller, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.preferences['headless'] = False
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno', lambda *_args, **_kwargs: True)
    tool_buttons(editor)[copy_text('audit_program.load_live')].invoke()
    assert controller.audit_starts == [(url, 'msedge', False, '', False)]
    assert editor._load_active
    assert all(widget.instate(['disabled']) for widget in editor._case_inputs)


def test_audit_program_committed_live_load_shows_success_popup(window, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import draft_to_record

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    shown = []
    monkeypatch.setattr(
        audit_program_window.messagebox, 'showinfo',
        lambda **kwargs: shown.append(kwargs))
    # A refused commit (no staged draft) shows no popup.
    editor.update_load({'type': 'terminal', 'status': 'COMPLETE', 'message': 'x'})
    assert not shown
    # A committed live load confirms itself with the success dialog.
    draft = _audit_draft_from_catalog(url)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft),
                                'digest': 'c' * 64, 'overlay': {},
                                'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    editor.update_load({'type': 'terminal', 'status': 'COMPLETE', 'message': 'x'})
    assert len(shown) == 1
    assert shown[0]['message'] == copy_text('audit_program.load_success_popup')
    assert shown[0]['title'] == copy_text('audit_program.load_live')


def test_audit_program_sync_catalog_reloads_reference_choices(window, tmp_path):
    import copy
    from spt_desktop.audit_program_catalog import load_bundled_catalog, save_catalog

    root, app, controller, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    tool_buttons(editor)[copy_text('audit_program.sync_catalog')].invoke()
    assert controller.audit_starts == [(url, 'msedge', True, '', True)]
    assert editor._load_active and editor._sync_active
    assert tool_buttons(editor)[copy_text('audit_program.sync_catalog')].instate(['disabled'])
    assert editor.load_template_button.instate(['disabled'])

    changed = copy.deepcopy(load_bundled_catalog())
    changed['methods']['AUDIT_METHODS_01'] = 'Langsung diperbarui'
    save_catalog(app.workspace, changed)
    app._on_audit_program_event({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'COMPLETE', 'percent': 100,
        'message_code': 'audit_program.sync_complete',
        'message': copy_text('worker.audit_program.sync_complete'),
    })
    assert not editor._load_active and not editor._sync_active
    assert editor._catalog['methods']['AUDIT_METHODS_01'] == 'Langsung diperbarui'
    assert editor.status.get() == copy_text('audit_program.sync_complete')
    assert tool_buttons(editor)[copy_text('audit_program.sync_catalog')].instate(['!disabled'])


def _audit_catalog_with_changes():
    import copy
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    entries = copy.deepcopy(load_bundled_catalog())
    entries['working_papers']['WP_ICT_CI_GTS'] = 'Kertas Kerja Umum Sintetis'
    entries['return_sheet_types']['ICT_RCITR'] = 'SPT Badan Sintetis'
    entries['methods']['AUDIT_METHODS_01'] = 'Metode Sintetis'
    entries['techniques']['AUDIT_TECHNIQUES_14'] = 'Teknik Sintetis'
    return entries


def _audit_draft_from_catalog(url):
    from spt_desktop.audit_program import AuditDraft, AuditPosition
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    catalog = load_bundled_catalog()
    paper = catalog['working_papers']['WP_ICT_CI_GTS']
    return AuditDraft(
        case_url=url,
        document_version=catalog['document_versions']['Normal'],
        purpose=catalog['audit_purposes']['COMPLIANCE'],
        period_start='2025-01', period_end='2025-12',
        working_papers=(paper,),
        positions=(AuditPosition(
            paper, catalog['return_sheet_types']['ICT_RCITR'],
            'EWS_ICT_CI_GTS_TOT01_ACC01',
            method=catalog['methods']['AUDIT_METHODS_01'],
            technique=catalog['techniques']['AUDIT_TECHNIQUES_14'],
        ),),
    )


def _commit_loaded_audit_draft(app, url):
    from spt_desktop.audit_program import draft_to_record

    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    draft = _audit_draft_from_catalog(url)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft),
                                'digest': 'a' * 64, 'overlay': {},
                                'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    return editor, draft


def _open_loaded_audit_program(root, app, *, url=AUDIT_URL):
    """Open the editor and commit a valid live-loaded draft with all papers."""
    from dataclasses import replace

    from spt_desktop.audit_program import WORKING_PAPERS, draft_to_record

    app.show_audit_program()
    root.update()
    editor = app._audit_program_window
    draft = replace(
        _audit_draft_from_catalog(url), working_papers=tuple(WORKING_PAPERS))
    editor.fields['case_url'].set(url)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft),
                                'digest': 'a' * 64, 'overlay': {},
                                'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    editor.positions[:] = []
    editor._show_positions()
    editor._baseline = editor._snapshot()
    return editor, draft


def test_audit_program_display_only_selection_survives_gestures_on_a_loaded_subset(window):
    root, app, _controller, _messages = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    root.update()
    editor, draft = _commit_loaded_audit_draft(app, url)
    root.update()
    # The proven selection is the loaded record's own nonempty subset (one
    # paper), not the all-14 catalog default: <<SelectAll>> widening is
    # therefore detectable.
    assert draft.working_papers == ('Kertas Kerja PPh Badan Sektor Umum, '
                                    'Perdagangan, dan Jasa',)
    assert str(editor.paper_list.cget('state')) == 'disabled'
    editor.notebook.select(2)
    editor.paper_list.focus_set()
    root.update()
    assert root.focus_get() is editor.paper_list
    expected = editor.paper_list.curselection()
    assert len(expected) == 1
    assert editor.paper_list.get(expected[0]) == draft.working_papers[0]
    assert editor._snapshot().working_papers == draft.working_papers
    for sequence, kwargs in (
            ('<Button-1>', {}),
            ('<B1-Motion>', {}),
            ('<space>', {}),
            ('<Control-Home>', {}),
            ('<Control-End>', {}),
            ('<End>', {}),
            ('<Select>', {}),
            ('<MouseWheel>', {'delta': 120})):
        editor.paper_list.event_generate(sequence, **kwargs)
    for virtual in ('<<SelectAll>>', '<<SelectNone>>', '<<Invoke>>'):
        editor.paper_list.event_generate(virtual)
    root.update()
    assert editor.paper_list.curselection() == expected
    assert editor._snapshot().working_papers == draft.working_papers
    # The same immutability holds in a busy phase.
    editor._state.begin_load()
    editor._apply_editor_state()
    assert editor.position_table.instate(['disabled'])
    for sequence, kwargs in (('<Button-1>', {}), ('<space>', {}),
                             ('<Control-Home>', {}), ('<<SelectAll>>', {})):
        editor.paper_list.event_generate(sequence, **kwargs)
    root.update()
    assert editor.paper_list.curselection() == expected
    assert editor._snapshot().working_papers == draft.working_papers
    editor._state.end_phase()
    editor._apply_editor_state()
    assert not editor.position_table.instate(['disabled'])
    # A programmatic rebuild (the guarded helper) restores the same subset.
    editor._populate(draft)
    root.update()
    assert editor.paper_list.curselection() == expected
    assert editor._snapshot().working_papers == draft.working_papers


def test_audit_program_blank_record_stages_catalog_default_without_automatic_post(window):
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, controller, _messages = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    root.update()
    editor = app._audit_program_window
    # A blank inbound record: no working papers, no positions.
    blank = AuditDraft(
        case_url=url,
        document_version='Normal',
        purpose=copy_text('audit_program.purpose.compliance'),
        period_start='2025-01', period_end='2025-12',
        working_papers=(), positions=(),
    )
    blank_digest = 'b' * 64
    blank_record = draft_to_record(blank, require_positions=False,
                                   require_papers=False)
    assert editor.stage_loaded({'step': 'loaded', 'draft': blank_record,
                                'digest': blank_digest, 'overlay': {},
                                'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    root.update()
    # The new-program workflow shows the documented catalog default prefill.
    assert editor._snapshot().working_papers == WORKING_PAPERS
    assert tuple(editor.paper_list.get(index)
                 for index in editor.paper_list.curselection()) == WORKING_PAPERS
    assert str(editor.paper_list.cget('state')) == 'disabled'
    # A valid new position makes the draft postable in principle.
    editor.positions[:] = [AuditPosition(
        WORKING_PAPERS[0], 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01')]
    editor._show_positions()
    root.update()
    assert editor._snapshot().positions
    # The stale-write digest stays bound to the original empty record, and
    # nothing posts automatically: the post action exists but no post draft
    # was produced, so the operator still runs the controlled first-Simpan gate.
    assert editor._loaded_digest == blank_digest
    assert editor.save_button.instate(['!disabled'])
    assert editor._post_draft is None
    assert not controller.audit_starts


def _begin_audit_post(app, editor, tmp_path, url, job_id):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController

    stdin = io.StringIO()
    process = SimpleNamespace(poll=lambda: None, returncode=None, stdin=stdin,
                              stdout=None, stderr=None)
    controller = JobController(tmp_path, lambda event: app._on_audit_program_event(event))
    app.controller = controller

    def start_save(case_url, digest, overlay):
        controller.active = True
        controller.operation = 'audit_program'
        controller.job_id = job_id
        controller.process = process
        controller._audit_program_case = (case_url, case_url.rsplit('/', 1)[-1].lower())
        controller._audit_program_save = True
        controller._audit_program_save_consent = False
        controller._percent = 60
        controller._cancel.clear()
        controller._terminal = None
        controller._pending_request = None
        controller._seen_requests.clear()
        controller._readers = []
        return job_id

    editor._start_save = start_save
    editor.post_button.invoke()
    assert controller.active and editor._post_active and editor._load_active
    return controller, process, stdin


def _confirm_audit_post(app, editor, controller, tmp_path, url, request_id, stdin, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.interaction import _write_message

    packet = {'step': 'confirm_save', 'case_url': url,
              'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
              'diff': {'added': 0, 'removed': 0, 'changed': 0}}
    _write_message(tmp_path / 'jobs' / controller.job_id, controller.job_id,
                   request_id, packet)
    controller._pending_request = (controller.job_id, 'audit_program_save', request_id)
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda *_args, **_kwargs: True)
    app._on_audit_program_event({
        'job_id': controller.job_id, 'type': 'audit_program_save_required',
        'request_id': request_id, 'stage': 'audit_program_save', 'percent': 60,
        'message': copy_text('worker.audit_program.post_review')})
    assert controller._audit_program_save_consent is True
    assert editor._post_confirmed is True
    assert 'audit_program_save' in stdin.getvalue()


def _finish_audit_post(controller, process, exit_code, terminal=None):
    if terminal is not None:
        controller._enqueue({'job_id': controller.job_id, 'type': 'terminal',
                             'stage': 'audit_program', 'output': None, **terminal})
    process.poll = lambda: exit_code
    process.returncode = exit_code
    controller.poll()
    assert not controller.active


@pytest.mark.parametrize(('worker_status', 'exit_code', 'worker_message'), [
    ('PARTIAL', 2, 'worker.audit_program.post_partial'),
    ('CANCELLED', 4, 'worker.audit_program.post_cancelled'),
])
def test_audit_program_stop_after_confirmed_post_requires_fresh_load(
        window, tmp_path, monkeypatch, worker_status, exit_code, worker_message):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    job_id = f'synthetic-post-stop-{worker_status.lower()}'
    controller, process, stdin = _begin_audit_post(app, editor, tmp_path, url, job_id)
    try:
        _confirm_audit_post(app, editor, controller, tmp_path, url, 'c' * 32,
                            stdin, monkeypatch)
        assert controller.stop() is True
        _finish_audit_post(controller, process, exit_code, terminal={
            'status': worker_status,
            'percent': 99 if worker_status == 'PARTIAL' else 10,
            'message': copy_text(worker_message),
        })
        assert editor.status.get() == copy_text('worker.audit_program.post_partial')
        assert not editor._post_active and not editor._live_loaded
        assert editor.post_button.instate(['disabled'])
        assert editor.save_button.instate(['disabled'])
    finally:
        controller.active = False


def test_audit_program_stop_before_confirmation_remains_retryable(
        window, tmp_path, monkeypatch):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    controller, process, stdin = _begin_audit_post(
        app, editor, tmp_path, url, 'synthetic-post-declined-stop')
    try:
        assert controller.stop() is True
        _finish_audit_post(controller, process, 4, terminal={
            'status': 'CANCELLED', 'percent': 10,
            'message': copy_text('worker.audit_program.post_cancelled'),
        })
        assert editor.status.get() == copy_text('worker.audit_program.post_cancelled')
        assert not editor._post_active and editor._live_loaded
        assert editor.post_button.instate(['!disabled'])
    finally:
        controller.active = False


@pytest.mark.parametrize('cancel', [False, True])
def test_audit_program_lost_terminal_after_confirmed_post_requires_fresh_load(
        window, tmp_path, monkeypatch, cancel):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    controller, process, stdin = _begin_audit_post(
        app, editor, tmp_path, url, f'synthetic-post-lost-{cancel}')
    try:
        _confirm_audit_post(app, editor, controller, tmp_path, url, 'd' * 32,
                            stdin, monkeypatch)
        if cancel:
            assert controller.stop() is True
        _finish_audit_post(controller, process, 1)
        assert editor.status.get() == copy_text('worker.audit_program.post_partial')
        assert not editor._post_active and not editor._live_loaded
        assert editor.post_button.instate(['disabled'])
        assert editor.save_button.instate(['disabled'])
    finally:
        controller.active = False


def test_audit_program_confirmed_post_error_without_stop_requires_fresh_load(
        window, tmp_path, monkeypatch):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    controller, process, stdin = _begin_audit_post(
        app, editor, tmp_path, url, 'synthetic-post-error')
    try:
        _confirm_audit_post(app, editor, controller, tmp_path, url, 'f' * 32,
                            stdin, monkeypatch)
        _finish_audit_post(controller, process, 1, terminal={
            'status': 'ERROR', 'percent': 10,
            'message': copy_text('worker.audit_program.post_error'),
            'message_code': 'audit_program.post_error',
        })
        assert editor.status.get() == copy_text('worker.audit_program.post_partial')
        assert not editor._post_active and not editor._live_loaded
        assert editor.post_button.instate(['disabled'])
        assert editor.save_button.instate(['disabled'])
    finally:
        controller.active = False


def test_audit_program_late_stop_after_confirmed_complete_preserves_result(
        window, tmp_path, monkeypatch):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, draft = _commit_loaded_audit_draft(app, url)
    controller, process, stdin = _begin_audit_post(
        app, editor, tmp_path, url, 'synthetic-post-complete')
    try:
        _confirm_audit_post(app, editor, controller, tmp_path, url, 'e' * 32,
                            stdin, monkeypatch)
        controller._enqueue({
            'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
            'status': 'COMPLETE', 'percent': 100, 'output': None,
            'message': copy_text('worker.audit_program.post_complete'),
        })
        assert controller.stop() is True
        process.poll = lambda: 0
        process.returncode = 0
        controller.poll()
        assert not controller.active and not editor._post_active
        assert editor._live_loaded and editor._snapshot() == draft
        assert editor.status.get() == copy_text('worker.audit_program.post_complete')
        assert editor.post_button.instate(['!disabled'])
    finally:
        controller.active = False


def test_audit_program_defaults_choose_normal_code_when_reordered(window):
    import copy
    from spt_desktop.audit_program_catalog import load_bundled_catalog, save_catalog

    root, app, _, _ = window
    reordered = copy.deepcopy(load_bundled_catalog())
    versions = reordered['document_versions']
    reordered['document_versions'] = {
        'Perubahan': versions['Perubahan'],
        'Perubahan Selanjutnya': versions['Perubahan Selanjutnya'],
        'Normal': versions['Normal'],
    }
    save_catalog(app.workspace, reordered)
    app.show_audit_program()
    editor = app._audit_program_window
    assert editor.fields['document_version'].get() == 'Normal'
    assert editor.fields['purpose'].get() == reordered['audit_purposes']['COMPLIANCE']


def _paper_list_items(editor):
    return tuple(editor.paper_list.get(index) for index in range(editor.paper_list.size()))


def test_audit_program_catalog_set_catalog_reconciles_renamed_captions_by_code(window):
    from spt_desktop.audit_program import validate_draft

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    changed = _audit_catalog_with_changes()
    assert editor.set_catalog(changed)
    snapshot = editor._snapshot()
    assert _paper_list_items(editor) == tuple(changed['working_papers'].values())
    assert snapshot.working_papers == ('Kertas Kerja Umum Sintetis',)
    assert snapshot.positions[0].working_paper == 'Kertas Kerja Umum Sintetis'
    assert snapshot.positions[0].return_type == 'SPT Badan Sintetis'
    assert snapshot.positions[0].method == 'Metode Sintetis'
    assert snapshot.positions[0].technique == 'Teknik Sintetis'
    assert snapshot.document_version == changed['document_versions']['Normal']
    assert snapshot.purpose == changed['audit_purposes']['COMPLIANCE']
    assert snapshot == editor._baseline
    assert editor._live_loaded and editor.save_button.instate(['!disabled'])
    validate_draft(snapshot, catalog=changed)


def test_audit_program_catalog_set_catalog_reconciles_reordered_and_swapped_codes(window):
    import copy
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    old = load_bundled_catalog()
    changed = copy.deepcopy(old)
    papers = list(changed['working_papers'].items())
    changed['working_papers'] = dict(reversed(papers))
    versions = changed['document_versions']
    changed['document_versions'] = {
        'Perubahan': versions['Perubahan'],
        'Normal': versions['Normal'],
    }
    old_caption = old['working_papers']['WP_ICT_CI_GTS']
    other_caption = old['working_papers']['WP_VAT_VAT']
    changed['working_papers']['WP_ICT_CI_GTS'] = other_caption
    changed['working_papers']['WP_VAT_VAT'] = old_caption
    assert editor.set_catalog(changed)
    snapshot = editor._snapshot()
    assert _paper_list_items(editor) == tuple(changed['working_papers'].values())
    assert tuple(editor.paper_list.get(index)
                 for index in editor.paper_list.curselection()) == (other_caption,)
    assert snapshot.working_papers == (other_caption,)
    assert snapshot.document_version == 'Normal'
    assert snapshot.positions[0].working_paper == other_caption


def test_audit_program_catalog_set_catalog_refuses_removed_selected_code(window):
    import copy
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    before = editor._snapshot()
    previous_catalog = editor._draft_catalog
    removed = copy.deepcopy(load_bundled_catalog())
    del removed['working_papers']['WP_ICT_CI_GTS']
    assert editor.set_catalog(removed) is False
    assert editor._catalog is removed
    assert editor._draft_catalog is previous_catalog
    assert editor._catalog_recovery
    assert editor._snapshot() == before
    assert not editor._live_loaded and editor.save_button.instate(['disabled'])
    assert editor.status.get() == copy_text('audit_program.catalog_recovery')


def _audit_draft_with_catalog(url, catalog):
    from spt_desktop.audit_program import AuditDraft, AuditPosition

    paper = next(iter(catalog['working_papers'].values()))
    return AuditDraft(
        case_url=url,
        document_version=catalog['document_versions']['Normal'],
        purpose=catalog['audit_purposes']['COMPLIANCE'],
        period_start='2025-01', period_end='2025-12',
        working_papers=(paper,),
        positions=(AuditPosition(
            paper, next(iter(catalog['return_sheet_types'].values())),
            'EWS_SDT_SD_TOT01_ACC01',
            method=next(iter(catalog['methods'].values())),
            technique=next(iter(catalog['techniques'].values())),
        ),),
    )


def test_audit_program_catalog_recovery_confirms_before_live_load(window, monkeypatch):
    import copy
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import draft_to_record
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    root, app, controller, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _ = _commit_loaded_audit_draft(app, url)
    previous = editor._snapshot()
    previous_catalog = editor._draft_catalog
    removed = copy.deepcopy(load_bundled_catalog())
    old_caption = removed['working_papers']['WP_ICT_CI_GTS']
    del removed['working_papers']['WP_ICT_CI_GTS']
    removed['working_papers']['WP_VAT_VAT'] = old_caption
    assert editor.set_catalog(removed) is False
    assert editor._catalog is removed
    assert editor._draft_catalog is previous_catalog
    assert editor.set_catalog(removed) is False
    assert editor._catalog is removed
    assert editor._draft_catalog is previous_catalog
    assert editor._catalog_recovery
    assert editor._snapshot() == previous
    assert editor.status.get() == copy_text('audit_program.catalog_recovery')
    assert editor.template_button.instate(['disabled'])
    assert editor.load_template_button.instate(['disabled'])
    assert editor.sync_button.instate(['disabled'])
    assert editor.add_button.instate(['disabled'])
    assert editor.edit_button.instate(['disabled'])
    assert editor.remove_button.instate(['disabled'])
    editor.position_table.selection_set('0')
    editor.position_table.event_generate('<<TreeviewSelect>>')
    root.update()
    assert editor.edit_button.instate(['disabled'])
    assert editor.remove_button.instate(['disabled'])
    editor._sync_catalog()
    assert not controller.audit_starts
    prompts = []
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args[1]) or False)
    editor._load_live()
    assert prompts == [copy_text('audit_program.catalog_confirm')]
    assert not controller.audit_starts
    assert editor._snapshot() == previous
    assert editor._catalog_recovery
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda *args, **kwargs: True)
    editor._load_live()
    assert controller.audit_starts == [(url, 'msedge', True, '', False)]
    assert editor._load_active
    assert editor._snapshot() == previous
    editor.update_load({'type': 'terminal', 'status': 'BLOCKED', 'message': 'Synthetic'})
    assert editor._catalog_recovery
    assert editor._snapshot() == previous
    assert not editor._load_active
    assert editor.save_button.instate(['disabled'])
    controller.active = False
    editor._load_live()
    assert len(controller.audit_starts) == 2
    assert editor._load_active
    assert editor._snapshot() == previous
    replacement = _audit_draft_with_catalog(url, removed)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(replacement)})
    editor.mark_staged_accepted()
    editor.update_load({'type': 'terminal', 'status': 'COMPLETE', 'message': 'Synthetic'})
    assert not editor._load_active
    assert not editor._catalog_recovery
    assert editor._snapshot() == replacement
    assert _paper_list_items(editor) == tuple(removed['working_papers'].values())
    assert editor._live_loaded
    assert editor.save_button.instate(['!disabled'])
    controller.active = False


def test_audit_program_presents_loaded_live_packet(window, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDocument, AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, controller, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    draft = AuditDraft(
        url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
        (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                 'EWS_SDT_SD_TOT01_ACC01'),),
        documents_to_borrow=(AuditDocument('Dokumen live sintetis', 'Keterangan live'),),
    )
    app.show_audit_program()
    editor = app._audit_program_window
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno', lambda *_args, **_kwargs: True)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(draft)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    assert editor._snapshot() == draft
    assert tuple(editor.document_table.item('0', 'values')) == (
        'Dokumen live sintetis', 'Keterangan live')
    assert editor.status.get() == copy_text('audit_program.loaded_live')
    assert tool_buttons(editor)[copy_text('audit_program.save')].instate(['!disabled'])


def _audit_controller(tmp_path, url):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController

    controller = JobController(tmp_path, lambda _event: None)
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = 'synthetic-audit'
    controller.process = SimpleNamespace(poll=lambda: None, stdin=io.StringIO())
    controller._audit_program_case = (url, url.rsplit('/', 1)[-1].lower())
    return controller


def _audit_request(tmp_path, controller, draft, request_id):
    from spt_desktop.audit_program import draft_to_record
    from spt_desktop.interaction import _write_message

    packet = {'step': 'loaded',
              'draft': draft_to_record(draft, require_positions=False, require_papers=False)}
    _write_message(tmp_path / 'jobs' / controller.job_id, controller.job_id, request_id, packet)
    controller._pending_request = (controller.job_id, 'audit_program', request_id)
    return {'job_id': controller.job_id, 'type': 'audit_program_required',
            'request_id': request_id}


def test_audit_program_live_load_stages_then_commits_on_complete(window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import AuditDraft, AuditPosition, WORKING_PAPERS

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    loaded = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                        (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                 'EWS_SDT_SD_TOT01_ACC01'),))
    controller = _audit_controller(tmp_path, url)
    try:
        app.show_audit_program()
        editor = app._audit_program_window
        app.controller = controller
        editor.fields['case_url'].set(url)
        editor.discard_staged()
        editor._load_start_snapshot = editor._snapshot()
        editor._set_loading(True)
        monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                            lambda *_args, **_kwargs: pytest.fail('duplicate discard prompt'))
        event = _audit_request(tmp_path, controller, loaded, 'c' * 32)
        app._on_audit_program_event(event)
        assert editor._staged_draft == loaded
        assert editor._staged_accepted
        assert editor._snapshot() != loaded
        assert not editor._live_loaded
        assert all(widget.instate(['disabled']) for widget in editor._case_inputs)
        app._on_audit_program_event({'job_id': controller.job_id, 'type': 'terminal',
                                     'status': 'COMPLETE', 'message': 'Synthetic complete'})
        assert editor._snapshot() == loaded
        assert editor._live_loaded
        assert editor._loaded_case_url == url
        assert editor.save_button.instate(['!disabled'])
        assert all(widget.instate(['!disabled']) for widget in editor._case_inputs)
    finally:
        controller.active = False


def test_audit_program_mapping_failure_allows_sync_then_reload(window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import AuditDraft, AuditPosition, draft_to_record
    from spt_desktop.audit_program_catalog import load_bundled_catalog, save_catalog
    from spt_desktop.controller import parse_event

    root, app, controller, _ = window
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(AUDIT_URL)
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda *_args, **_kwargs: True)
    blocking_buttons = (
        editor.template_button, editor.load_template_button,
        editor.save_button, editor.post_button, editor.upload_attachment_button,
        editor.delete_attachment_button,
        editor.add_button, editor.edit_button, editor.remove_button,
        editor.duplicate_button, editor.edit_uraian_button,
        editor.document_add_button, editor.document_edit_button,
        editor.document_remove_button,
    )

    editor.load_button.invoke()
    assert controller.audit_starts == [(AUDIT_URL, 'msedge', True, '', False)]
    assert editor._load_active
    mapping_message = copy_text('worker.audit_program.mapping_blocked')
    terminal = {
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'BLOCKED', 'percent': 10, 'output': None,
        'message': mapping_message, 'message_code': 'audit_program.mapping_blocked',
    }
    parsed = parse_event(json.dumps(terminal), controller.job_id,
                         operation='audit_program')
    assert parsed is not None
    controller.active = False
    app._on_audit_program_event(parsed)
    assert not editor._load_active
    assert editor._mapping_recovery and not editor._live_loaded
    assert editor.status.get() == mapping_message
    assert not editor.load_button.instate(['disabled'])
    assert not editor.sync_button.instate(['disabled'])
    assert all(button.instate(['disabled']) for button in blocking_buttons)
    assert all(str(button.cget('state')) == 'disabled'
               for button in editor._section_buttons)

    editor.sync_button.invoke()
    assert controller.audit_starts[-1] == (AUDIT_URL, 'msedge', True, '', True)
    assert editor._sync_active and editor._load_active
    assert editor.sync_button.instate(['disabled'])
    changed = copy.deepcopy(load_bundled_catalog())
    changed['methods']['AUDIT_METHODS_99'] = 'Metode Baru Sintetis'
    save_catalog(app.workspace, changed)
    controller.active = False
    app._on_audit_program_event({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'COMPLETE', 'percent': 100, 'output': None,
        'message_code': 'audit_program.sync_complete',
        'message': copy_text('worker.audit_program.sync_complete'),
    })
    assert not editor._sync_active and not editor._mapping_recovery
    assert not editor._live_loaded
    assert editor._catalog['methods']['AUDIT_METHODS_99'] == 'Metode Baru Sintetis'
    assert editor.sync_button.instate(['disabled'])
    assert all(button.instate(['disabled']) for button in blocking_buttons)

    editor.load_button.invoke()
    assert controller.audit_starts[-1] == (AUDIT_URL, 'msedge', True, '', False)
    assert editor._load_active
    paper = changed['working_papers']['WP_ICT_CI_GTS']
    draft = AuditDraft(
        AUDIT_URL, changed['document_versions']['Normal'],
        changed['audit_purposes']['COMPLIANCE'], '2025-01', '2025-12',
        (paper,), (AuditPosition(
            paper, changed['return_sheet_types']['ICT_RCITR'],
            'EWS_ICT_CI_GTS_TOT01_ACC01',
            method=changed['methods']['AUDIT_METHODS_99'],
            technique=changed['techniques']['AUDIT_TECHNIQUES_14'],
        ),))
    assert editor.stage_loaded({
        'step': 'loaded', 'draft': draft_to_record(draft, catalog=changed),
        'digest': 'a' * 64, 'overlay': {},
        'catalog_digest': _catalog_digest(changed),
    })
    editor.mark_staged_accepted()
    app._on_audit_program_event({
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'COMPLETE', 'percent': 100, 'output': None,
        'message_code': 'audit_program.complete',
        'message': copy_text('worker.audit_program.complete'),
    })
    assert editor._live_loaded and not editor._mapping_recovery
    assert editor._snapshot() == draft
    assert editor.post_button.instate(['!disabled'])
    assert editor.sync_button.instate(['!disabled'])


def test_audit_program_live_load_failure_preserves_previous_draft(window, tmp_path):
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    previous = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2024-01', '2024-12',
                          (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                   'EWS_SDT_SD_TOT01_ACC01'),))
    replacement = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                             (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                      'EWS_SDT_SD_TOT01_ACC01'),))
    controller = _audit_controller(tmp_path, url)
    try:
        app.show_audit_program()
        editor = app._audit_program_window
        app.controller = controller
        editor.fields['case_url'].set(url)
        assert editor.stage_loaded({'step': 'loaded',
                                    'draft': draft_to_record(previous, require_positions=False,
                                                             require_papers=False)})
        editor.mark_staged_accepted()
        assert editor.commit_loaded()
        editor.discard_staged()
        editor._load_start_snapshot = editor._snapshot()
        editor._set_loading(True)
        event = _audit_request(tmp_path, controller, replacement, 'd' * 32)
        app._on_audit_program_event(event)
        assert editor._staged_draft == replacement
        app._on_audit_program_event({'job_id': controller.job_id, 'type': 'terminal',
                                     'status': 'BLOCKED', 'message': 'Synthetic blocked'})
        assert editor._snapshot() == previous
        assert editor._live_loaded
        assert editor.save_button.instate(['!disabled'])
        assert editor.post_button.instate(['!disabled'])
        assert editor.sync_button.instate(['!disabled'])
    finally:
        controller.active = False


def test_audit_program_receipt_failure_preserves_previous_draft(window, tmp_path, monkeypatch):
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    previous = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2024-01', '2024-12',
                          (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                   'EWS_SDT_SD_TOT01_ACC01'),))
    replacement = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                             (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                      'EWS_SDT_SD_TOT01_ACC01'),))
    controller = _audit_controller(tmp_path, url)
    try:
        app.show_audit_program()
        editor = app._audit_program_window
        app.controller = controller
        editor.fields['case_url'].set(url)
        assert editor.stage_loaded({'step': 'loaded',
                                    'draft': draft_to_record(previous, require_positions=False,
                                                             require_papers=False)})
        editor.mark_staged_accepted()
        assert editor.commit_loaded()
        editor.discard_staged()
        editor._load_start_snapshot = editor._snapshot()
        editor._set_loading(True)
        event = _audit_request(tmp_path, controller, replacement, 'e' * 32)
        monkeypatch.setattr(controller, 'respond', lambda *_args: False)
        app._on_audit_program_event(event)
        assert editor._staged_draft is None
        assert editor._snapshot() == previous
        assert editor._live_loaded
        app._on_audit_program_event({'job_id': controller.job_id, 'type': 'terminal',
                                     'status': 'CANCELLED', 'message': 'Synthetic cancelled'})
        assert not editor._load_active
    finally:
        controller.active = False


def test_audit_program_invalid_packet_preserves_previous_draft(window, tmp_path):
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    other_url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
                 '00000000-0000-4000-8000-000000000002')
    paper = WORKING_PAPERS[0]
    previous = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2024-01', '2024-12',
                          (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                   'EWS_SDT_SD_TOT01_ACC01'),))
    wrong_case = AuditDraft(other_url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                            (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                     'EWS_SDT_SD_TOT01_ACC01'),))
    controller = _audit_controller(tmp_path, url)
    try:
        app.show_audit_program()
        editor = app._audit_program_window
        app.controller = controller
        editor.fields['case_url'].set(url)
        assert editor.stage_loaded({'step': 'loaded',
                                    'draft': draft_to_record(previous, require_positions=False,
                                                             require_papers=False)})
        editor.mark_staged_accepted()
        assert editor.commit_loaded()
        editor.discard_staged()
        editor._load_start_snapshot = editor._snapshot()
        editor._set_loading(True)
        event = _audit_request(tmp_path, controller, wrong_case, 'f' * 32)
        app._on_audit_program_event(event)
        assert editor._staged_draft is None
        assert editor._snapshot() == previous
        assert editor._live_loaded
        assert controller._cancel.is_set()
        app._on_audit_program_event({'job_id': controller.job_id, 'type': 'terminal',
                                     'status': 'CANCELLED', 'message': 'Synthetic cancelled'})
        assert not editor._load_active
    finally:
        controller.active = False


def _real_audit_controller(tmp_path, app, url, job_id):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController

    stdin = io.StringIO()
    process = SimpleNamespace(poll=lambda: None, returncode=None, stdin=stdin,
                              stdout=None, stderr=None)
    controller = JobController(tmp_path, lambda _event: None)
    controller.on_event = app.on_event
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller.process = process
    controller._audit_program_case = (url, url.rsplit('/', 1)[-1].lower())
    return controller, process, stdin


def test_audit_program_late_refused_stop_during_cleanup_commits_and_saves_draft(
        window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record, load_draft,
    )
    from spt_desktop.controller import parse_event

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    previous = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2024-01', '2024-12',
                          (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                   'EWS_SDT_SD_TOT01_ACC01'),))
    loaded = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                        (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                 'EWS_SDT_SD_TOT01_ACC01'),))
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(previous)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    controller, process, stdin = _real_audit_controller(
        tmp_path, app, url, 'synthetic-audit-late')
    app.controller = controller
    editor.discard_staged()
    editor._load_start_snapshot = editor._snapshot()
    editor._set_loading(True)
    request_id = 'a' * 32
    event = _audit_request(tmp_path, controller, loaded, request_id)
    app._on_audit_program_event(event)
    assert editor._staged_draft == loaded and editor._staged_accepted
    assert (tmp_path / 'jobs' / controller.job_id
            / f'.interaction-{request_id}.reply.json').is_file()

    terminal = {
        'job_id': controller.job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'COMPLETE', 'percent': 100, 'output': None,
        'message_code': 'audit_program.complete',
        'message': copy_text('worker.audit_program.complete'),
    }
    parsed = parse_event(json.dumps(terminal), controller.job_id, operation='audit_program')
    assert parsed is not None
    controller._enqueue(parsed)
    process.poll = lambda: 0
    process.returncode = 0

    class PendingReader:
        def is_alive(self):
            return True

    controller._readers = [PendingReader()]
    controller.poll()
    assert controller.active and editor._staged_draft == loaded
    reply_input = stdin.getvalue()
    assert json.loads(reply_input) == {
        'job_id': controller.job_id, 'command': 'audit_program',
        'request_id': request_id}
    editor.stop_button.invoke()
    assert not controller._cancel.is_set() and stdin.getvalue() == reply_input
    assert editor.status.get() != copy_text('audit_program.stopping')
    assert editor._staged_draft == loaded and editor._staged_accepted

    controller._readers = []
    controller.poll()
    assert not controller.active and not editor._load_active
    assert editor._snapshot() == loaded and editor._live_loaded
    assert editor.status.get() == copy_text('audit_program.loaded_live')
    assert app.status.get() == copy_text('audit_program.loaded_live')

    destination = tmp_path / 'audit-program.json'
    monkeypatch.setattr(audit_program_window.filedialog, 'asksaveasfilename',
                        lambda **_kwargs: str(destination))
    tool_buttons(editor)[copy_text('audit_program.save')].invoke()
    assert load_draft(destination) == loaded


def test_audit_program_early_accepted_stop_discards_staged_and_keeps_previous_draft(
        window, tmp_path):
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    previous = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2024-01', '2024-12',
                          (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                   'EWS_SDT_SD_TOT01_ACC01'),))
    loaded = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                        (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                 'EWS_SDT_SD_TOT01_ACC01'),))
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(previous)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    controller, process, stdin = _real_audit_controller(
        tmp_path, app, url, 'synthetic-audit-early')
    app.controller = controller
    editor.discard_staged()
    editor._load_start_snapshot = editor._snapshot()
    editor._set_loading(True)
    event = _audit_request(tmp_path, controller, loaded, 'b' * 32)
    app._on_audit_program_event(event)
    assert editor._staged_draft == loaded and editor._staged_accepted

    editor.stop_button.invoke()
    assert controller._cancel.is_set()
    lines = [json.loads(line) for line in stdin.getvalue().splitlines()]
    assert lines == [
        {'job_id': controller.job_id, 'command': 'audit_program',
         'request_id': 'b' * 32},
        {'command': 'stop', 'job_id': controller.job_id},
    ]
    assert editor.status.get() == copy_text('audit_program.stopping')
    assert editor._staged_draft is None and not editor._staged_accepted
    assert editor._snapshot() == previous

    process.poll = lambda: 4
    process.returncode = 4
    controller._finish(4)
    assert not controller.active and not editor._load_active
    assert editor._snapshot() == previous and editor._live_loaded
    assert editor.status.get() == copy_text('worker.audit_program.cancelled')
    assert editor.save_button.instate(['!disabled'])


def test_audit_program_ineffective_stop_callback_preserves_staged_draft(window):
    from spt_desktop.audit_program import draft_to_record

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    loaded = _audit_draft_from_catalog(url)
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    editor._load_start_snapshot = editor._snapshot()
    editor._set_loading(True)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(loaded)})
    editor.mark_staged_accepted()
    assert editor._stop_loading() is False
    assert editor._staged_draft == loaded and editor._staged_accepted
    editor._stop_load = None
    assert editor._stop_loading() is False
    assert editor._staged_draft == loaded and editor._staged_accepted


def test_audit_program_refused_local_commit_reports_failure_in_editor_and_main(
        window, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import draft_to_record

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    loaded = _audit_draft_from_catalog(url)
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    editor._load_start_snapshot = editor._snapshot()
    editor._set_loading(True)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(loaded)})
    editor.mark_staged_accepted()
    editor.fields['purpose'].set('Tujuan sintetis berubah')
    assert editor._snapshot() != editor._load_start_snapshot
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda *_args, **_kwargs: False)
    app._on_audit_program_event({
        'job_id': 'synthetic-audit-refused',
        'type': 'terminal', 'stage': 'audit_program', 'status': 'COMPLETE',
        'percent': 100, 'output': None,
        'message_code': 'audit_program.complete',
        'message': copy_text('worker.audit_program.complete'),
    })
    failure = copy_text('audit_program.error.commit')
    assert editor.status.get() == failure
    assert app.status.get() == failure
    assert editor._staged_draft is None
    assert not editor._live_loaded
    assert editor.save_button.instate(['disabled'])
    assert editor.fields['purpose'].get() == 'Tujuan sintetis berubah'


def test_audit_program_case_change_invalidates_loaded_draft(window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDraft, AuditPosition, WORKING_PAPERS, draft_to_record,
    )

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    paper = WORKING_PAPERS[0]
    loaded = AuditDraft(url, 'Normal', 'Menguji Kepatuhan', '2025-01', '2025-12',
                        (paper,), (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                                 'EWS_SDT_SD_TOT01_ACC01'),))
    app.show_audit_program()
    editor = app._audit_program_window
    editor.fields['case_url'].set(url)
    assert editor.stage_loaded({'step': 'loaded', 'draft': draft_to_record(loaded)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    assert editor.save_button.instate(['!disabled'])
    editor.fields['case_url'].set(url[:-1] + '2')
    assert not editor._live_loaded
    assert editor.save_button.instate(['disabled'])
    called = []
    monkeypatch.setattr(audit_program_window.filedialog, 'asksaveasfilename',
                        lambda **_kwargs: called.append(True))
    editor._save()
    assert not called



def test_audit_program_position_dialog_refuses_duplicate_rows(window):
    from spt_desktop.audit_program import WORKING_PAPERS

    root, app, _, _ = window
    editor, _draft = _open_loaded_audit_program(root, app)
    notebook = editor.notebook
    notebook.select(2)
    root.update_idletasks()

    def open_dialog():
        tool_buttons(editor)[copy_text('audit_program.add_position')].invoke()
        dialog = editor._position_dialog
        body = dialog.winfo_children()[0]
        paper_choice = next(w for w in body.winfo_children()
                            if w.winfo_class() == 'TCombobox'
                            and int(w.grid_info()['row']) == 1)
        return_choice = next(w for w in body.winfo_children()
                             if w.winfo_class() == 'TCombobox'
                             and int(w.grid_info()['row']) == 3)
        position = next(w for w in body.winfo_children()
                        if w.winfo_class() == 'TCombobox'
                        and int(w.grid_info()['row']) == 5)
        return dialog, body, paper_choice, return_choice, position

    dialog, body, paper_choice, return_choice, position = open_dialog()
    paper_choice.set(WORKING_PAPERS[0])
    return_choice.set('SPT PPh Badan Rupiah')
    position.set('Surat berharga berupa Cek dan Bilyet Giro')
    tool_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    assert editor._position_dialog is None
    assert len(editor.positions) == 1
    assert editor.positions[0].position == 'EWS_SDT_SD_TOT01_ACC01'

    dialog, body, paper_choice, return_choice, position = open_dialog()
    paper_choice.set(WORKING_PAPERS[0])
    return_choice.set('SPT PPh Badan Rupiah')
    position.set('Surat berharga berupa Cek dan Bilyet Giro')
    tool_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    assert editor._position_dialog is dialog
    assert len(editor.positions) == 1
    error_label = next(w for w in body.winfo_children()
                       if w.winfo_class() == 'TLabel'
                       and str(w.cget('style')) == 'SPT.Error.TLabel')
    assert root.getvar(error_label.cget('textvariable')) == copy_text(
        'audit_program.error.duplicate')
    dialog.destroy()


def test_audit_program_position_dialog_filters_return_types_by_working_paper(
        window, monkeypatch):
    from dataclasses import replace

    from spt_desktop import audit_program as draft_module
    from spt_desktop.audit_program import WORKING_PAPERS, position_choice_options
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    root, app, _, _ = window
    editor, _draft = _open_loaded_audit_program(root, app)
    notebook = editor.notebook
    notebook.select(2)
    root.update_idletasks()

    catalog = load_bundled_catalog()
    all_returns = tuple(catalog['return_sheet_types'].values())
    gts = 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'
    assert WORKING_PAPERS[4] == gts

    def choices_for(paper):
        return tuple(label for label, _code in position_choice_options(paper, catalog))

    def open_dialog():
        tool_buttons(editor)[copy_text('audit_program.add_position')].invoke()
        dialog = editor._position_dialog
        body = dialog.winfo_children()[0]
        paper_choice = next(w for w in body.winfo_children()
                            if w.winfo_class() == 'TCombobox'
                            and int(w.grid_info()['row']) == 1)
        return_choice = next(w for w in body.winfo_children()
                             if w.winfo_class() == 'TCombobox'
                             and int(w.grid_info()['row']) == 3)
        position_choice = next(w for w in body.winfo_children()
                               if w.winfo_class() == 'TCombobox'
                               and int(w.grid_info()['row']) == 5)
        return dialog, paper_choice, return_choice, position_choice

    # Unrestricted spec: every catalog return type stays selectable, and the
    # Pos SPT field updates to readable live catalog choices for the paper.
    dialog, paper_choice, return_choice, position_choice = open_dialog()
    assert str(return_choice.cget('state')) == 'readonly'
    assert return_choice.cget('values') == all_returns
    paper_choice.set(WORKING_PAPERS[1])
    paper_choice.event_generate('<<ComboboxSelected>>')
    root.update()
    assert return_choice.cget('values') == all_returns
    assert position_choice.cget('values') == choices_for(WORKING_PAPERS[1])
    dialog.destroy()

    # A paper with repeated live captions gets code-disambiguated choices.
    dialog, paper_choice, return_choice, position_choice = open_dialog()
    paper_choice.set(gts)
    paper_choice.event_generate('<<ComboboxSelected>>')
    root.update()
    gts_choices = position_choice.cget('values')
    assert gts_choices == choices_for(gts)
    assert 'Biaya_Lainnya (EWS_ICT_CI_GTS_TOT01_ACC08)' in gts_choices
    assert 'Biaya_Lainnya (EWS_ICT_CI_GTS_TOT01_ACC24)' in gts_choices
    dialog.destroy()

    restricted = {
        spec.code: (replace(spec, allowed_return_types=frozenset({'VAT_VATR'}))
                    if spec.code == 'WP_SDT_SD' else spec)
        for spec in WORKING_PAPER_SPECS
    }
    monkeypatch.setattr(draft_module, '_SPECS_BY_CODE', restricted)
    dialog, paper_choice, return_choice, position_choice = open_dialog()
    assert return_choice.cget('values') == all_returns
    paper_choice.set(WORKING_PAPERS[0])
    paper_choice.event_generate('<<ComboboxSelected>>')
    root.update()
    assert return_choice.cget('values') == ('SPT Masa PPN',)
    assert position_choice.cget('values') == choices_for(WORKING_PAPERS[0])
    dialog.destroy()


def test_audit_program_adds_edits_and_removes_a_selected_position(window, monkeypatch):
    from spt_desktop.audit_program import AuditPosition, WORKING_PAPERS

    root, app, _, _ = window
    editor, _draft = _open_loaded_audit_program(root, app)
    notebook = editor.notebook
    notebook.select(2)
    root.update_idletasks()

    tool_buttons(editor)[copy_text('audit_program.add_position')].invoke()
    dialog = editor._position_dialog
    body = dialog.winfo_children()[0]
    paper_choice = next(w for w in body.winfo_children()
                        if w.winfo_class() == 'TCombobox'
                        and int(w.grid_info()['row']) == 1)
    paper_choice.set(WORKING_PAPERS[0])
    return_type = next(w for w in body.winfo_children()
                       if w.winfo_class() == 'TCombobox'
                       and int(w.grid_info()['row']) == 3)
    position = next(w for w in body.winfo_children()
                    if w.winfo_class() == 'TCombobox'
                    and int(w.grid_info()['row']) == 5)
    return_type.set('SPT PPh Badan Rupiah')
    position.set('Surat berharga berupa Cek dan Bilyet Giro')
    tool_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    assert editor._snapshot().positions == (AuditPosition(
        WORKING_PAPERS[0], 'ICT_RCITR', 'EWS_SDT_SD_TOT01_ACC01'),)
    assert editor.position_table.selection() == ('0',)
    assert tuple(editor.position_table.item('0', 'values')) == (
        WORKING_PAPERS[0], 'SPT PPh Badan Rupiah',
        'Surat berharga berupa Cek dan Bilyet Giro')

    tool_buttons(editor)[copy_text('audit_program.edit_position')].invoke()
    dialog = editor._position_dialog
    assert dialog is not None
    assert root.grab_current() is None
    from spt_desktop import audit_program_window

    def unexpected_dialog(**_kwargs):
        pytest.fail('The position editor must be resolved before opening a file dialog')

    monkeypatch.setattr(audit_program_window.filedialog, 'asksaveasfilename', unexpected_dialog)
    tool_buttons(editor)[copy_text('audit_program.remove_position')].invoke()
    tool_buttons(editor)[copy_text('audit_program.save')].invoke()
    tool_buttons(editor)[copy_text('audit_program.save_template')].invoke()
    assert not editor.allow_discard()
    assert len(editor._snapshot().positions) == 1
    assert editor._position_dialog is dialog
    old_position = next(w for w in dialog.winfo_children()[0].winfo_children()
                        if w.winfo_class() == 'TCombobox'
                        and int(w.grid_info()['row']) == 5)
    old_position.set('')
    tool_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    assert editor._position_dialog is dialog
    old_position.set('Meterai elektronik')
    tool_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    assert editor._position_dialog is None
    assert editor._snapshot().positions == (AuditPosition(
        WORKING_PAPERS[0], 'ICT_RCITR', 'EWS_SDT_SD_TOT01_ACC08'),)

    tool_buttons(editor)[copy_text('audit_program.remove_position')].invoke()
    assert editor._snapshot().positions == ()


def test_audit_program_edits_selected_uraian(window):
    from spt_desktop.audit_program import AuditDraft, AuditPosition, WORKING_PAPERS

    root, app, _, _ = window
    editor, _draft = _open_loaded_audit_program(root, app)
    paper = WORKING_PAPERS[0]
    position = AuditPosition(paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01')
    position_caption = 'Surat berharga berupa Cek dan Bilyet Giro'
    editor._populate(AuditDraft(
        case_url=AUDIT_URL,
        document_version='Normal',
        purpose='Menguji Kepatuhan',
        period_start='2025-01',
        period_end='2025-12',
        working_papers=WORKING_PAPERS,
        positions=(position,),
    ))
    editor.notebook.select(4)
    editor.uraian_table.selection_set('0')
    root.update()
    tool_buttons(editor)[copy_text('audit_program.edit_uraian')].invoke()
    dialog = editor._uraian_dialog
    assert dialog is not None
    body = dialog.winfo_children()[0]

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    objective = next(w for w in body.winfo_children()
                     if w.winfo_class() == 'TEntry' and int(w.grid_info()['row']) == 1
                     and int(w.grid_info()['column']) == 0)
    method = next(w for w in body.winfo_children()
                  if w.winfo_class() == 'TCombobox' and int(w.grid_info()['row']) == 1
                  and int(w.grid_info()['column']) == 2)
    technique_choice = next(w for w in descendants(body)
                            if w.winfo_class() == 'Listbox')
    assert str(technique_choice.cget('selectmode')) == 'multiple'
    technique_choice.selection_set(0)
    technique_choice.selection_set(1)
    selected_techniques = [technique_choice.get(index)
                           for index in technique_choice.curselection()]
    assignee = next(w for w in body.winfo_children()
                    if w.winfo_class() == 'TEntry' and int(w.grid_info()['row']) == 3
                    and int(w.grid_info()['column']) == 2)
    procedure = next(w for w in descendants(body) if w.winfo_class() == 'Text')
    objective.insert(0, 'Tujuan uji sintetis')
    method.set('Langsung')
    assignee.insert(0, 'Tim sintetis')
    procedure.insert('1.0', 'Prosedur sintetis')
    tool_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    expected = AuditPosition(
        paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01',
        objective='Tujuan uji sintetis', method='Langsung',
        technique='; '.join(selected_techniques),
        procedure='Prosedur sintetis', assignee='Tim sintetis',
    )
    assert editor._uraian_dialog is None
    assert editor._snapshot().positions == (expected,)
    assert tuple(editor.position_table.item('0', 'values')) == (
        paper, 'SPT PPh Badan Rupiah', position_caption)
    assert tuple(editor.uraian_table.item('0', 'values')) == (
        paper, 'SPT PPh Badan Rupiah', position_caption,
        'Tujuan uji sintetis', 'Langsung', '; '.join(selected_techniques),
        'Prosedur sintetis', 'Tim sintetis')


def test_audit_program_adds_edits_and_removes_a_selected_document(window, monkeypatch):
    from spt_desktop import audit_program_window
    from spt_desktop.audit_program import (
        AuditDocument, borrow_document_options, resolve_borrow_document,
    )

    root, app, _, _ = window
    editor, _draft = _open_loaded_audit_program(root, app)
    notebook = editor.notebook
    notebook.select(5)
    root.update_idletasks()
    options = borrow_document_options(editor._catalog)
    first_document, second_document = options[0], options[1]

    def document_entries(dialog):
        body = dialog.winfo_children()[0]
        return (
            next(w for w in body.winfo_children()
                 if w.winfo_class() == 'TCombobox'
                 and int(w.grid_info()['row']) == 1),
            next(w for w in body.winfo_children()
                 if w.winfo_class() == 'TEntry'
                 and int(w.grid_info()['row']) == 3),
        )

    tool_buttons(editor)[copy_text('audit_program.borrow.add')].invoke()
    dialog = editor._document_dialog
    assert dialog is not None
    document_entry, remark_entry = document_entries(dialog)
    assert document_entry.cget('values') == options
    tool_buttons(dialog)[copy_text('audit_program.borrow.apply')].invoke()
    assert editor._document_dialog is dialog
    assert editor._snapshot().documents_to_borrow == ()
    document_entry.set(first_document)
    remark_entry.insert(0, 'Keterangan sintetis')
    tool_buttons(dialog)[copy_text('audit_program.borrow.apply')].invoke()
    root.update()
    assert editor._document_dialog is None
    assert editor._snapshot().documents_to_borrow == (
        AuditDocument(resolve_borrow_document(first_document, editor._catalog),
                      'Keterangan sintetis'),
    )
    assert editor.document_table.selection() == ('0',)
    assert tuple(editor.document_table.item('0', 'values')) == (
        first_document, 'Keterangan sintetis')

    tool_buttons(editor)[copy_text('audit_program.borrow.edit')].invoke()
    dialog = editor._document_dialog
    assert dialog is not None
    edit_document, edit_remark = document_entries(dialog)
    assert edit_document.get() == first_document
    assert edit_remark.get() == 'Keterangan sintetis'

    def unexpected_dialog(**_kwargs):
        pytest.fail('The document editor must be resolved before opening a file dialog')

    monkeypatch.setattr(audit_program_window.filedialog, 'asksaveasfilename', unexpected_dialog)
    tool_buttons(editor)[copy_text('audit_program.borrow.remove')].invoke()
    tool_buttons(editor)[copy_text('audit_program.save_template')].invoke()
    assert not editor.allow_discard()
    assert len(editor._snapshot().documents_to_borrow) == 1
    assert editor._document_dialog is dialog
    edit_document.set('')
    tool_buttons(dialog)[copy_text('audit_program.borrow.apply')].invoke()
    assert editor._document_dialog is dialog
    edit_document.set(second_document)
    edit_remark.delete(0, 'end')
    edit_remark.insert(0, 'Keterangan pengganti')
    tool_buttons(dialog)[copy_text('audit_program.borrow.apply')].invoke()
    root.update()
    assert editor._document_dialog is None
    assert editor._snapshot().documents_to_borrow == (
        AuditDocument(resolve_borrow_document(second_document, editor._catalog),
                      'Keterangan pengganti'),
    )
    assert tuple(editor.document_table.item('0', 'values')) == (
        second_document, 'Keterangan pengganti')

    tool_buttons(editor)[copy_text('audit_program.borrow.remove')].invoke()
    assert editor._snapshot().documents_to_borrow == ()

def tool_scope_entries(dialog):
    return [widget for widget in dialog.winfo_children()[0].winfo_children()
            if widget.winfo_class() == 'TEntry']


@pytest.mark.parametrize('tool', ['tools.mpn', 'tools.faktur'])
@pytest.mark.parametrize('main_scope', [('', ''), (NPWP, '2024')])
def test_tools_require_own_scope_without_changing_main_form(window, monkeypatch, tool, main_scope):
    root, app, controller, messages = window
    app.npwp.set(main_scope[0])
    app.year.set(main_scope[1])
    app.preferences.update(browser='chrome', headless=True, detail_source='json-first',
                           identifier='SYNTHETIC_SATU_ACCOUNT')
    button_widget = app.view.mpn_button if tool == 'tools.mpn' else app.view.faktur_button
    button_widget.invoke()
    settle(root)
    dialog = app._tool_scope_dialog
    assert root.grab_current() is dialog and dialog.title() == copy_text(tool)
    npwp, year = tool_scope_entries(dialog)
    assert (npwp.get(), year.get()) == ('', '')
    assert root.focus_get() is npwp
    app.download_faktur()
    app.start_mpn()
    app.download_spt()
    app.start()
    app.show_kkp()
    assert app._tool_scope_dialog is dialog and app._kkp_dialog is None
    assert dialog.title() == copy_text(tool)
    assert not controller.starts and not controller.faktur_starts
    body = dialog.winfo_children()[0]
    assert all(widget.winfo_class() != 'TCheckbutton' for widget in body.winfo_children())
    button = tool_buttons(dialog)[copy_text(tool)]
    button.invoke()
    root.update()
    assert npwp.instate(['invalid']) and year.instate(['invalid'])
    assert root.focus_get() is npwp and not controller.active
    npwp.insert(0, '0000000000000002')
    year.insert(0, '2101')
    button.invoke()
    root.update()
    assert not npwp.instate(['invalid']) and year.instate(['invalid'])
    assert root.focus_get() is year and not controller.active
    year.delete(0, 'end')
    year.insert(0, '2025')
    start_method = 'start' if tool == 'tools.mpn' else 'start_faktur'
    start = getattr(controller, start_method)

    def verify_dialog_closed(*args, **kwargs):
        assert app._tool_scope_dialog is None and not dialog.winfo_exists()
        assert root.grab_current() is None
        return start(*args, **kwargs)

    monkeypatch.setattr(controller, start_method, verify_dialog_closed)
    button.invoke()
    root.update()
    if tool == 'tools.mpn':
        assert controller.starts == [('0000000000000002', '2025', 'chrome', True,
                                      'json-first', 'SYNTHETIC_SATU_ACCOUNT', True, True)]
        assert not controller.faktur_starts
    else:
        assert controller.faktur_starts == [('0000000000000002', '2025', 'chrome', True)]
        assert not controller.starts
    assert not messages
    assert (app.npwp.get(), app.year.get()) == main_scope
    assert (app.view.scope_npwp.get(), app.view.scope_year.get()) == ('0000000000000002', '2025')
    assert app._ui_state.job_id == controller.job_id
    assert app.status.get() == copy_text(f'{tool}.preparing')
    assert app.view.mpn_button.instate(['disabled']) and app.stop_button.instate(['!disabled'])
    app.download_faktur()
    app.start_mpn()
    app.download_spt()
    assert app._tool_scope_dialog is None
    assert len(controller.starts) + len(controller.faktur_starts) == 1
    app.stop_button.invoke()
    assert controller.stops == 1


@pytest.mark.parametrize('tool', ['tools.mpn', 'tools.faktur'])
@pytest.mark.parametrize('dismissal', ['button', 'escape', 'window'])
def test_tool_scope_cancel_and_reopen_discard_inputs(window, tool, dismissal):
    root, app, controller, _ = window
    app.npwp.set(NPWP)
    app.year.set('2024')
    launch = app.start_mpn if tool == 'tools.mpn' else app.download_faktur
    launch()
    settle(root)
    dialog = app._tool_scope_dialog
    npwp, year = tool_scope_entries(dialog)
    npwp.insert(0, '0000000000000002')
    year.insert(0, '2025')
    if dismissal == 'button':
        tool_buttons(dialog)[copy_text('tools.close')].invoke()
    elif dismissal == 'escape':
        npwp.event_generate('<Escape>')
    else:
        dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
    root.update()
    assert app._tool_scope_dialog is None and not dialog.winfo_exists()
    assert root.grab_current() is None
    assert not controller.starts and not controller.faktur_starts
    assert (app.npwp.get(), app.year.get()) == (NPWP, '2024')
    launch()
    settle(root)
    assert tuple(entry.get() for entry in tool_scope_entries(app._tool_scope_dialog)) == ('', '')
    app._close_tool_scope_dialog()


def test_scope_snapshot_does_not_follow_later_stringvar_changes(window):
    root, app, controller, _ = window
    begin(app)
    app.npwp.set('0000000000000002')
    app.year.set('2024')
    app.on_event(progress(controller, processed=1, total=3, verified=1))
    assert app.view.scope_npwp.get() == NPWP and app.view.scope_year.get() == '2025'


def test_setup_login_required_and_counts_use_correct_presentation(window):
    root, app, controller, _ = window
    begin(app)
    assert str(app.bar['mode']) == 'indeterminate' and app.percent.get() == '—'
    app.on_event(progress(controller, type='login_required', stage='authentication', percent=5))
    assert app.view.process_title.get() == copy_text('view.state.title.selesaikan.login.di.browser')
    app.on_event(progress(controller, stage='inventory', processed=4, total=4, scanned=90, percent=20))
    assert format_text('view.metric.baris.terbaca.scanned', scanned=90) in app.view.metric_text.get()
    app.on_event(progress(controller, processed=1, total=3))
    assert '1 / 3' in app.view.metric_text.get()
    assert '90' not in app.view.metric_text.get() and format_text('view.metric.lengkap.verified', verified=1) not in app.view.metric_text.get()


@pytest.mark.parametrize('output', [None, 'SYNTHETIC_NOT_VERIFIED'])
def test_99_percent_cannot_open_a_result(window, output):
    root, app, controller, _ = window
    begin(app)
    app.on_event(progress(controller, stage='publish', percent=99, output=output))
    assert app._ui_state.output is None and app._result is None
    assert app.open_button.instate(['disabled']) and controller.active


def test_premature_terminal_does_not_release_controls(window):
    root, app, controller, _ = window
    begin(app)
    before = app._ui_state
    app.on_event(progress(controller, type='terminal', percent=100, status='COMPLETE', output='SYNTHETIC_OUTPUT'))
    assert app._ui_state == before and app._result is None
    assert app.start_button.instate(['disabled']) and app.stop_button.instate(['!disabled'])


def test_duplicate_stop_and_late_progress_do_not_reenable_actions(window):
    root, app, controller, _ = window
    begin(app)
    app.stop()
    app.stop()
    app.on_event(progress(controller, processed=2, total=3, verified=2))
    assert controller.stops == 1 and app._ui_state.view_state == 'stopping'
    assert app.start_button.instate(['disabled']) and app.stop_button.instate(['disabled'])
    controller.active = False
    app.on_event(progress(controller, type='terminal', status='CANCELLED'))
    assert app._ui_state.view_state == 'cancelled' and app.start_button.instate(['!disabled'])


def test_old_or_missing_job_events_cannot_replace_current_presentation(window):
    root, app, controller, _ = window
    begin(app)
    before = app._ui_state
    app.on_event({'type': 'progress', 'stage': 'details', 'percent': 10})
    app.on_event(progress(controller, job_id='old-job', message='Must not replace status'))
    assert app._ui_state == before and app.status.get() != 'Must not replace status'


def test_poll_failure_does_not_claim_terminal_or_repeat_cleanup(window, monkeypatch):
    root, app, controller, _ = window
    begin(app)
    def broken():
        raise RuntimeError('Synthetic monitor failure')
    def close_owned():
        controller.closes += 1
    monkeypatch.setattr(controller, 'poll', broken)
    monkeypatch.setattr(controller, 'close', close_owned)
    settle(root)
    assert controller.active and controller.closes == 1
    assert app._ui_state.terminal_status is None and app._ui_state.view_state == 'stopping'
    assert app.start_button.instate(['disabled'])


def test_self_test_uses_job_bound_progress_and_real_captions(tmp_path, monkeypatch):
    from spt_desktop import app as gui
    from spt_gui import self_test
    def forbidden_controller(*args, **kwargs):
        raise AssertionError('Self-test must inject a synthetic controller')
    monkeypatch.setattr(gui, 'JobController', forbidden_controller)
    original = gui.App.on_event
    seen = []
    def observed(self, item):
        assert item['job_id'] == self.controller.job_id and item['job_id']
        seen.append(item)
        return original(self, item)
    monkeypatch.setattr(gui.App, 'on_event', observed)
    report = tmp_path / 'synthetic-self-test.json'
    assert self_test(report) == 0
    data = json.loads(report.read_text(encoding='utf-8'))
    assert seen and seen[-1]['percent'] == 42
    assert {copy_text(key) for key in ('action.start', 'action.stop', 'action.open_result',
        'settings.widget.simpan', 'settings.delete')} <= set(data['gui_controls'])
    assert data['credentials_accessed'] is False and data['live_scrape'] is False


def test_closing_root_disposes_view_and_poll_callbacks(window, monkeypatch):
    root, app, controller, _ = window
    app.view.request_reflow()
    owned = {app._poll_after, app.view._reflow_after}
    assert None not in owned
    before_destroy = []
    destroy = root.destroy
    def observed_destroy():
        before_destroy.extend(root.tk.splitlist(root.tk.call('after', 'info')))
        destroy()
    monkeypatch.setattr(root, 'destroy', observed_destroy)
    app.request_close()
    assert not owned & set(before_destroy)


def test_new_download_gets_its_own_poll_failure_cleanup(window, monkeypatch):
    root, app, controller, _ = window
    begin(app)
    def broken():
        raise RuntimeError('Synthetic monitoring failure')
    def cleanup():
        controller.closes += 1
    monkeypatch.setattr(controller, 'poll', broken)
    monkeypatch.setattr(controller, 'close', cleanup)
    settle(root)
    assert controller.closes == 1
    monkeypatch.setattr(controller, 'poll', lambda: controller.active)
    controller.active = False
    app.on_event(progress(controller, type='terminal', status='CANCELLED'))
    begin(app)
    assert controller.operation == 'export' and controller.active
    monkeypatch.setattr(controller, 'poll', broken)
    settle(root)
    assert controller.closes == 2, 'A new download job must request its own cleanup'


@pytest.mark.parametrize('status,has_output,focus_name', [
    ('PARTIAL', True, 'open_button'),
    ('CANCELLED', False, 'start_button'),
])
def test_compact_terminal_focus_targets_visible_outcome_after_reveal(
        window, tmp_path, status, has_output, focus_name):
    root, app, controller, _ = window
    root.geometry('540x390')
    settle(root)
    begin(app)
    root.update_idletasks()
    controller.active = False
    output = tmp_path / 'synthetic-output'
    if has_output:
        output.mkdir()
    event = progress(controller, type='terminal', status=status, percent=90,
                     output=str(output) if has_output else None)
    app.on_event(event)
    settle(root)  # Allows both reflow and delayed scroll reveal to finish.
    focus = root.focus_get()
    expected = getattr(app, focus_name)
    assert focus is expected, 'Focus must remain on an actionable visible control after result scroll'
    assert expected.winfo_ismapped() and expected.instate(['!disabled'])
    assert not hasattr(app.view, 'npwp_entry')
    assert app.view.result_title_label.winfo_ismapped()
    top = app.view.canvas.winfo_rooty()
    bottom = top + app.view.canvas.winfo_height()
    title = app.view.result_title_label
    assert top <= title.winfo_rooty()
    assert title.winfo_rooty() + title.winfo_height() <= bottom


def test_kkp_warns_on_an_empty_tax_selection_without_starting_a_worker(window, monkeypatch):
    from spt_desktop import kkp_window

    root, app, controller, _ = window
    warnings, starts = [], []
    monkeypatch.setattr(kkp_window.messagebox, 'showwarning',
                        lambda title, message, *, parent: warnings.append((title, message, parent)))
    monkeypatch.setattr(controller, 'start_kkp', lambda *args, **kwargs: starts.append(args), raising=False)
    app.show_kkp()
    root.update()
    dialog = app._kkp_dialog
    dialog.load.invoke()
    assert dialog.url_error.winfo_manager() == 'grid' and not warnings
    dialog.url.set('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
                   'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    dialog.load.invoke()
    assert warnings == [(copy_text('tools.kkp'), copy_text('kkp.error.taxes'), dialog)]
    assert dialog.status.get() == copy_text('kkp.error.taxes')
    assert dialog.load.instate(['!disabled'])
    assert not starts and not controller.active


@pytest.mark.parametrize('outcome', ['COMPLETE', 'PARTIAL', 'CANCELLED', 'ERROR', 'BLOCKED'])
def test_kkp_tool_previews_and_confirms_exact_batch_using_current_settings(window, monkeypatch, outcome):
    from spt_desktop import kkp_window
    from spt_desktop.kkp_catalog import save_catalog
    from spt_desktop.kkp_plan import preview_digest

    root, app, controller, messages = window
    case_url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
                'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    starts, replies, reminders = [], [], []
    monkeypatch.setattr(kkp_window.messagebox, 'showinfo',
                        lambda title, message, *, parent: reminders.append((title, message, parent)))
    request_packets = {}

    def start_kkp(config, browser, headless, *, account):
        starts.append((config, browser, headless, account))
        controller.active = True
        controller.operation = 'kkp'
        controller.job_id = 'synthetic-kkp'
        return controller.job_id

    def respond(kind, request_id, payload):
        replies.append((kind, request_id, payload))
        return True

    def send_request(request_id, packet):
        request_packets[request_id] = packet
        app.on_event({'job_id': controller.job_id, 'type': 'kkp_required', 'percent': 5,
                      'request_id': request_id})
        root.update()

    monkeypatch.setattr(controller, 'start_kkp', start_kkp, raising=False)
    monkeypatch.setattr(controller, 'respond', respond, raising=False)
    monkeypatch.setattr(controller, 'read_request', lambda event: request_packets[event['request_id']],
                        raising=False)
    save_catalog(app.workspace, {'ppn': {'Synthetic A': ['One'], 'Synthetic B': ['Synthetic object']}})
    app.preferences.update(browser='chrome', headless=False, identifier='Synthetic account')
    app.year.set('2025')
    app.view.kkp_button.invoke()
    root.update()
    dialog = app._kkp_dialog
    assert dialog.winfo_viewable()
    url_entry = dialog.settings[0]
    url_label = next(widget for widget in url_entry.master.winfo_children()
                     if widget.winfo_class() == 'TLabel' and widget.cget('text') == copy_text('kkp.url'))
    assert url_label.winfo_rooty() < url_entry.winfo_rooty()
    app.show_kkp()
    assert app._kkp_dialog is dialog
    assert dialog.url.get() == '' and not starts
    dialog.taxes['ppn'].set(True)
    root.update()
    fields = dialog.choice_fields['ppn']
    assert dialog._choice_tabs.select() == str(fields)
    assert fields.worksheet.winfo_viewable()
    dialog.taxes['ppn'].set(False)
    root.update()
    assert not fields.winfo_viewable()
    dialog.taxes['ppn'].set(True)
    root.update()
    assert fields.worksheet.winfo_viewable()
    dialog.load.invoke()
    root.update()
    assert dialog.url_error.winfo_ismapped()
    assert dialog.url_error.cget('text') == copy_text('kkp.error.url_empty')
    assert dialog.settings[0].instate(['invalid'])
    dialog.url.set(case_url)
    root.update()
    assert not dialog.url_error.winfo_ismapped()
    assert dialog.settings[0].instate(['!invalid'])
    dialog.taxes['rupiah'].set(True)
    rupiah = dialog.choice_fields['rupiah']
    rupiah.worksheet.set('Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa')
    rupiah._load_objects()
    dialog._choice_tabs.select(rupiah)
    dialog.load.invoke()
    root.update()
    assert not starts and dialog._choice_tabs.select() == str(fields)
    assert fields.worksheet.winfo_viewable()
    assert dialog.status.get() == format_text('kkp.catalog.choose_worksheet', tax=copy_text('kkp.tax.ppn'))
    dialog.taxes['rupiah'].set(False)
    worksheet = dialog.choice_fields['ppn'].worksheet
    worksheet.current(1)
    worksheet.event_generate('<<ComboboxSelected>>')
    root.update()
    dialog.load.invoke()
    assert starts == [({'url': case_url, 'start': '2025-01', 'end': '2025-12', 'taxes': ['ppn'],
                        'choices': {'ppn': {'worksheet': 'Synthetic B', 'tax_objects': ['Synthetic object']}}},
                       'chrome', False, 'Synthetic account')]
    assert dialog.load.instate(['disabled']) and app.stop_button.instate(['!disabled'])
    assert not dialog.advance.winfo_ismapped() and not dialog.retry.winfo_ismapped()

    choices = {'tax': 'SPT Masa PPN', 'worksheet': 'Synthetic B', 'tax_object': 'Synthetic object'}
    review = {'step': 'confirm', 'tin_suffix': '0000', 'process': 'Pemeriksaan', 'plan_digest': 'a' * 64, 'rows': [
        {**choices, 'period': 'Januari 2025', 'exists': True},
        {**choices, 'period': 'Februari 2025', 'exists': False},
        {**choices, 'period': 'Maret 2025', 'exists': False},
    ]}
    send_request('confirm', review)
    width, height = dialog.minsize()
    dialog.geometry(f'{width}x{height}')
    root.update()
    assert dialog.advance.winfo_rooty() + dialog.advance.winfo_height() <= (
        dialog.winfo_rooty() + dialog.winfo_height())
    assert replies == []
    assert dialog.preview.get_children() == ('1', '2', '3')
    assert dialog.preview.set('1', 'status') == copy_text('kkp.row.existing')
    assert dialog.preview.set('2', 'status') == copy_text('kkp.row.planned')
    dialog.advance.invoke()
    dialog.advance.invoke()
    assert replies[-1] == ('kkp', 'confirm', {'confirm': True, 'digest': preview_digest(review)})
    assert len(replies) == 1 and dialog.confirmed

    if outcome != 'BLOCKED':
        app.on_event({'job_id': controller.job_id, 'type': 'progress', 'percent': 68,
                      'processed': 2, 'total': 3, 'message': 'Synthetic verified rows'})
        assert dialog.preview.set('2', 'status') == copy_text('kkp.row.created')
        assert not dialog.retry.winfo_ismapped()
    if outcome == 'CANCELLED':
        dialog.close_button.invoke()
        assert controller.stops == 1 and dialog.close_button.instate(['disabled'])
    controller.active = False
    processed = {'COMPLETE': 3, 'BLOCKED': 0}.get(outcome, 2)
    retry_visible = outcome in ('PARTIAL', 'CANCELLED', 'ERROR')
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': outcome,
                  'percent': 100 if outcome == 'COMPLETE' else 68,
                  'processed': processed, 'total': 3, 'message': 'Synthetic terminal',
                  **({'kkp_create_row': 3} if retry_visible else {})})
    status_key = {'COMPLETE': 'kkp.row.created', 'BLOCKED': 'kkp.row.planned'}.get(outcome, 'kkp.row.uncertain')
    assert dialog.preview.set('3', 'status') == copy_text(status_key)
    assert dialog.load.instate(['!disabled'])
    expected_reminders = [(copy_text('tools.kkp'), copy_text('kkp.complete.reminder'), dialog)] if (
        outcome == 'COMPLETE') else []
    assert reminders == expected_reminders
    # A repeated delivery must not open another completion popup.
    dialog.update_job({'type': 'terminal', 'status': outcome,
                       'processed': processed, 'total': 3})
    assert reminders == expected_reminders
    root.update()
    assert dialog._choice_tabs.winfo_viewable()
    table = dialog.preview.master
    results = table.master
    panes = results.master
    layout = {
        name: (widget.winfo_geometry(), widget.winfo_ismapped(),
               widget.winfo_reqwidth(), widget.winfo_reqheight())
        for name, widget in (
            ('window', dialog), ('case field', url_entry.master), ('body', panes.master),
            ('panes', panes), ('choices', dialog._choice_tabs), ('results', results),
            ('table', table), ('preview', dialog.preview),
        )
    }
    assert dialog.preview.winfo_viewable(), (layout, panes.sashpos(0))
    assert dialog.preview.winfo_rootx() >= dialog._choice_tabs.winfo_rootx() + dialog._choice_tabs.winfo_width()
    assert dialog.preview['displaycolumns'][0] == 'status'
    assert bool(dialog.retry.winfo_ismapped()) is retry_visible
    if retry_visible:
        assert dialog.retry.winfo_rootx() > dialog.load.winfo_rootx()
        dialog.url.set('')
        dialog.retry.invoke()
        dialog.retry.invoke()
        assert len(starts) == 2 and len(replies) == 1
        assert starts[-1][0] == {**starts[0][0], 'retry': {'plan_digest': 'a' * 64, 'required_existing': 3}}
        assert dialog.url.get() == case_url and not dialog.retry.winfo_ismapped()
        if outcome == 'PARTIAL':
            controller.active = False
            app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'BLOCKED',
                          'percent': 5, 'processed': 0, 'total': 0, 'message': 'Synthetic unresolved retry'})
            root.update()
            assert dialog.retry.winfo_ismapped() and len(replies) == 1
            assert dialog.preview.set('3', 'status') == copy_text('kkp.row.uncertain')
            dialog.retry.invoke()
            assert len(starts) == 3 and starts[-1][0] == starts[-2][0]
        fresh_review = {**review, 'rows': [{**row, 'exists': True} for row in review['rows']]}
        send_request('new-confirm', fresh_review)
        assert dialog.prompt.get().startswith(copy_text('kkp.review.refreshed'))
        assert dialog.preview.set('3', 'status') == copy_text('kkp.row.existing')
        assert len(replies) == 1
        dialog.advance.invoke()
        assert replies[-1] == ('kkp', 'new-confirm', {'confirm': True, 'digest': preview_digest(fresh_review)})
        controller.active = False
        app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                      'percent': 100, 'processed': 3, 'total': 3, 'message': 'Synthetic terminal'})
        assert not dialog.retry.winfo_ismapped()
    assert dialog.close_button.winfo_rooty() + dialog.close_button.winfo_height() <= (
        dialog.winfo_rooty() + dialog.winfo_height())
    dialog.close_button.invoke()
    assert app._kkp_dialog is None and not messages


@pytest.mark.parametrize(('confirmed', 'outcome', 'message_code', 'row_status'), [
    (False, 'CANCELLED', 'kkp.delete_declined', None),
    (True, 'COMPLETE', 'kkp.delete_complete', 'kkp.delete.done'),
    (True, 'PARTIAL', 'kkp.delete_unacknowledged', 'kkp.delete.absent'),
    (True, 'CANCELLED', 'kkp.delete_partial', 'kkp.row.uncertain'),
    (True, 'ERROR', 'kkp.delete_partial', 'kkp.row.uncertain'),
])
@pytest.mark.parametrize('select_all', [False, True])
def test_kkp_delete_requires_confirmation_of_selected_drafts(
        window, monkeypatch, confirmed, outcome, message_code, row_status, select_all):
    from spt_desktop import kkp_window
    from spt_desktop.kkp_plan import preview_digest

    root, app, controller, _messages = window
    starts, replies, confirmation, reminders = [], [], [], []
    monkeypatch.setattr(kkp_window.messagebox, 'showinfo',
                        lambda title, message, *, parent: reminders.append((title, message, parent)))
    case_url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
                'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    packet = {'step': 'delete', 'tin_suffix': '0000', 'rows': [
        {'tax': 'PPN', 'period': 'Januari 2025', 'worksheet': 'Synthetic A', 'tax_object': 'One',
         'owner_suffix': '11111111'},
        {'tax': 'PPN', 'period': 'Februari 2025', 'worksheet': 'Synthetic B', 'tax_object': 'Two',
         'owner_suffix': '22222222'},
    ]}

    def start(config, *_args, **_kwargs):
        starts.append(config)
        controller.active = True
        controller.operation = 'kkp'
        controller.job_id = 'delete-test'

    def confirm(_title, detail, **options):
        confirmation.append((detail, options['default']))
        return confirmed

    monkeypatch.setattr(controller, 'start_kkp', start, raising=False)
    monkeypatch.setattr(controller, 'read_request', lambda _event: packet, raising=False)
    monkeypatch.setattr(controller, 'respond', lambda *args: replies.append(args) or True, raising=False)
    monkeypatch.setattr(kkp_window.messagebox, 'askyesno', confirm)
    app.show_kkp()
    root.update()
    dialog = app._kkp_dialog
    dialog.url.set(case_url)
    dialog.delete_button.invoke()
    assert starts == [{'url': case_url, 'delete_existing': True}]
    app.on_event({'job_id': controller.job_id, 'type': 'kkp_required', 'request_id': 'delete', 'percent': 5})
    assert dialog.advance.instate(['disabled']) and not replies
    assert dialog.select_all_kkp.winfo_class() == 'TCheckbutton'
    assert not dialog.select_all_kkp.instate(['selected'])
    assert dialog.load.cget('text') == 'Load dan Buat KKP'
    assert dialog.delete_button.cget('text') == 'Pilih dan Hapus KKP'
    assert dialog.close_button.cget('text') == 'Hentikan Proses'
    if select_all:
        dialog.select_all_kkp.invoke()
        assert set(dialog.preview.selection()) == {'1', '2'}
        assert dialog.select_all_kkp.instate(['selected'])
        assert not dialog.advance.instate(['disabled'])
        dialog.select_all_kkp.invoke()
        assert not dialog.preview.selection()
        assert not dialog.select_all_kkp.instate(['selected'])
        assert dialog.advance.instate(['disabled'])
        root.update()
        for timestamp, row, expected in ((1000, '1', {'1'}), (2000, '2', {'1', '2'}),
                                         (3000, '1', {'2'}), (4000, '2', set())):
            dialog.preview.see(row)
            root.update()
            x, y, width, height = dialog.preview.bbox(row, '#1')
            dialog.preview.event_generate('<ButtonPress-1>', x=x + width // 2, y=y + height // 2,
                                          time=timestamp)
            dialog.preview.event_generate('<ButtonRelease-1>', x=x + width // 2, y=y + height // 2,
                                          time=timestamp + 30)
            root.update()
            assert set(dialog.preview.selection()) == expected
            assert dialog.select_all_kkp.instate(['selected']) == (len(expected) == 2)
            assert dialog.advance.instate(['disabled']) == (not expected)
            assert not replies and not confirmation
        dialog.select_all_kkp.invoke()
        assert set(dialog.preview.selection()) == {'1', '2'}
        assert not replies
    else:
        dialog.preview.selection_set('2')
        dialog.preview.event_generate('<<TreeviewSelect>>')
    root.update()
    dialog.advance.invoke()
    assert confirmation[-1][1] == kkp_window.messagebox.NO
    if select_all:
        assert copy_text('kkp.delete.selected_count') + ' 2' in confirmation[-1][0]
        assert '11111111' in confirmation[-1][0] and '22222222' in confirmation[-1][0]
    else:
        assert '22222222' in confirmation[-1][0] and '11111111' not in confirmation[-1][0]
    dialog.advance.invoke()
    assert replies == [('kkp', 'delete', {'delete_indices': [0, 1] if select_all else [1],
                                         'digest': preview_digest(packet), 'confirm': confirmed})]
    controller.active = False
    selected_count = 2 if select_all else 1
    if select_all and confirmed:
        app.on_event({'job_id': controller.job_id, 'type': 'progress', 'stage': 'kkp',
                      'percent': 57, 'processed': 1, 'total': 2, 'message': 'Synthetic progress'})
        assert dialog.preview.set('1', 'status') == copy_text('kkp.delete.done')
    processed = selected_count if outcome == 'COMPLETE' else int(select_all and confirmed)
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': outcome, 'stage': 'kkp',
                  'percent': 100 if outcome == 'COMPLETE' else 5, 'processed': processed,
                  'total': selected_count, 'message_code': message_code, 'message': 'Synthetic completion'})
    if row_status is None:
        assert dialog.status.get() == copy_text('worker.kkp.delete_declined')
        assert dialog.preview.set('2', 'status').endswith('22222222')
    else:
        assert dialog.preview.set('2', 'status') == copy_text(row_status)
    if select_all and confirmed:
        assert dialog.preview.set('1', 'status') == copy_text('kkp.delete.done')
    else:
        assert dialog.preview.set('1', 'status').endswith('11111111')
    assert (copy_text('kkp.delete.incomplete_hint') in dialog.status.get()) == (
        confirmed and outcome in ('PARTIAL', 'CANCELLED', 'ERROR'))
    expected = [(copy_text('tools.kkp'), copy_text('kkp.delete.complete.reminder'), dialog)] if (
        outcome == 'COMPLETE') else []
    assert reminders == expected
    dialog.update_job({'type': 'terminal', 'status': outcome, 'processed': processed, 'total': selected_count})
    assert reminders == expected
    assert not dialog.retry.winfo_ismapped()
    dialog.close_button.invoke()


@pytest.mark.parametrize('path', ['controller', 'worker'])
def test_kkp_uncertain_terminal_displays_its_reviewed_warning(window, monkeypatch, path):
    from spt_desktop import kkp_window
    from spt_desktop.controller import JobController
    from spt_desktop.event_messages import annotate_message

    root, app, controller, _messages = window
    monkeypatch.setattr(kkp_window.messagebox, 'showinfo', lambda *args, **kwargs: None)
    app.show_kkp()
    root.update()
    dialog = app._kkp_dialog
    dialog._working(False)
    controller.active = True
    controller.operation = 'kkp'
    controller.job_id = 'uncertain-terminal'
    if path == 'controller':
        from spt_desktop.controller import _kkp_uncertain_event
        helper = JobController(app.workspace, lambda _event: None)
        helper.operation = 'kkp'
        helper.job_id = controller.job_id
        helper._kkp_write_consent = True
        event = _kkp_uncertain_event(helper)
        key = 'worker.kkp.partial_after_consent'
    else:
        event = {'job_id': controller.job_id, 'type': 'terminal', 'stage': 'kkp',
                 'status': 'PARTIAL', 'percent': 30, 'processed': 1, 'total': 2,
                 'kkp_create_row': 1,
                 'message': 'Batch dihentikan setelah Kertas Kerja diproses. '
                            'Periksa Coretax sebelum menjalankan ulang.'}
        event = annotate_message(event, 'kkp')
        assert event['message_code'] == 'kkp.stop_partial'
        key = 'worker.kkp.stop_partial'
    controller.active = False
    app.on_event(event)
    assert dialog.status.get() == copy_text(key)
    assert copy_text(key) != copy_text('worker.message.unavailable')
    assert 'Periksa Coretax' in dialog.status.get()
    dialog.close_button.invoke()


@pytest.mark.parametrize('include_bundled', [False, True])
def test_kkp_preview_starts_without_refresh_for_uncatalogued_tax(window, monkeypatch, include_bundled):
    root, app, controller, messages = window
    case = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
            'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    starts = []
    monkeypatch.setattr(controller, 'start_kkp', lambda config, *args, **kwargs: starts.append(config),
                        raising=False)
    app.year.set('2025')
    app.show_kkp()
    dialog = app._kkp_dialog
    dialog.url.set(case)
    dialog.taxes['ppn'].set(True)
    dialog.taxes['rupiah'].set(include_bundled)
    # Simulate a genuinely unavailable catalog without relying on shipped omissions.
    worksheet = 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'
    dialog.set_catalog({'rupiah': {worksheet: ['Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa']}})
    root.update()
    dialog.load.invoke()
    expected = {'url': case, 'start': '2025-01', 'end': '2025-12', 'taxes': ['ppn']}
    if include_bundled:
        expected['taxes'].insert(0, 'rupiah')
        expected['choices'] = {'rupiah': {
            'worksheet': 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
            'tax_objects': ['Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa'],
        }}
    assert starts == [expected]
    assert not messages and not dialog.confirmed


@pytest.mark.parametrize('failure', [ValueError, RuntimeError])
def test_kkp_launch_failure_keeps_safe_ui_status_and_records_error_type(window, monkeypatch, failure):
    from spt_desktop import diagnostics

    root, app, controller, _messages = window
    recorded = []

    def fail_launch(*_args, **_kwargs):
        raise failure('Synthetic private details')

    monkeypatch.setattr(controller, 'start_kkp', fail_launch, raising=False)
    monkeypatch.setattr(diagnostics, 'record',
                        lambda event, **fields: recorded.append((event, fields)))
    app.show_kkp()
    dialog = app._kkp_dialog
    dialog.apply_case_selection({'url': (
        'https://coretax.intranet.pajak.go.id/case-management/id-ID/'
        'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')})
    dialog.taxes['ppn'].set(True)
    dialog.set_catalog({})
    root.update()
    dialog.load.invoke()

    assert dialog.status.get() == copy_text('kkp.error.start')
    assert dialog.load.instate(['!disabled'])
    errors = [diagnostics._error_summary(fields['error']) for event, fields in recorded
              if event == 'gui.callback_failed']
    assert [error['type'] for error in errors] == [failure.__name__]
    assert 'Synthetic private details' not in str(errors)


def test_kkp_fresh_profile_has_every_tax_and_preserves_valid_selections(window):
    from spt_desktop.kkp_catalog import load_catalog
    from spt_desktop.kkp_plan import TAXES

    root, app, controller, messages = window
    assert not (app.workspace / 'kkp-catalog.json').exists()
    app.show_kkp()
    dialog = app._kkp_dialog
    catalog = load_catalog(app.workspace)
    assert set(dialog.choice_fields) == set(catalog) == set(TAXES)
    for kind, fields in dialog.choice_fields.items():
        dialog.taxes[kind].set(True)
        root.update()
        assert tuple(fields.worksheet.cget('values')) == tuple(catalog[kind])
        for worksheet, objects in catalog[kind].items():
            fields.worksheet.set(worksheet)
            fields._load_objects()
            if fields._multiple:
                assert list(fields.objects.get(0, 'end')) == objects
                fields.objects.selection_set(0)
            else:
                assert tuple(fields.objects.cget('values')) == tuple(objects)
            assert fields.selection() == {'worksheet': worksheet, 'tax_objects': objects[:1]}
        previous = fields.selection()
        dialog.set_catalog(catalog)
        assert fields.selection() == previous
    assert not controller.active and not messages


def test_kkp_inline_refresh_reloads_open_form_and_accepts_all_unifikasi_objects(window, monkeypatch):
    from datetime import date

    from spt_desktop import kkp_window
    from spt_desktop.kkp_catalog import save_catalog
    from spt_desktop.kkp_plan import TAXES

    root, app, controller, messages = window
    case = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
            'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    from spt_desktop.kkp_catalog import load_catalog

    worksheet = 'Kertas Kerja Pemotongan Pajak'
    objects = load_catalog(app.workspace)['unifikasi'][worksheet]
    assert len(objects) == 8
    starts = []

    def start_kkp(config, browser, headless, *, account):
        starts.append((config, browser, headless, account))
        controller.active = True
        controller.operation = 'kkp'
        controller.job_id = f'kkp-{len(starts)}'
        return controller.job_id

    monkeypatch.setattr(controller, 'start_kkp', start_kkp, raising=False)
    app.preferences.update(browser='chrome', headless=False, identifier='Saved account')
    app.year.set('2025')
    app.show_kkp()
    dialog = app._kkp_dialog
    dialog.url.set(case)
    dialog.taxes['unifikasi'].set(True)
    root.update()
    assert dialog.choice_fields['unifikasi'].worksheet.get() == worksheet
    dialog.load.invoke()
    assert not starts
    assert dialog.status.get() == format_text('kkp.catalog.choose_objects', tax=copy_text('kkp.tax.unifikasi'))

    settings = app.settings()
    assert copy_text('settings.kkp.catalog.refresh') not in tool_buttons(settings)
    app._settings_close()
    dialog.catalog_button.invoke()
    root.update()
    assert app._kkp_catalog_dialog is None
    assert dialog.catalog_button.instate(['disabled']) and dialog.list_button.instate(['disabled'])
    year = date.today().year
    assert starts == [({
        'url': case, 'start': f'{year}-01', 'end': f'{year}-12', 'taxes': list(TAXES), 'catalog_refresh': True,
    }, 'chrome', False, 'Saved account')]
    scope = {'url': case, 'start': '2025-01', 'end': '2025-12', 'taxes': ['unifikasi']}
    assert not dialog.advance.winfo_ismapped() and not dialog.confirmed
    monkeypatch.setattr(kkp_window.messagebox, 'showinfo',
                        lambda *_args, **_kwargs: pytest.fail('Catalog refresh must not show the EWS reminder'))
    save_catalog(app.workspace, {'unifikasi': {worksheet: objects}})
    controller.active = False
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                  'percent': 100, 'processed': 0, 'total': 0,
                  'message': copy_text('worker.kkp.catalog_complete')})
    assert dialog.status.get() == copy_text('worker.kkp.catalog_complete')
    assert dialog.catalog_button.instate(['!disabled'])
    root.update()

    fields = dialog.choice_fields['unifikasi']
    assert fields.worksheet.get() == worksheet and fields.objects.curselection() == ()
    assert str(fields.objects.cget('font')) == 'SPTToolsBody'
    assert fields.objects.winfo_viewable()
    assert dialog.url.get() == case
    fields.objects.selection_set(0, 'end')
    chosen = [fields.objects.get(index) for index in fields.objects.curselection()]
    assert set(chosen) == set(objects)
    dialog.load.invoke()
    assert starts[-1] == ({**scope, 'choices': {'unifikasi': {'worksheet': worksheet, 'tax_objects': chosen}}},
                          'chrome', False, 'Saved account')
    assert len(starts) == 2 and not dialog.confirmed and not messages


@pytest.mark.parametrize('kind', ['pph21', 'ppn'])
def test_kkp_masa_pane_submits_multiple_tax_objects(window, monkeypatch, kind):
    from spt_desktop.kkp_catalog import save_catalog

    root, app, controller, messages = window
    seed = {kind: {'Synthetic worksheet': ['Synthetic A', 'Synthetic B', 'Synthetic C']}}
    save_catalog(app.workspace, seed)
    starts = []
    monkeypatch.setattr(controller, 'start_kkp', lambda config, *args, **kwargs: starts.append(config),
                        raising=False)
    app.show_kkp()
    dialog = app._kkp_dialog
    dialog.url.set('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
                   'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    dialog.taxes[kind].set(True)
    root.update()
    objects = dialog.choice_fields[kind].objects
    assert objects.winfo_viewable()
    assert str(objects.cget('font')) == 'SPTToolsBody'
    objects.selection_set(0)
    objects.selection_set(2)
    dialog.load.invoke()
    assert starts[0]['choices'] == {kind: {
        'worksheet': 'Synthetic worksheet', 'tax_objects': ['Synthetic A', 'Synthetic C'],
    }}
    assert not messages and not dialog.confirmed


@pytest.mark.parametrize(('kind', 'worksheet_index', 'count'), [
    ('unifikasi', 0, 8), ('pph21', 0, 3), ('ppn', 0, 6), ('ppn', 1, 9),
])
def test_kkp_masa_pane_submits_every_bundled_object(window, monkeypatch, kind, worksheet_index, count):
    from spt_desktop.kkp_catalog import load_catalog

    root, app, controller, messages = window
    starts = []
    monkeypatch.setattr(controller, 'start_kkp', lambda config, *args, **kwargs: starts.append(config),
                        raising=False)
    app.show_kkp()
    dialog = app._kkp_dialog
    dialog.url.set('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
                   'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    dialog.taxes[kind].set(True)
    root.update()
    fields = dialog.choice_fields[kind]
    worksheet, objects = list(load_catalog(app.workspace)[kind].items())[worksheet_index]
    assert len(objects) == count
    fields.worksheet.set(worksheet)
    fields._load_objects()
    fields.objects.selection_set(0, 'end')
    dialog.load.invoke()
    assert len(starts) == 1 and starts[0]['choices'] == {
        kind: {'worksheet': worksheet, 'tax_objects': objects},
    }
    assert not messages and not dialog.confirmed


def test_kkp_controller_refuses_choices_that_exceed_the_worker_frame(tmp_path, monkeypatch):
    from spt_desktop.controller import JobController

    controller = JobController(tmp_path, lambda _event: None)
    monkeypatch.setattr(controller, '_start_worker', lambda *_args, **_kwargs: pytest.fail('started worker'))
    caption = 'é' * 350
    taxes = ['rupiah', 'ppn']
    with pytest.raises(ValueError, match='Batch Kertas Kerja belum dapat dimulai'):
        controller.start_kkp({
            'url': ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
                    'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'),
            'start': '2025-01', 'end': '2025-12', 'taxes': taxes,
            'choices': {kind: {'worksheet': caption, 'tax_objects': [caption]} for kind in taxes},
        })


def test_request_close_releases_idle_kkp_and_settings_dialogs(window):
    root, app, controller, messages = window
    app.show_kkp()
    settings = app.settings()
    root.update()
    assert root.grab_current() is settings
    app.request_close()
    assert app._disposed and app._kkp_dialog is None and app._settings_dialog is None
    assert controller.closes == 1 and not messages


@pytest.mark.parametrize('button_name', ['load', 'delete_button', 'catalog_button', 'list_button'])
@pytest.mark.parametrize('empty', ['', '   '])
def test_kkp_empty_url_inline_validation_precedes_other_choices(window, monkeypatch, button_name, empty):
    from spt_desktop import kkp_window

    root, app, controller, _messages = window
    starts, warnings = [], []
    monkeypatch.setattr(controller, 'start_kkp', lambda *args, **kwargs: starts.append(args), raising=False)
    monkeypatch.setattr(kkp_window.messagebox, 'showwarning', lambda *args, **kwargs: warnings.append(args))
    app.show_kkp()
    root.update()
    dialog = app._kkp_dialog
    dialog.url.set(empty)
    getattr(dialog, button_name).invoke()
    root.update()
    assert dialog.url_error.winfo_ismapped()
    assert dialog.url_error.cget('text') == copy_text('kkp.error.url_empty')
    assert str(dialog.url_error.cget('foreground')) == '#b91c1c'
    assert dialog.settings[0].instate(['invalid'])
    assert not starts and not warnings and not controller.active
    dialog.url.set('not a Coretax URL')
    root.update()
    assert not dialog.url_error.winfo_ismapped()
    assert dialog.settings[0].instate(['!invalid'])
    dialog.taxes['ppn'].set(True)
    getattr(dialog, button_name).invoke()
    assert dialog.status.get() == copy_text('kkp.error.route')
    assert not starts


def test_download_kkp_ews_starts_auto_case_scan_and_opens_verified_output(window, monkeypatch, tmp_path):
    root, app, controller, _messages = window
    from spt_desktop import app as gui
    notices = []
    monkeypatch.setattr(gui.messagebox, 'showinfo',
                        lambda title, message, **kwargs: notices.append(
                            (title, message, kwargs.get('parent'))))
    started = []

    def start(browser, headless, *, account, unblock=False):
        started.append((browser, headless, account, unblock))
        controller.operation, controller.job_id, controller.active = 'kkp_ews', 'synthetic-ews', True
        return controller.job_id

    monkeypatch.setattr(controller, 'start_kkp_ews', start, raising=False)
    app.view.kkp_ews_button.invoke()
    dialog = app._tool_scope_dialog
    root.update()
    assert tool_scope_entries(dialog) == []
    labels = []
    checks = []

    def collect(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == 'TLabel':
                labels.append(child.cget('text'))
            elif child.winfo_class() == 'TCheckbutton':
                checks.append(child)
            collect(child)

    collect(dialog)
    assert copy_text('tools.kkp_ews.case') in labels
    assert len(checks) == 1
    trust_check = checks[0]
    assert str(trust_check.cget('text')) == copy_text('tools.kkp_ews.trust_macro')
    assert not trust_check.instate(['selected'])
    tool_buttons(dialog)[copy_text('tools.kkp_ews')].invoke()
    root.update()
    assert app._tool_scope_dialog is None
    assert started == [(app.preferences['browser'], app.preferences['headless'],
                        app.preferences['identifier'], False)]
    assert app.stop_button.instate(['!disabled'])
    controller.active = False
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                  'percent': 100, 'output': str(tmp_path), 'message': 'Unduhan selesai.'})
    assert app._result == tmp_path
    assert app.open_button.instate(['!disabled'])
    assert notices == [(copy_text('tools.kkp_ews'),
                        copy_text('tools.kkp_ews.folder_structure_note'), app.root)]

    # Opt-in unblock applies only when explicitly checked and resets on reopen.
    app.view.kkp_ews_button.invoke()
    dialog = app._tool_scope_dialog
    root.update()
    trust_check, = [widget for widget in dialog.winfo_children()[0].winfo_children()
                    if widget.winfo_class() == 'TCheckbutton']
    assert not trust_check.instate(['selected'])
    trust_check.invoke()
    assert trust_check.instate(['selected'])
    tool_buttons(dialog)[copy_text('tools.kkp_ews')].invoke()
    root.update()
    assert started[-1] == (app.preferences['browser'], app.preferences['headless'],
                           app.preferences['identifier'], True)
    controller.active = False
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                  'percent': 100, 'output': str(tmp_path), 'message': 'Unduhan selesai.'})
    assert len(notices) == 2 and notices[-1] == (
        copy_text('tools.kkp_ews'), copy_text('tools.kkp_ews.folder_structure_note'), app.root)
    app.view.kkp_ews_button.invoke()
    dialog = app._tool_scope_dialog
    root.update()
    reopened_check, = [widget for widget in dialog.winfo_children()[0].winfo_children()
                       if widget.winfo_class() == 'TCheckbutton']
    assert not reopened_check.instate(['selected'])
    tool_buttons(dialog)[copy_text('tools.close')].invoke()


def test_case_selection_dialog_replies_selected_url(window, monkeypatch):
    from spt_desktop.ui_state import begin_export

    root, app, controller, _messages = window
    controller.job_id = 'a' * 32
    controller.active = True
    controller.operation = 'kkp_ews'
    app._ui_state = begin_export(controller.job_id, '', '')
    replies = []
    request_id = 'b' * 32
    first = ('https://ews.intranet.pajak.go.id/mytask/11111111-2222-4333-8444-555555555555'
             '?caseId=0123456789abcdef01234567')
    second = ('https://ews.intranet.pajak.go.id/mytask/22222222-3333-4444-8555-666666666666'
              '?caseId=111111111111111111111111')
    payload = {'cases': [
        {'url': first, 'taxpayer_name': 'PT Synthetic Satu', 'tax_year': '2025', 'case_number': 'C001'},
        {'url': second, 'taxpayer_name': 'PT Synthetic Dua', 'tax_year': '2024', 'case_number': 'C002'},
    ]}
    monkeypatch.setattr(controller, 'read_request', lambda event: payload, raising=False)
    monkeypatch.setattr(controller, 'respond',
                        lambda kind, req, reply: replies.append((kind, req, reply)) or True,
                        raising=False)
    app.on_event({'job_id': controller.job_id, 'type': 'case_required',
                  'request_id': request_id, 'stage': 'case', 'percent': 0,
                  'message': 'Pilih kasus EWS dari daftar My Task.'})
    root.update()
    interaction = app._interaction
    assert interaction is not None and interaction['key'] == (controller.job_id, 'case', request_id)
    dialog = interaction['dialog']
    assert dialog.title() == copy_text('tools.kkp_ews.select_case')
    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)
    tree, = [widget for widget in descendants(dialog) if widget.winfo_class() == 'Treeview']
    rows = [tree.item(iid, 'values') for iid in tree.get_children()]
    assert rows == [('PT Synthetic Satu', '2025', 'C001'), ('PT Synthetic Dua', '2024', 'C002')]
    buttons = tool_buttons(dialog)
    assert buttons[copy_text('tools.kkp_ews.select_case.confirm')].instate(['disabled'])
    tree.selection_set('case-1')
    root.update()
    assert buttons[copy_text('tools.kkp_ews.select_case.confirm')].instate(['!disabled'])
    buttons[copy_text('tools.kkp_ews.select_case.confirm')].invoke()
    root.update()
    assert replies == [('case', request_id, {'case': second})]
    assert app._interaction is None


@pytest.mark.parametrize(('tool', 'route'), [
    ('audit_program', 'case-routing'), ('kkp', 'case-pinned-components'),
])
@pytest.mark.parametrize('decision', ['confirm', 'cancel', 'partial', 'stop'])
def test_generator_picker_uses_coretax_case_selection(window, monkeypatch, tool, route, decision):
    root, app, controller, _messages = window
    calls = []
    url = (f'https://coretax.intranet.pajak.go.id/case-management/id-ID/{route}/'
           '11111111-2222-4333-8444-000000000001')

    def start_my_cases(*_args, selection, **_kwargs):
        calls.append(selection)
        controller.job_id = 'c' * 32
        controller.active = True
        controller.operation = 'my_cases'
        return controller.job_id

    monkeypatch.setattr(controller, 'start_my_cases', start_my_cases, raising=False)
    is_partial = decision == 'partial'
    monkeypatch.setattr(controller, 'take_my_cases_result', lambda: {'partial': is_partial, 'rows': [
        {'url': url, 'taxpayer_name': 'Synthetic Taxpayer', 'tax_year': '2025', 'case_number': 'C001'},
    ]}, raising=False)

    if tool == 'audit_program':
        app.show_audit_program()
        editor = app._audit_program_window
        link = editor.fields['case_url']
    else:
        app.show_kkp()
        editor = app._kkp_dialog
        link = editor.url
    editor.case_picker_button.invoke()
    assert calls == [tool]
    if decision == 'stop':
        monkeypatch.setattr(controller, 'stop', lambda: False)
        app.stop()
    controller.active = False
    app.on_event({'job_id': controller.job_id, 'type': 'terminal',
                  'status': 'PARTIAL' if is_partial else 'COMPLETE'})
    root.update()
    dialog = app._tool_scope_dialog
    if decision == 'partial':
        buttons = tool_buttons(dialog)
        assert copy_text('tools.kkp_ews.select_case.confirm') not in buttons
        buttons[copy_text('tools.close')].invoke()
    elif decision != 'stop':
        tree = dialog.nametowidget('picker.table.cases')
        assert tree.item('case-0', 'values') == ('Synthetic Taxpayer', '2025', 'C001')
        tree.selection_set('case-0')
        root.update()
        tool_buttons(dialog)[copy_text(f'tools.kkp_ews.select_case.{decision}')].invoke()

    assert app._tool_scope_dialog is None
    assert link.get() == (url if decision == 'confirm' else '')
    expected_loads = [url] if tool == 'audit_program' and decision == 'confirm' else []
    assert [start[0] for start in controller.audit_starts] == expected_loads


@pytest.mark.parametrize('rows', [[], [
    {'tax': 'SPT Masa PPN', 'period': 'Januari 2025', 'worksheet': 'Synthetic worksheet', 'tax_object': 'Synthetic object'},
    {'tax': 'SPT Masa PPh Unifikasi', 'period': 'Februari 2025', 'worksheet': 'Synthetic worksheet',
     'tax_object': 'Synthetic object'},
]])
def test_kkp_inventory_lists_read_only_without_write_confirmation(window, monkeypatch, rows):
    from spt_desktop import kkp_window
    from spt_desktop.kkp_plan import preview_digest

    root, app, controller, _messages = window
    starts, receipts = [], []
    case = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
            'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
    def start(config, *_args, **_kwargs):
        starts.append(config)
        controller.active = True
        controller.operation = 'kkp'
        controller.job_id = 'synthetic-inventory'
    monkeypatch.setattr(controller, 'start_kkp', start, raising=False)
    monkeypatch.setattr(controller, 'respond', lambda kind, rid, reply: (receipts.append((kind, rid, reply)), True)[1],
                        raising=False)
    monkeypatch.setattr(kkp_window.messagebox, 'showinfo', lambda *a, **k: pytest.fail('No success write popup'))
    monkeypatch.setattr(kkp_window.messagebox, 'askyesno', lambda *a, **k: pytest.fail('No write consent'))
    app.show_kkp()
    dialog = app._kkp_dialog
    root.update()
    assert not dialog.url.get() and dialog._url_placeholder.winfo_ismapped()
    assert dialog._url_placeholder.cget('text') == copy_text('kkp.url.placeholder')
    dialog.url.set(case)
    root.update()
    assert not dialog._url_placeholder.winfo_ismapped()
    dialog.list_button.invoke()
    assert starts == [{'url': case, 'list_existing': True}]
    assert all(button.instate(['disabled']) for button in
               (dialog.load, dialog.delete_button, dialog.catalog_button, dialog.list_button))
    packet = {'step': 'inventory', 'rows': rows}
    monkeypatch.setattr(controller, 'read_request', lambda _event: packet, raising=False)
    app.on_event({'job_id': controller.job_id, 'type': 'kkp_required', 'request_id': 'inventory', 'percent': 5})
    assert receipts == [('kkp', 'inventory', {'received': True, 'digest': preview_digest(packet)})]
    assert dialog.pending is None and not dialog.confirmed
    assert not dialog.advance.winfo_ismapped() and not dialog.select_all_kkp.winfo_ismapped()
    assert str(dialog.preview.cget('selectmode')) == 'browse'
    controller.active = False
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE', 'percent': 100,
                  'processed': len(rows), 'total': len(rows), 'message': copy_text('worker.kkp.list_complete')})
    assert len(dialog.preview.get_children()) == len(rows)
    assert all(dialog.preview.set(row, 'status') == copy_text('kkp.row.existing')
               for row in dialog.preview.get_children())
    assert dialog.status.get().endswith(str(len(rows)))
    assert dialog.list_button.instate(['!disabled'])
    dialog.url.set('')
    root.update()
    assert not dialog.preview.get_children() and dialog._url_placeholder.winfo_ismapped()


def test_kkp_corporate_currency_tabs_are_exclusive_and_generator_maximizes(window):
    root, app, controller, _messages = window
    app.show_kkp()
    dialog = app._kkp_dialog
    root.update()
    assert not dialog.transient()
    assert dialog.resizable() == (1, 1)
    dialog.state('zoomed')
    root.update()
    assert dialog.state() == 'zoomed'
    dialog.state('normal')
    root.update()
    assert dialog.state() == 'normal'
    dialog.taxes['ppn'].set(True)
    dialog.taxes['rupiah'].set(True)
    root.update()
    assert dialog._choice_tabs.tab(dialog.choice_fields['rupiah'], 'text') == 'Badan Rupiah'
    assert dialog.taxes['rupiah'].get() and not dialog.taxes['dolar'].get()
    dialog.taxes['dolar'].set(True)
    root.update()
    assert dialog._choice_tabs.tab(dialog.choice_fields['dolar'], 'text') == 'Badan Dollar'
    assert dialog.taxes['dolar'].get() and not dialog.taxes['rupiah'].get()
    assert dialog._choice_tabs.tab(dialog.choice_fields['rupiah'], 'state') == 'hidden'
    dialog.taxes['rupiah'].set(True)
    root.update()
    assert dialog.taxes['rupiah'].get() and not dialog.taxes['dolar'].get()
    assert dialog._choice_tabs.tab(dialog.choice_fields['dolar'], 'state') == 'hidden'
    assert dialog.taxes['ppn'].get() and not controller.active


def test_kkp_selected_tax_highlight_tracks_notebook(window):
    root, app, _controller, _messages = window
    app.show_kkp()
    dialog = app._kkp_dialog
    dialog.taxes['pph21'].set(True)
    dialog.taxes['ppn'].set(True)
    dialog._choice_tabs.select(dialog.choice_fields['ppn'])
    root.update()
    assert dialog._selected_tax.winfo_ismapped()
    assert dialog._selected_tax.cget('text') == copy_text('kkp.tax.ppn')
    assert str(dialog._selected_tax.cget('background')) == '#dbeafe'
    dialog._choice_tabs.select(dialog.choice_fields['pph21'])
    root.update()
    assert dialog._selected_tax.cget('text') == copy_text('kkp.tax.pph21')
    dialog.taxes['pph21'].set(False)
    dialog.taxes['ppn'].set(False)
    root.update()
    assert not dialog._selected_tax.winfo_ismapped()


def test_kkp_action_buttons_wrap_at_minimum_width(window):
    root, app, _controller, _messages = window
    app.show_kkp()
    dialog = app._kkp_dialog
    root.update()
    dialog.geometry(f'{dialog.minsize()[0]}x{dialog.winfo_height()}')
    root.update()
    assert dialog._compact_actions
    assert int(dialog._secondary_actions.grid_info()['row']) == 1
    assert all(button.winfo_ismapped() for button in
               (dialog.load, dialog.delete_button, dialog.catalog_button, dialog.list_button, dialog.close_button))
    for button in (dialog.catalog_button, dialog.list_button, dialog.close_button):
        assert button.winfo_rootx() + button.winfo_width() <= dialog.winfo_rootx() + dialog.winfo_width()


def test_kkp_case_link_is_read_only_and_switching_case_clears_old_results(window):
    root, app, _controller, _messages = window
    app.show_kkp()
    dialog = app._kkp_dialog
    entry = dialog.settings[0]
    dialog.focus_force()
    root.update()
    assert dialog._url_placeholder.winfo_ismapped()
    assert entry.instate(['readonly'])
    entry.insert(0, 'synthetic')
    assert dialog.url.get() == ''

    base = 'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-pinned-components/'
    first = base + '00000000-0000-4000-8000-000000000001'
    second = base + '00000000-0000-4000-8000-000000000002'
    dialog.apply_case_selection({'url': first})
    dialog.preview.insert('', 'end', iid='old')
    dialog._retry_config = {'url': first}
    dialog.apply_case_selection({'url': second})
    root.update()
    assert not dialog._url_placeholder.winfo_ismapped()
    assert dialog.url.get() == second
    assert not dialog.preview.get_children()
    assert dialog._retry_config is None


def test_upload_kkp_ews_dialog_collects_folder(window, monkeypatch, tmp_path):
    root, app, controller, _messages = window
    folder = tmp_path / 'KKP EWS'
    folder.mkdir()
    started = []

    def start_upload(selected, browser, headless, *, account):
        started.append((selected, browser, headless, account))
        controller.operation, controller.job_id, controller.active = 'kkp_ews_upload', 'synthetic-upload', True
        return controller.job_id

    monkeypatch.setattr(controller, 'start_kkp_ews_upload', start_upload, raising=False)
    app.view.kkp_ews_upload_button.invoke()
    dialog = app._tool_scope_dialog
    settle(root)
    assert dialog.title() == copy_text('tools.kkp_ews_upload')
    entries = [widget for widget in dialog.winfo_children()[0].winfo_children()
               for widget in (widget, *widget.winfo_children()) if widget.winfo_class() == 'TEntry']
    assert len(entries) == 1
    folder_entry, = entries
    assert folder_entry.get() == ''
    tool_buttons(dialog)[copy_text('tools.kkp_ews_upload')].invoke()
    root.update()
    assert folder_entry.instate(['invalid']) and not started
    folder_entry.insert(0, str(tmp_path / 'missing'))
    tool_buttons(dialog)[copy_text('tools.kkp_ews_upload')].invoke()
    assert folder_entry.instate(['invalid']) and not started
    folder_entry.delete(0, 'end')
    folder_entry.insert(0, str(folder))
    tool_buttons(dialog)[copy_text('tools.kkp_ews_upload')].invoke()
    root.update()
    assert app._tool_scope_dialog is None
    assert started == [(str(folder), app.preferences['browser'],
                        app.preferences['headless'], app.preferences['identifier'])]
    assert app.status.get() == copy_text('tools.kkp_ews_upload.preparing')
    assert app.view.kkp_ews_upload_button.instate(['disabled'])
    controller.active = False
    app.on_event({'job_id': controller.job_id, 'type': 'terminal', 'status': 'COMPLETE',
                  'percent': 100, 'output': str(folder), 'message': 'Unggahan KKP EWS selesai.'})
    assert app._result == folder


def test_upload_stop_keeps_valid_complete_result_and_controls(window, tmp_path):
    from spt_desktop.ui_state import begin_export

    root, app, controller, _messages = window
    folder = tmp_path / 'KKP EWS'
    folder.mkdir()
    job_id = 'synthetic-upload-stop'
    controller.active = True
    controller.operation = 'kkp_ews_upload'
    controller.job_id = job_id
    app._ui_state = begin_export(job_id, '', '')
    app.view.render(app._ui_state, active=True)
    app.on_event({'job_id': job_id, 'type': 'progress', 'stage': 'kkp_ews_upload',
                  'percent': 50, 'message': 'KKP EWS terunggah 1/2.',
                  'processed': 1, 'total': 2, 'verified': 1})
    root.update()

    app.stop_button.invoke()
    root.update()
    assert controller.stops == 1
    assert app._ui_state.view_state == 'stopping'
    assert app.stop_button.instate(['disabled'])

    # Worker exited 0 after its preserved COMPLETE terminal; the controller is idle.
    controller.active = False
    controller.returncode = 0
    app.on_event({'job_id': job_id, 'type': 'terminal', 'stage': 'finished',
                  'status': 'COMPLETE', 'percent': 100, 'output': str(folder),
                  'message': 'Unggahan KKP EWS selesai.', 'verified': 2, 'total': 2})
    root.update()

    assert app._ui_state.terminal_status == 'COMPLETE'
    assert app._ui_state.view_state == 'complete'
    assert app._ui_state.output == str(folder)
    assert app._result == folder
    assert app.start_button.instate(['!disabled'])
    assert app.open_button.instate(['!disabled'])


def test_upload_confirmation_dialog_replies_once(window, monkeypatch, tmp_path):
    from spt_desktop.ui_state import begin_export

    root, app, controller, _messages = window
    folder = tmp_path / 'KKP EWS'
    folder.mkdir()
    scope = tmp_path / '0000000000000001 - Synthetic WP' / '2025'
    controller.job_id = 'a' * 32
    controller.active = True
    controller.operation = 'kkp_ews_upload'
    app._ui_state = begin_export(controller.job_id, '', '')
    replies = []
    request_id = 'b' * 32
    payload = {'folder': str(folder), 'scope': str(scope),
               'files': ['SPT Badan/Januari - Desember 2025.xlsm'],
               'field': 'firstFile'}
    monkeypatch.setattr(controller, 'read_request', lambda event: payload, raising=False)
    monkeypatch.setattr(controller, 'respond',
                        lambda kind, req, reply: replies.append((kind, req, reply)) or True,
                        raising=False)
    app.on_event({'job_id': controller.job_id, 'type': 'upload_required',
                  'request_id': request_id, 'stage': 'upload', 'percent': 0,
                  'message': 'Konfirmasi unggahan KKP EWS.'})
    root.update()
    interaction = app._interaction
    assert interaction is not None and interaction['key'] == (controller.job_id, 'upload', request_id)
    dialog = interaction['dialog']
    labels = []

    def collect_labels(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == 'TLabel':
                labels.append(child.cget('text'))
            collect_labels(child)

    collect_labels(dialog)
    assert copy_text('upload.scope_label') in labels and str(scope) in labels
    buttons = tool_buttons(dialog)
    assert copy_text('upload.confirm') in buttons and copy_text('upload.cancel') in buttons
    buttons[copy_text('upload.confirm')].invoke()
    root.update()
    assert replies == [('upload', request_id, {'upload': True})]
    assert app._interaction is None


def _force_paper_selection(editor, keep_indices):
    """Simulate selection drift for scope-recheck tests.

    The display-only listbox refuses every mutation while disabled, so a
    test that needs a drifted scope toggles the Tk state directly.
    """
    editor.paper_list.configure(state='normal')
    editor.paper_list.selection_clear(0, 'end')
    for index in keep_indices:
        editor.paper_list.selection_set(index)
    editor.paper_list.configure(state='disabled')


def _audit_editor_with_positions(root, app):
    from spt_desktop.audit_program import AuditPosition, WORKING_PAPERS

    editor, _draft = _open_loaded_audit_program(root, app)
    paper = WORKING_PAPERS[0]
    # Strict #610 stores and validates catalog-mapped return types, so the
    # fixture rows use real bundled catalog captions for the first paper.
    editor.positions[:] = [
        AuditPosition(paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01'),
        AuditPosition(paper, 'SPT Pajak Penghasilan Badan Dolar', 'EWS_SDT_SD_TOT02_ACC02'),
        AuditPosition(paper, 'SPT Masa PPh Pasal 21/26', 'EWS_SDT_SD_TOT03_ACC03'),
    ]
    editor._show_positions()
    return editor


def _dialog_buttons(dialog):
    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    return {widget.cget('text'): widget for widget in descendants(dialog)
            if widget.winfo_class() == 'TButton'}




def test_audit_program_duplicate_opens_a_prefilled_dialog_with_the_next_free_code(window):
    from spt_desktop.audit_program import next_free_position, position_label

    root, app, _controller, _messages = window
    editor = _audit_editor_with_positions(root, app)
    editor.position_table.selection_set('0')
    root.update()
    editor.duplicate_button.invoke()
    root.update()
    dialog = editor._position_dialog
    assert dialog is not None
    assert dialog.title() == copy_text('audit_program.duplicate_position')
    # An exact copy would share its source row's canonical duplicate key, so
    # Duplikat Pos opens the position dialog as a template instead: the source
    # row's values pre-fill it with the NEXT FREE catalog position, shown as
    # its readable caption, and Terapkan stores the canonical code.
    free_code = next_free_position(
        editor.positions[0].working_paper, editor.positions, editor._catalog)
    free_label = position_label(
        free_code, editor.positions[0].working_paper, editor._catalog)
    assert free_code is not None and free_label != free_code
    position = next(child for child in dialog.winfo_children()
                    for child in (child, *child.winfo_children())
                    if child.winfo_class() == 'TCombobox'
                    and int(child.grid_info()['row']) == 5)
    assert position.get() == free_label
    _dialog_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    assert len(editor.positions) == 4
    assert editor.positions[3].position == free_code
    assert editor.positions[3].working_paper == editor.positions[0].working_paper
    assert editor.positions[3].return_type == 'ICT_RCITR'
    assert len(editor.position_table.get_children()) == 4
    assert len(editor.uraian_table.get_children()) == 4
    assert tuple(editor.position_table.item('3', 'values'))[2] == free_label
    assert tuple(editor.uraian_table.item('3', 'values'))[2] == free_label
    assert editor._position_dialog is None


def test_audit_program_duplicate_template_still_refuses_the_source_code(window):
    root, app, _controller, _messages = window
    editor = _audit_editor_with_positions(root, app)
    editor.position_table.selection_set('0')
    root.update()
    editor.duplicate_button.invoke()
    root.update()
    dialog = editor._position_dialog
    entry = next(child for child in dialog.winfo_children()
                 for child in (child, *child.winfo_children())
                 if child.winfo_class() == 'TCombobox'
                 and int(child.grid_info()['row']) == 5)
    # Typing the source row's own code back in reproduces the canonical
    # duplicate the strict validator refuses; the dialog stays open and the
    # table keeps exactly three rows in both linked tabs.
    entry.set('EWS_SDT_SD_TOT01_ACC01')
    _dialog_buttons(dialog)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    labels = []

    def collect_labels(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == 'TLabel':
                labels.append(str(child.cget('text')))
            collect_labels(child)

    collect_labels(dialog)
    assert copy_text('audit_program.error.duplicate') in labels
    assert len(editor.positions) == 3
    assert len(editor.position_table.get_children()) == 3
    assert len(editor.uraian_table.get_children()) == 3
    assert editor._position_dialog is not None
    dialog.destroy()
    root.update()


def test_audit_program_removes_bulk_and_csv_controls_and_keeps_detail_in_business_tab(window):
    root, app, _controller, _messages = window
    editor = _audit_editor_with_positions(root, app)
    assert not hasattr(editor, 'bulk_button')
    assert not hasattr(editor, 'import_button')
    assert hasattr(editor, '_detail_dialog')
    assert hasattr(editor, 'detail_table')

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    tabs = tuple(editor.notebook.tab(index, 'text')
                 for index in range(editor.notebook.index('end')))
    assert 'Detail Tujuan, Teknik, dan Prosedur Pemeriksaan' not in tabs
    button_texts = [button.cget('text') for button in editor._section_buttons]
    assert 'Detail Tujuan, Teknik, dan Prosedur Pemeriksaan' not in button_texts
    assert 'Terapkan ke Pos Terpilih' not in button_texts
    assert 'Impor CSV' not in button_texts
    business_tab = editor.nametowidget(editor.notebook.tabs()[1])
    business_widgets = tuple(descendants(business_tab))
    assert editor.detail_table in business_widgets
    assert not hasattr(editor, 'notes')
    assert editor.detail_table.heading('purpose', 'text') == 'Tujuan Kegiatan'
    assert editor.detail_table.heading('technique', 'text') == 'Teknik Pemeriksaan'
    assert editor.detail_table.heading('procedure', 'text') == 'Prosedur Pemeriksaan'
    assert editor._snapshot().detail_rows == ()
    # The Pos-pos SPT and Program Uraian tabs show the same linked rows.
    assert tuple(editor.position_table.get_children()) == tuple(
        editor.uraian_table.get_children()) == ('0', '1', '2')


def test_audit_program_adds_edits_resets_and_removes_a_detail_row(window):
    from spt_desktop.audit_program import AuditDetail

    root, app, _, _ = window
    editor, _draft = _open_loaded_audit_program(root, app)
    root.update_idletasks()

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    tool_buttons(editor)[copy_text('audit_program.detail.add')].invoke()
    dialog = editor._detail_dialog
    assert dialog is not None
    assert dialog.title() == copy_text('audit_program.detail.title') == (
        'Detail Tujuan Teknik dan Prosedur Pemeriksaan')
    dialog_labels = {widget.cget('text') for widget in descendants(dialog)
                     if widget.winfo_class() == 'TLabel'}
    assert {copy_text('audit_program.detail.purpose'),
            copy_text('audit_program.detail.technique'),
            copy_text('audit_program.detail.procedure')} == {
                'Tujuan Kegiatan', 'Teknik Pemeriksaan', 'Prosedur Audit'}
    assert {'Tujuan Kegiatan', 'Teknik Pemeriksaan', 'Prosedur Audit'} <= dialog_labels
    buttons = tool_buttons(dialog)
    assert set(buttons) == {
        copy_text('audit_program.detail.save'),
        copy_text('audit_program.detail.reset'),
    }
    assert copy_text('audit_program.detail.save') == 'Simpan'
    assert copy_text('audit_program.detail.reset') == 'Atur Ulang'
    # Apply without a purpose refuses and keeps the dialog open.
    buttons[copy_text('audit_program.detail.save')].invoke()
    assert editor._detail_dialog is dialog
    assert editor._snapshot().detail_rows == ()

    body = dialog.winfo_children()[0]
    purpose_entry = next(w for w in body.winfo_children()
                         if w.winfo_class() == 'TEntry'
                         and int(w.grid_info()['row']) == 1)
    procedure_entry = next(w for w in body.winfo_children()
                           if w.winfo_class() == 'TEntry'
                           and int(w.grid_info()['row']) == 5)
    technique_box = next(w for w in descendants(dialog)
                         if w.winfo_class() == 'Listbox')
    purpose_entry.insert(0, 'Tujuan sementara')
    procedure_entry.insert(0, 'Prosedur sementara')
    technique_box.selection_set(0)
    buttons[copy_text('audit_program.detail.reset')].invoke()
    assert purpose_entry.get() == ''
    assert procedure_entry.get() == ''
    assert technique_box.curselection() == ()
    assert copy_text('audit_program.error.detail') not in {
        str(widget.cget('text')) for widget in descendants(dialog)
        if widget.winfo_class() == 'TLabel'}

    first_technique = technique_box.get(0)
    purpose_entry.insert(0, 'Tujuan sintetis')
    procedure_entry.insert(0, 'Prosedur sintetis')
    technique_box.selection_set(0)
    buttons[copy_text('audit_program.detail.save')].invoke()
    root.update()
    assert editor._detail_dialog is None
    assert editor._snapshot().detail_rows == (
        AuditDetail('Tujuan sintetis', first_technique, 'Prosedur sintetis'),)
    assert editor.detail_table.selection() == ('0',)
    assert tuple(editor.detail_table.item('0', 'values')) == (
        'Tujuan sintetis', first_technique, 'Prosedur sintetis')

    tool_buttons(editor)[copy_text('audit_program.detail.edit')].invoke()
    dialog = editor._detail_dialog
    assert dialog is not None
    body = dialog.winfo_children()[0]
    edit_purpose = next(w for w in body.winfo_children()
                        if w.winfo_class() == 'TEntry'
                        and int(w.grid_info()['row']) == 1)
    edit_procedure = next(w for w in body.winfo_children()
                          if w.winfo_class() == 'TEntry'
                          and int(w.grid_info()['row']) == 5)
    edit_technique = next(w for w in descendants(dialog)
                          if w.winfo_class() == 'Listbox')
    assert edit_purpose.get() == 'Tujuan sintetis'
    assert edit_procedure.get() == 'Prosedur sintetis'
    assert edit_technique.curselection() == (0,)
    edit_purpose.delete(0, 'end')
    edit_purpose.insert(0, 'Tujuan sementara')
    edit_procedure.delete(0, 'end')
    edit_technique.selection_clear(0, 'end')
    tool_buttons(dialog)[copy_text('audit_program.detail.reset')].invoke()
    assert edit_purpose.get() == 'Tujuan sintetis'
    assert edit_procedure.get() == 'Prosedur sintetis'
    assert edit_technique.curselection() == (0,)
    # The open detail dialog is resolved before another action or discard.
    tool_buttons(editor)[copy_text('audit_program.detail.remove')].invoke()
    assert editor._detail_dialog is dialog
    assert len(editor._snapshot().detail_rows) == 1

    edit_purpose.delete(0, 'end')
    edit_purpose.insert(0, 'Tujuan pengganti')
    tool_buttons(dialog)[copy_text('audit_program.detail.save')].invoke()
    root.update()
    assert editor._detail_dialog is None
    assert editor._snapshot().detail_rows == (
        AuditDetail('Tujuan pengganti', first_technique, 'Prosedur sintetis'),)

    tool_buttons(editor)[copy_text('audit_program.detail.remove')].invoke()
    assert editor._snapshot().detail_rows == ()

    # A committed live load decodes its Detail Tujuan rows into the table.
    from dataclasses import replace

    from spt_desktop.audit_program import draft_to_record

    loaded_detail = AuditDetail('Tujuan live', first_technique, 'Prosedur live')
    loaded_draft = replace(
        _audit_draft_from_catalog(AUDIT_URL), detail_rows=(loaded_detail,))
    assert editor.stage_loaded({
        'step': 'loaded', 'draft': draft_to_record(loaded_draft),
        'digest': 'b' * 64, 'overlay': {},
        'catalog_digest': _catalog_digest(editor._catalog)})
    editor.mark_staged_accepted()
    assert editor.commit_loaded()
    root.update()
    assert editor._snapshot().detail_rows == (loaded_detail,)
    assert tuple(editor.detail_table.item('0', 'values')) == (
        'Tujuan live', first_technique, 'Prosedur live')


def test_audit_program_position_picker_offers_readable_choices_and_maps_to_code(window):
    from spt_desktop.audit_program import WORKING_PAPERS, position_choice_options

    root, app, _controller, _messages = window
    editor = _audit_editor_with_positions(root, app)
    editor.add_button.invoke()
    root.update()
    dialog = editor._position_dialog
    paper_field = next(child for child in dialog.winfo_children()
                       for child in (child, *child.winfo_children())
                       if child.winfo_class() == 'TCombobox'
                       and int(child.grid_info()['row']) == 1)
    paper_field.set(WORKING_PAPERS[0])
    paper_field.event_generate('<<ComboboxSelected>>')
    root.update()
    options = position_choice_options(WORKING_PAPERS[0], editor._catalog)
    pick_button = _dialog_buttons(dialog)[copy_text('audit_program.pick_position')]
    pick_button.invoke()
    root.update()
    picker = next(child for child in editor.winfo_children()
                  if child.winfo_class() == 'Toplevel'
                  and child.title() == copy_text('audit_program.pick_position'))
    listbox = next(child for child in picker.winfo_children()
                   for child in (child, *child.winfo_children())
                   if child.winfo_class() == 'Listbox')
    assert listbox.get(0) == options[0][0]
    assert not listbox.get(0).startswith('EWS_')
    listbox.selection_set(0)
    _dialog_buttons(picker)[copy_text('audit_program.apply_position')].invoke()
    root.update()
    entry = next(child for child in dialog.winfo_children()
                 for child in (child, *child.winfo_children())
                 if child.winfo_class() == 'TCombobox'
                 and int(child.grid_info()['row']) == 5)
    assert entry.get() == options[0][0]
    dialog.destroy()
    picker.destroy()
    root.update()

def test_audit_program_has_no_suggest_from_data_control_or_copy(window):
    root, app, _controller, _messages = window
    app.show_audit_program()
    root.update()
    editor = app._audit_program_window

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    texts = [str(widget.cget('text')) for widget in descendants(editor)
             if 'text' in widget.keys()]
    assert not hasattr(editor, 'suggest_button')
    assert not any(key.startswith('audit_program.suggest') for key in COPY)
    assert 'Saran dari Data' not in texts
    assert not any('Saran dari Data' in value for value in COPY.values())


def test_audit_program_upload_confirmation_and_completion(window, tmp_path, monkeypatch):
    import hashlib
    import io
    from types import SimpleNamespace
    from spt_desktop import audit_program_window
    from spt_desktop.interaction import _write_message, read_message

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    source = tmp_path / 'Lampiran Uji.pdf'
    source.write_bytes(b'%PDF synthetic')
    job_id = 'synthetic-upload'
    controller = _audit_controller(tmp_path, url)
    controller.active = False
    controller._audit_program_upload = True
    controller.process = SimpleNamespace(poll=lambda: None, returncode=None,
                                         stdin=io.StringIO(), stdout=None, stderr=None)
    starts = []

    def start(target, browser, headless, *, account='', sync_catalog=False, save=False,
              upload=False, file=None, document_number=None, digest=None, overlay=None,
              upload_fields=None):
        starts.append({'target': target, 'browser': browser, 'headless': headless,
                       'account': account, 'sync': sync_catalog, 'save': save,
                       'upload': upload, 'file': file,
                       'document_number': document_number,
                       'digest': digest, 'overlay': overlay,
                       'upload_fields': upload_fields})
        controller.active = True
        controller.operation = 'audit_program'
        controller.job_id = job_id
        return job_id

    monkeypatch.setattr(controller, 'start_audit_program', start, raising=False)
    app.controller = controller
    monkeypatch.setattr(audit_program_window.filedialog, 'askopenfilename',
                        lambda **_: str(source))
    editor.attachment_label.set('Nomor Uji')
    editor.upload_attachment_button.invoke()
    assert editor._upload_dialog is not None
    dialog_fields = editor._upload_dialog_fields
    assert dialog_fields['label'].get() == 'Nomor Uji'
    assert dialog_fields['document_no'].get() == 'Nomor Uji'
    assert dialog_fields['subject'].get() == (
        '[AUD20053] Lampiran Pemberitahuan Pemeriksaan')
    dialog_fields['document_no'].set('Nomor Dokumen Uji')
    dialog_fields['document_date'].set('29-12-2026')
    dialog_fields['receipt_date'].set('30-12-2026')
    dialog_fields['subject'].set('Perihal Uji')
    dialog_fields['sender'].set('Pengirim Uji')
    dialog_fields['originality'].set('Copy')
    dialog_fields['description'].set('Deskripsi Uji')
    dialog_fields['notes'].set('Catatan Uji')
    dialog_fields['tag'].set('Tag Uji')
    dialog_fields['language'].set('English')
    dialog_fields['tax_year'].set('2025')
    dialog_fields['tax_month'].set('Juni')
    editor._upload_dialog_choose_button.invoke()
    assert editor._upload_dialog_file.get() == str(source)
    editor._upload_dialog_save_button.invoke()
    assert editor._upload_dialog is None
    expected_fields = {
        'document_no': 'Nomor Dokumen Uji',
        'document_date': '2026-12-29', 'receipt_date': '2026-12-30',
        'subject': 'Perihal Uji', 'sender': 'Pengirim Uji',
        'originality': 'Copy', 'description': 'Deskripsi Uji',
        'notes': 'Catatan Uji', 'tag': 'Tag Uji', 'language': 'en-EN',
        'tax_year': '2025', 'tax_month': 'TD.00706'}
    assert starts == [{
        'target': url, 'browser': 'msedge', 'headless': True, 'account': '',
        'sync': False, 'save': False, 'upload': True, 'file': str(source),
        'document_number': 'Nomor Uji', 'digest': 'a' * 64, 'overlay': {},
        'upload_fields': expected_fields}]
    assert editor._upload_active and editor._load_active
    assert editor.upload_attachment_button.instate(['disabled'])
    assert app.status.get() == copy_text('audit_program.upload_loading')
    prompts = []

    def confirm(title, body, **kwargs):
        prompts.append((title, body, kwargs))
        return True

    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno', confirm)
    request_id = 'f' * 32
    packet = {'step': 'confirm_upload', 'case_url': url,
              'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
              'filename': 'Lampiran Uji.pdf', 'size': 14,
              'sha256': hashlib.sha256(b'%PDF synthetic').hexdigest(),
              'document_number': 'Nomor Uji', 'upload_fields': expected_fields}
    controller._audit_program_upload_fields = dict(expected_fields)
    _write_message(tmp_path / 'jobs' / job_id, job_id, request_id, packet)
    controller._pending_request = (job_id, 'audit_program_upload', request_id)
    app._on_audit_program_event({
        'job_id': job_id, 'type': 'audit_program_upload_required',
        'request_id': request_id, 'stage': 'audit_program_upload', 'percent': 40,
        'message': copy_text('worker.audit_program.upload_review')})
    assert len(prompts) == 1
    assert prompts[0][0] == copy_text('audit_program.upload_attachment')
    body = prompts[0][1]
    assert body.count(url) == 1 and 'Synthetic taxpayer' in body
    assert '0000000000000000' in body and 'Lampiran Uji.pdf' in body
    assert '14 byte' in body and packet['sha256'] in body and 'Nomor Uji' in body
    for shown in ('Nomor Dokumen Uji', '29-12-2026', '30-12-2026',
                  'Perihal Uji', 'Pengirim Uji', 'Copy', 'Deskripsi Uji',
                  'Catatan Uji', 'Tag Uji', 'English', '2025', 'Juni'):
        assert shown in body
    assert prompts[0][2] == {'parent': editor, 'default': 'no'}
    assert read_message(tmp_path / 'jobs' / job_id, job_id, request_id,
                        reply=True) == {
        'confirm': True, 'upload_fields': expected_fields}
    assert controller._audit_program_upload_consent is True
    assert 'audit_program_upload' in controller.process.stdin.getvalue()
    app._on_audit_program_event({
        'job_id': job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'COMPLETE', 'percent': 100, 'output': None,
        'message': copy_text('worker.audit_program.upload_complete'),
        'message_code': 'audit_program.upload_complete'})
    assert not editor._upload_active and not editor._load_active
    assert not editor._live_loaded and editor.status.get() == copy_text(
        'worker.audit_program.upload_complete')
    assert editor.upload_attachment_button.instate(['disabled'])
    assert editor.delete_attachment_button.instate(['disabled'])
    assert editor.post_button.instate(['disabled'])
    assert editor.attachment_table.get_children() == ()
    assert editor.load_button.instate(['!disabled'])
    controller.active = False


def test_audit_program_upload_dialog_layout_and_validation(window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    editor.upload_attachment_button.invoke()
    dialog = editor._upload_dialog
    assert dialog is not None

    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    label_rows = {}
    for widget in descendants(dialog):
        if widget.winfo_class() == 'TLabel':
            text = str(widget.cget('text'))
            if text:
                label_rows[text] = int(widget.grid_info().get('row', -1))
    assert label_rows['Nomor/Nama Dokumen'] == 0
    ordered = [
        'Tindakan *', 'Nama Jenis Dokumen *', 'Nomor Dokumen',
        'Dokumen Wajib Pajak', 'Tanggal Dokumen *', 'Tanda Terima Dokumen *',
        'Perihal Dokumen *', 'Pengirim Dokumen *', 'Keaslian Dokumen *',
        'Deskripsi Dokumen', 'Catatan & Komentar', 'Tag Dokumen',
        'Klasifikasi *', 'Bahasa *', 'Dokumen Fisik', 'Tahun Pajak',
        'Bulan Pajak', 'Mengarsipkan *',
    ]
    for label in ordered:
        assert label_rows[label] > 0
    assert label_rows['Tindakan *'] < label_rows['Bulan Pajak'] < label_rows['Mengarsipkan *']
    fields = editor._upload_dialog_fields
    editor._upload_dialog_save_button.invoke()
    assert editor._upload_dialog_error.get() == copy_text(
        'audit_program.error.upload_label')
    fields['label'].set('Nomor Uji')
    editor._upload_dialog_save_button.invoke()
    assert editor._upload_dialog_error.get() == copy_text(
        'audit_program.error.upload_file')
    source = tmp_path / 'Lampiran Uji.pdf'
    source.write_bytes(b'%PDF synthetic')
    monkeypatch.setattr(audit_program_window.filedialog, 'askopenfilename',
                        lambda **_: str(source))
    editor._upload_dialog_choose_button.invoke()
    fields['document_date'].set('2026-12-29')
    editor._upload_dialog_save_button.invoke()
    assert editor._upload_dialog_error.get() == copy_text(
        'audit_program.error.upload_date')
    fields['document_date'].set('29-12-2026')
    fields['tax_year'].set('26')
    editor._upload_dialog_save_button.invoke()
    assert editor._upload_dialog_error.get() == copy_text(
        'audit_program.error.upload_tax_year')
    dialog.destroy()
    root.update()
    assert editor._upload_dialog is None


def test_audit_program_upload_dialog_scope_drift_blocks_launch(
        window, tmp_path, monkeypatch):
    from spt_desktop import audit_program_window

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    url_b = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
             '00000000-0000-4000-8000-000000000002')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    starts = []

    def fake_start(*args, **kwargs):
        starts.append((args, kwargs))
        return 'synthetic-upload'

    editor._start_upload = fake_start
    source = tmp_path / 'Lampiran Uji.pdf'
    source.write_bytes(b'%PDF synthetic')
    monkeypatch.setattr(audit_program_window.filedialog, 'askopenfilename',
                        lambda **_: str(source))
    editor.upload_attachment_button.invoke()
    assert editor._upload_dialog is not None
    assert not editor._allowed('load_live')
    assert not editor._allowed('post')
    fields = editor._upload_dialog_fields
    fields['label'].set('Nomor Uji')
    editor._upload_dialog_choose_button.invoke()
    _commit_loaded_audit_draft(app, url_b)
    editor._upload_dialog_save_button.invoke()
    assert starts == []
    assert editor._upload_dialog_error.get() == copy_text(
        'audit_program.error.upload_start')
    dialog = editor._upload_dialog
    dialog.destroy()
    root.update()
    assert editor._upload_dialog is None and editor._upload_dialog_binding is None
    assert not editor._state.dialog_open

    editor._loaded_case_url = url_b
    editor._loaded_digest = 'c' * 64
    editor._loaded_overlay = {}
    editor._state.set_live_loaded(True)
    editor.upload_attachment_button.invoke()
    assert editor._upload_dialog is not None
    fields = editor._upload_dialog_fields
    fields['label'].set('Nomor Uji')
    editor._upload_dialog_choose_button.invoke()
    editor._state.begin_load()
    editor._upload_dialog_save_button.invoke()
    assert starts == []
    assert editor._upload_dialog_error.get() == copy_text(
        'audit_program.error.upload_start')
    editor._state.end_phase()
    editor._upload_dialog.destroy()
    root.update()


@pytest.mark.parametrize(('code', 'message_key', 'begin'), [
    ('audit_program.upload_stale', 'worker.audit_program.upload_stale', 'begin_upload'),
    ('audit_program.post_stale', 'worker.audit_program.post_stale', 'begin_post'),
])
def test_audit_program_stale_terminal_invalidates_provenance_and_keeps_draft(
        window, code, message_key, begin):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    editor.fields['period_start'].set('2025-02')
    before = editor._snapshot()
    getattr(editor._state, begin)()
    editor._apply_editor_state()
    editor.update_load({
        'type': 'terminal', 'status': 'BLOCKED', 'percent': 10,
        'message': copy_text(message_key), 'message_code': code})
    assert not editor._live_loaded and not editor._load_active
    assert editor._snapshot() == before
    assert editor.status.get() == copy_text(message_key)
    assert editor.load_button.instate(['!disabled'])
    for button in (editor.save_button, editor.post_button,
                   editor.upload_attachment_button):
        assert button.instate(['disabled'])


def test_audit_program_post_duplicate_refusal_keeps_live_provenance(window):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    editor._state.begin_post()
    editor._apply_editor_state()
    editor.update_load({
        'type': 'terminal', 'status': 'BLOCKED', 'percent': 10,
        'message': copy_text('worker.audit_program.post_duplicate'),
        'message_code': 'audit_program.post_duplicate'})
    assert editor._live_loaded and not editor._load_active
    assert editor.post_button.instate(['!disabled'])


def test_audit_program_upload_partial_invalidates_live_provenance(window, tmp_path):
    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    editor._upload_confirmed = True
    editor._state.begin_upload()
    editor._apply_editor_state()
    editor.update_load({'type': 'terminal', 'status': 'PARTIAL', 'percent': 99,
                        'message': copy_text('worker.audit_program.upload_partial')})
    assert not editor._live_loaded and not editor._upload_active
    assert editor.save_button.instate(['disabled'])
    assert editor.post_button.instate(['disabled'])
    assert 'jangan unggah ulang' in editor.status.get()


def test_audit_program_upload_confirmation_decline_is_not_confirmed(window, monkeypatch):
    from spt_desktop import audit_program_window

    root, app, _, _ = window
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    app.show_audit_program()
    editor, _draft = _commit_loaded_audit_draft(app, url)
    editor._state.begin_upload()
    fields = {
        'document_no': 'Nomor Dokumen Uji', 'document_date': '2026-12-29',
        'receipt_date': '2026-12-30', 'subject': 'Perihal Uji',
        'sender': 'Pengirim Uji', 'originality': 'Original',
        'description': 'Deskripsi Uji', 'notes': 'Catatan Uji',
        'tag': 'Tag Uji', 'language': 'id-ID', 'tax_year': '2025',
        'tax_month': 'TD.00706',
    }
    editor._active_upload_fields = dict(fields)
    packet = {'step': 'confirm_upload', 'case_url': url,
              'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
              'filename': 'Lampiran Uji.pdf', 'size': 14, 'sha256': 'a' * 64,
              'document_number': 'Nomor Uji', 'upload_fields': dict(fields)}
    captured = {}
    monkeypatch.setattr(audit_program_window.messagebox, 'askyesno',
                        lambda title, body, **kwargs: captured.update(body=body) or False)
    changed = dict(fields)
    changed['document_no'] = 'Nomor Berubah'
    assert editor._confirm_upload({**packet, 'upload_fields': changed}) == {
        'confirm': False}
    assert not captured
    assert editor._confirm_upload(packet) == {'confirm': False}
    assert editor._upload_confirmed is False
    assert 'Lampiran Uji.pdf' in captured['body']
    assert 'Nomor Dokumen Uji' in captured['body']
