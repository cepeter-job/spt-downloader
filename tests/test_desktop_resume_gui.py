"""Synthetic, offline contracts for the desktop resume picker and PARTIAL prompt."""
import gc
import tkinter as tk

import pytest

from spt_desktop.ui_copy import copy_text, format_text
from support_gui import button, named_widget, widgets


NPWP = '0000000000000001'


class ResumeController:
    def __init__(self):
        self.active = False
        self.operation = 'export'
        self.job_id = None
        self.starts = []
        self.resume_starts = []
        self.resume_error = None
        self.stops = 0
        self.closes = 0

    def start(self, npwp, year, browser, headless, *, detail_source='dom', account='',
              mpn_only=False, mpn_scoped_only=False):
        assert not self.active
        self.starts.append((npwp, year, browser, headless, detail_source, account,
                            mpn_only, mpn_scoped_only))
        self.job_id = f'synthetic-export-{len(self.starts)}'
        self.active = True
        self.operation = 'export'
        return self.job_id

    def start_resume(self, source_job_id, browser='msedge', headless=True, *,
                     account='', source_identity=None):
        # The real controller refuses to launch without the picker-bound
        # identity; keep the same gate so GUI tests prove it is threaded.
        if source_identity is None:
            raise ValueError('Resume identity required')
        if self.active:
            raise RuntimeError('Pekerjaan masih berjalan.')
        if self.resume_error is not None:
            raise self.resume_error
        self.resume_starts.append((source_job_id, browser, headless, account,
                                   source_identity))
        self.job_id = f'synthetic-resume-{len(self.resume_starts)}'
        self.active = True
        self.operation = 'export'
        return self.job_id

    def poll(self):
        return self.active

    def stop(self):
        self.stops += 1

    def close(self):
        self.closes += 1
        self.active = False


@pytest.fixture
def window(tmp_path, request):
    from spt_desktop import app as gui

    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    controller = ResumeController()
    app = gui.App(root, tmp_path, controller=controller, design_b=getattr(request, 'param', False))
    try:
        yield root, app, controller
    finally:
        controller.active = False
        try:
            if root.winfo_exists():
                app._dispose()
                for token in root.tk.splitlist(root.tk.call('after', 'info')):
                    root.after_cancel(token)
                root.destroy()
        except tk.TclError:
            # Root may already be gone during teardown; nothing to clean up.
            pass
        del app
        gc.collect()
        assert not errors, errors


def begin(app):
    app.npwp.set(NPWP)
    app.year.set('2025')
    app.start()


def attest(app, controller, job_id=None, identity=None):
    """Deliver the worker-certified fresh-export origin before terminal."""
    job = job_id or controller.job_id
    if identity is None:
        identity = resume_row(job)['source_identity']
    app.on_event({'job_id': job, 'type': 'resume_attest', 'stage': 'selection',
                  'percent': 30, 'resume_identity': identity})


def pump(root, condition, *, timeout=5.0):
    """Run the Tk loop until a background resume scan is delivered."""
    import time as _time

    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        root.update()
        if condition():
            return
        _time.sleep(0.01)
    raise AssertionError('resume scan did not deliver in time')


def has_resume_tree(dialog):
    return any(widget.winfo_name() == 'resume_jobs' for widget in widgets(dialog))


def resume_row(job_id, *, npwp=NPWP, year='2025', detail_source='json-first',
               selected_count=2, checkpoint_time=1_700_000_000.0,
               source_identity=None):
    if source_identity is None:
        source_identity = {
            'folder': [1, 2], 'inventory_sha256': '0' * 64,
            'selection_sha256': '1' * 64, 'npwp': npwp, 'year': year,
            'year_basis': 'period', 'detail_source': detail_source,
            'selected_ids_sha256': '2' * 64}
    return {'job_id': job_id, 'npwp': npwp, 'year': year,
            'detail_source': detail_source, 'selected_count': selected_count,
            'checkpoint_time': checkpoint_time,
            'source_identity': source_identity}


def terminal(controller, status, *, percent=90, output=None):
    return {'job_id': controller.job_id, 'type': 'terminal', 'status': status,
            'percent': percent, 'output': output, 'message': f'Synthetic {status}'}


def test_main_view_has_resume_button_wired_to_callback():
    from spt_desktop.ui_views import MainView

    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *args: errors.append(args)
    calls = []
    view = None
    try:
        view = MainView(
            root,
            on_start=lambda: calls.append('start'), on_stop=lambda: calls.append('stop'),
            on_settings=lambda: calls.append('settings'),
            on_open_result=lambda: calls.append('open'),
            on_faktur=lambda: calls.append('faktur'), on_mpn=lambda: calls.append('mpn'),
            on_kkp=lambda: calls.append('kkp'), on_kkp_ews=lambda: calls.append('kkp_ews'),
            on_kkp_ews_upload=lambda: calls.append('kkp_ews_upload'),
            on_resume=lambda: calls.append('resume'),
            on_audit_program=lambda: calls.append('audit_program'),
            on_my_cases=lambda: calls.append('my_cases'),
            on_merge_sedotan=lambda: calls.append('merge_sedotan'))
        view.pack(fill='both', expand=True)
        root.update_idletasks()
        assert view.resume_button.cget('text') == copy_text('tools.resume')
        assert view.resume_button in view._tool_buttons
        assert view._tool_buttons.index(view.resume_button) == (
            view._tool_buttons.index(view.kkp_ews_upload_button) + 1)
        view.resume_button.invoke()
        assert calls == ['resume']
    finally:
        if view is not None:
            view.dispose()
        for callback in root.tk.splitlist(root.tk.call('after', 'info')):
            root.after_cancel(callback)
        root.destroy()
        del view
        gc.collect()
        assert not errors, errors


@pytest.mark.parametrize('window', [False, True], indirect=True, ids=['legacy', 'workspace'])
def test_show_resume_lists_scanner_results_and_starts_selected_job(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    app.preferences.update(browser='chrome', headless=False, identifier='SYNTHETIC_ACCOUNT')
    rows = [
        resume_row('a' * 32, npwp='0000000000000001', year='2025',
                   detail_source='json-first', selected_count=2),
        resume_row('b' * 32, npwp='0000000000000002', year='2024',
                   detail_source='dom', selected_count=1),
    ]
    scanned = []

    def scan(workspace, *, check_cancel=None):
        scanned.append(workspace)
        return rows

    monkeypatch.setattr(gui, 'resumable_jobs', scan)
    app.view.resume_button.invoke()
    dialog = app._resume_dialog
    assert dialog is not None and dialog.title() == copy_text('tools.resume.title')
    assert dialog.grab_current() is dialog
    pump(root, lambda: has_resume_tree(dialog))
    assert scanned == [app.workspace]
    tree = named_widget(dialog, 'resume_jobs')
    assert tree.heading('npwp', 'text') == copy_text('tools.resume.column_npwp')
    assert tree.heading('year', 'text') == copy_text('tools.resume.column_year')
    assert tree.heading('source', 'text') == copy_text('tools.resume.column_source')
    assert tree.heading('count', 'text') == copy_text('tools.resume.column_count')
    assert tree.get_children() == ('resume-0', 'resume-1')
    assert tree.set('resume-0', 'npwp') == '0000000000000001'
    assert tree.set('resume-0', 'year') == '2025'
    assert tree.set('resume-0', 'source') == copy_text('main.source.label.json.hybrid.pilot')
    assert tree.set('resume-0', 'count') == '2'
    assert tree.set('resume-1', 'source') == copy_text('main.source.label.dom')
    start = button(dialog, copy_text('tools.resume.start'))
    assert start.instate(['disabled'])
    tree.selection_set('resume-0')
    tree.event_generate('<<TreeviewSelect>>')
    root.update()
    assert start.instate(['!disabled'])
    start.invoke()
    root.update()
    assert app._resume_dialog is None
    assert controller.resume_starts == [
        ('a' * 32, 'chrome', False, 'SYNTHETIC_ACCOUNT',
         rows[0]['source_identity'])]
    assert controller.active and app._ui_state.job_id == controller.job_id
    assert app.status.get() == copy_text('main.status.menyiapkan.aplikasi.untuk.mengunduh.spt')
    assert app.stop_button.instate(['!disabled'])
    assert app.view.resume_button.instate(['disabled'])


def test_show_resume_empty_list_shows_empty_copy_only(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    monkeypatch.setattr(gui, 'resumable_jobs',
                        lambda workspace, *, check_cancel=None: [])
    app.show_resume()
    dialog = app._resume_dialog
    assert dialog is not None and dialog.title() == copy_text('tools.resume.title')
    pump(root, lambda: any(
        widget.winfo_class() == 'TLabel'
        and str(widget.cget('text')) == copy_text('tools.resume.empty')
        for widget in widgets(dialog)))
    labels = [str(widget.cget('text')) for widget in widgets(dialog)
              if widget.winfo_class() == 'TLabel']
    assert labels == [copy_text('tools.resume.empty')]
    assert not [widget for widget in widgets(dialog) if widget.winfo_class() == 'Treeview']
    start = button(dialog, copy_text('tools.resume.start'))
    assert start.instate(['disabled'])
    button(dialog, copy_text('tools.resume.close')).invoke()
    root.update()
    assert app._resume_dialog is None
    assert not controller.resume_starts and not controller.active


def test_partial_terminal_prompts_and_resume_starts_same_job(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []

    def confirm(title, body, **kwargs):
        prompts.append((title, body, kwargs.get('parent')))
        return True

    monkeypatch.setattr(gui.messagebox, 'askyesno', confirm)
    attest(app, controller)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    pump(root, lambda: bool(prompts))
    assert prompts == [(copy_text('resume.prompt_title'),
                        format_text('resume.prompt_body', job=job_id,
                                    npwp=NPWP, year='2025', count='2'), app.root)]
    assert controller.resume_starts == [
        (job_id, app.preferences['browser'], app.preferences['headless'],
         app.preferences['identifier'],
         resume_row(job_id)['source_identity'])]
    assert controller.active and controller.job_id != job_id
    assert app._ui_state.job_id == controller.job_id
    assert app.stop_button.instate(['!disabled'])


def test_resumed_partial_terminal_prompts_again_with_source_job(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    source_job = 'a' * 32
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(source_job)])
    prompts = []

    def confirm(title, body, **kwargs):
        prompts.append((title, body, kwargs.get('parent')))
        return len(prompts) == 1

    monkeypatch.setattr(gui.messagebox, 'askyesno', confirm)
    identity = resume_row(source_job)['source_identity']
    assert app._start_resume(source_job, identity)
    first_job = controller.job_id
    assert first_job != source_job
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    pump(root, lambda: len(prompts) == 1)
    prompt_body = format_text('resume.prompt_body', job=source_job,
                              npwp=NPWP, year='2025', count='2')
    assert prompts == [(copy_text('resume.prompt_title'), prompt_body, app.root)]
    assert len(controller.resume_starts) == 2
    assert controller.resume_starts[-1] == (
        source_job, app.preferences['browser'], app.preferences['headless'],
        app.preferences['identifier'], identity)
    second_job = controller.job_id
    assert second_job != first_job
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    pump(root, lambda: len(prompts) == 2)
    assert prompts[-1][1] == prompt_body
    assert len(controller.resume_starts) == 2
    app._prompt_resume_partial()
    root.update()
    assert len(prompts) == 2


def test_fresh_export_after_resume_never_prompts_with_stale_source(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    source_job = 'a' * 32
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(source_job)])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    assert app._start_resume(source_job, resume_row(source_job)['source_identity'])
    controller.active = False
    app.on_event(terminal(controller, 'CANCELLED'))
    begin(app)
    assert controller.job_id != source_job
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    root.update()
    assert prompts == [] and len(controller.resume_starts) == 1


def test_cancelled_terminal_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    controller.active = False
    app.on_event(terminal(controller, 'CANCELLED'))
    assert prompts == [] and controller.resume_starts == []
    assert app._ui_state.terminal_status == 'CANCELLED'


def test_blocked_terminal_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    controller.active = False
    app.on_event(terminal(controller, 'BLOCKED'))
    assert prompts == [] and controller.resume_starts == []
    assert app._ui_state.terminal_status == 'BLOCKED'


def test_error_terminal_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    controller.active = False
    app.on_event(terminal(controller, 'ERROR'))
    assert prompts == [] and controller.resume_starts == []
    assert app._ui_state.terminal_status == 'ERROR'


def test_prompt_declined_starts_nothing(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []

    def decline(title, body, **kwargs):
        prompts.append((title, body))
        return False

    monkeypatch.setattr(gui.messagebox, 'askyesno', decline)
    attest(app, controller)
    controller.active = False
    event = terminal(controller, 'PARTIAL')
    app.on_event(event)
    pump(root, lambda: len(prompts) == 1)
    assert controller.resume_starts == [] and not controller.active
    assert app._ui_state.terminal_status == 'PARTIAL'
    app.on_event(event)
    app._prompt_resume_partial()
    root.update()
    assert len(prompts) == 1


def test_partial_terminal_without_checkpoint_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    assert prompts == [] and controller.resume_starts == []


def test_non_export_partial_terminal_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    controller.operation = 'faktur'
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    assert prompts == [] and controller.resume_starts == []


def test_partial_terminal_while_controller_active_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []
    monkeypatch.setattr(gui.messagebox, 'askyesno',
                        lambda *args, **kwargs: prompts.append(args) or True)
    app.on_event(terminal(controller, 'PARTIAL'))
    assert prompts == [] and controller.resume_starts == []
    assert app._ui_state.terminal_status is None


def test_start_failure_after_pick_shows_error_copy(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    job_id = 'c' * 32
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    controller.resume_error = ValueError('Folder pekerjaan tidak ditemukan.')
    errors = []
    monkeypatch.setattr(gui.messagebox, 'showerror',
                        lambda title, message, **kwargs: errors.append(
                            (title, message, kwargs.get('parent'))))
    app.show_resume()
    dialog = app._resume_dialog
    pump(root, lambda: has_resume_tree(dialog))
    tree = named_widget(dialog, 'resume_jobs')
    tree.selection_set('resume-0')
    tree.event_generate('<<TreeviewSelect>>')
    root.update()
    button(dialog, copy_text('tools.resume.start')).invoke()
    root.update()
    assert errors == [(copy_text('tools.resume.title'), copy_text('resume.error'), app.root)]
    assert app._resume_dialog is None
    assert not controller.active and controller.resume_starts == []


def test_prompt_resume_failure_shows_error_copy(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(gui, 'resumable_jobs', lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    monkeypatch.setattr(gui.messagebox, 'askyesno', lambda *args, **kwargs: True)
    controller.resume_error = ValueError('Folder pekerjaan tidak ditemukan.')
    errors = []
    monkeypatch.setattr(gui.messagebox, 'showerror',
                        lambda title, message, **kwargs: errors.append(
                            (title, message, kwargs.get('parent'))))
    attest(app, controller)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    pump(root, lambda: bool(errors))
    assert errors == [(copy_text('tools.resume.title'), copy_text('resume.error'), app.root)]
    assert not controller.active and controller.resume_starts == []


def test_close_before_scan_delivery_drops_stale_result(window, monkeypatch):
    from spt_desktop import app as gui
    import threading as _threading

    root, app, controller = window
    gate = _threading.Event()

    def slow_scan(workspace, *, check_cancel=None):
        gate.wait(5)
        return [resume_row('a' * 32)]

    monkeypatch.setattr(gui, 'resumable_jobs', slow_scan)
    app.show_resume()
    dialog = app._resume_dialog
    assert dialog is not None
    assert not has_resume_tree(dialog)
    app._close_resume()
    assert app._resume_dialog is None
    gate.set()
    root.update()
    app._poll_resume_scan(0, 'picker', (dialog, dialog))
    root.update()
    assert app._resume_dialog is None
    assert controller.resume_starts == [] and not controller.active


def test_replacement_resume_scan_cancels_previous_token_before_launch(
        window, monkeypatch):
    from spt_desktop import app as gui
    import threading as _threading

    root, app, controller = window
    release = _threading.Event()
    started = []

    def blocking_scan(workspace, *, check_cancel=None):
        started.append(check_cancel)
        check_cancel()
        release.wait(5)
        check_cancel()
        return []

    monkeypatch.setattr(gui, 'resumable_jobs', blocking_scan)
    try:
        _gen1, cancel1 = app._begin_resume_scan('picker', None)
        pump(root, lambda: len(started) >= 1)
        _gen2, cancel2 = app._begin_resume_scan('picker', None)
        assert cancel1.is_set()
        assert not cancel2.is_set()
        app._cancel_resume_scan()
        assert cancel2.is_set()
    finally:
        release.set()
        app._cancel_resume_scan()
    root.update()
    assert controller.resume_starts == [] and not controller.active


def test_terminal_scan_stale_generation_never_prompts(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    monkeypatch.setattr(
        gui, 'resumable_jobs',
        lambda workspace, *, check_cancel=None: [resume_row(job_id)])
    prompts = []
    monkeypatch.setattr(
        gui.messagebox, 'askyesno',
        lambda *args, **kwargs: prompts.append(args) or True)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    # A newer scan generation invalidates the in-flight terminal prompt.
    app._cancel_resume_scan()
    root.update()
    assert prompts == [] and controller.resume_starts == []


def test_terminal_prompt_refuses_identity_drift(window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    source_job = 'a' * 32
    identity = resume_row(source_job)['source_identity']
    drifted = resume_row(source_job, npwp='0000000000000099')
    monkeypatch.setattr(
        gui, 'resumable_jobs',
        lambda workspace, *, check_cancel=None: [drifted])
    prompts = []
    monkeypatch.setattr(
        gui.messagebox, 'askyesno',
        lambda *args, **kwargs: prompts.append(args) or True)
    assert app._start_resume(source_job, identity)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    root.update()
    # The background scan reproduced a different scope/identity than the
    # originating selection: no prompt, no restart.
    assert prompts == [] and len(controller.resume_starts) == 1


def test_fresh_partial_prompt_refuses_same_id_same_count_different_subset(
        window, monkeypatch):
    from spt_desktop import app as gui

    root, app, controller = window
    begin(app)
    job_id = controller.job_id
    original = resume_row(job_id)['source_identity']
    swapped = dict(original, selected_ids_sha256='f' * 64)
    monkeypatch.setattr(
        gui, 'resumable_jobs',
        lambda workspace, *, check_cancel=None: [
            resume_row(job_id, source_identity=swapped)])
    prompts = []
    monkeypatch.setattr(
        gui.messagebox, 'askyesno',
        lambda *args, **kwargs: prompts.append(args) or True)
    attest(app, controller, job_id, original)
    controller.active = False
    app.on_event(terminal(controller, 'PARTIAL'))
    root.update()
    # Same job ID, NPWP, year and count, but a different selected subset:
    # the certified fresh-export origin refuses automatic continuation.
    assert prompts == [] and controller.resume_starts == []


def test_close_reopen_old_result_first_then_new_picker_works(window, monkeypatch):
    from spt_desktop import app as gui
    import threading as _threading

    root, app, controller = window
    gate = _threading.Event()
    calls = []

    def scan(workspace, *, check_cancel=None):
        calls.append(1)
        if len(calls) == 1:
            gate.wait(5)
            return [resume_row('a' * 32)]
        return [resume_row('b' * 32)]

    monkeypatch.setattr(gui, 'resumable_jobs', scan)
    app.show_resume()
    app._close_resume()
    app.show_resume()
    dialog = app._resume_dialog
    assert dialog is not None
    gate.set()
    pump(root, lambda: has_resume_tree(dialog))
    tree = named_widget(dialog, 'resume_jobs')
    assert tree.get_children() == ('resume-0',)
    assert tree.set('resume-0', 'npwp') == NPWP
    tree.selection_set('resume-0')
    tree.event_generate('<<TreeviewSelect>>')
    root.update()
    assert button(dialog, copy_text('tools.resume.start')).instate(['!disabled'])
